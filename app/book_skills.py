"""Team-managed versioned book-reading skills. Only leads may approve a revision."""

import json
import os
from typing import Annotated

from fastapi import APIRouter
from pydantic import Field

from . import agent_service, book_rules, identity, sources
from . import identity_db as repo
from .model_gateway import Strict

router = APIRouter(prefix="/api/skills", tags=["Навыки чтения"])
Key = Annotated[str, Field(pattern="^[a-f0-9]{32}$")]


class Trial(Strict):
    skill: Key | None = None
    team: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=2, max_length=90)
    bank: str = Field(pattern="^[a-z][a-z0-9_-]{1,39}$")
    expected: str = Field(min_length=4, max_length=150)
    rule: book_rules.Rule


class Pick(Strict):
    skill: Key
    edition: int = Field(strict=True, ge=1)
    expectedActive: int | None = Field(default=None, strict=True, ge=0)


class Disable(Strict):
    skill: Key


def edit(actor, team):
    return actor.admin or actor.teams.get(team) in ("lead", "editor")


def manage(actor, team):
    return actor.admin or actor.teams.get(team) == "lead"


def visible(actor, skill, team=None):
    return (
        skill
        and (not team or skill["team"] == team)
        and (actor.admin or skill["team"] in actor.teams)
    )


def fetch(c, actor, key, team=None):
    s = c.one("SELECT * FROM book_skills WHERE id=?", (key,))
    if not visible(actor, s, team):
        raise identity.AccessError("Навык недоступен", 404)
    return s


def version(c, key, edition):
    return c.one(
        "SELECT * FROM skill_editions WHERE skill=? AND edition=?", (key, edition)
    )


def active(c, actor, key, team=None):
    skill = fetch(c, actor, key, team)
    if skill["disabled"] or not skill["active"]:
        raise identity.AccessError("Навык отключён или ещё не принят", 409)
    return skill


def choices(c, actor):
    return [
        dict(
            id=r["id"],
            name=r["name"],
            team=r["team"],
            bank=r["bank"],
            edition=r["active"],
        )
        for r in c.all(
            "SELECT * FROM book_skills WHERE disabled=0 AND active IS NOT NULL ORDER BY name"
        )
        if visible(actor, r)
    ]


@router.get("")
def directory():
    with repo.connect() as c:
        actor = identity.lookup(c, identity.user().id)
        teams = [
            dict(t, edit=edit(actor, t["id"]), manage=manage(actor, t["id"]))
            for t in c.all("SELECT * FROM teams ORDER BY name")
            if actor.admin or t["id"] in actor.teams
        ]
        items = []
        for s in c.all("SELECT * FROM book_skills ORDER BY changed DESC,id"):
            if not visible(actor, s):
                continue
            rows = []
            for item in c.all(
                "SELECT * FROM skill_editions WHERE skill=? ORDER BY edition DESC",
                (s["id"],),
            ):
                trial = json.loads(item["trial"])
                counts = c.one(
                    """SELECT count(*) AS remembered,coalesce(sum(readings),0) AS readings,
                            coalesce(sum(CASE WHEN location='!' THEN 1 ELSE 0 END),0) AS misses
                            FROM skill_memory WHERE skill=? AND edition=?""",
                    (s["id"], item["edition"]),
                )
                evaluated = c.one(
                    "SELECT checked,replay FROM skill_replays WHERE skill=? AND edition=? AND reference=?",
                    (s["id"], s["active"], item["edition"]),
                )
                rows.append(
                    dict(
                        replay=(
                            dict(
                                json.loads(evaluated["replay"]),
                                checked=evaluated["checked"],
                            )
                            if evaluated
                            else None
                        ),
                        edition=item["edition"],
                        base=item["base"],
                        created=item["created"],
                        accepted=bool(item["accepted"]),
                        rule=json.loads(item["rule"]),
                        trial=trial,
                        memory=counts,
                    )
                )
            items.append(
                {k: v for k, v in s.items() if k != "sample"} | dict(versions=rows)
            )
        return dict(teams=teams, items=items)


def execute(req):
    if os.getenv("RADAR_AGENT_URL"):
        return agent_service.call("skill", req)
    return book_rules.execute(req)


def validate_scope(c, request, actor):
    if not edit(actor, request.team) or not c.one(
        "SELECT id FROM teams WHERE id=?", (request.team,)
    ):
        raise identity.AccessError()
    if (
        request.bank not in sources.BANKS
        or len(request.name.strip()) < 2
        or len(request.expected.strip()) < 4
    ):
        raise identity.AccessError("Проверьте банк, название и контрольную фразу", 422)
    if request.skill:
        skill = fetch(c, actor, request.skill, request.team)
        if (
            skill["bank"] != request.bank
            or skill["expected"] != request.expected.strip()
            or skill["name"] != request.name.strip()
        ):
            raise identity.AccessError(
                "Контрольную выборку уже созданного навыка изменять нельзя", 409
            )
        return skill
    if c.one(
        "SELECT id FROM book_skills WHERE name=? AND team=? AND bank=?",
        (request.name.strip(), request.team, request.bank),
    ):
        raise identity.AccessError(
            "Для этого банка уже есть навык с таким названием", 409
        )
    return None


@router.post("/trial")
def trial(request: Trial):
    with repo.connect() as c:
        actor = identity.lookup(c, identity.user().id)
        skill = validate_scope(c, request, actor)
        base = skill and skill["active"]
        previous = (
            version(c, skill["id"], base)
            if base
            else c.one(
                "SELECT * FROM skill_editions WHERE skill=? ORDER BY edition DESC LIMIT 1",
                (request.skill,),
            )
            if skill
            else None
        )
    result = execute(
        book_rules.Check(
            action="trial",
            bank=request.bank,
            rule=request.rule,
            expected=request.expected.strip(),
            sample=json.loads(skill["sample"]) if skill else {},
            prior=book_rules.Rule.model_validate_json(previous["rule"])
            if previous
            else None,
        )
    )
    if "problem" in result:
        raise identity.AccessError(result["problem"], 422)
    sample = result.pop("sample")
    result["comparedWith"] = previous["edition"] if previous else None
    key = request.skill or identity.uid()
    now = identity.now()
    with repo.connect(write=True) as c:
        actor = identity.lookup(c, identity.user().id)
        latest = validate_scope(c, request, actor)
        if latest and (
            latest["active"] != base or json.loads(latest["sample"]) != sample
        ):
            raise identity.AccessError(
                "Контрольные данные или версия изменились. Повторите проверку.", 409
            )
        if not latest:
            c.run(
                """INSERT INTO book_skills(id,team,bank,name,expected,sample,changed) VALUES(?,?,?,?,?,?,?)""",
                (
                    key,
                    request.team,
                    request.bank,
                    request.name.strip(),
                    request.expected.strip(),
                    json.dumps(sample),
                    now,
                ),
            )
        edition = c.one(
            "SELECT coalesce(max(edition),0)+1 AS n FROM skill_editions WHERE skill=?",
            (key,),
        )["n"]
        c.run(
            """INSERT INTO skill_editions(skill,edition,rule,trial,base,actor,created)
            VALUES(?,?,?,?,?,?,?)""",
            (
                key,
                edition,
                request.rule.model_dump_json(),
                json.dumps(result, ensure_ascii=False),
                base,
                actor.id,
                now,
            ),
        )
        c.run("UPDATE book_skills SET changed=? WHERE id=?", (now, key))
        identity.trail(c, actor.id, "skill.trial", key, request.team, str(edition))
    return dict(skill=key, edition=edition, trial=result)


def check_active(skill, request):
    if request.expectedActive is not None and request.expectedActive != (
        skill["active"] or 0
    ):
        raise identity.AccessError("Активная версия изменилась. Обновите список.", 409)


@router.post("/replay")
def replay(request: Pick):
    """Compare two accepted rules on the same current material, retaining the original trial."""
    with repo.connect() as c:
        actor = identity.lookup(c, identity.user().id)
        skill = active(c, actor, request.skill)
        check_active(skill, request)
        if not edit(actor, skill["team"]):
            raise identity.AccessError()
        current = version(c, request.skill, skill["active"])
        prior = version(c, request.skill, request.edition)
        if not prior or not prior["accepted"] or request.edition == skill["active"]:
            raise identity.AccessError(
                "Выберите другую принятую версию для сравнения.", 422
            )
    result = execute(
        book_rules.Check(
            action="trial",
            bank=skill["bank"],
            expected=skill["expected"],
            rule=book_rules.Rule.model_validate_json(current["rule"]),
            prior=book_rules.Rule.model_validate_json(prior["rule"]),
        )
    )
    if "problem" in result:
        raise identity.AccessError(result["problem"], 422)
    sample = result.pop("sample")
    fixed = json.loads(skill["sample"])
    result.update(
        edition=skill["active"],
        comparedWith=request.edition,
        fresh=sum(fixed.get(k) != stamp for k, stamp in sample.items()),
        regressed=result["score"]["errors"] > result["baseline"]["errors"],
    )
    now = identity.now()
    with repo.connect(write=True) as c:
        actor = identity.lookup(c, identity.user().id)
        latest = active(c, actor, request.skill)
        if not edit(actor, latest["team"]):
            raise identity.AccessError()
        if latest["active"] != skill["active"]:
            raise identity.AccessError(
                "Активная версия изменилась. Повторите сравнение.", 409
            )
        c.run(
            """INSERT INTO skill_replays(skill,edition,reference,replay,checked,actor) VALUES(?,?,?,?,?,?)
        ON CONFLICT(skill,edition,reference) DO UPDATE SET replay=excluded.replay, checked=excluded.checked, actor=excluded.actor""",
            (
                request.skill,
                skill["active"],
                request.edition,
                json.dumps(result, ensure_ascii=False),
                now,
                actor.id,
            ),
        )
        identity.trail(
            c,
            actor.id,
            "skill.replay",
            request.skill,
            skill["team"],
            str(request.edition),
        )
    return dict(result, checked=now)


@router.post("/activate")
def activate(request: Pick):
    with repo.connect(write=True) as c:
        actor = identity.lookup(c, identity.user().id)
        key = request.skill
        skill = fetch(c, actor, key)
        check_active(skill, request)
        if not manage(actor, skill["team"]):
            raise identity.AccessError()
        selected = version(c, key, request.edition)
        if not selected:
            raise identity.AccessError("Версия не найдена", 404)
        if not selected["accepted"] and selected["base"] != skill["active"]:
            raise identity.AccessError(
                "После проверки изменилась активная версия. Повторите испытание.", 409
            )
        result = json.loads(selected["trial"])
        if result["score"]["errors"] or not result["score"]["correct"]:
            raise identity.AccessError(
                "На контрольных документах есть ошибки. Исправьте правило и повторите проверку.",
                409,
            )
        now = identity.now()
        c.run(
            "UPDATE book_skills SET active=?,disabled=0,changed=? WHERE id=?",
            (request.edition, now, key),
        )
        c.run(
            "UPDATE skill_editions SET accepted=coalesce(accepted,?) WHERE skill=? AND edition=?",
            (now, key, request.edition),
        )
        identity.trail(
            c,
            actor.id,
            "skill.restore" if selected["accepted"] else "skill.activate",
            key,
            skill["team"],
            str(request.edition),
        )
    return {"edition": request.edition}


@router.post("/disable")
def disable(request: Disable):
    with repo.connect(write=True) as c:
        actor = identity.lookup(c, identity.user().id)
        skill = fetch(c, actor, request.skill)
        if not manage(actor, skill["team"]):
            raise identity.AccessError()
        c.run(
            "UPDATE book_skills SET disabled=1,changed=? WHERE id=?",
            (identity.now(), request.skill),
        )
        c.run("DELETE FROM skill_memory WHERE skill=?", (request.skill,))
        identity.trail(c, actor.id, "skill.disable", request.skill, skill["team"])
    return {"disabled": True}


def run(c, actor, skill, edition):
    current = active(c, actor, skill["id"], skill["team"])
    if current["active"] != edition:
        raise identity.AccessError("Версия навыка изменилась", 409)
    rule = version(c, skill["id"], edition)
    hints = c.all(
        """SELECT stamp,location FROM skill_memory WHERE skill=? AND edition=? ORDER BY at DESC LIMIT 120""",
        (skill["id"], edition),
    )
    return book_rules.Check(
        action="read",
        bank=skill["bank"],
        rule=book_rules.Rule.model_validate_json(rule["rule"]),
        hints={r["stamp"]: r["location"] for r in hints},
    )


def remember(c, key, edition, result):
    for entry in result.pop("marks", []):
        c.run(
            """INSERT INTO skill_memory(skill,edition,stamp,location,readings,at) VALUES(?,?,?,?,1,?)
              ON CONFLICT(skill,edition,stamp) DO UPDATE SET location=excluded.location,
              readings=skill_memory.readings+1,at=excluded.at""",
            (key, edition, entry["key"], entry["location"], identity.now()),
        )
    values = result.get("measured", {})
    result["edition"] = edition
    result["summary"] = f"Навык v{edition}. " + result["summary"]
    if values.get("reused"):
        result["summary"] += f" Применён прошлый опыт по {values['reused']} редакциям."
    if not result.get("count"):
        result["suggestion"] = (
            "Проверьте название раздела или добавьте другую формулировку из сборника. Испытайте её на этой же выборке."
        )
