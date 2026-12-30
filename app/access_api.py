"""Personal session policies and workspace administration."""

from typing import Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from . import identity, identity_db

router = APIRouter(prefix="/api/access", tags=["Доступ"])
Role = Literal["lead", "editor", "observer"]
# Allow only known query operations and writes scoped to the authenticated user.
PERSONAL_POSTS = {
    "/api/logout",
    "/api/login",
    "/api/activate",
    "/api/access/password",
    "/api/access/clients",
    "/api/access/preferences",
    "/api/profiles/insights",
    "/api/comparison-groups",
    "/api/indices",
    "/api/profiles/calculate",
    "/api/profiles/simulate",
    "/api/profiles/save",
    "/api/watch",
    "/api/scenario",
    "/api/compare",
    "/api/placements/compare",
    "/api/ask",
    "/api/tasks",
    "/api/inbox",
    "/api/audio/transcriptions",
    "/api/tasks/draft",
    "/api/research",
    "/api/research/cancel",
    "/api/research/resume",
    "/api/research/share",
    "/api/research/withdraw",
    "/api/skills/trial",
    "/api/skills/activate",
    "/api/skills/replay",
    "/api/skills/disable",
}
LEAD_POSTS = {
    "/api/access/invitations",
    "/api/access/revoke",
    "/api/access/membership",
}


PERSONAL_GETS = {
    "access",
    "access/clients",
    "research",
    "tasks",
    "inbox",
    "skills",
    "health",
    "overview/activity",
    "build",
    "state",
    "knowledge",
    "profiles",
    "comparison-groups",
    "indices",
    "overview",
    "coverage",
    "placements",
    "products",
    "digests",
    "changes",
    "news",
    "tariffs",
}


def allowed(actor, method, path):
    if actor.admin:
        return True
    if method in {"GET", "HEAD"}:
        if not path.startswith("/api/"):
            return True
        key = path.removeprefix("/api/")
        return (
            key in PERSONAL_GETS
            or key.startswith(
                (
                    "tasks/",
                    "research/",
                    "sources/pages/",
                    "file/",
                    "evidence/",
                    "text/",
                    "jobs/",
                )
            )
            or (key.startswith("sources/") and key.endswith("/history"))
        )
    if path in LEAD_POSTS:
        return method == "POST" and "lead" in actor.teams.values()
    return method == "POST" and path in PERSONAL_POSTS


def problem(_, exc):
    return JSONResponse(
        {"detail": exc.detail},
        status_code=exc.status,
        headers={"Cache-Control": "private, no-store"},
    )


def private(s):
    if not identity.enabled():
        return s
    user = identity.user()
    try:
        settings = identity_db.settings(user.id)
    except PermissionError:
        raise identity.AccessError() from None
    s = dict(
        s,
        **{
            key: settings.get(key, default)
            for key, default in [
                ("watch", {}),
                ("custom_profiles", []),
                ("preferences", {}),
            ]
        },
    )
    s["personalSettings"] = settings.get("browser", {})
    if s["custom_profiles"]:
        s.pop("profile_insights", None)
    return s


def save(update):
    try:
        return identity_db.settings(identity.user().id, update)
    except PermissionError:
        raise identity.AccessError() from None


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Team(Strict):
    name: str = Field(min_length=2, max_length=64)


class Invite(Strict):
    team: str = Field(min_length=1, max_length=64)
    role: Role


class Revoke(Strict):
    id: str = Field(min_length=32, max_length=32)


class Assignment(Strict):
    team: str = Field(min_length=1, max_length=64)
    account: str = Field(min_length=32, max_length=32)
    role: Role | None


class Account(Strict):
    account: str = Field(min_length=32, max_length=32)
    active: bool


@router.get("")
def access():
    return identity.directory()


@router.post("/teams")
def team(item: Team):
    return identity.create_team(item.name)


@router.post("/invitations")
def invite(item: Invite):
    return identity.invitation(item.team, item.role)


@router.post("/revoke")
def revoke(item: Revoke):
    identity.cancel(item.id)
    return {"ok": True}


@router.post("/membership")
def manage(item: Assignment):
    identity.membership(item.team, item.account, item.role)
    return {"ok": True}


@router.post("/status")
def status(item: Account):
    identity.set_active(item.account, item.active)
    return {"ok": True}


class PersonalChoice(Strict):
    key: Literal["radar.month.1", "radar.portraits.v1", "radar.simulations.v1"]
    value: str = Field(max_length=100000)


@router.post("/preferences")
def preferences(item: PersonalChoice):
    import json

    try:
        value = json.loads(item.value)
    except (ValueError, RecursionError):
        raise identity.AccessError("Не удалось сохранить настройку", 422) from None
    formats = {
        "radar.month.1": dict,
        "radar.portraits.v1": dict,
        "radar.simulations.v1": list,
    }
    if not isinstance(value, formats[item.key]):
        raise identity.AccessError("Проверьте формат настройки", 422)

    def update(d):
        d.setdefault("browser", {})[item.key] = item.value

    save(update)
    return {"ok": True}
