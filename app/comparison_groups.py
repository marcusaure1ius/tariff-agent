"""Reusable bank cohorts. Store a copy of the members with each saved task."""

import json
import re
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import Field, model_validator

from . import identity, sources, workspaces
from . import identity_db as repo
from .model_gateway import Strict

router = APIRouter(prefix="/api/comparison-groups", tags=["Группы сравнения"])

PRESETS = (
    (
        "market",
        "Весь рынок",
        tuple(sources.BANKS),
        r"по всему рынку|весь рынок|у всех банков",
    ),
    (
        "key",
        "Ключевые конкуренты",
        ("alfa", "sber", "tbank", "tochka", "vtb", "psb"),
        r"(?:основн|ключев)\w+\s+конкурент\w*",
    ),
    (
        "digital",
        "Цифровые банки",
        ("alfa", "tbank", "tochka", "modul", "delo", "ozon", "wb"),
        r"цифров\w+\s+банк\w*",
    ),
    (
        "marketplaces",
        "Банки маркетплейсов",
        ("alfa", "ozon", "wb"),
        r"банк\w+\s+маркетплейс\w*",
    ),
)


def presets():
    return [
        dict(id=key, name=name, banks=list(banks)) for key, name, banks, _ in PRESETS
    ]


def match(text):
    hits = [
        (name, list(banks))
        for _, name, banks, pattern in PRESETS
        if re.search(pattern, text, re.I)
    ]
    # Ambiguous requests remain editable without merging two different cohorts.
    return hits[0] if len(hits) == 1 else ("", [])


class Change(Strict):
    action: Literal["save", "archive"] = "save"
    id: str | None = Field(default=None, pattern="^[a-f0-9]{32}$")
    version: int = Field(default=0, strict=True, ge=0)
    team: str | None = Field(default=None, min_length=1, max_length=64)
    name: str = Field(default="", max_length=90)
    banks: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def valid(self):
        if bool(self.id) != bool(self.version):
            raise ValueError("Укажите версию изменяемой группы")
        if self.action == "archive":
            if not self.id:
                raise ValueError("Укажите группу для удаления")
            return self
        self.name = " ".join(self.name.split())
        if (
            len(self.name) < 2
            or not self.name.isprintable()
            or self.name.casefold() in {r["name"].casefold() for r in presets()}
        ):
            raise ValueError("Укажите своё название группы")
        if (
            len(set(self.banks)) != len(self.banks)
            or set(self.banks) - sources.BANKS.keys()
            or not set(self.banks) - {"alfa"}
        ):
            raise ValueError("Добавьте хотя бы одного конкурента из реестра")
        self.banks = list(dict.fromkeys(["alfa", *self.banks]))
        return self


def visible(c, actor, space):
    if space:
        workspaces.check(c, actor, space)
    clause = "team=?" if space else "team IS NULL AND creator=?"
    groups = c.all(
        "SELECT id,name,banks,version,team,updated FROM comparison_groups WHERE archived=0 AND "
        + clause
        + " ORDER BY normalized",
        (space or actor.id,),
    )
    return presets() + [dict(row, banks=json.loads(row["banks"])) for row in groups]


@router.get("")
def listing(team: str = Query(default="", max_length=64)):
    if not identity.enabled():
        return dict(groups=presets(), canEdit=False, teams=[])
    with repo.connect() as c:
        actor = workspaces.user(c)
        return dict(
            groups=visible(c, actor, team or None),
            canEdit=not team or workspaces.editor(actor, team),
            teams=workspaces.spaces(c, actor),
        )


@router.post("")
def update(change: Change):
    identity.user()
    with repo.connect(write=True) as c:
        actor = workspaces.user(c)
        space = change.team
        if space:
            workspaces.check(c, actor, space, write=True)
        old = None
        if change.id:
            old = c.one(
                "SELECT * FROM comparison_groups WHERE id=? AND archived=0",
                (change.id,),
            )
            if (
                not old
                or old["team"] != space
                or (not space and old["creator"] != actor.id)
            ):
                raise identity.AccessError("Группа недоступна", 404)
            if old["version"] != change.version:
                raise identity.AccessError("Группа изменилась. Обновите список.", 409)
        stamp = identity.now()
        version = change.version + 1
        key = change.id or identity.uid()
        archived = int(change.action == "archive")
        name, banks = (
            (old["name"], old["banks"])
            if archived
            else (change.name, json.dumps(change.banks))
        )
        if not archived:
            existing = visible(c, actor, space)
            if any(
                row["name"].casefold() == name.casefold() and row["id"] != key
                for row in existing
            ):
                raise identity.AccessError(
                    "Это имя уже занято в выбранном пространстве.", 409
                )
        if old is None:
            c.run(
                "INSERT INTO comparison_groups(id,creator,team,name,normalized,banks,version,updated,archived) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    key,
                    actor.id,
                    space,
                    name,
                    name.casefold(),
                    banks,
                    version,
                    stamp,
                    archived,
                ),
            )
        else:
            c.run(
                "UPDATE comparison_groups SET name=?,normalized=?,banks=?,version=?,updated=?,archived=? WHERE id=?",
                (name, name.casefold(), banks, version, stamp, archived, key),
            )
        c.run(
            "INSERT INTO comparison_group_versions(id,version,actor,updated,name,banks,archived) VALUES(?,?,?,?,?,?,?)",
            (key, version, actor.id, stamp, name, banks, archived),
        )
        identity.trail(c, actor.id, "group." + change.action, key, space, str(version))
        return dict(id=key, version=version, groups=visible(c, actor, space))
