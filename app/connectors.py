"""Team-owned, revocable read grants. Never share connector credentials with the UI."""

import json
import os
from typing import Literal

import httpx
from cryptography.fernet import InvalidToken
from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, ValidationError
from starlette.concurrency import run_in_threadpool

from . import identity, mcp_reader, model_settings
from . import identity_db as repo
from .model_gateway import Strict
from .public_http import RemoteFailure, parse

router = APIRouter(prefix="/api/access/connectors", tags=["Источники агента"])


class Add(Strict):
    action: Literal["add"]
    team: str = Field(min_length=1, max_length=72)
    name: str = Field(min_length=2, max_length=96)
    link: mcp_reader.Link


class Remove(Strict):
    action: Literal["revoke"]
    id: str = Field(pattern="^[a-f0-9]{32}$")


def accessible(actor, row, team=None):
    if not row or row["revoked"] is not None or (team and row["team"] != team):
        return False
    return actor.admin or row["team"] in actor.teams


def options(c, actor):
    return [
        dict(
            id=r["id"],
            name=r["name"],
            team=r["team"],
            teamName=r["group_name"],
            kind=r["kind"],
        )
        for r in c.all("""SELECT a.id,a.name,a.team,a.kind,a.revoked,t.name AS group_name FROM agent_links a
                         JOIN teams t ON t.id=a.team WHERE a.revoked IS NULL ORDER BY t.name,a.name""")
        if accessible(actor, r)
    ]


def item(c, actor, key, team=None):
    row = c.one("SELECT * FROM agent_links WHERE id=?", (key,))
    return row if accessible(actor, row, team) else None


def configure(request):
    with repo.connect(write=True) as c:
        actor = identity.require_admin(c)
        if isinstance(request, Remove):
            old = item(c, actor, request.id)
            if not old:
                raise identity.AccessError("Источник уже отключён", 404)
            c.run(
                "UPDATE agent_links SET revoked=?,secret='' WHERE id=?",
                (identity.now(), request.id),
            )
            identity.trail(c, actor.id, "connector.revoke", request.id, old["team"])
        else:
            if not c.one("SELECT id FROM teams WHERE id=?", (request.team,)):
                raise identity.AccessError("Команда не найдена", 404)
            name = " ".join(request.name.split())
            secret = request.link.key.get_secret_value()
            if len(name) < 2 or (secret and secret in name):
                raise identity.AccessError("Проверьте название источника", 422)
            if c.one(
                "SELECT id FROM agent_links WHERE team=? AND name=? AND revoked IS NULL",
                (request.team, name),
            ):
                raise identity.AccessError(
                    "В команде уже есть источник с таким названием", 409
                )
            key = identity.uid()
            sealed = (
                model_settings.vault()
                .encrypt(json.dumps(request.link.wire(), ensure_ascii=False).encode())
                .decode()
            )
            c.run(
                """INSERT INTO agent_links(id,name,team,kind,secret,creator,created) VALUES(?,?,?,?,?,?,?)""",
                (
                    key,
                    name,
                    request.team,
                    request.link.kind,
                    sealed,
                    actor.id,
                    identity.now(),
                ),
            )
            identity.trail(c, actor.id, "connector.add", key, request.team)
        return options(c, actor)


@router.get("")
def registered():
    with repo.connect() as c:
        return options(c, identity.require_admin(c))


@router.post("")
async def update(request: Request):
    if not identity.user().admin:
        raise identity.AccessError()
    try:
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > 14500:
                raise ValueError
            body.extend(part)
        raw = parse(bytes(body))
        if not isinstance(raw, dict):
            raise ValueError
        value = (
            Remove.model_validate(raw)
            if raw.get("action") == "revoke"
            else Add.model_validate(raw)
        )
        return await run_in_threadpool(configure, value)
    except RemoteFailure as problem:
        detail = (
            "Хранилище ключей недоступно"
            if problem.code == "vault"
            else "Нужен публичный адрес HTTPS без логина и параметров"
        )
        raise HTTPException(422, detail) from None
    except (ValidationError, ValueError, TypeError, RecursionError):
        raise HTTPException(
            422, "Проверьте название, адрес и настройки чтения источника MCP."
        ) from None


def via_agent(link):
    root = os.getenv("RADAR_AGENT_URL", "").rstrip("/")
    if not root:
        return mcp_reader.fetch(link)
    token = os.environ.get("RADAR_AGENT_TOKEN", "")
    if not token:
        raise RemoteFailure("provider")
    try:
        with httpx.Client(
            trust_env=False, timeout=httpx.Timeout(44, connect=4)
        ) as client:
            result = client.post(
                root + "/internal/v1/connector",
                json=link.wire(),
                headers={"Authorization": "Bearer " + token},
            )
            result.raise_for_status()
            data = result.json()
            if data.get("error"):
                raise RemoteFailure("provider")
            return data["items"]
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        raise RemoteFailure("provider") from None


def unavailable():
    return dict(
        summary="Доступ к источнику MCP отозван. Его материалы исключены из отчёта.",
        count=0,
        items=[],
        unavailable=True,
    )


def read(row):
    from .research_tools import cite, public_url, result

    try:
        raw = model_settings.vault().decrypt(row["secret"].encode())
        link = mcp_reader.Link.model_validate_json(raw)
        values = via_agent(link)
        url = public_url(link.target) if link.kind == "resource" else ""
        items = [
            cite(
                "",
                row["name"],
                text,
                url,
                "mcp",
                loc="Открыть ресурс" if url else "Источник команды",
            )
            for text in values
        ]
        return result(
            items,
            "Источник команды · "
            + row["name"]
            + ". Данные MCP требуют сверки с тарифным документом.",
        )
    except (InvalidToken, ValueError, TypeError):
        return dict(
            summary="Источник MCP недоступен или вернул неподходящие данные.",
            count=0,
            items=[],
            unavailable=True,
        )
