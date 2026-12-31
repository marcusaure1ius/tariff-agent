import logging
import os
import re
import threading
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import urlsplit

import psycopg
from fastapi import FastAPI, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from pydantic_core import to_json
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import (
    access_api,
    access_transition,
    agent,
    agent_service,
    api_keys,
    assignments,
    assistant,
    auth,
    book_changes,
    book_skills,
    briefing,
    browser,
    cadence,
    catalog,
    change_notes,
    client_api,
    comparison_groups,
    config,
    connectors,
    db,
    desk,
    dictation,
    extraction,
    feed,
    identity,
    identity_db,
    inbox,
    indices_api,
    jobs,
    knowledge,
    market,
    model_api,
    model_gateway,
    model_settings,
    news_archive,
    observations,
    official_pages,
    placements,
    polza,
    portrait_advice,
    profiles,
    queue_metrics,
    reading,
    regions,
    research,
    research_api,
    research_tools,
    resolution,
    reviewed,
    roster,
    scenarios,
    snapshots,
    store,
    supplement,
    task_runner,
    terms,
    triage,
    vtb_portfolio,
    workspaces,
)
from .collect import TOPICS, error_text, trusted
from .documents import MAX_BYTES, SERVICES
from .extraction import Tier
from .sources import EXTRA, canonical, feeds, inventory, owner, registry


@asynccontextmanager
async def lifespan(app):
    if not os.getenv("PYTEST_CURRENT_TEST"):
        config.init()
    with db.web_connections():
        async with runtime(app):
            yield


@asynccontextmanager
async def runtime(app):
    store.initialize()
    if identity.enabled():
        access_transition.check()
        identity_db.initialize()
    elif store.LOCK.read("personal_access").get("personal_access"):
        raise RuntimeError("Общий вход закрыт. Установите персональный режим.")
    stop = threading.Event()
    if identity.enabled() and not os.getenv("PYTEST_CURRENT_TEST"):
        threading.Thread(
            target=research.loop, args=(stop,), daemon=True, name="research"
        ).start()
        threading.Thread(
            target=task_runner.loop, args=(stop,), daemon=True, name="assignments"
        ).start()
    if (
        not os.getenv("PYTEST_CURRENT_TEST")
        and os.getenv("RADAR_WORKER", "embedded") == "embedded"
    ):
        threading.Thread(target=jobs.loop, args=(stop,), daemon=True).start()
    try:
        async with client_api.mcp_endpoint.endpoint.running(identity.enabled()):
            yield
    finally:
        stop.set()


app = FastAPI(lifespan=lifespan, title="Тарифный радар")
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=[
        "127.0.0.1",
        "localhost",
        "testserver",
        "api",
        os.getenv("RADAR_HOST", "localhost"),
    ],
)
app.add_middleware(GZipMiddleware, minimum_size=2000, compresslevel=3)
app.add_middleware(snapshots.Capacity)


app.add_exception_handler(identity.AccessError, access_api.problem)
app.include_router(access_api.router)
app.include_router(api_keys.router)
app.mount("/v1", client_api.app)
app.include_router(assignments.router)
app.include_router(comparison_groups.router)
app.include_router(indices_api.router)
app.include_router(inbox.router)
app.include_router(dictation.router)
app.include_router(model_api.router)
app.include_router(connectors.router)
app.include_router(book_skills.router)
app.include_router(workspaces.router)
app.include_router(research_api.router)


@app.middleware("http")
async def local(request, call_next):
    try:
        return await dispatch(request, call_next)
    except psycopg.OperationalError as exc:
        logging.getLogger(__name__).warning(
            "Database unavailable (%s), request rejected", type(exc).__name__
        )
        # Database failures can occur before route handling, including while
        # verifying the session. Fail closed without exposing driver details.
        return JSONResponse(
            {
                "detail": "База временно недоступна. Повторите запрос через несколько секунд."
            },
            status_code=503,
            headers={
                "Cache-Control": "private, no-store",
                "Retry-After": "3",
                "X-Content-Type-Options": "nosniff",
            },
        )


_BUNDLE = re.compile(r"/(?:login/)?assets/[A-Za-z0-9_-]+-[a-zA-Z0-9_-]{8}\.(js|css)")


def browser_cache(response, method, path):
    # Only fingerprinted, static UI code may outlive the request. Account data,
    # documents, the entry page, auth failures and every API response stay fresh.
    response.headers["Cache-Control"] = "private, no-store"
    if method not in {"GET", "HEAD"} or response.status_code != 200:
        return
    match = _BUNDLE.fullmatch(path)
    if not match or "set-cookie" in response.headers:
        return
    expected = {
        "js": {"text/javascript", "application/javascript"},
        "css": {"text/css"},
    }
    mime = response.headers.get("content-type", "").partition(";")[0]
    if mime in expected[match[1]]:
        response.headers["Cache-Control"] = "private, max-age=86400, immutable"
        response.headers.add_vary_header("Cookie")


async def dispatch(request, call_next):
    path = request.scope["path"]
    if path.startswith("/v1/"):
        return await call_next(request)
    if request.method == "POST" and request.headers.get("x-tariff") != "local":
        return JSONResponse({"detail": "Нужен локальный клиент"}, 403)
    personal = identity.enabled()
    actor = None
    if personal:
        actor = await run_in_threadpool(
            identity.verify_session, request.cookies.get(auth.COOKIE)
        )
    signed = actor is not None if personal else auth.authorized(request)
    expected = request.headers.get("x-radar-account")
    if expected and (not actor or expected != actor.id):
        response = auth.denied()
    elif not personal and (
        path.startswith(
            (
                "/api/access",
                "/api/research",
                "/api/skills",
                "/api/tasks",
                "/api/inbox",
                "/api/audio",
            )
        )
        or path == "/api/activate"
    ):
        response = JSONResponse({"detail": "Личный вход не подключён"}, 404)
    elif auth.required() and not signed:
        private_health = (
            path == "/api/health"
            and request.client
            and request.client.host == "127.0.0.1"
            and "x-forwarded-for" not in request.headers
        )
        if path == "/" and request.method in {"GET", "HEAD"}:
            response = FileResponse("dist/login/index.html")
        elif (
            private_health
            or path in {"/api/login", "/api/logout", "/api/build", "/api/activate"}
            or (
                request.method in {"GET", "HEAD"}
                and path.startswith(("/login/", "/fonts/"))
            )
        ):
            response = await call_next(request)
        else:
            response = auth.denied()
    elif personal and not access_api.allowed(actor, request.method, path):
        response = access_api.problem(request, identity.AccessError())
    else:
        ctx = identity.current.set(actor)
        try:
            response = await call_next(request)
        finally:
            identity.current.reset(ctx)
    if auth.required():
        browser_cache(response, request.method, path)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


app.post("/api/login")(auth.login)
app.post("/api/activate", tags=["Доступ"])(auth.activate)
app.post("/api/access/password", tags=["Доступ"])(auth.change)
app.post("/api/logout")(auth.logout)
app.mount("/login", StaticFiles(directory="dist/login", html=True, check_dir=False))
app.mount("/fonts", StaticFiles(directory="dist/fonts", check_dir=False))


def history(s):
    return [
        dict(
            e,
            status="scheduled"
            if e.get("start", "") > store.now()[:10]
            else "effective"
            if e.get("start")
            else "verified",
        )
        for e in s["history"]
    ]


def overview(s, intelligence=None, *, rates=None, listed=None):
    digest = s["digests"][0] if s["digests"] else market.digest(s, partial=True)
    current = (intelligence or briefing.build(s)) if digest.get("events") else {}
    daily = list(
        catalog.daily_events(digest.get("events", []), current.get("highlights", []))
    )
    job = cadence.choose(s["jobs"])
    cost = polza.report()
    worker = desk.heartbeat()
    metrics = queue_metrics.summarize(s["queue"])
    cost.update(metrics.budget(cost["averageTextCost"]))
    cost["incomplete"] = sum(
        len(set(d.get("incomplete", []))) for d in s["docs"] if d["active"]
    )
    return dict(
        alerts=regions.group_events(knowledge.alerts(s)),
        digest=dict(
            digest,
            events=daily,
            pages=list(catalog.new_pages(digest.get("events", []))),
            news=list(feed.current_context(digest.get("news", []), registry(s))),
            history=regions.group_events(digest.get("history", [])),
            future=regions.group_events(digest.get("future", [])),
        ),
        job=job or (s["jobs"] or [None])[0],
        running=bool(job),
        monitoring=cadence.timeline(s, processor=worker),
        extractionWorker=worker,
        lastExtraction=max(
            (j["extractionSummary"] for j in s["jobs"] if j.get("extractionSummary")),
            key=lambda x: x.get("at", ""),
            default=None,
        ),
        budget=cost,
        extractionQueue=metrics.stages(),
        coverage=market.live_coverage(s, rates=rates, listed=listed),
        calculationServices=knowledge.SCOPE,
        serviceGroups=knowledge.GROUPS,
        pending=len(s["queue"]),
    )


@app.get("/api/health")
def health():
    store.LOCK.read("version")
    return {"ok": True}


@app.get("/api/overview/activity")
def activity():
    return desk.activity()


@app.get("/api/build", include_in_schema=False)
def build_info():
    if os.getenv("RADAR_ENV") != "test":
        return {"test": False}
    return {
        "test": True,
        "version": os.environ.get("RADAR_VERSION", "dev"),
        "commit": os.environ.get("RADAR_BUILD", "local")[:12],
    }


@app.get("/api/state")
def read_state(
    view: Literal[
        "all", "desk", "sources", "products", "records", "document", "sites"
    ] = "all",
    doc: str = "",
    x_radar_layout: str = Header(default=""),
    compare: bool = False,
):
    if view == "sources":
        s = store.LOCK.read("checks", "catalog_scans", "official_pages", "sources")
        result = dict(
            checks=roster.display_checks(s),
            sourceCauses={
                k: {
                    name: observations.causes(check, name)
                    for name in check.get("freshness", {})
                }
                for k, check in s.get("checks", {}).items()
            },
            catalogScans=s.get("catalog_scans", {}),
            officialPages=[x for x in s.get("official_pages", []) if x["active"]],
        )
    elif view == "sites":
        result = inbox.site_changes(store.LOCK.read("notifications"))
    elif view == "products":
        s = snapshots.news_projection(
            news_archive.preview, *snapshots.PRODUCTS, facts=True
        )
        result = dict(
            products=list(catalog.products(s)),
            catalogScans=s.get("catalog_scans", {}),
        )
    elif view == "records":
        result = dict(
            docs=[
                d
                for d in snapshots.read("docs").get("docs", [])
                if not d.get("duplicateOf")
            ]
        )
    elif view == "document":
        result = find(doc, compare=compare)
    else:
        result = state(compact=view == "desk")
        if view == "all":
            return StreamingResponse(
                news_archive.fragments(result.pop("news"), fields=result),
                media_type="application/json",
                headers={
                    "Vary": "X-Radar-Layout",
                    "Cache-Control": "private, no-store",
                },
            )
        if view == "desk" and x_radar_layout == "clauses-v1":
            result = desk.pack_evidence(result)
        elif view == "desk" and x_radar_layout == "desk-v2":
            result = desk.pack_dashboard(result)
    return Response(
        to_json(result),
        media_type="application/json",
        headers={"Vary": "X-Radar-Layout", "Cache-Control": "private, no-store"},
    )


def state(*, compact=False):
    s = snapshots.dashboard(
        queue_counts=True, news_preview=True, retain_news=not compact
    )
    s = access_api.private(s)
    s = dict(s, checks=roster.display_checks(s))
    SERVICES.update(s["custom_services"])
    today = store.now()[:10]
    listed = catalog.listings(s)
    intelligence = briefing.build(s, listed=listed)
    rows, conflicts = resolution.view(s, today)
    data = dict(
        **{k: s[k] for k in ("schedule", "checks", "preferences", "sources", "events")},
        docs=[d for d in s["docs"] if not d.get("duplicateOf")],
        **overview(s, intelligence, rates=rows, listed=listed),
        **inbox.site_changes(s, preview=compact),
        references=supplement.active(s),
        news=s["_newsPreview"]
        if compact
        else news_archive.reviewed(s["_archive"], registry(s)),
        **({"newsCount": s["_newsTotal"]} if compact else {}),
        products=[]
        if compact
        else list(catalog.products(s, intelligence["rows"], listed=listed)),
        catalogScans=s.get("catalog_scans", {}),
        intelligence=intelligence,
        history=change_notes.annotate(s, regions.group_events(history(s))),
        rows=rows,
        conflicts=conflicts,
        desk=desk.summary(s, rows),
        review=desk.review_snapshot(s, today),
        tariffZones=regions.zones(rows),
        services=SERVICES,
        categories={k: v[0] for k, v in catalog.CATEGORIES.items()},
        banks=registry(s),
        sourceMap={bank: inventory(s, bank) for bank in registry(s)},
        feeds=feeds(s),
        topics=TOPICS,
        model=bool(config.key() or agent.enabled() or model_settings.active()),
        canLogout=auth.required(),
        personalSettings=s.get("personalSettings", {}),
        account=identity.user().public() if identity.enabled() else None,
        today=today,
    )
    return desk.compact(data) if compact else data


@app.get("/api/sources/pages/{page_id}")
def official_page(page_id: str):
    versions = store.LOCK.read("official_pages").get("official_pages", [])
    item = next((x for x in versions if x["id"] == page_id), None)
    if not item:
        raise HTTPException(404, "Версия страницы не найдена")
    try:
        return official_pages.details(item, versions)
    except (OSError, ValueError) as exc:
        raise HTTPException(409, "Нужна повторная сверка сохранённой страницы") from exc


@app.get("/api/knowledge")
def knowledge_base():
    return knowledge.catalogue(
        access_api.private(
            snapshots.read(
                "docs",
                "sources",
                "queue",
                "consolidation",
                "recoveries",
                "watch",
                "service_review",
                "official_pages",
                "aliases",
                "rulings",
                "checks",
                "check_history",
                facts=True,
            )
        )
    )


@app.get("/api/profiles")
def presets():
    s = access_api.private(snapshots.profiles())
    schedule = vtb_portfolio.Schedule(s, store.now()[:10])
    sources = observations.PriceSources(s)
    prices = list(knowledge.costs(s, schedule=schedule, sources=sources))
    presets = list(profiles.presets(s))
    return dict(
        presets=presets,
        vtb=schedule.coverage(s, presets, prices),
        excludedSources=sources.summary(),
        days=knowledge.comparable_days(s),
        parameters=[profiles.parameters(k) for k in profiles.ALFA],
        labels=profiles.LABELS,
        history=knowledge.comparable_history(s),
        prices=prices,
        insights=knowledge.insights(s, prices)["rows"],
    )


@app.post("/api/profiles/insights")
def profile_insights(query: portrait_advice.Query):
    return portrait_advice.analyze(access_api.private(snapshots.profiles()), query)


@app.post("/api/profiles/calculate")
def calculate_profile(profile: profiles.Profile):
    return profiles.compare(access_api.private(snapshots.profiles()), profile)


@app.post("/api/profiles/simulate")
def simulate(h: profiles.Hypothesis):
    s = access_api.private(snapshots.profiles())
    before = list(knowledge.costs(s))
    if not any(
        r["bank"] == "alfa" and r["plan"] == h.plan and not r.get("missingFee")
        for r in before
    ):
        raise HTTPException(422, "Нет сверенной редакции пакета")
    return dict(before=before, after=list(knowledge.costs(s, hypothesis=h)))


class SavedPortrait(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    profile: profiles.Profile
    band: Literal["0–10", "10–120", "120–500", ""] = ""


@app.post("/api/profiles/save")
def save_portrait(q: SavedPortrait):
    def add(s):
        custom = s.setdefault("custom_profiles", [])
        name = q.name.strip()
        if not name or any(x["name"].casefold() == name.casefold() for x in custom):
            raise HTTPException(422, "Введите уникальное название портрета")
        if len(custom) >= 100:
            raise HTTPException(422, "Уже сохранено 100 портретов")
        item = dict(
            id="user-" + store.uid(),
            name=name,
            profile=q.profile.model_dump(),
            band=q.band,
            share=None,
        )
        custom.append(item)
        return item

    if identity.enabled():
        return access_api.save(add)["custom_profiles"][-1]
    with store.LOCK:
        s = store.load(*snapshots.PROFILES)
        item = add(s)
        if db.url():
            s["check_history"] = store.LOCK.history_for_publish()
        knowledge.checkpoint(s, store.now(), update_index=False)
        if db.url():
            del s["check_history"]
        store.commit(s)
    return item


class Watch(BaseModel):
    enabled: bool = True
    bank: str = ""
    group: str = ""
    profiles: bool = True
    threshold: int = Field(0, ge=0, le=10**9)
    days: int = Field(1, ge=1, le=31)


@app.post("/api/watch")
def save_watch(q: Watch):
    with store.LOCK:
        s = store.load("sources", "watch")
        if (q.bank and q.bank not in registry(s)) or (
            q.group and q.group not in {*knowledge.GROUPS.values(), "Другие услуги"}
        ):
            raise HTTPException(422, "Неизвестный банк или группа")
        if identity.enabled():
            access_api.save(lambda d: d.update(watch=q.model_dump()))
            return q
        s["watch"] = q.model_dump()
        store.commit(s)
    return q


@app.get("/api/overview")
def get_overview():
    return overview(
        access_api.private(snapshots.dashboard(queue_counts=True, news_preview=True))
    )


@app.get("/api/placements", tags=["Накопления"])
def placement_map():
    """Карта первичных источников, статусы проверки и доступность сравнения."""
    return placements.overview(placement_snapshot())


def placement_snapshot():
    return snapshots.read(
        *snapshots.TARIFFS, "official_pages", "products", "catalog_scans", facts=True
    )


@app.post("/api/placements/compare", tags=["Накопления"])
def compare_placements(query: placements.Comparison):
    """Сравнить одинаковые потоки и показать расчёт отдельно от личной гипотезы."""
    try:
        result = placements.comparison(placement_snapshot(), query)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return Response(
        to_json(result),
        media_type="application/json",
        headers={"Cache-Control": "private, no-store"},
    )


@app.get("/api/coverage")
def coverage():
    return market.live_coverage(snapshots.read(*snapshots.COVERAGE, facts=True))


@app.get("/api/products")
def products():
    return list(catalog.products(snapshots.read(*snapshots.PRODUCTS, facts=True)))


@app.get("/api/digests")
def digests(summary: bool = False):
    if not summary:
        return snapshots.read("digests")["digests"]
    rows = snapshots.read("digests", digest_view="archive")["digests"]
    return [
        dict(
            day=d.get("day"),
            created=d.get("created"),
            revision=d.get("revision"),
            attention=d.get("attention") or [],
            history=d.get("history") or [],
            news=d.get("news") or [],
        )
        for d in rows
    ]


@app.get("/api/sources/{key}/history")
def check_history(key: str, summary: bool = False):
    rows = snapshots.source_history(key)
    if not summary:
        return rows
    return [
        dict(
            date=r["date"],
            count=r.get("count", 0),
            tables=r.get("tableCount", 0),
            errors=len(r.get("failed", [])),
            parseErrors=len(r.get("processingErrors", [])),
            deferred=r.get("skipped", 0),
            **roster.summary(r),
            **({"rssWindow": r["rssWindow"]} if r.get("rssWindow") else {}),
            reason=(observations.explain(r) or [{}])[0].get("reason"),
        )
        for r in rows
    ]


@app.get("/api/changes")
def changes(start: date | None = None, end: date | None = None, bank: str = ""):
    return [
        e
        for e in history(snapshots.read("history"))
        if (not bank or e["bank"] == bank)
        and str(start or "") <= (e.get("start") or e["date"][:10]) <= str(end or "9999")
    ]


@app.get("/api/news")
def news(
    topic: str = "",
    bank: str = "",
    size: Annotated[int | None, Query(ge=1, le=100)] = None,
    after: Annotated[str, Query(pattern="^(?:[a-f0-9]{64})?$")] = "",
    product: str = "any",
    start: date | None = None,
    end: date | None = None,
    story: Annotated[str, Query(max_length=128)] = "",
    q: Annotated[
        str,
        Query(
            max_length=160,
            description="Фраза из заголовка, описания, пояснения или названия источника",
        ),
    ] = "",
):
    if size is not None:
        if story and q.strip():
            raise HTTPException(422, "Откройте публикацию отдельно от поиска")
        if start and end and end < start:
            raise HTTPException(422, "Дата окончания раньше даты начала")
        return news_archive.page(
            size=size,
            after=after,
            topic=topic,
            bank=bank,
            product=product,
            start=start,
            end=end,
            story=story,
            q=q,
        )
    if q.strip() or after or story or product != "any" or start or end:
        raise HTTPException(422, "Укажите размер страницы")
    s = snapshots.read("news", "sources", news_bytes=True)
    rows = (
        n
        for n in news_archive.reviewed(s["news"], registry(s), skip_duplicates=False)
        if (not topic or topic == n["topic"]) and (not bank or n.get("bank") == bank)
    )
    return StreamingResponse(
        news_archive.fragments(rows),
        media_type="application/json",
        headers={"Cache-Control": "private, no-store"},
    )


@app.get("/api/tariffs")
def tariffs(
    segment: str = "",
    region: str = "",
    category: str = "",
    service: str = "",
    as_of: date | None = None,
):
    return [
        r
        for r in store.active_rows(
            snapshots.read(*snapshots.TARIFFS, facts=True),
            as_of.isoformat() if as_of else None,
            region=region,
            segment=segment,
        )
        if terms.matches(r, category=category, service=service)
    ]


class Compare(BaseModel):
    region: str = ""
    segment: str = ""
    category: str = ""
    service: str = ""
    as_of: date | None = None
    plan: str = ""
    remember: bool = False
    detail: bool = False
    volume: Decimal | None = Field(
        None, ge=0, le=10**12, decimal_places=2, allow_inf_nan=False
    )


@app.post("/api/scenario")
def scenario(q: scenarios.Scenario):
    return scenarios.calculate(
        snapshots.read(*snapshots.CALCULATOR, calculator=True), q
    )


@app.post("/api/compare")
def compare(q: Compare, x_radar_layout: str = Header(default="")):
    if q.remember and identity.enabled():
        key = "|".join([q.segment, q.region, q.category])

        def remember(data):
            preferences = data.setdefault("preferences", {})
            if (
                len(key) > 300
                or len(q.plan) > 300
                or len(preferences) >= 200
                and key not in preferences
            ):
                raise HTTPException(422, "Проверьте размер и количество настроек")
            preferences[key] = q.plan

        access_api.save(remember)
    elif q.remember:
        with store.LOCK:
            s = store.load("preferences")
            s["preferences"]["|".join([q.segment, q.region, q.category])] = q.plan
            store.commit(s)
    day = q.as_of.isoformat() if q.as_of else store.now()[:10]
    s = snapshots.read(
        *snapshots.TARIFFS, *(("official_pages",) if q.detail else ()), facts=True
    )
    candidates, issues = resolution.view(s, day, q.region, q.segment)
    rates = [
        r
        for r in candidates
        if terms.matches(r, category=q.category, service=q.service)
    ]
    rows = terms.compare(rates, q.plan, q.volume)
    if not q.detail:
        return rows
    gaps = [
        g
        for g in issues
        if (not q.service or g["service"] == q.service)
        and (not q.category or g.get("category") == q.category)
    ]
    result = dict(
        asOf=day,
        rows=rows,
        issues=gaps,
        zones=regions.zones(rows),
        missing=desk.missing(s, day, q, gaps),
        references=reviewed.offers(s, day, q),
    )
    return desk.pack_evidence(result) if x_radar_layout == "clauses-v1" else result


@app.post("/api/run/{key}")
def run(key: str):
    s = store.load("sources")
    if key not in [
        *registry(s),
        *feeds(s),
        "all",
        "news",
        "extract",
        "drain",
        "portraits",
    ]:
        raise HTTPException(404)
    return dict(ok=True, id=jobs.enqueue(key))


@app.get("/api/jobs/{job_id}")
def job(job_id: str):
    result = next(
        (j for j in store.LOCK.read("jobs").get("jobs", []) if j["id"] == job_id), None
    )
    if not result:
        raise HTTPException(404)
    return result


ClockTime = Annotated[str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]


class Schedule(BaseModel):
    rssMinutes: Literal[0, 30, 60, 120] = 0
    time: ClockTime | None = None
    times: list[ClockTime] | None = Field(None, min_length=1, max_length=8)
    publish: ClockTime = "09:00"
    days: list[int] = Field(max_length=7)


@app.post("/api/schedule")
def schedule(config: Schedule):
    if not set(config.days) <= set(range(7)) or len(set(config.days)) != len(
        config.days
    ):
        raise HTTPException(422, "Проверьте дни недели")
    if not config.time and not config.times:
        raise HTTPException(422, "Укажите время проверки")
    if config.times:
        if len(set(config.times)) != len(config.times):
            raise HTTPException(422, "Укажите разное время для каждого запуска")
        config.times.sort()
        if config.time and config.time != config.times[0]:
            raise HTTPException(422, "Время первого запуска не совпадает")
        config.time = config.times[0]
    if "publish" not in config.model_fields_set:
        config.publish = max(config.time, config.publish)
    if config.publish < config.time:
        raise HTTPException(422, "Публикация должна быть после первого запуска")
    with store.LOCK:
        state = store.load("schedule")
        if "rssMinutes" not in config.model_fields_set:
            config.rssMinutes = state["schedule"].get("rssMinutes", 0)
        state["schedule"].update(config.model_dump(), custom=True)
        store.commit(state)
    return config


class Source(BaseModel):
    bank: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,39}$")
    name: str = Field("", max_length=100)
    url: str = Field(max_length=2048)
    kind: Literal["page", "catalog", "press", "file", "rss"] = "page"
    region: str = Field("", max_length=80)
    segment: str = Field("", max_length=30)


@app.post("/api/sources")
def register(item: Source):
    if item.bank in (
        "all",
        "news",
        "extract",
        "drain",
        "portraits",
        "constructor",
        "prototype",
    ) or (item.bank == "rss" and item.kind != "rss"):
        raise HTTPException(422, "Зарезервированный код")
    item.name = item.name.strip()
    item.region = item.region.strip()
    item.segment = item.segment.strip()
    if not browser.valid_url(item.url):
        raise HTTPException(422, "Укажите публичный HTTPS-адрес")

    # Known sources are a no-op, including when their DNS is temporarily down.
    def known(s):
        for row in inventory(s, item.bank):
            if canonical(row["url"]) != canonical(item.url):
                continue
            if (item.kind == "press") != (row["kind"] == "press"):
                raise HTTPException(
                    409, "Пресс-центр и тарифы должны иметь разные адреса"
                )
            if row["region"] == item.region and row["segment"] == item.segment:
                return dict(
                    item.model_dump(),
                    kind=row["kind"],
                    url=row["url"],
                    created=False,
                    message="Источник уже в реестре",
                )
        return None

    if item.kind != "rss" and (existing := known(store.load("sources"))):
        return existing
    try:
        browser.public(item.url)
    except (OSError, ValueError):
        raise HTTPException(422, "Укажите доступный публичный адрес HTTPS")
    with store.LOCK:
        s = store.load("sources")
        banks = registry(s)
        if item.kind == "rss":
            item.name = item.name.strip()
            if (
                not item.name
                or "/" in item.name
                or item.name
                in {
                    *feeds(s),
                    *banks,
                    "all",
                    "news",
                    "extract",
                    "constructor",
                    "__proto__",
                    "prototype",
                }
            ):
                raise HTTPException(422, "Укажите уникальное название новостной ленты")
            item.bank = "rss"
        elif existing := known(s):
            return existing
        elif (registered := owner(s, item.url)) and registered != item.bank:
            raise HTTPException(
                409, "Домен уже закреплён за банком " + banks[registered][0]
            )
        elif item.bank in feeds(s):
            raise HTTPException(422, "Код занят новостной лентой")
        elif item.bank in banks:
            domain = urlsplit(banks[item.bank][1][0]).hostname.removeprefix("www.")
            if not trusted(item.url, [domain, *EXTRA.get(item.bank, [])]):
                raise HTTPException(
                    422, "Ссылка должна вести на официальный домен банка"
                )
            item.name = banks[item.bank][0]
        elif any(bank[0].casefold() == item.name.casefold() for bank in banks.values()):
            raise HTTPException(409, "Банк с таким названием уже есть")
        elif not item.name.strip():
            raise HTTPException(422, "Укажите название банка")
        if any(
            x["url"] == item.url
            and x["bank"] == item.bank
            and x.get("region") == item.region
            and x.get("segment") == item.segment
            for x in s["sources"]
        ):
            raise HTTPException(409, "Этот источник уже добавлен")
        s["sources"].append(dict(item.model_dump(), id=store.uid()))
        store.commit(s)
    return dict(item.model_dump(), created=True, message="Источник добавлен")


@app.post("/api/upload")
def upload(
    file: UploadFile,
    bank: str = Form(),
    plan: str = Form("", max_length=100),
    segment: str = Form(""),
    region: str = Form(""),
    start: str = Form(""),
):
    if bank not in registry(store.load("sources")):
        raise HTTPException(422)
    title = file.filename or "Файл"
    try:
        msg = store.ingest(
            bank,
            "upload:" + title,
            file.file.read(MAX_BYTES + 1),
            title,
            plan.strip(),
            profile=dict(segment=segment, region=region, start=terms.valid_day(start)),
        )
        if msg == "Без изменений":
            return dict(message=msg, job=None)
        with store.LOCK:
            s = store.load("docs", "queue")
            n = len(s["queue"])
            extraction.enqueue(s)
            store.commit(s)
        return dict(
            message=msg,
            job=jobs.enqueue("extract")
            if config.key() and len(s["queue"]) > n
            else None,
        )
    except Exception as e:
        raise HTTPException(422, error_text(e))


def find(doc_id, *, compare=False, file_only=False):
    doc, previous = snapshots.document(doc_id, compare=compare, file_only=file_only)
    if not doc:
        raise HTTPException(404)
    if compare:
        return dict(doc, textChanges=book_changes.preview(doc, previous))
    return doc


@app.get("/api/file/{doc_id}")
def download(doc_id: str):
    d = find(doc_id, file_only=True)
    return FileResponse(store.ROOT / "files" / (d["hash"] + "." + d["kind"]))


@app.get("/api/evidence/{doc_id}/{row_id}")
def row_evidence(doc_id: str, row_id: str):
    d = find(doc_id)
    row = next((x for x in d["rows"] if x["id"] == row_id), None)
    if not row:
        raise HTTPException(404, "Условие не найдено")
    return dict(
        **reading.anchor(d, row),
        footnotes=row.get("footnotes", []),
        context=row.get("context", []),
        supplements=row.get("supplements", []),
        observed=d["date"],
        start=row.get("start"),
        end=row.get("end"),
        ocr=row.get("ocr"),
        proof=row.get("proof"),
    )


@app.get("/api/text/{doc_id}")
def evidence(doc_id: str):
    return store.pages(find(doc_id))


class Mapping(BaseModel):
    plan: str = Field("", max_length=160)
    service: str = ""
    amount: float | None = Field(None, ge=0, le=1e12, allow_inf_nan=False)
    note: str = Field("", max_length=2000)
    loc: str = ""
    quote: str = Field("", max_length=2000)
    id: str = ""
    action: Literal["approve", "correct", "reject"] = "approve"
    region: str = ""
    segment: str = ""
    currency: str = "RUB"
    unit: str = ""
    period: str = ""
    start: str = ""
    end: str = ""
    variant: str = "Стандарт"
    tiers: list[Tier] = []
    minimum: float | None = None
    maximum: float | None = None
    fixed: float | None = None
    percent: float | None = None
    limit: float | None = None
    individual: bool = False
    exception: str = ""
    category: str = ""
    clause: str = ""
    published: str = ""


@app.post("/api/approve/{doc_id}")
def approve(doc_id: str, item: Mapping):
    item.plan = item.plan.strip()
    if item.action != "reject" and (
        not item.plan
        or item.service not in SERVICES
        or (not item.id and not item.quote.strip())
    ):
        raise HTTPException(422, "Укажите пакет, услугу и цитату")
    try:
        terms.valid_day(item.start)
        terms.valid_day(item.end)
        terms.valid_day(item.published)
        fields = item.model_dump(exclude_unset=True)
        for k in ("amount", "note", "service", "plan"):
            fields[k] = getattr(item, k)
        store.approve(doc_id, item.id, fields)
    except StopIteration:
        raise HTTPException(409, "Версия уже изменилась")
    except ValueError as e:
        raise HTTPException(422, str(e))
    if store.LOCK.published(store.now()[:10]):
        market.publish()
    return dict(ok=True)


@app.post("/api/mappings/{row_id}/review")
def review(row_id: str, item: Mapping):
    doc = next(
        (
            d
            for d in snapshots.read("docs")["docs"]
            if d["active"] and any(x["id"] == row_id for x in d["rows"])
        ),
        None,
    )
    if not doc:
        raise HTTPException(404)
    item.id = row_id
    return approve(doc["id"], item)


class Ruling(BaseModel):
    row: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=2000)


@app.post("/api/review/{question}/resolve")
def resolve(question: str, item: Ruling):
    try:
        ruling = triage.settle(question, item.row, item.reason)
    except LookupError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(422, str(e))
    if store.LOCK.published(store.now()[:10]):
        market.publish()
    return dict(ok=True, ruling=ruling)


class Fragment(BaseModel):
    quote: str = Field(min_length=1, max_length=2000)


@app.post("/api/suggest")
def suggest(item: Fragment):
    if os.getenv("RADAR_AGENT_URL"):
        return agent_service.call("suggest", item)
    try:
        return agent.suggest(item.quote)
    except Exception:
        raise HTTPException(502, "Проверьте подключение модели Strands")


class Query(BaseModel):
    text: str = Field(min_length=1, max_length=800)


@app.post("/api/ask")
def ask(q: Query):
    # Proposals and source URLs stay on the explicit, local confirmation path.
    if (
        research_tools.wants_sites(q.text)
        or research_tools.wants_transfer(q.text)
        or research_tools.wants_packages(q.text)
        or research_tools.deposit_bank(q.text)
        or research_tools.edition_bank(q.text)
        or research_tools.balance_target(q.text)
    ):
        return (
            agent_service.call("ask", q)
            if os.getenv("RADAR_AGENT_URL")
            else agent_service.ask(q)
        )
    if "://" not in q.text and (profile := model_settings.active()):
        meta = {}
        try:
            intent, used = model_settings.route(q.text, profile)
            meta.update(model=profile["model"], tokens=used)
        except model_gateway.RemoteFailure as exc:
            intent = agent.route(q.text, local=True)
            meta["warning"] = (
                model_gateway.ERRORS.get(exc.code, model_gateway.ERRORS["provider"])
                + " Использован локальный поиск."
            )
        routed = agent_service.Routed(text=q.text, intent=intent)
        answer = (
            agent_service.call("lookup", routed)
            if os.getenv("RADAR_AGENT_URL")
            else agent_service.lookup(routed)
        )
        return {**answer, **meta}
    if os.getenv("RADAR_AGENT_URL"):
        return agent_service.call("ask", q)
    return assistant.ask(q.text, snapshots.dashboard())


app.mount("/", StaticFiles(directory="dist", html=True, check_dir=False))
