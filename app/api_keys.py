"""Short lived, revocable integration keys. Browser cookies cannot be used as API keys."""

import secrets
import threading
import time
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Literal

from fastapi import APIRouter
from pydantic import Field, model_validator

from . import identity
from . import identity_db as db
from .model_gateway import Strict

router = APIRouter(prefix="/api/access/clients", tags=["Доступ к API"])
Audience = Literal["data", "agent", "mcp"]
PREFIX = "tr1_"
WINDOW = 60
MAX_PER_MINUTE = 60
CAP = 12
lock = threading.Lock()
counters = {}


@dataclass(frozen=True)
class Client:
    id: str
    principal: identity.Principal
    audience: str


current: ContextVar[Client | None] = ContextVar("integration_client", default=None)


def active():
    value = current.get()
    if not value:
        raise identity.AccessError("Нужен ключ интеграции", 401)
    return value


def eligible(actor):
    if not (actor.admin or actor.teams):
        raise identity.AccessError("Нет доступа к рабочему пространству")


def validate(bearer, scope, *, limit=True):
    if not identity.enabled() or not bearer.startswith("Bearer " + PREFIX):
        raise identity.AccessError("Нужен ключ интеграции", 401)
    digest = identity.digest(bearer[len(PREFIX) + 7 :])
    if not digest:
        raise identity.AccessError("Некорректный или отозванный ключ", 401)
    with db.connect() as c:
        key = c.one(
            "SELECT id,owner,audience FROM api_clients WHERE digest=? AND revoked IS NULL AND expires>?",
            (digest, identity.now()),
        )
        if not key:
            raise identity.AccessError("Некорректный или отозванный ключ", 401)
        actor = identity.lookup(c, key["owner"])
        eligible(actor)
    if (
        scope != "docs"
        and key["audience"] != scope
        and not (scope == "data" and key["audience"] == "agent")
    ):
        raise identity.AccessError("Доступ к этой операции не выдан")
    if limit:
        now = int(time.monotonic()) // WINDOW
        with lock:
            expired = [k for k, v in counters.items() if v[0] != now]
            for k in expired:
                del counters[k]
            n = counters.get(key["id"], (now, 0))[1]
            if n >= MAX_PER_MINUTE:
                raise identity.AccessError(
                    "Слишком много запросов. Повторите через минуту.", 429
                )
            counters[key["id"]] = (now, n + 1)
    return Client(key["id"], actor, key["audience"])


class Issue(Strict):
    action: Literal["create", "revoke"]
    label: str = Field(default="", max_length=70)
    audience: Audience = "data"
    hours: Literal[1, 24, 168, 720] = 24
    id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")

    @model_validator(mode="after")
    def check(self):
        self.label = " ".join(self.label.split())
        if self.action == "create":
            if (
                self.id
                or len(self.label) < 2
                or not self.label.isprintable()
                or self.label.startswith(PREFIX)
            ):
                raise ValueError("Укажите имя интеграции")
        elif not self.id:
            raise ValueError("Выберите ключ")
        return self


def listing(c, actor):
    return [
        dict(item)
        for item in c.all(
            "SELECT id,label,audience,created,expires FROM api_clients WHERE owner=? AND revoked IS NULL AND expires>? ORDER BY created DESC,id",
            (actor.id, identity.now()),
        )
    ]


@router.get("")
def keys():
    with db.connect() as c:
        actor = identity.lookup(c, identity.user().id)
        eligible(actor)
        return dict(items=listing(c, actor), limit=CAP)


@router.post("")
def update(item: Issue):
    with db.connect(write=True) as c:
        actor = identity.lookup(c, identity.user().id)
        token = None
        stamp = identity.now()
        if item.action == "create":
            eligible(actor)
            if len(listing(c, actor)) >= CAP:
                raise identity.AccessError("Отзовите один из действующих ключей.", 409)
            raw = secrets.token_urlsafe(32)
            key = identity.uid()
            c.run(
                "INSERT INTO api_clients(id,owner,label,audience,digest,created,expires) VALUES (?,?,?,?,?,?,?)",
                (
                    key,
                    actor.id,
                    item.label,
                    item.audience,
                    identity.digest(raw),
                    stamp,
                    stamp + item.hours * 3600,
                ),
            )
            token = PREFIX + raw
        else:
            key = item.id
            if (
                c.run(
                    "UPDATE api_clients SET revoked=? WHERE id=? AND owner=? AND revoked IS NULL",
                    (stamp, key, actor.id),
                ).rowcount
                != 1
            ):
                raise identity.AccessError("Ключ недоступен", 404)
        identity.trail(c, actor.id, "api." + item.action, key)
        return dict(items=listing(c, actor), id=key, limit=CAP, token=token)
