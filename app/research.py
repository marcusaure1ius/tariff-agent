"""Durable, leased agent loop. No network operations inside a database transaction."""

import json
import logging
import os
import re

import httpx

from . import (
    agent_service,
    book_skills,
    change_watch,
    connectors,
    identity,
    model_gateway,
    model_settings,
    news_watch,
    placement_watch,
    rate_watch,
    snapshots,
    sources,
    workspaces,
)
from . import identity_db as repo
from . import research_plan as plan
from . import research_tools as tools
from .public_http import RemoteFailure

logger = logging.getLogger(__name__)
LEASE = 180
ACTIVE = ("queued", "running")
MAX_OPEN = 5
MAX_ATTEMPTS = 3
NOT_FOUND = "Исследование недоступно"


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def outputs(c, key, *, monitor=False):
    rows = [
        dict(json.loads(r["evidence"]), tool=r["tool"], at=r["collected"])
        for r in c.all(
            "SELECT * FROM research_outputs WHERE run=? ORDER BY step", (key,)
        )
    ]

    # Earlier PostgreSQL headline options could leave markers in saved excerpts.
    # Correct only the presentation. The collected document remains immutable.
    for row in rows:
        if not monitor:
            row.pop("newsDelta", None)
            row.pop("placementBook", None)
            row.pop("changeDelta", None)
            row.pop("rateDelta", None)
            for item in row.get("items", []) + row.get("rateMore", []):
                item.pop("rateKey", None)
        if row["tool"] == "documents":
            for item in row["items"]:
                if item.get("kind") == "fragment" and ",StopSel=" in item["text"]:
                    item["text"] = re.sub(
                        r",StopSel=([^<>]*?)</b>", lambda m: m.group(1), item["text"]
                    ).replace(",StopSel=", "")
    return rows


def present(row, c=None, *, monitor=False):
    args = json.loads(row["args"])
    state = json.loads(row["progress"])
    active = state["active"] or {}
    info = dict(
        id=row["id"],
        question=args["question"],
        status=row["status"],
        team=row["team"],
        created=row["created"],
        updated=row["updated"],
        operation=state["operation"],
        partial=state.get("partial", False),
        spent=state["spent"],
        reserved=state["reserved"],
        tokens=args["tokens"],
        model=state["model"],
        local=state["local"],
        note=state["note"],
        recoveries=state["recoveries"],
        done=len(state["steps"]),
        limit=min(args["steps"], len(state["plan"])),
        attempts=active.get("attempts", 0),
    )
    if c is not None:
        info.update(
            parameters={k: v for k, v in args.items() if k != "requestId"},
            steps=[{k: v for k, v in s.items() if k != "call"} for s in state["steps"]],
            outputs=outputs(c, row["id"], monitor=monitor),
            report=state.get("report"),
        )
        if state.get("skillBank") and not args.get("banks"):
            info["parameters"]["banks"] = [state["skillBank"]]
        hidden = {}
        if args.get("connector") and not connector_for(
            c, row, args["connector"], viewer=True
        ):
            hidden["mcp"] = connectors.unavailable()["summary"]
            info["parameters"]["connector"] = ""
        if args.get("skill"):
            viewer = identity.current.get()
            try:
                book_skills.active(
                    c,
                    identity.lookup(c, viewer.id)
                    if viewer
                    else workspaces.principal(c, row["owner"], row["team"]),
                    args["skill"],
                    row["team"],
                )
            except identity.AccessError:
                hidden["skill"] = (
                    "Доступ к навыку отозван. Его материалы исключены из отчёта."
                )
                info["parameters"]["skill"] = ""
        if hidden:
            for step, output in zip(info["steps"], info["outputs"], strict=True):
                tool = output["tool"]
                if tool in hidden:
                    at = output["at"]
                    output.clear()
                    output.update(
                        tool=tool,
                        at=at,
                        summary=hidden[tool],
                        items=[],
                        count=0,
                        unavailable=True,
                    )
                    step.update(count=0, sources=0, summary=hidden[tool])
                    info["note"] = hidden[tool]
                    info["partial"] = True
            if info.get("report"):
                info["report"] = plan.report(info["outputs"])
    return info


def connector_for(c, row, connector, *, viewer=False):
    if not row:
        return None
    actor = workspaces.principal(c, row["owner"], row["team"])
    link = connectors.item(c, actor, connector, row["team"])
    principal = identity.current.get()
    if (
        viewer
        and principal
        and not connectors.accessible(
            identity.lookup(c, principal.id), link, row["team"]
        )
    ):
        return None
    return link


def get_owned(c, key):
    return workspaces.owned(c, key)


def details(key):
    with repo.connect() as c:
        actor = workspaces.user(c)
        row = workspaces.owned(c, key)
        author = c.one("SELECT display_name FROM accounts WHERE id=?", (row["owner"],))
        return dict(
            present(row, c),
            author=author["display_name"],
            canEdit=not row["team"] or workspaces.editor(actor, row["team"]),
            destinations=workspaces.sharable(c, actor, row),
            shares=workspaces.grants(c, actor, row),
        )


def can_browse(actor):
    return os.getenv("RADAR_BROWSER_ENABLED") == "1" and (
        actor.admin or bool({"lead", "editor"} & set(actor.teams.values()))
    )


def recent(team=None, search=""):
    with repo.connect() as c:
        actor = workspaces.user(c)
        if team:
            workspaces.check(c, actor, team)
        where = "team=?" if team else "owner=? AND team IS NULL"
        rows = c.all(
            "SELECT * FROM research WHERE "
            + where
            + """
                   ORDER BY CASE WHEN status IN ('queued','running') THEN 0 ELSE 1 END,
                   created DESC, id DESC"""
            + ("" if search else " LIMIT 50"),
            (team or actor.id,),
        )
        search = search.casefold().strip()
        items = []
        for row in rows:
            if search and search not in json.loads(row["args"])["question"].casefold():
                continue
            items.append(present(row))
            if len(items) == 50:
                break
        model = model_settings.current(c)
        caps = (
            workspaces.capabilities(c, team)
            if team
            else {"model": True, "browser": True}
        )
        return dict(
            items=items,
            team=team,
            spaces=workspaces.spaces(c, actor),
            publications=workspaces.publications(c, actor, team, search),
            canEdit=not team or workspaces.editor(actor, team),
            browser=caps["browser"] and can_browse(actor),
            connectors=[
                x for x in connectors.options(c, actor) if not team or x["team"] == team
            ],
            skills=[
                x
                for x in book_skills.choices(c, actor)
                if not team or x["team"] == team
            ],
            model=model["model"]
            if caps["model"] and model and model["enabled"] and model["verified"]
            else "",
        )


def check_capacity(c, owner, team=None, needed=1):
    where = "team=?" if team else "owner=? AND team IS NULL"
    count = c.one(
        "SELECT count(*) AS n FROM research WHERE "
        + where
        + " AND status IN ('queued','running')",
        (team or owner,),
    )["n"]
    if count + needed > MAX_OPEN:
        raise identity.AccessError(
            "Уже выполняется пять исследований. Дождитесь завершения или остановите одно.",
            429,
        )


def enqueue(c, req, owner, *, origin=None, team=None, allow_missing=False):
    args = encode(req.model_dump(mode="json"))
    if origin:
        prior = c.one("SELECT * FROM research WHERE origin=?", (origin,))
        if prior:
            if (
                plan.Request.model_validate_json(prior["args"]) != req
                or prior["owner"] != owner
                or prior["team"] != team
            ):
                raise identity.AccessError(
                    "Этот запрос уже использован с другими параметрами", 409
                )
            return present(prior, c)
    actor = workspaces.principal(c, owner, team)
    workspaces.ensure_tools(
        c, team, model=req.model, browser=req.browser or bool(req.page)
    )
    if (
        req.connector
        and not connectors.item(c, actor, req.connector, team)
        and (not allow_missing or req.requireConnector)
    ):
        raise identity.AccessError("Нет доступа к источнику MCP")
    if req.page and not can_browse(actor):
        raise identity.AccessError("Нет доступа к открытым страницам")
    if req.browser and (not can_browse(actor) or req.banks[0] not in sources.BANKS):
        raise identity.AccessError("Нет доступа к поиску в браузере для этого банка")
    check_capacity(c, owner, team)
    profile = model_settings.current(c) if req.model else None
    if req.model and not (profile and profile["enabled"] and profile["verified"]):
        raise identity.AccessError("Модель отключена. Выберите локальный поиск.", 409)
    state = plan.prepare(req, profile)
    if req.skill:
        skill = book_skills.active(c, actor, req.skill, team)
        if req.banks and req.banks != [skill["bank"]]:
            raise identity.AccessError(
                "Выбранный навык относится к другому банку.", 422
            )
        state["edition"] = skill["active"]
        state["skill"] = req.skill
        state["skillBank"] = skill["bank"]
    key = identity.uid()
    now = identity.now()
    c.run(
        """INSERT INTO research(id,owner,team,origin,created,updated,status,args,progress)
             VALUES(?,?,?,?,?,?,'queued',?,?)""",
        (key, owner, team, origin, now, now, args, encode(state)),
    )
    identity.trail(c, owner, "research.start", key, team)
    return present(c.one("SELECT * FROM research WHERE id=?", (key,)), c)


def create(req, *, team=None):
    if (
        req.banks
        and set(req.banks) - sources.registry(snapshots.read("sources")).keys()
    ):
        raise identity.AccessError("Выберите банки из реестра", 422)
    with repo.connect(write=True) as c:
        actor = identity.lookup(c, identity.user().id)
        if team:
            workspaces.check(c, actor, team, write=True)
        scope = "team:" + team + ":" + actor.id if team else "personal:" + actor.id
        origin = f"{scope}:{req.requestId}" if req.requestId else None
        return enqueue(c, req, actor.id, origin=origin, team=team)


def save(c, key, state, status, lease=None):
    now = identity.now()
    c.run(
        "UPDATE research SET progress=?,status=?,updated=?,lease=?,expires=? WHERE id=?",
        (encode(state), status, now, lease, now + LEASE if lease else None, key),
    )


def settle(c, state):
    """Charge once from the provider ledger. An uncertain call is never reissued."""
    active = state.get("active") or {}
    op = active.pop("modelRequest", None)
    if not op:
        return
    usage = c.one(
        "SELECT reserved,charged,result FROM model_usage WHERE id=? AND scope='research'",
        (op,),
    )
    if not usage:
        return
    active["cost"] = usage["charged"] or usage["reserved"]
    state["spent"] += active["cost"]
    if usage["result"] != "actual":
        state["reserved"] += active["cost"]


def change(key, *, resume):
    with repo.connect(write=True) as c:
        row = workspaces.owned(c, key, write=True)
        state = json.loads(row["progress"])
        if resume:
            if row["status"] != "failed":
                raise identity.AccessError("Повтор доступен после ошибки чтения", 409)
            check_capacity(c, row["owner"], row["team"])
            state.update(
                active=None,
                operation="Повтор в очереди",
                recoveries=state["recoveries"] + 1,
            )
            status = "queued"
        else:
            if row["status"] not in ACTIVE:
                return present(row, c)
            settle(c, state)
            state.update(operation="Остановлено сотрудником", active=None)
            status = "cancelled"
        save(c, key, state, status)
        identity.trail(c, identity.user().id, "research." + status, key, row["team"])
        return present(get_owned(c, key), c)


def allowed(c, row, state):
    try:
        if (row["origin"] or "").startswith("response:"):
            allowed_key = c.one(
                """SELECT a.id FROM api_responses r JOIN api_clients a ON a.id=r.client
                WHERE r.run=? AND r.owner=? AND a.owner=r.owner AND a.audience='agent'
                AND a.revoked IS NULL AND a.expires>? AND r.expires>?""",
                (row["id"], row["owner"], identity.now(), identity.now()),
            )
            if not allowed_key:
                raise identity.AccessError()

        actor = workspaces.principal(c, row["owner"], row["team"])
        workspaces.ensure_tools(
            c,
            row["team"],
            model=bool(state.get("model") and not state.get("local")),
            browser=bool({"browser", "page"}.intersection(state["plan"])),
        )
        if state.get("skill"):
            skill = book_skills.active(c, actor, state["skill"], row["team"])
            if skill["active"] != state["edition"]:
                raise identity.AccessError("Выбрана другая версия навыка")
        if {"browser", "page"}.intersection(state["plan"]) and not can_browse(actor):
            raise identity.AccessError("Доступ к браузеру отозван")
        if row["team"] and row["team"] not in actor.teams:
            raise identity.AccessError()
        return True
    except identity.AccessError:
        settle(c, state)
        state.update(operation="Доступ отозван", active=None)
        save(c, row["id"], state, "cancelled")
        return False


def claim():
    now = identity.now()
    # Cheap idle poll. Acquire the writer lock only if there may be work.
    sql = """SELECT * FROM research WHERE status IN ('queued','running') AND coalesce(expires,0)<=?
           ORDER BY updated,created,id LIMIT 1"""
    with repo.connect() as c:
        if not c.one(sql, (now,)):
            return None
    with repo.connect(write=True) as c:
        # Drain revoked entries without leaving an unrelated workspace waiting.
        for _ in range(20):
            row = c.one(sql, (now,))
            if not row:
                return None
            key = row["id"]
            state = json.loads(row["progress"])
            if allowed(c, row, state):
                break
        else:
            return None
        req = plan.Request.model_validate_json(row["args"])
        if row["status"] == "running":
            state["recoveries"] += 1
        active = state["active"]
        if active and active.get("modelRequest"):
            settle(c, state)
            state.update(
                local=True,
                note="Ответ модели прерван. Продолжили локально без повтора запроса.",
            )
        if not active:
            active = state["active"] = dict(started=now, attempts=0)
        if active["attempts"] >= MAX_ATTEMPTS:
            state.update(
                operation="Чтение было прервано. Можно продолжить с этого шага."
            )
            save(c, key, state, "failed")
            return None
        if not active.get("tool"):
            if state["local"] or plan.available(state)[0] in state.get("forced", []):
                active["tool"] = plan.available(state)[0]
            else:
                active["modelRequest"] = identity.uid()
        if "tool" in active:
            state["operation"] = plan.title(active["tool"], state)
            active["attempts"] += 1
        else:
            state["operation"] = "Модель выбирает следующий источник"
        lease = identity.uid()
        save(c, key, state, "running", lease)
        return key, lease, req, state


def held(c, key, lease):
    row = c.one(
        "SELECT * FROM research WHERE id=? AND status='running' AND lease=?",
        (key, lease),
    )
    if not row:
        return None
    state = json.loads(row["progress"])
    if not allowed(c, row, state):
        return None
    return state


def route(key, lease, req, prior):
    problem = None
    try:
        output = model_settings.complete(
            prior["revision"],
            plan.instruction(req, prior),
            "research",
            limit=req.tokens - prior["spent"],
            operation=prior["active"]["modelRequest"],
            permitted=lambda c: held(c, key, lease) is not None,
        )
        choice, call = plan.choose(output.message, prior)
    except RemoteFailure as exc:
        problem = model_gateway.ERRORS.get(exc.code, model_gateway.ERRORS["provider"])
        choice, call = plan.available(prior)[0], ""
    with repo.connect(write=True) as c:
        state = held(c, key, lease)
        if not state:
            return None
        settle(c, state)
        if problem:
            state.update(local=True, note=problem + " Продолжили локально.")
        state["active"].update(tool=choice, call=call, attempts=1)
        state["operation"] = plan.title(choice, state)
        save(c, key, state, "running", lease)
        return state


def read(request):
    if os.getenv("RADAR_AGENT_URL"):
        return agent_service.call("research", request)
    return tools.execute(request)


def external(key, lease, req):
    with repo.connect() as c:
        row = c.one(
            "SELECT * FROM research WHERE id=? AND status='running' AND lease=?",
            (key, lease),
        )
        link = connector_for(c, row, req.connector)
    if not link:
        return connectors.unavailable()
    return connectors.read(link)


def apply_skill(key, lease, req, state):
    with repo.connect() as c:
        row = c.one(
            "SELECT * FROM research WHERE id=? AND status='running' AND lease=?",
            (key, lease),
        )
        if not row:
            raise identity.AccessError()
        actor = workspaces.principal(c, row["owner"], row["team"])
        skill = book_skills.active(c, actor, req.skill, row["team"])
        check = book_skills.run(c, actor, skill, state["edition"])
    result = book_skills.execute(check)
    if result.get("problem"):
        raise ValueError("skill")
    return result


def complete(key, lease, req, result):
    with repo.connect(write=True) as c:
        state = held(c, key, lease)
        if not state:
            return
        active = state["active"]
        step = len(state["steps"]) + 1
        tool = active["tool"]
        if tool == "skill":
            book_skills.remember(c, req.skill, state["edition"], result)
        if tool == "mcp":
            row = c.one("SELECT * FROM research WHERE id=?", (key,))
            if not connector_for(c, row, req.connector):
                result = connectors.unavailable()
            if result.get("unavailable"):
                state["note"] = result["summary"]
                if req.requireConnector:
                    state.update(
                        active=None,
                        operation="Требуется доступ к обязательному источнику MCP.",
                    )
                    save(c, key, state, "failed")
                    return
        now = identity.now()
        c.run(
            "INSERT INTO research_outputs(run,step,tool,collected,evidence) VALUES(?,?,?,?,?)",
            (key, step, tool, now, encode(result)),
        )
        state["steps"].append(plan.compact(step, tool, result, active, now))
        state["active"] = None
        if result.get("unavailable") or result.get("gaps"):
            state["partial"] = True
        if step >= req.steps or not plan.available(state):
            state.update(
                report=plan.report(outputs(c, key)),
                operation="Отчёт с пробелами"
                if state.get("partial")
                else "Отчёт готов",
            )
            save(c, key, state, "done")
        else:
            state["operation"] = "Выбор следующего шага"
            save(c, key, state, "queued")


def failed(key, lease):
    with repo.connect(write=True) as c:
        state = held(c, key, lease)
        if not state:
            return
        if state["active"].get("modelRequest"):
            settle(c, state)
            state.update(local=True, note="Модель недоступна. Продолжили локально.")
        if state["active"]["attempts"] >= MAX_ATTEMPTS:
            state["operation"] = (
                "Не удалось прочитать данные. Выполненные шаги сохранены."
            )
            save(c, key, state, "failed")
        else:
            delay = 5 if state["active"]["attempts"] < 2 else 20
            state["operation"] = f"Чтение прервано. Повтор через {delay} с"
            save(c, key, state, "queued")
            c.run(
                "UPDATE research SET expires=? WHERE id=?",
                (identity.now() + delay, key),
            )


def once():
    job = claim()
    if not job:
        return False
    key, lease, req, state = job
    try:
        if state["active"].get("modelRequest"):
            state = route(*job)
            if not state:
                return True
        if state["active"]["tool"] == "mcp":
            result = external(key, lease, req)
        elif state["active"]["tool"] == "skill":
            result = apply_skill(key, lease, req, state)
        else:
            request = plan.read_request(req, state, state["active"]["tool"])
            if request.tool == "news":
                with repo.connect() as c:
                    request.newsWatch = news_watch.context(c, key, lease)
            elif (
                request.tool == "rates"
                and not request.fee
                and not tools.transfer_request(request, request.product)
            ):
                with repo.connect() as c:
                    request.rateWatch = rate_watch.context(c, key, lease)
            elif request.tool == "changes":
                with repo.connect() as c:
                    request.changeWatch = change_watch.context(c, key, lease)
            elif (
                request.tool == "placement" and request.scenario and not request.edition
            ):
                with repo.connect() as c:
                    request.placementWatch = placement_watch.context(
                        c, key, lease, request.scenario.product
                    )
            result = read(request)
        complete(key, lease, req, result)
    except Exception as exc:
        # Neither question text nor external payloads belong in a shared log.
        logger.warning(
            "Research %s stopped at a checkpoint (%s)", key, type(exc).__name__
        )
        failed(key, lease)
    return True


def ready():
    address = os.environ.get("RADAR_AGENT_URL", "").rstrip("/")
    if not address:
        return True
    try:
        with httpx.Client(timeout=3, trust_env=False) as client:
            health = client.get(address + "/health")
            return health.status_code == 200 and health.json().get("ok") is True
    except (httpx.HTTPError, ValueError, AttributeError):
        return False


def loop(stop):
    # The web process becomes available before the agent on cold starts.
    # A readiness poll never claims a job or reserves model credits.
    for _ in range(38):
        if stop.is_set() or ready():
            break
        stop.wait(2)
    while not stop.is_set():
        try:
            delay = 0.15 if once() else 2
        except Exception as exc:
            logger.error("Research queue unavailable (%s)", type(exc).__name__)
            delay = 6
        stop.wait(delay)
