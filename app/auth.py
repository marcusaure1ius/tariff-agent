"""Secure browser sessions. Shared credentials are disabled in personal mode."""

import json
import os
import secrets
import threading
import time
from collections import deque

import bcrypt
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from . import identity

COOKIE = "__Host-radar"
LIFETIME = 12 * 60 * 60
_lock = threading.Lock()
_sessions = {}
_attempts = deque()


def required():
    return identity.enabled() or bool(
        os.getenv("RADAR_HOST") or os.getenv("RADAR_HASH")
    )


def authorized(request):
    if not required():
        return True
    token = request.cookies.get(COOKIE, "")
    if identity.enabled():
        return identity.verify_session(token) is not None
    with _lock:
        return _sessions.get(token, 0) > time.monotonic()


def denied():
    return JSONResponse(
        {"detail": "Войдите в Тарифный радар"},
        status_code=401,
        headers={"Cache-Control": "no-store"},
    )


async def credentials(request: Request, action):
    if not required():
        return JSONResponse({"ok": True})
    error = JSONResponse({"detail": "Неверный логин или пароль"}, status_code=401)
    # Caddy overwrites the forwarded address. Direct connections are only local.
    ip = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
    if not ip:
        ip = request.client.host if request.client else "local"
    now = time.monotonic()
    with _lock:
        while _attempts and now - _attempts[0][0] >= 60:
            _attempts.popleft()
        if len(_attempts) >= 40 or sum(a == ip for _, a in _attempts) >= 8:
            return JSONResponse(
                {"detail": "Слишком много попыток. Попробуйте через минуту."},
                status_code=429,
                headers={"Retry-After": "60"},
            )
        _attempts.append((now, ip))
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        return error
    try:
        # Keep malformed bodies and password values out of validation responses.
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > (8192 if identity.enabled() else 1024):
                return error
            body.extend(part)
        data = json.loads(body)
        if not isinstance(data, dict) or not isinstance(data.get("password"), str):
            return error
        if identity.enabled():
            previous = request.cookies.get(COOKIE)
            if action == "activate":
                token = await run_in_threadpool(
                    identity.activate,
                    data.get("token"),
                    data.get("username"),
                    data.get("name"),
                    data.get("password"),
                    previous,
                )
            elif action == "change":
                token = await run_in_threadpool(
                    identity.change_password, data.get("previous"), data["password"]
                )
            else:
                token = await run_in_threadpool(
                    identity.authenticate,
                    data.get("username"),
                    data["password"],
                    previous,
                )
            return cookie(token)
        password = data["password"].encode()
        if not 1 <= len(password) <= 72:
            return error
        valid = await run_in_threadpool(
            bcrypt.checkpw, password, os.environ.get("RADAR_HASH", "").encode()
        )
    except (ValueError, RecursionError):
        return error
    if not valid or data.get("username") != "radar":
        return error
    token = secrets.token_urlsafe(32)
    with _lock:
        _sessions.pop(request.cookies.get(COOKIE), None)
        for key in list(_sessions):
            if _sessions[key] <= now:
                del _sessions[key]
        if len(_sessions) >= 32:
            del _sessions[next(iter(_sessions))]
        _sessions[token] = now + LIFETIME
    return cookie(token)


async def login(request: Request):
    return await credentials(request, "login")


async def activate(request: Request):
    return await credentials(request, "activate")


async def change(request: Request):
    return await credentials(request, "change")


def cookie(token):
    response = JSONResponse({"ok": True})
    response.set_cookie(
        COOKIE, token, max_age=LIFETIME, secure=True, httponly=True, samesite="strict"
    )
    return response


def logout(request: Request):
    if identity.enabled():
        identity.logout(request.cookies.get(COOKIE))
    with _lock:
        _sessions.pop(request.cookies.get(COOKIE), None)
    response = JSONResponse({"ok": True})
    response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict")
    return response
