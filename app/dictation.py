"""Accept raw mono 16 kHz signed little-endian PCM. The server never writes recordings."""

import asyncio
import os
from contextlib import asynccontextmanager

import httpx
from fastapi import APIRouter, HTTPException, Request

from . import identity
from .loop_lock import LoopLock

router = APIRouter(prefix="/api/audio", tags=["Диктовка"])
RETRY = "Распознавание сейчас недоступно. Введите запрос с клавиатуры."
BUSY = "Распознавание занято. Повторите через несколько секунд."
MIN_BYTES = 8000
MAX_BYTES = 2 * 16000 * 90
CAPACITY = 3
_PENDING = 0
_DECODER = LoopLock()


def settings():
    return os.getenv("RADAR_ASR_URL", "").rstrip("/"), os.getenv("RADAR_ASR_TOKEN", "")


@asynccontextmanager
async def reserve():
    # The API is a single event loop. Count uploads too, before allocating a buffer.
    global _PENDING
    if _PENDING >= CAPACITY:
        raise HTTPException(429, BUSY, headers={"Retry-After": "10"})
    _PENDING += 1
    try:
        yield
    finally:
        _PENDING -= 1


@asynccontextmanager
async def turn(request: Request):
    # Keep the decoder single-flight. A queued request never writes audio to disk.
    decoder = _DECODER.current()
    try:
        async with asyncio.timeout(50):
            await decoder.acquire()
    except TimeoutError:
        raise HTTPException(429, BUSY, headers={"Retry-After": "10"}) from None
    try:
        if await request.is_disconnected():
            raise HTTPException(499, "Диктовка отменена.")
        yield
    finally:
        decoder.release()


@router.post(
    "/transcriptions",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {
                    "schema": {"type": "string", "format": "binary"}
                }
            },
        }
    },
)
async def transcribe(request: Request):
    identity.user()
    url, token = settings()
    if not url or len(token) < 32:
        raise HTTPException(503, RETRY)
    if (
        request.headers.get("content-type") != "application/octet-stream"
        or "content-encoding" in request.headers
    ):
        raise HTTPException(415, "Нужна монофоническая запись PCM 16 кГц.")
    length = request.headers.get("content-length", "")
    if (
        not length.isascii()
        or not length.isdecimal()
        or len(length) > 8
        or int(length) > MAX_BYTES
    ):
        raise HTTPException(413, "Запись может длиться до 90 секунд.")
    if int(length) < MIN_BYTES or int(length) % 2:
        raise HTTPException(422, "Запись слишком короткая или повреждена.")
    async with reserve():
        data = bytearray()
        try:
            async with asyncio.timeout(15):
                async for part in request.stream():
                    if len(data) + len(part) > int(length):
                        raise HTTPException(413, "Слишком длинная запись.")
                    data.extend(part)
            if len(data) != int(length):
                raise HTTPException(422, "Неполная запись.")
            async with (
                turn(request),
                httpx.AsyncClient(
                    trust_env=False, timeout=httpx.Timeout(65, connect=3)
                ) as client,
            ):
                response = await client.post(
                    url + "/internal/v1/transcriptions",
                    headers={
                        "Authorization": "Bearer " + token,
                        "Content-Type": "application/octet-stream",
                    },
                    content=bytes(data),
                )
            if response.status_code == 429:
                raise HTTPException(429, BUSY)
            if response.status_code == 422:
                raise HTTPException(
                    422, "Речь не распознана. Повторите диктовку или введите текст."
                )
            response.raise_for_status()
            body = response.json()
            if (
                not isinstance(body, dict)
                or not isinstance(body.get("text"), str)
                or not body["text"].strip()
            ):
                raise ValueError
            return dict(text=body["text"].strip())
        except (ValueError, httpx.HTTPError, TimeoutError):
            raise HTTPException(503, RETRY) from None
        finally:
            data.clear()
