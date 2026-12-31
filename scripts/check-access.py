"""Run a personal migration and two simultaneous invitation claims on disposable PostgreSQL."""

import hashlib
import os
import secrets
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app import access_transition, db, identity, identity_db, store


def check_connections(pool, token, owner_id):
    """A burst larger than the full test server, including session verification."""
    from app import snapshots

    wave = 48
    gate = threading.Barrier(wave, timeout=20)
    with db.connect() as c:
        base_schema = c.execute("SELECT current_schema()").fetchone()[0]

    def once(i):
        gate.wait()
        assert identity.verify_session(token).id == owner_id
        with db.connect() as client:
            # SET LOCAL and dict_row in identity_db must not affect this lease.
            res = client.execute(
                "SELECT pg_backend_pid(), current_schema(), pg_sleep(0.012)"
            ).fetchone()
            assert isinstance(res, tuple) and res[1] == base_schema
        if i % 2:
            assert snapshots.read("history")["history"] == [{"amount": 125}]
        return res[0]

    with ThreadPoolExecutor(max_workers=wave) as executor:
        pids = set(executor.map(once, range(wave)))
    stats = pool.get_stats()
    assert 1 <= len(pids) <= 4 and stats["pool_size"] <= 4
    assert stats.get("requests_queued", 0) > 0 and stats.get("requests_errors", 0) == 0
    # An exception at the end of a write must roll back before the next lease.
    try:
        with store.LOCK:
            with store.LOCK:
                store.commit({"history": [{"amount": 999}]})
                raise ValueError("exercise pooled rollback")
    except ValueError as exc:
        assert str(exc) == "exercise pooled rollback"
    assert snapshots.read("history")["history"] == [{"amount": 125}]
    print(
        f"PostgreSQL sessions: {wave} parallel reads, {len(pids)} connections, isolation and rollback OK"
    )


def check_snapshot_revisions():
    """Two real database sessions, with the same shape as the dashboard."""
    from app import scenarios, snapshots

    cache = db.shared_reads
    assert cache is not None
    tag = "Выгрузка " * 120

    def batch(n):
        return dict(
            docs=[
                dict(
                    id="book",
                    title=tag,
                    active=True,
                    hash=scenarios.EDITIONS["raif"],
                    revision=n,
                    rows=[dict(status="review"), dict(status="rejected")],
                )
            ],
            history=[dict(revision=n, info=tag)],
            preferences={"private": tag},
        )

    with store.LOCK:
        store.commit(batch(1))
    original = snapshots.read("docs", "history", "preferences")
    raw = cache.known(("docs", "history", "preferences"), False)
    assert set(raw) == {"docs", "history"}
    original["docs"][0]["rows"].clear()
    original["history"][0]["revision"] = -1
    # A separate shape for the price simulator must never overwrite full documents.
    assert snapshots.profiles()["docs"][0]["rows"] == [{"status": "rejected"}]
    assert cache.known(("docs",), True)["docs"][1] != raw["docs"][1]
    assert len(snapshots.read("docs")["docs"][0]["rows"]) == 2
    with store.LOCK:
        store.commit(batch(2))
        # The dashboard still sees the previous committed, internally consistent pair.
        old = snapshots.read("docs", "history")
        assert old["docs"][0]["revision"] == old["history"][0]["revision"] == 1
    fresh = snapshots.read("docs", "history")
    assert fresh["docs"][0]["revision"] == fresh["history"][0]["revision"] == 2
    assert cache.known(("docs",), False)["docs"][0] != raw["docs"][0]
    assert snapshots.profiles()["docs"][0]["revision"] == 2
    with db.connect() as conn:
        conn.execute(
            "DELETE FROM radar WHERE collection = ANY(%s)",
            (["docs", "history", "preferences"],),
        )
    assert not snapshots.read("docs", "history")["docs"]
    print(
        "PostgreSQL snapshots: full, calculator, private exclusion, new commit and delete OK"
    )


def check_accounts(pool):
    db.initialize()
    check_snapshot_revisions()
    shared = {
        "docs": [{"url": "https://example.org/prices.pdf", "id": "tariff"}],
        "history": [{"amount": 125}],
        "custom_profiles": [{"id": "user-one", "name": "До перехода"}],
    }
    with store.LOCK:
        store.commit(shared)
    password = secrets.token_urlsafe(32)
    result = access_transition.migrate("owner", "Владелец", password)
    assert result["publicDocuments"] == 1 and result["profiles"] == 1
    state = store.load()
    assert state["history"] == shared["history"] and state["docs"] == shared["docs"]
    assert state["custom_profiles"] == [] and "До перехода" not in str(state)
    with identity_db.connect() as c:
        assert (
            "До перехода" in c.one("SELECT payload FROM migration_archive")["payload"]
        )
    session = identity.authenticate("owner", password)
    owner = identity.verify_session(session)
    identity.current.set(owner)
    check_connections(pool, session, owner.id)
    from cryptography.fernet import Fernet

    from app import model_settings

    os.environ["RADAR_VAULT_KEY"] = Fernet.generate_key().decode()
    sample = uuid4().hex
    model_settings.update(
        model_settings.Setup(
            action="save",
            revision="",
            endpoint="https://test.example.org/v1",
            model="demo/local",
            key=sample,
            daily=15000,
        )
    )
    with identity_db.connect() as c:
        row = model_settings.current(c)
        assert (
            sample not in str(row)
            and model_settings.decode(row).key.get_secret_value() == sample
        )
    assert sample not in str(model_settings.describe())
    identity_db.initialize()
    assert model_settings.describe()["configured"]
    model_settings.update(
        model_settings.Setup(action="delete", revision=row["revision"])
    )
    from app import comparison_groups as cohorts

    os.environ["RADAR_ACCESS"] = "personal"

    group = cohorts.update(cohorts.Change(name="Группа аналитика", banks=["sber"]))
    assert cohorts.listing(team="")["groups"][-1]["banks"] == ["alfa", "sber"]
    cohorts.update(cohorts.Change(id=group["id"], version=1, action="archive"))
    team_group = cohorts.update(
        cohorts.Change(name="Группа аналитика", banks=["tbank"], team="rko")
    )
    identity_db.initialize()
    assert cohorts.listing(team="rko")["groups"][-1]["id"] == team_group["id"]
    assert all(row["id"] != group["id"] for row in cohorts.listing(team="")["groups"])
    with identity_db.connect() as c:
        assert (
            len(
                c.all(
                    "SELECT version FROM comparison_group_versions WHERE id=?",
                    (group["id"],),
                )
            )
            == 2
        )
    from app import research
    from app.research_plan import Request

    task = research.create(Request(question="Новости и источники Т-Банка", steps=2))
    with ThreadPoolExecutor(max_workers=3) as workers:
        assert sum(
            bool(claim) for claim in workers.map(lambda _: research.once(), range(3))
        ) in (1, 2)
    identity_db.initialize()
    while research.once():
        pass
    finished = research.details(task["id"])
    assert finished["status"] == "done" and len(finished["outputs"]) == 2
    assert {r["tool"] for r in finished["outputs"]} == {"news", "coverage"}
    from app import api_keys, federation, responses

    # The customer's integration receives one result across replay and schema init.
    issued = api_keys.update(
        api_keys.Issue(action="create", label="Аналитика", audience="agent")
    )
    credential = "Bearer " + issued["token"]
    api = api_keys.validate(credential, "agent")
    handle = api_keys.current.set(api)
    try:
        message = responses.Request(
            input="Какие новости рынка?",
            metadata={"resource": "news"},
            model="radar-local",
            background=True,
        )
        pending = responses.create(message, "retry")
        identity_db.initialize()
        assert responses.create(message, "retry").id == pending.id
        assert research.once()
        result = responses.get(pending.id)
        assert result.status == "completed" and len(result.output) == 1
    finally:
        api_keys.current.reset(handle)
        api_keys.update(api_keys.Issue(action="revoke", id=issued["id"]))
    os.environ["RADAR_SSO_ISSUER"] = "https://sso.example.org"
    verified = federation.Verified(os.environ["RADAR_SSO_ISSUER"], uuid4().hex)
    federation.provision(owner.id, verified)
    assert federation.resolve(verified).id == owner.id
    assert research.details(task["id"])["status"] == "done"
    from app import book_skills as skills

    target = "Переводы физическим лицам"
    doc = dict(
        id=store.uid(),
        url="https://alfabank.ru/business/test.pdf",
        bank="alfa",
        hash=hashlib.sha256(target.encode()).hexdigest(),
        date=store.now(),
        title="Сборник",
        kind="pdf",
        active=True,
        rows=[],
    )
    with store.LOCK:
        state = store.load()
        (store.ROOT / "files").mkdir(parents=True, exist_ok=True)
        store.save_text(doc["hash"], {"Стр. 1": "Условия", "Стр. 2": target})
        state["docs"].append(doc)
        store.commit(state)
    result = skills.trial(
        skills.Trial(
            team="rko",
            bank="alfa",
            name="Переводы",
            expected=target,
            rule={"phrases": ["переводы"]},
        )
    )
    key = result["skill"]
    skills.activate(skills.Pick(skill=key, edition=1))
    pages = []
    for _ in range(2):
        task = research.create(
            Request(question="Где комиссия за перевод?", skill=key, steps=1)
        )
        while research.once():
            pass
        pages.append(research.details(task["id"])["outputs"][0]["measured"]["pages"])
        identity_db.initialize()
    assert pages == [2, 1], pages
    assert skills.directory()["items"][0]["versions"][0]["memory"]["readings"] == 2
    secret = identity.invitation("rko", "lead")["path"].split("=")[-1]

    def claim(i):
        try:
            return identity.activate(secret, f"candidate{i}", "Коллега", password)
        except identity.AccessError as exc:
            return exc.status

    with ThreadPoolExecutor(max_workers=2) as worker:
        values = list(worker.map(claim, [1, 2]))
    assert values.count(410) == 1
    cookie = next(x for x in values if x != 410)
    user = identity.verify_session(cookie)
    assert user.teams == {"rko": "lead"}
    from app import workspaces

    share = workspaces.publish(
        workspaces.Publication(run=task["id"], team="rko", title="Условия переводов")
    )
    token = identity.current.set(user)
    try:
        assert workspaces.report(share["id"])["evidence"][0]["text"] == target
        queued = research.create(
            Request(question="Проверка команды", skill=key, steps=1), team="rko"
        )
    finally:
        identity.current.reset(token)
    identity.membership("rko", user.id, None)
    assert identity.verify_session(cookie).teams == {}
    identity.set_active(user.id, False)
    assert not identity.verify_session(cookie)
    assert identity.verify_session(session) == owner
    identity_db.initialize()
    assert research.once()
    assert research.details(queued["id"])["status"] == "done"
    assert research.recent("rko", "ПРОВЕРКА КОМАНДЫ")["items"][0]["id"] == queued["id"]
    workspaces.withdraw(workspaces.Removal(id=share["id"]))
    assert not research.recent("rko")["publications"]
    from app import assignments, task_runner
    from app.task_spec import Task

    spec = Task(
        title="Проверка источников",
        goal="Какие источники удалось получить?",
        sources=["coverage"],
        banks=["alfa"],
    )
    cmd = assignments.Save(action="confirm", task=spec, requestId="one-dispatch")
    task = assignments.update(cmd)
    assert assignments.update(cmd)["id"] == task["id"]
    identity_db.initialize()
    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(lambda _: task_runner.dispatch(), range(2))) == 1
    assert research.once()
    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(lambda _: task_runner.reconcile(), range(2))) == 1
    report = assignments.get(task["id"])
    assert report["status"] == "completed"
    assert len(report["history"]) == 1
    assert (
        report["history"][0]["status"] in ("done", "partial")
        and report["history"][0]["alert"]
    )
    assert len(report["history"][0]["studies"]) == 1
    from app import inbox

    notification = next(
        item for item in inbox.view()["items"] if item["kind"] == "task"
    )
    assert notification["task"] == task["id"]
    inbox.mark(inbox.Mark(events=[notification["id"]], read=True))
    assert any(item.get("readAt") for item in inbox.view()["items"])

    # The scheduling database must persist the exact filters without
    # manufacturing a default savings calculation on a missing bank visit.
    from app.account_change import Selection, options

    selection = Selection(
        bank="delo",
        effective=options()["delo"]["effective"],
        package="ДелоПро",
        amount="2345678.90",
    )
    choice = Task(**selection.draft())
    cmd = assignments.Save(action="confirm", task=choice, requestId="edition-dispatch")
    key = assignments.update(cmd)["id"]
    identity_db.initialize()
    assert Task.model_validate(assignments.get(key)["task"]).edition == selection
    with ThreadPoolExecutor(2) as workers:
        assert sum(workers.map(lambda _: task_runner.dispatch(), range(2))) == 1
    assert research.once()
    assert task_runner.reconcile()
    [run] = assignments.get(key)["history"]
    assert run["status"] == "partial" and not run["alert"]
    [record] = research.details(run["studies"][0]["study"])["outputs"]
    assert record["tool"] == "placement" and record["editionSignal"] is None
    assert record["measurements"] == {} and record["gaps"]
    assert all(item.get("task") != key for item in inbox.view()["items"])
    # The next case advances the clock by days. Do not dispatch the hourly
    # edition monitor as well when checking the two workers against one slot.
    paused = assignments.update(assignments.Control(id=key, version=1, action="pause"))
    assert paused["status"] == "paused"
    check_quote_pool()
    check_delayed_change()
    check_late_news()


def check_delayed_change():
    """Resolve real historical events from approved rows, then insert one behind the preview."""
    from unittest.mock import patch

    from app import assignments, inbox, research, resolution, task_runner
    from app.task_spec import Task

    records = []
    for price, day in [(10, "2026-10-01"), (20, "2026-12-01")]:
        records.append(
            dict(
                id=store.uid(),
                bank="alfa",
                hash=hashlib.sha256(day.encode()).hexdigest(),
                url=f"https://example.org/fees/{day}.xlsx",
                kind="xlsx",
                date=day,
                title="Пример",
                active=True,
                rows=[
                    dict(
                        bank="alfa",
                        id=store.uid(),
                        approved=True,
                        service="person",
                        amount=price,
                        period="операция",
                        currency="RUB",
                        plan=f"Тест {i:02d}",
                        unit="₽",
                        region="Москва",
                        segment="ЮЛ",
                        cell=f"A{i + 1}",
                        loc="Переводы",
                        variant="Стандарт",
                        start=day,
                    )
                    for i in range(20)
                ],
            )
        )
    state = {"docs": records[::-1], "checks": {}}
    groups = resolution.groups(state)
    events = [
        resolution.transition(old, new, new["start"]) for old, new in groups.values()
    ]
    assert len(events) == 20 and all(events)
    spec = Task(
        title="Редакции",
        goal="Проверь историю РКО",
        sources=["changes"],
        products=["rko"],
        banks=["alfa"],
        steps=1,
        condition={"kind": "changed"},
        when={"kind": "event", "interval": 60},
    )
    key = assignments.update(assignments.Save(action="confirm", task=spec))["id"]
    for n in range(3):
        with store.LOCK:
            store.commit(dict(state, history=events[:19] if not n else events))
        identity_db.initialize()
        stamp = assignments.get(key)["next"]
        with (
            patch.object(identity, "now", return_value=stamp),
            ThreadPoolExecutor(2) as workers,
        ):
            for fn in (task_runner.dispatch, research.once, task_runner.reconcile):
                assert sum(workers.map(lambda _, fn=fn: fn(), range(2))) == 1
            latest = assignments.get(key)["history"][0]
            assert latest["status"] == "done" and latest["alert"] == (n == 1)
            [step] = research.details(latest["studies"][0]["study"])["outputs"]
            assert len(step["items"]) == 12 and "changeDelta" not in step
            if n == 1:
                first = step["items"][0]
                assert (
                    step["newTransitions"] == 1
                    and first["newTransition"]
                    and events[-1]["plan"] in first["text"]
                )
                assert [
                    first["analysis"][side]["doc"] for side in ("before", "after")
                ] == [d["id"] for d in records]
            assert sum(i.get("task") == key for i in inbox.view()["items"]) == int(
                n >= 1
            )
    assert (
        assignments.update(assignments.Control(id=key, version=1, action="pause"))[
            "status"
        ]
        == "paused"
    )
    print("PostgreSQL: 20 RKO transitions, two source editions, one late alert OK")
    check_active_prices(records[-1])


def check_active_prices(book):
    """The same 20 packages, now watched as active prices through a reissue."""
    from copy import deepcopy
    from unittest.mock import patch

    from app import assignments, inbox, research, task_runner
    from app.task_spec import Task

    edition = deepcopy(book)
    edition.update(
        id=store.uid(),
        url="https://example.org/new.xlsx",
        date="2026-12-10",
        hash=hashlib.sha256(b"new").hexdigest(),
    )
    for row in edition["rows"]:
        row.update(id=store.uid(), start=edition["date"])
    edition["rows"][18]["amount"] = 21
    spec = Task(
        title="Действующие ставки",
        goal="Проверь условия РКО",
        sources=["rates"],
        products=["rko"],
        banks=["alfa"],
        steps=1,
        condition={"kind": "changed"},
        when={"kind": "event", "interval": 60},
    )
    key = assignments.update(assignments.Save(action="confirm", task=spec))["id"]
    for n in range(3):
        with store.LOCK:
            store.commit(
                dict(docs=[edition, book] if n else [book], checks={}, history=[])
            )
        identity_db.initialize()
        stamp = assignments.get(key)["next"]
        with (
            patch.object(identity, "now", return_value=stamp),
            patch.object(store, "now", return_value="2026-12-15T11:00:00+03:00"),
            ThreadPoolExecutor(2) as workers,
        ):
            for fn in (task_runner.dispatch, research.once, task_runner.reconcile):
                assert sum(workers.map(lambda _, fn=fn: fn(), range(2))) == 1
            latest = assignments.get(key)["history"][0]
            assert latest["status"] == "done" and latest["alert"] == (n == 1)
            [step] = research.details(latest["studies"][0]["study"])["outputs"]
            assert (
                len(step["items"]) == 12
                and step["count"] == 20
                and "rateDelta" not in step
            )
            assert step["rateChanges"] == int(n == 1)
            if n == 1:
                hit = step["items"][0]
                assert (
                    "rateKey" not in hit
                    and hit["rateChange"]["before"]["doc"] == book["id"]
                )
                assert hit["rateChange"]["after"]["doc"] == edition["id"]
                assert hit["rateChange"]["after"]["location"] == "A19"
            assert sum(i.get("task") == key for i in inbox.view()["items"]) == int(
                n >= 1
            )
    assert (
        assignments.update(assignments.Control(id=key, version=1, action="pause"))[
            "status"
        ]
        == "paused"
    )
    print("PostgreSQL: 20 active RKO packages, two editions, one price alert OK")


def check_quote_pool():
    """A result outside the visible twelve still belongs to the watched group."""
    from unittest.mock import patch

    from app import assignments, inbox, placements, research, sources, task_runner
    from app.task_spec import Task

    banks = list(sources.BANKS)
    assert len(banks) == 20
    task = Task(
        title="Сравнение условий",
        goal="Какие предложения изменились?",
        products=["deposit"],
        sources=["placement"],
        banks=banks,
        steps=1,
        condition={"kind": "changed"},
        when={"kind": "event", "interval": 60},
    )
    key = assignments.update(assignments.Save(action="confirm", task=task, team="rko"))[
        "id"
    ]

    def fixture(data, selection):
        assert set(selection.banks) == set(banks)
        return {
            "compared": len(banks),
            "rows": [
                {
                    "offer": {
                        "bank": bank,
                        "code": "demo-" + bank,
                        "comparable": True,
                        "title": "Условный депозит",
                        "proof": [{"url": "https://example.org/" + bank}],
                    },
                    "result": {
                        "availableForPlacement": True,
                        "income": "10500.50",
                        "returned": "2027-02-01",
                        "rate": "11.5" if turn and bank == banks[-1] else "10.0",
                    },
                    "insight": {"summary": "Синтетический расчёт."},
                }
                for bank in banks
            ],
        }

    for turn in range(3):
        identity_db.initialize()
        stamp = assignments.get(key)["next"]
        with (
            patch.object(identity, "now", return_value=stamp),
            patch.object(placements, "comparison", fixture),
            ThreadPoolExecutor(2) as workers,
        ):
            assert sum(workers.map(lambda _: task_runner.dispatch(), range(2))) == 1
            assert sum(workers.map(lambda _: research.once(), range(2))) == 1
            assert sum(workers.map(lambda _: task_runner.reconcile(), range(2))) == 1
            run = assignments.get(key)["history"][0]
            assert run["status"] == "done" and run["alert"] == (turn == 1)
            [reading] = research.details(run["studies"][0]["study"])["outputs"]
            assert (
                reading["monitoredQuotes"] == 20
                and "placementBook" not in reading
                and len(reading["items"]) == 12
            )
            if turn == 1:
                change = reading["items"][0]
                assert change["bank"] == banks[-1] and change["quoteChange"][
                    "fields"
                ] == ["rate"]
            assert sum(r.get("task") == key for r in inbox.view()["items"]) == int(
                turn >= 1
            )
    assert (
        assignments.update(assignments.Control(id=key, version=1, action="pause"))[
            "status"
        ]
        == "paused"
    )
    print("PostgreSQL: 20 banks, 12 visible, 3 cycles, one alert for bank 20 OK")


def check_late_news():
    """Discover a late item once across worker and database restarts."""
    from unittest.mock import patch

    from app import assignments, inbox, research, task_runner
    from app.task_spec import Task

    spec = Task(
        title="Поздняя публикация",
        goal="Проверяй новости бизнеса",
        sources=["news"],
        banks=["sber"],
        products=["rko"],
        steps=1,
        condition={"kind": "news"},
        when={"kind": "weekly"},
    )
    key = assignments.update(assignments.Save(action="confirm", task=spec))["id"]

    def entry(n, day):
        return dict(
            id=f"article-{n}",
            url=f"https://news.example.org/rko/{n}",
            bank="sber",
            title=f"Изменение тарифа для бизнеса · {n}",
            topic="tariff",
            directions=["rko"],
            date=day,
            source="Тестовый банк",
        )

    archive = [entry(i, "2026-12-30") for i in range(25)]
    late = entry(100, "2026-12-15")
    for iteration in range(3):
        if iteration == 1:
            archive.append(late)
        with store.LOCK:
            store.commit({"news": list(archive)})
        identity_db.initialize()
        stamp = assignments.get(key)["next"]
        with (
            patch.object(identity, "now", return_value=stamp),
            ThreadPoolExecutor(2) as workers,
        ):
            assert sum(workers.map(lambda _: task_runner.dispatch(), range(2))) == 1
            assert sum(workers.map(lambda _: research.once(), range(2))) == 1
            assert sum(workers.map(lambda _: task_runner.reconcile(), range(2))) == 1
            history = assignments.get(key)["history"]
            assert len(history) == iteration + 1
            current = history[0]
            assert current["status"] == "done" and current["alert"] == (iteration == 1)
            [result] = research.details(current["studies"][0]["study"])["outputs"]
            assert (
                "newsDelta" not in result
                and result["count"] == len(archive)
                and len(result["items"]) == 12
            )
            if iteration == 1:
                assert (
                    result["items"][0]["url"] == late["url"]
                    and result["items"][0]["newPublication"]
                )
            else:
                assert not any(i["newPublication"] for i in result["items"])
            assert sum(i.get("task") == key for i in inbox.view()["items"]) == int(
                iteration >= 1
            )
    print("PostgreSQL: 26 articles, 3 cycles, one alert for late discovery OK")


def check():
    url = os.environ["TEST_DATABASE_URL"]
    params = conninfo_to_dict(url)
    if params.get("dbname") != "radar_ci" or params.get("host") not in (
        "127.0.0.1",
        "localhost",
    ):
        raise RuntimeError("Only the local radar_ci test database is allowed")
    namespace = "access_" + uuid4().hex
    identity_db.PRIVATE_SCHEMA = namespace + "_private"
    reader = sql.Identifier(namespace + "_reader")
    private = sql.Identifier(identity_db.PRIVATE_SCHEMA)
    public = sql.Identifier(namespace)
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(public))
        try:
            os.environ["DATABASE_URL"] = make_conninfo(
                url, options=f"-c search_path={namespace},public"
            )
            with tempfile.TemporaryDirectory() as temp:
                store.ROOT = Path(temp)
                os.environ["RADAR_DB_POOL_SIZE"] = "4"
                with db.web_connections() as pool:
                    check_accounts(pool)
            admin.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(reader))
            admin.execute(
                sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(public, reader)
            )
            admin.execute(
                sql.SQL("GRANT SELECT ON {}.radar TO {}").format(public, reader)
            )
            admin.execute(sql.SQL("SET ROLE {}").format(reader))
            assert admin.execute(
                sql.SQL("SELECT COUNT(*) FROM {}.radar").format(public)
            ).fetchone()[0]
            try:
                admin.execute(sql.SQL("SELECT 1 FROM {}.accounts").format(private))
                raise AssertionError("Shared reader reached the account directory")
            except psycopg.errors.InsufficientPrivilege:
                pass
            print(
                "Access transition, one-time claim, membership, revocation and SQL separation OK"
            )
        finally:
            admin.execute("RESET ROLE")
            for schema in (private, public):
                admin.execute(
                    sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(schema)
                )
            admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(reader))


if __name__ == "__main__":
    check()
