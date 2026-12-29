"""Workspace access and explicit publication of one completed report.

For a team run research.owner records the human creator for attribution only.
Its permissions always come from the current team, never from that account.
"""

import json
from typing import Annotated

from fastapi import APIRouter
from pydantic import Field

from . import book_skills, connectors, identity
from . import identity_db as repo
from .model_gateway import Strict

router = APIRouter(prefix="/api/research", tags=["Исследования"])
Key = Annotated[str, Field(pattern="^[a-f0-9]{32}$")]
Team = Annotated[str, Field(min_length=1, max_length=64)]
HIDDEN = "Материал недоступен"


class Publication(Strict):
    run: Key
    team: Team
    title: str = Field(min_length=2, max_length=150)


class Removal(Strict):
    id: Key


class Policy(Strict):
    team: Team
    browser: bool = Field(strict=True)
    model: bool = Field(strict=True)
    revision: str = Field(max_length=32)


def user(c):
    return identity.lookup(c, identity.user().id)


def member(actor, team):
    return actor.admin or team in actor.teams


def editor(actor, team):
    return actor.admin or actor.teams.get(team) in ("lead", "editor")


def check(c, actor, team, *, write=False):
    if not member(actor, team) or not c.one("SELECT id FROM teams WHERE id=?", (team,)):
        raise identity.AccessError(HIDDEN, 404)
    if write and not editor(actor, team):
        raise identity.AccessError("Наблюдатель может только читать материалы команды.")


def capabilities(c, team):
    row = c.one("SELECT * FROM team_capabilities WHERE team=?", (team,))
    return dict(
        browser=bool(row["browser"]) if row else True,
        model=bool(row["model"]) if row else True,
        revision=row["revision"] if row else "",
    )


def spaces(c, actor):
    return [
        dict(
            id=t["id"],
            name=t["name"],
            role="admin" if actor.admin else actor.teams[t["id"]],
            edit=editor(actor, t["id"]),
            **capabilities(c, t["id"]),
        )
        for t in c.all("SELECT id,name FROM teams ORDER BY name")
        if member(actor, t["id"])
    ]


def principal(c, owner, team):
    if not team:
        return identity.lookup(c, owner)
    row = c.one("SELECT name FROM teams WHERE id=?", (team,))
    if not row:
        raise identity.AccessError(HIDDEN, 404)
    return identity.Principal("team:" + team, "", row["name"], False, {team: "editor"})


def ensure_tools(c, team, *, model, browser):
    if team:
        rights = capabilities(c, team)
        if model and not rights["model"]:
            raise identity.AccessError("Команде отключили доступ к модели.")
        if browser and not rights["browser"]:
            raise identity.AccessError("Команде отключили поиск через браузер.")


@router.post("/policy")
def policy(change: Policy):
    with repo.connect(write=True) as c:
        actor = identity.require_admin(c)
        check(c, actor, change.team)
        old = capabilities(c, change.team)
        if change.revision != old["revision"]:
            raise identity.AccessError("Права изменились. Обновите список команд.", 409)
        c.run(
            """INSERT INTO team_capabilities(team,browser,model,changed,revision) VALUES(?,?,?,?,?)
                ON CONFLICT(team) DO UPDATE SET browser=excluded.browser,model=excluded.model,revision=excluded.revision,changed=excluded.changed""",
            (
                change.team,
                int(change.browser),
                int(change.model),
                identity.now(),
                identity.uid(),
            ),
        )
        identity.trail(
            c,
            actor.id,
            "team.tools",
            change.team,
            change.team,
            json.dumps(dict(browser=change.browser, model=change.model)),
        )
        return capabilities(c, change.team)


def owned(c, key, *, write=False):
    actor = user(c)
    row = c.one("SELECT * FROM research WHERE id=?", (key,))
    if not row or (not row["team"] and row["owner"] != actor.id):
        raise identity.AccessError("Исследование недоступно", 404)
    if row["team"]:
        check(c, actor, row["team"], write=write)
    return row


def compatible(c, actor, team, row):
    args = json.loads(row["args"])
    if args.get("connector") and not connectors.item(c, actor, args["connector"], team):
        return False
    if args.get("skill"):
        try:
            book_skills.active(c, actor, args["skill"], team)
        except identity.AccessError:
            return False
    return True


def sharable(c, actor, row):
    if row["team"] or row["status"] != "done" or row["owner"] != actor.id:
        return []
    return [
        t["id"]
        for t in spaces(c, actor)
        if t["edit"] and compatible(c, actor, t["id"], row)
    ]


def grants(c, actor, row):
    if row["team"] or row["owner"] != actor.id:
        return []
    return [
        item
        for item in c.all(
            "SELECT id,team,title,created FROM shared_reports WHERE run=? AND revoked IS NULL ORDER BY created DESC",
            (row["id"],),
        )
        if member(actor, item["team"])
    ]


@router.post("/share")
def publish(item: Publication):
    title = " ".join(item.title.split())
    if len(title) < 2 or "\0" in title:
        raise identity.AccessError("Введите название отчёта.", 422)
    with repo.connect(write=True) as c:
        actor = user(c)
        check(c, actor, item.team, write=True)
        row = owned(c, item.run)
        if item.team not in sharable(c, actor, row):
            raise identity.AccessError(
                "Можно передать только свой завершённый отчёт с доступными команде источниками."
            )
        earlier = c.one(
            "SELECT id,title FROM shared_reports WHERE team=? AND run=? AND revoked IS NULL",
            (item.team, item.run),
        )
        if earlier:
            if earlier["title"] != title:
                raise identity.AccessError("Этот отчёт уже есть у команды.", 409)
            return earlier
        key = identity.uid()
        c.run(
            "INSERT INTO shared_reports(id,team,run,title,author,created) VALUES(?,?,?,?,?,?)",
            (key, item.team, row["id"], title, actor.id, identity.now()),
        )
        identity.trail(c, actor.id, "report.share", key, item.team)
        return dict(id=key, title=title)


@router.post("/withdraw")
def withdraw(item: Removal):
    with repo.connect(write=True) as c:
        actor = user(c)
        share = c.one(
            "SELECT * FROM shared_reports WHERE id=? AND revoked IS NULL", (item.id,)
        )
        if (
            not share
            or not member(actor, share["team"])
            or not (
                actor.admin
                or actor.id == share["author"]
                or actor.teams.get(share["team"]) == "lead"
            )
        ):
            raise identity.AccessError(HIDDEN, 404)
        c.run(
            "UPDATE shared_reports SET revoked=? WHERE id=?", (identity.now(), item.id)
        )
        identity.trail(c, actor.id, "report.withdraw", item.id, share["team"])
        return {"withdrawn": True}


def publications(c, actor, team, search=""):
    if not team:
        return []
    check(c, actor, team)
    items = []
    for x in c.all(
        """SELECT p.id,p.team,p.title,p.created,p.author,a.display_name,r.args
          FROM shared_reports p JOIN research r ON r.id=p.run JOIN accounts a ON a.id=p.author
          WHERE p.team=? AND p.revoked IS NULL ORDER BY p.created DESC, p.id DESC""",
        (team,),
    ):
        if search.casefold() not in x["title"].casefold() or not compatible(
            c, actor, team, x
        ):
            continue
        items.append(
            dict(
                id=x["id"],
                team=x["team"],
                title=x["title"],
                created=x["created"],
                author=x["display_name"],
                canWithdraw=actor.admin
                or actor.id == x["author"]
                or actor.teams.get(team) == "lead",
            )
        )
        if len(items) >= 50:
            break
    return items


@router.get("/shared/{key}")
def report(key: Key):
    from . import research

    with repo.connect() as c:
        actor = user(c)
        item = c.one(
            """SELECT p.*,a.display_name FROM shared_reports p JOIN accounts a ON a.id=p.author WHERE p.id=? AND p.revoked IS NULL""",
            (key,),
        )
        if not item:
            raise identity.AccessError(HIDDEN, 404)
        team = item["team"]
        check(c, actor, team)
        row = c.one(
            "SELECT * FROM research WHERE id=? AND status='done' AND team IS NULL",
            (item["run"],),
        )
        if not row or not compatible(c, actor, team, row):
            raise identity.AccessError(HIDDEN, 404)
        data = research.present(dict(row, team=team), c)
        result = data["report"]
        # Only cited fragments are published. Suppress the personal question, other steps,
        # model parameters, task source, connector identifiers and all links back to the run.
        excerpts = [
            data["outputs"][h["step"] - 1]["items"][h["item"]]
            for h in result["highlights"]
        ]
        return dict(
            id=key,
            team=team,
            created=item["created"],
            title=item["title"],
            author=item["display_name"],
            partial=data["partial"],
            summary=result["title"],
            action=result["action"],
            evidence=excerpts,
            canWithdraw=actor.admin
            or actor.id == item["author"]
            or actor.teams.get(team) == "lead",
        )
