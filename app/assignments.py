"""Persistent personal and team work. Every write and run is checked server-side."""

import json
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import Field

from . import (
    account_change,
    book_skills,
    comparison_groups,
    connectors,
    identity,
    model_settings,
    research,
    snapshots,
    sources,
    tax_draft,
    workspaces,
)
from . import identity_db as repo
from .model_gateway import Strict
from .site_query import Clarify
from .task_spec import AreaError, Key, Prompt, Task, interpret

router = APIRouter(prefix="/api/tasks", tags=["Поручения"])
Team = Annotated[str, Field(min_length=1, max_length=64)]


class Save(Strict):
    action: Literal["draft", "confirm"]
    team: Team | None = None
    id: Key | None = None
    version: int = Field(default=0, ge=0, strict=True)
    requestId: str = Field(default="", pattern=r"^[\w-]{0,64}$")
    task: Task


class Control(Strict):
    action: Literal["pause", "resume", "run", "archive"]
    id: Key
    version: int = Field(ge=1, strict=True)


Command = Annotated[Save | Control, Field(discriminator="action")]


def load(c, actor, key, *, write=False):
    row = c.one("SELECT * FROM assignments WHERE id=?", (key,))
    if not row or (not row["team"] and actor.id != row["creator"]):
        raise identity.AccessError("Задание недоступно", 404)
    if row["team"]:
        workspaces.check(c, actor, row["team"], write=write)
    return row


def scope(c, actor, item, *, launch=False):
    team = item.team
    if team:
        workspaces.check(c, actor, team, write=True)
    task = item.task
    if task.skill:
        rule = book_skills.active(c, actor, task.skill, team)
        if task.banks and task.banks != [rule["bank"]]:
            raise identity.AccessError("Навык относится к другому банку.", 422)
    if task.connector and not connectors.item(c, actor, task.connector, team):
        raise identity.AccessError("У вас нет доступа к этому источнику MCP.")
    if (task.browser or task.page) and not research.can_browse(actor):
        raise identity.AccessError("Поиск через браузер отключён.")
    if launch:
        workspaces.ensure_tools(
            c, team, model=task.model, browser=task.browser or bool(task.page)
        )
        if task.model:
            profile = model_settings.current(c)
            if not profile or not profile["enabled"] or not profile["verified"]:
                raise identity.AccessError(
                    "Подключите модель или выберите локальный поиск.", 409
                )


def preview_slot(task, now):
    try:
        slot = task.when.next(now, first=True)
        list(task.requests(slot))
        return slot
    except ValueError as exc:
        raise identity.AccessError(
            "Проверьте дату и параметры поручения." if "\n" in str(exc) else str(exc),
            422,
        ) from None


def save(c, actor, item, now):
    scope(c, actor, item, launch=item.action == "confirm")
    team = item.team
    spec = item.task.model_dump_json()
    status = "active" if item.action == "confirm" else "draft"
    next_at = preview_slot(item.task, now) if status == "active" else None
    origin = f"{actor.id}:{item.requestId}" if item.requestId else None
    if not item.id:
        if item.version:
            raise identity.AccessError("У нового задания нет версии.", 422)
        if origin:
            old = c.one("SELECT * FROM assignments WHERE origin=?", (origin,))
            if old:
                if (
                    old["team"] != team
                    or Task.model_validate_json(old["spec"]) != item.task
                    or old["version"] != 1
                    or (old["status"] == "draft") != (status == "draft")
                ):
                    raise identity.AccessError(
                        "Этот запрос уже использован с другими параметрами.", 409
                    )
                return old["id"]
        key = identity.uid()
        c.run(
            """INSERT INTO assignments(id,creator,team,origin,created,updated,version,spec,status,next_at)
                 VALUES(?,?,?,?,?,?,1,?,?,?)""",
            (key, actor.id, team, origin, now, now, spec, status, next_at),
        )
    else:
        old = load(c, actor, item.id, write=True)
        guard(old, item)
        if old["team"] != team:
            raise identity.AccessError(
                "Нельзя менять владельца существующего задания.", 409
            )
        if old["status"] == "archived":
            raise identity.AccessError("Задание в архиве.", 409)
        key = item.id
        # A time-only edit preserves the remembered side of a threshold.
        prior = Task.model_validate_json(old["spec"])
        omit = {"title", "when", "format"}
        baseline = (
            old["baseline"]
            if prior.model_dump(exclude=omit) == item.task.model_dump(exclude=omit)
            else None
        )
        c.run(
            """UPDATE assignments SET spec=?,updated=?,version=version+1,status=?,next_at=?,baseline=?,problem=''
               WHERE id=?""",
            (spec, now, status, next_at, baseline, key),
        )
    record(c, actor, key, item.action, now)
    return key


def guard(row, item):
    if row["version"] != item.version:
        raise identity.AccessError(
            "Задание уже изменилось. Обновите список перед сохранением.", 409
        )


def record(c, actor, key, action, now):
    updated = c.one("SELECT * FROM assignments WHERE id=?", (key,))
    c.run(
        """INSERT INTO assignment_versions(task,version,actor,created,action,spec)
            VALUES(?,?,?,?,?,?)""",
        (key, updated["version"], actor.id, now, action, updated["spec"]),
    )
    identity.trail(
        c, actor.id, "task." + action, key, updated["team"], str(updated["version"])
    )


def control(c, actor, item, now):
    old = load(c, actor, item.id, write=True)
    guard(old, item)
    task = Task.model_validate_json(old["spec"])
    action = item.action
    allowed = {
        "pause": {"active"},
        "resume": {"paused", "blocked"},
        "run": {"active", "completed", "blocked"},
        "archive": {"active", "paused", "draft", "completed", "blocked"},
    }
    if old["status"] not in allowed[action]:
        raise identity.AccessError("Это действие недоступно в текущем состоянии.", 409)
    if action == "run" and c.one(
        "SELECT id FROM assignment_runs WHERE task=? AND status='running'", (item.id,)
    ):
        raise identity.AccessError("Предыдущий запуск ещё выполняется.", 409)
    status = {"pause": "paused", "archive": "archived"}.get(action, "active")
    due = None
    if status == "active":
        scope(
            c, actor, Save(action="confirm", task=task, team=old["team"]), launch=True
        )
        due = now if action == "run" else preview_slot(task, now)
    c.run(
        """UPDATE assignments SET version=version+1,updated=?,status=?,next_at=?,problem='' WHERE id=?""",
        (now, status, due, item.id),
    )
    record(c, actor, item.id, action, now)
    return item.id


def entry(row):
    spec = json.loads(row["spec"])
    return dict(
        id=row["id"],
        team=row["team"],
        title=spec["title"],
        status=row["status"],
        version=row["version"],
        created=row["created"],
        updated=row["updated"],
        next=row["next_at"],
        when=spec["when"],
        problem=row["problem"],
    )


def history(c, key, requested=None):
    output = []
    runs = c.all(
        """SELECT r.*,v.spec FROM assignment_runs r JOIN assignment_versions v
            ON v.task=r.task AND v.version=r.version WHERE r.task=? AND
            (r.id=? OR r.id IN (SELECT id FROM assignment_runs WHERE task=? ORDER BY planned DESC,started DESC,version DESC LIMIT 50))
            ORDER BY r.planned DESC,r.started DESC,r.version DESC""",
        (key, requested or "", key),
    )
    if requested and not any(x["id"] == requested for x in runs):
        raise identity.AccessError("Этот запуск недоступен.", 404)
    if not runs:
        return []
    groups = {x["id"]: [] for x in runs}
    args = ",".join("?" for _ in groups)
    for entry in c.all(
        """SELECT s.run,s.study,s.product,r.status,r.created FROM assignment_steps s
            JOIN research r ON r.id=s.study WHERE s.run IN ("""
        + args
        + ") ORDER BY s.product",
        tuple(groups),
    ):
        groups[entry.pop("run")].append(entry)
    for r in runs:
        steps = groups[r["id"]]
        output.append(
            dict(
                id=r["id"],
                version=r["version"],
                planned=r["planned"],
                format=json.loads(r["spec"])["format"],
                started=r["started"],
                finished=r["finished"],
                status=r["status"],
                message=r["message"],
                alert=bool(r["alert"]),
                studies=steps,
            )
        )
    return output


def detail(c, actor, key, requested=None):
    row = load(c, actor, key)
    author = c.one("SELECT display_name FROM accounts WHERE id=?", (row["creator"],))
    revisions = c.all(
        """SELECT v.version,v.created,v.action,a.display_name AS author FROM assignment_versions v
             JOIN accounts a ON a.id=v.actor WHERE v.task=? ORDER BY version DESC LIMIT 40""",
        (key,),
    )
    info = dict(
        entry(row),
        author=author["display_name"],
        history=history(c, key, requested),
        versions=revisions,
        canEdit=not row["team"] or workspaces.editor(actor, row["team"]),
    )
    spec = json.loads(row["spec"])
    if spec.get("connector") and not connectors.item(
        c, actor, spec["connector"], row["team"]
    ):
        spec["connector"] = None
        info["missingConnector"] = True
    if spec.get("skill"):
        try:
            book_skills.active(c, actor, spec["skill"], row["team"])
        except identity.AccessError:
            spec["skill"] = None
            info["missingSkill"] = True
    return dict(info, task=spec)


@router.get("")
def directory(team: str = Query(default="", max_length=64)):
    space = team or None
    with repo.connect() as c:
        actor = workspaces.user(c)
        if space:
            workspaces.check(c, actor, space)
        where = "team=?" if space else "creator=? AND team IS NULL"
        rows = c.all(
            "SELECT * FROM assignments WHERE "
            + where
            + " ORDER BY updated DESC,id DESC",
            (space or actor.id,),
        )
        return dict(
            items=[entry(r) for r in rows],
            groups=comparison_groups.visible(c, actor, space),
            editions=account_change.options(),
            team=space,
            canEdit=not space or workspaces.editor(actor, space),
        )


@router.get("/{key}")
def get(key: Key, run: Key | None = None):
    with repo.connect() as c:
        return detail(c, workspaces.user(c), key, run)


@router.post("/draft")
def draft(request: Prompt):
    try:
        return interpret(request.text, identity.now())
    except (AreaError, Clarify, account_change.Clarify, tax_draft.Clarify) as exc:
        raise identity.AccessError(str(exc), 422) from None
    except ValueError:
        raise identity.AccessError(
            "Не удалось распознать дату, сумму или условие. Уточните запрос или заполните форму.",
            422,
        ) from None


@router.post("")
def update(item: Command):
    if isinstance(item, Save):
        requested = set(item.task.banks)
        if item.task.condition and item.task.condition.bank:
            requested.add(item.task.condition.bank)
        if requested and requested - sources.registry(snapshots.read("sources")).keys():
            raise identity.AccessError("Выберите банки из реестра.", 422)
    with repo.connect(write=True) as c:
        actor = workspaces.user(c)
        now = identity.now()
        key = (
            save(c, actor, item, now)
            if isinstance(item, Save)
            else control(c, actor, item, now)
        )
        return detail(c, actor, key)
