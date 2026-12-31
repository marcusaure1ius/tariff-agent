"""Deterministic task schedules and atomic state transitions without a real timer."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app import assignments as tasks
from app import identity, identity_db, research
from app.task_spec import Task, Timing, interpret

MSK = ZoneInfo("Europe/Moscow")


def at(moment, zone=MSK):
    return int(datetime.fromisoformat(moment).replace(tzinfo=zone).timestamp())


@pytest.fixture
def users(monkeypatch):
    monkeypatch.setenv("RADAR_ACCESS", "personal")
    identity_db.initialize()
    people = {}
    with identity_db.connect(write=True) as c:
        for role in ("admin", "lead", "editor", "observer", "other"):
            uid = identity.account(c, role, role, "unused", admin=role == "admin")
            if role != "admin":
                c.run(
                    "INSERT INTO membership(team,account,role) VALUES(?,?,?)",
                    (
                        "savings" if role == "other" else "rko",
                        uid,
                        "editor" if role == "other" else role,
                    ),
                )
            people[role] = identity.lookup(c, uid)
    ctx = identity.current.set(people["editor"])
    yield people
    identity.current.reset(ctx)


def test_plain_language_and_visual_input_match_draft(users):
    text = "Каждое утро в 08:30 сравни депозиты Сбера и ВТБ на 2,5 млн рублей на 45 дней в таблице"
    spec = tasks.draft(tasks.Prompt(text=text))
    manual = Task(
        title=text,
        goal=text,
        products=["deposit"],
        banks=["sber", "vtb"],
        terms={"days": 45, "amount": 2500000},
        format="table",
        when={"kind": "weekly", "clock": "08:30"},
    )
    assert spec == manual and spec.terms.amount == Decimal("2500000")
    assert not tasks.directory(team="")["items"] and not research.recent()["items"]
    morning = next(spec.requests(at("2027-01-03 08:30")))
    assert morning.scenario.days == 45 and str(morning.scenario.start) == "2027-01-03"
    assert morning.independent


def test_recognise_event_and_local_source_filters():
    now = at("2027-01-01 21:15")
    task = interpret("Уведоми, если Альфа-Банк выйдет из тройки по овернайту", now)
    assert (
        task.condition.bank == "alfa"
        and task.condition.threshold == 3
        and task.banks == []
    )
    assert next(task.requests(now)).scenario.days == 1
    assert next(task.requests(now)).market
    assert task.required("overnight") == ["placement"]
    task = interpret("Завтра в 10:15 проверь РКО для ИП в Казани", now)
    assert task.segment == "ИП" and task.area == "Казань" and task.products == ["rko"]
    assert task.when.next(now, first=True) == at("2027-01-02 10:15")
    task = interpret(
        "Проверяй по будням в 9 утра налоговую копилку и депозиты на 1 200 000 рублей",
        now,
    )
    assert task.terms.amount == 1200000
    assert {r.product for r in task.requests(now)} == {"tax", "deposit"}
    assert task.when.next(now) == at("2027-01-04 09:00")
    task = interpret(
        "Уведоми, если ставки Сбера по депозитам опустятся ниже 10,5%", now
    )
    assert task.condition.kind == "rate_below" and task.condition.threshold == Decimal(
        "10.5"
    )


def test_timezones_gaps_and_repeated_wall_time():
    tokyo = Timing(kind="weekly", days=[0, 3], clock="08:15", zone="Asia/Tokyo")
    assert tokyo.next(at("2027-01-04 02:12")) == at("2027-01-04 02:15")
    assert tokyo.next(at("2027-01-04 02:15")) == at("2027-01-07 02:15")
    zone = ZoneInfo("Europe/Berlin")
    rule = Timing(kind="weekly", clock="02:30", zone=zone.key)
    assert rule.next(at("2027-03-28 00:00", zone)) == at("2027-03-29 02:30", zone)
    first = rule.next(at("2027-10-31 00:00", zone))
    assert first == at("2027-10-31 02:30", zone)
    assert rule.next(first) == at("2027-11-01 02:30", zone)
    with pytest.raises(ValidationError):
        Timing(zone="../unknown")
    with pytest.raises(ValidationError):
        Timing(kind="weekly", days=[])


def test_draft_change_pause_and_reactivate_with_audit(users, monkeypatch):
    clock = at("2027-01-01 10:00")
    monkeypatch.setattr(identity, "now", lambda: clock)
    rule = interpret("По будням сравни депозиты Сбера на 2 млн руб. на 30 дней", clock)
    item = tasks.Save(action="draft", team="rko", task=rule, requestId="editor-a")
    draft = tasks.update(item)
    assert not draft["next"] and draft["status"] == "draft"
    assert tasks.update(item)["id"] == draft["id"]
    key = draft["id"]
    assert not tasks.directory(team="")["items"]
    with pytest.raises(identity.AccessError):
        tasks.update(tasks.Control(id=key, action="run", version=1))
    identity.current.set(users["lead"])
    revised = rule.model_copy(
        update={"when": rule.when.model_copy(update={"clock": "12:00"})}
    )
    enabled = tasks.update(
        tasks.Save(id=key, team="rko", version=1, action="confirm", task=revised)
    )
    assert enabled["next"] == at("2027-01-01 12:00") and enabled["author"] == "editor"
    assert Decimal(enabled["task"]["terms"]["amount"]) == 2000000
    assert enabled["task"]["banks"] == ["sber"]
    pause = tasks.Control(id=key, action="pause", version=2)
    assert tasks.update(pause)["next"] is None
    with pytest.raises(identity.AccessError) as err:
        tasks.update(pause)
    assert err.value.status == 409
    clock = at("2027-01-01 12:01")
    resumed = tasks.update(tasks.Control(id=key, action="resume", version=3))
    assert resumed["next"] == at("2027-01-04 12:00")
    assert [r["action"] for r in resumed["versions"]] == [
        "resume",
        "pause",
        "confirm",
        "draft",
    ]
    identity.current.set(users["observer"])
    assert not tasks.get(key)["canEdit"]
    with pytest.raises(identity.AccessError):
        tasks.update(tasks.Control(id=key, action="archive", version=4))
    identity.current.set(users["other"])
    with pytest.raises(identity.AccessError):
        tasks.get(key)
    with pytest.raises(identity.AccessError):
        tasks.directory(team="rko")


def test_two_editors_only_one_revision_and_private_ownership(users):
    spec = Task(title="Анализ", goal="Анализ накоплений")
    key = tasks.update(tasks.Save(team="rko", action="draft", task=spec))["id"]

    def change(actor):
        ctx = identity.current.set(users[actor])
        try:
            return tasks.update(
                tasks.Save(team="rko", action="confirm", task=spec, id=key, version=1)
            )["version"]
        except identity.AccessError as exc:
            return exc.status
        finally:
            identity.current.reset(ctx)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(change, ["lead", "editor"])) == [2, 409]
    private = tasks.update(tasks.Save(action="confirm", task=spec))
    identity.current.set(users["admin"])
    with pytest.raises(identity.AccessError):
        tasks.get(private["id"])
    assert not tasks.directory(team="")["items"]


def drain():
    from app import task_runner

    for _ in range(25):
        if not research.once() and not task_runner.reconcile():
            return
    raise AssertionError("queue did not drain")


def test_once_group_rehydrates_once_and_separates_private_and_team(users, monkeypatch):
    from app import task_runner

    stamp = at("2027-01-04 09:15")
    monkeypatch.setattr(identity, "now", lambda: stamp)
    spec = Task(
        title="Ставки и источники",
        goal="Проверяй источники",
        banks=["alfa"],
        products=["savings", "deposit"],
        sources=["coverage"],
    )
    draft = tasks.update(tasks.Save(action="draft", team="rko", task=spec))
    assert not task_runner.dispatch()
    key = draft["id"]
    tasks.update(tasks.Save(id=key, version=1, action="confirm", team="rko", task=spec))
    identity.current.set(users["admin"])
    identity.membership("rko", users["editor"].id, None)
    identity.set_active(users["editor"].id, False)
    identity.current.set(users["lead"])
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert sum(pool.map(lambda _: task_runner.dispatch(), range(3))) == 1
    assert tasks.get(key)["status"] == "running"
    identity_db.initialize()
    assert not task_runner.dispatch()
    drain()
    row = tasks.get(key)
    assert row["status"] == "completed" and row["next"] is None
    [run] = row["history"]
    assert run["status"] == "done" and run["alert"] and len(run["studies"]) == 2
    assert all(
        research.details(s["study"])["author"] == "editor" for s in run["studies"]
    )
    assert not task_runner.tick()
    identity.current.set(users["other"])
    with pytest.raises(identity.AccessError):
        tasks.get(key)


def test_regular_run_does_not_backfill_old_slots_or_run_when_paused(users, monkeypatch):
    from app import task_runner

    stamp = at("2027-01-04 08:00")
    monkeypatch.setattr(identity, "now", lambda: stamp)
    spec = Task(
        title="Новое у банков",
        goal="Новости",
        sources=["news"],
        when={"kind": "weekly"},
    )
    row = tasks.update(tasks.Save(action="confirm", task=spec))
    key = row["id"]
    assert not task_runner.tick()
    stamp = at("2027-01-08 10:00")
    assert task_runner.dispatch()
    assert not task_runner.dispatch()
    drain()
    row = tasks.get(key)
    assert len(row["history"]) == 1 and row["next"] == at("2027-01-09 09:00")
    tasks.update(tasks.Control(id=key, action="pause", version=1))
    stamp = at("2027-01-11 09:00")
    assert not task_runner.dispatch()


def test_rank_threshold_requires_complete_comparison_and_prevents_repeats(
    users, monkeypatch
):
    from app import task_runner, task_signals

    stamp = at("2027-01-04 09:00")
    monkeypatch.setattr(identity, "now", lambda: stamp)
    banks = ["alfa", "vtb", "sber", "bspb"]
    spec = Task(
        title="Ставки",
        goal="Овернайт",
        products=["overnight"],
        banks=banks,
        steps=1,
        when={"kind": "event"},
        condition={"kind": "rank", "bank": "alfa", "threshold": 3},
    )
    key = tasks.update(tasks.Save(action="confirm", task=spec))["id"]
    position = 2

    def comparison(req):
        assert req.tool == "placement"
        entries = [
            dict(
                title="Овернайт",
                text="Сводка",
                bank=b,
                kind="quote",
                url="https://example.org/" + b,
                comparable=True,
                rate="10",
                rank=(position if b == "alfa" else i + 1),
                returned="2027-01-05",
            )
            for i, b in enumerate(banks)
            if b != "alfa" or position
        ]
        return dict(
            summary="Расчёт",
            items=entries,
            count=len(entries),
            measurements=task_signals.measurements(entries, banks),
        )

    monkeypatch.setattr(research, "read", comparison)
    for i, position in enumerate([2, None, 4, 4]):
        stamp = at("2027-01-04 09:00") + i * 3600
        assert task_runner.dispatch()
        drain()
    runs = list(reversed(tasks.get(key)["history"]))
    assert [r["alert"] for r in runs] == [False, False, True, False]
    assert runs[1]["status"] == "partial" and "Не хватает" in runs[1]["message"]
    assert "2 → 4" in runs[2]["message"]
    from app import inbox

    notifications = [i for i in inbox.view()["items"] if i["kind"] == "task"]
    assert len(notifications) == 1 and notifications[0]["run"] == runs[2]["id"]


def test_incomplete_ranking_group_cannot_claim_top_exit():
    from app import task_signals

    rows = [
        dict(
            bank="alfa",
            rate="10",
            url="https://example.org/a",
            comparable=True,
            rank=4,
            returned="2027-01-05",
        ),
        dict(
            bank="vtb",
            rate="11",
            url="https://example.org/v",
            comparable=True,
            rank=1,
            returned="2027-01-08",
        ),
    ]
    result = task_signals.measurements(rows, ["alfa", "vtb"])
    assert result["alfa"]["rate"] == "10" and "rank" not in result["alfa"]


def test_revoked_connector_skipped_or_stopped_before_scheduled_call(users, monkeypatch):
    from cryptography.fernet import Fernet

    from app import connectors, task_runner

    monkeypatch.setenv("RADAR_VAULT_KEY", Fernet.generate_key().decode())
    identity.current.set(users["admin"])
    connectors.configure(
        connectors.Add(
            action="add",
            team="rko",
            name="Проверка",
            link=dict(
                endpoint="https://example.org/mcp",
                kind="resource",
                target="radar://team/news",
            ),
        )
    )
    ref = research.recent("rko")["connectors"][0]["id"]
    identity.current.set(users["editor"])
    keys = []
    for mandatory in [False, True]:
        spec = Task(
            title="Отчёт",
            goal="Новости банков",
            steps=2,
            connector=ref,
            requireConnector=mandatory,
            sources=["news"],
        )
        keys.append(
            tasks.update(tasks.Save(action="confirm", team="rko", task=spec))["id"]
        )
    identity.current.set(users["admin"])
    connectors.configure(connectors.Remove(action="revoke", id=ref))
    monkeypatch.setattr(
        connectors, "read", lambda *_: pytest.fail("used a revoked source")
    )
    for _ in keys:
        assert task_runner.dispatch()
    drain()
    optional, required = [tasks.get(k) for k in keys]
    assert optional["history"][0]["status"] == "partial"
    assert required["status"] == "blocked" and not required["history"][0]["studies"]
    assert "MCP" in required["problem"]
    assert "connector" not in str(optional["history"]) and ref not in str(optional)


def test_price_return_and_reappearing_news():
    from app.task_signals import evaluate
    from app.task_spec import Condition

    condition = Condition(kind="changed")
    baseline = None
    for value, expected in [
        ("10", False),
        ("11", True),
        (None, False),
        ("11", False),
        ("10", True),
    ]:
        items = (
            [dict(title="Овернайт", bank="alfa", url="https://example.org", rate=value)]
            if value
            else []
        )
        baseline, alert, _, _ = evaluate(
            condition, baseline, [dict(tool="placement", items=items)]
        )
        assert alert is expected
    baseline = None
    for url, expected in [("a", False), ("b", True), ("a", False)]:
        baseline, alert, _, _ = evaluate(
            condition, baseline, [dict(tool="news", items=[dict(url=url)])]
        )
        assert alert is expected


def test_two_colleagues_same_public_page_different_interests(users, monkeypatch):
    from app import task_page, task_runner

    monkeypatch.setenv("RADAR_BROWSER_ENABLED", "1")
    stamp = at("2027-01-01 08:00")
    monkeypatch.setattr(identity, "now", lambda: stamp)
    url = "https://example.org/business/overnight/"
    ids = {}
    for user, phrase, field in [
        ("editor", "минимальная сумма", "page_minimum"),
        ("lead", "ставка", "page_rate"),
    ]:
        identity.current.set(users[user])
        task = interpret(
            "Каждое утро в 09:00 проверяй "
            + url
            + " Сообщи мне, если изменится "
            + phrase,
            stamp,
        )
        assert task.page == url and task.condition.kind == field
        assert task.when.kind == "weekly" and task.when.clock == "09:00"
        ids[user] = tasks.update(tasks.Save(action="confirm", task=task))["id"]

    def fixture(link):
        assert link == url
        return (
            f"""<html><nav>Ставка 20%</nav><main><form>Минимальная сумма 777 ₽</form>
        <h1>Бизнес</h1><p>{amount}</p><p>Ставка 10,5% годовых</p></main>
        <script>Минимальная сумма 900 ₽</script></html>""",
            link,
        )

    monkeypatch.setattr(task_page, "load", fixture)
    for i, amount in enumerate(
        [
            "Минимальная сумма 1 млн рублей",
            "Минимальная сумма 1 млн рублей. Минимальная сумма 2 млн рублей.",
            "Минимальная сумма размещения — 1 500 000 ₽",
            "Минимальная сумма 1,5 млн рублей",
        ]
    ):
        stamp = at("2027-01-01 09:00") + i * 86400
        assert task_runner.dispatch() and task_runner.dispatch()
        drain()
    for user, key in ids.items():
        identity.current.set(users[user])
        runs = list(reversed(tasks.get(key)["history"]))
        assert [x["alert"] for x in runs] == [False, False, user == "editor", False]
        if user == "editor":
            assert runs[1]["status"] == "partial"
            assert "1000000 ₽ → 1500000 ₽" in runs[2]["message"]
            report = research.details(runs[2]["studies"][0]["study"])
            assert report["outputs"][0]["items"][0]["url"] == url
            assert report["outputs"][0]["items"][0]["metrics"]["rate"] == ["10,5 %"]


def test_assignment_notification_policy_is_separate_from_recurrence(users, monkeypatch):
    from app import task_runner

    stamp = at("2027-01-04 08:50")
    monkeypatch.setattr(identity, "now", lambda: stamp)
    for kind in ("silent", "always"):
        spec = Task(
            title="Охват",
            goal="Проверка охвата",
            notify=kind,
            when={"kind": "weekly"},
            banks=["sber"],
            sources=["coverage"],
        )
        task = tasks.update(tasks.Save(action="confirm", task=spec))
        stamp = task["next"]
        assert task_runner.dispatch()
        drain()
        result = tasks.get(task["id"])
        assert result["history"][0]["alert"] is (kind == "always")
        assert result["status"] == "active"
        tasks.update(tasks.Control(id=task["id"], version=1, action="pause"))


def test_public_read_limited_to_granted_users_and_approved_url(users, monkeypatch):
    from app import task_page
    from app.public_http import RemoteFailure

    monkeypatch.setenv("RADAR_BROWSER_ENABLED", "1")
    for url in [
        "http://example.org/",
        "https://example.org:8080/a",
        "https://127.0.0.1/",
        "https://example.org/a?k=secret",
        "https://example.org/a#key",
        "https://member@example.org/",
    ]:
        with pytest.raises(ValidationError):
            Task(title="Охват", goal="Открыть страницу", page=url)
    good = Task(
        title="Обзор", goal="Открыть страницу", page="https://example.org/terms/"
    )
    identity.current.set(users["observer"])
    with pytest.raises(identity.AccessError):
        tasks.update(tasks.Save(action="confirm", task=good))

    def reject(url):
        raise RemoteFailure("network")

    monkeypatch.setattr(task_page, "load", reject)
    assert task_page.read(good.page, "")["unavailable"]


def test_inbox_can_mark_every_visible_notification_after_adding_site_changes(
    users, monkeypatch
):
    from app import inbox

    entries = [
        inbox.item(k, number, number, "Сообщение", "Текст")
        for k in ("site", "document", "rate", "daily", "market", "task")
        for number in range(101)
    ]
    monkeypatch.setattr(inbox, "common", lambda: entries)
    current = inbox.view()
    assert current["unread"] == 600
    ids = [r["id"] for r in current["items"]]
    with pytest.raises(ValidationError):
        inbox.Mark(events=ids + [ids[0]], read=True)
    assert inbox.mark(inbox.Mark(events=ids, read=True))["marked"] == 600
    assert not inbox.view()["unread"]
    token = identity.current.set(users["observer"])
    try:
        assert inbox.view()["unread"] == 600
    finally:
        identity.current.reset(token)
    assert inbox.mark(inbox.Mark(events=ids, read=False))["marked"] == 600
    assert inbox.view()["unread"] == 600


def test_inbox_private_team_and_receipt_scope(users, monkeypatch):
    from app import inbox, task_runner

    monkeypatch.setattr(inbox, "common", lambda: [])
    for team in ("rko", None):
        tasks.update(
            tasks.Save(
                action="confirm",
                team=team,
                task=Task(
                    title="Команда" if team else "Личный вопрос",
                    goal="Сводка",
                    banks=["alfa"],
                    sources=["coverage"],
                ),
            )
        )
        assert task_runner.dispatch()
        drain()
    own = inbox.view()
    assert own["unread"] == 2
    private = next(i for i in own["items"] if not i["team"])
    group = next(i for i in own["items"] if i["team"])
    assert tasks.get(group["task"], group["run"])["history"][0]["id"] == group["run"]
    with pytest.raises(identity.AccessError):
        tasks.get(group["task"], private["run"])
    mark = inbox.Mark(events=[group["id"]], read=True)
    inbox.mark(mark)
    inbox.mark(mark)
    assert inbox.view()["unread"] == 1
    identity.current.set(users["observer"])
    assert inbox.view()["unread"] == 1 and inbox.view()["items"] == [group]
    with pytest.raises(identity.AccessError):
        inbox.mark(inbox.Mark(events=[private["id"], group["id"]], read=True))
    assert inbox.view()["unread"] == 1
    inbox.mark(mark)
    assert inbox.view()["unread"] == 0
    inbox.mark(inbox.Mark(events=[group["id"]], read=False))
    assert inbox.view()["unread"] == 1
    with identity_db.connect(write=True) as c:
        c.run("DELETE FROM membership WHERE account=?", (users["observer"].id,))
    assert not inbox.view()["items"]
    with pytest.raises(identity.AccessError):
        inbox.mark(mark)
    identity.current.set(users["admin"])
    assert [x["id"] for x in inbox.view()["items"]] == [group["id"]]
    identity.current.set(users["editor"])
    assert inbox.view()["unread"] == 1


def test_inbox_updates_daily_digest_and_publication_without_realert(users, monkeypatch):
    from app import inbox

    news = dict(
        id="news",
        url="https://example.org/press/?utm_source=first",
        title="Условия обслуживания",
        topic="tariff",
        date="2026-12-28",
        bank="alfa",
        directions=["rko"],
    )
    digest = dict(day="2026-12-28", partial=True, news=[news])
    transition = dict(
        id="r",
        eventKey="key",
        date="2026-12-28",
        approved=True,
        service="account",
        plan="Пакет",
        before=1000,
        amount=100,
        unit="₽",
        bank="alfa",
        start="2027-01-03",
        loc="Стр. 8",
        doc="a" * 32,
    )
    system = dict(
        sources=[],
        news=[
            news,
            dict(news, duplicate=True),
            dict(news, topic="other", url="https://example.org/b"),
        ],
        digests=[digest],
        history=[transition, dict(transition)],
        notifications=[dict(kind="tariff.anomaly", event="key")],
    )
    monkeypatch.setattr(inbox, "common", lambda: list(inbox.public_changes(system)))
    rows = inbox.view()["items"]
    assert len(rows) == 3
    assert {row["kind"] for row in rows} == {"rate", "market", "daily"}
    rate = next(x for x in rows if x["kind"] == "rate")
    assert (
        "1000 → 100 ₽" in rate["body"]
        and rate["attention"]
        and rate["location"] == "Стр. 8"
    )
    inbox.mark(inbox.Mark(events=[i["id"] for i in rows], read=True))
    digest.update(partial=False, created="2026-12-28T12:00:00+03:00")
    news.update(url="https://example.org/press?utm_campaign=1")
    refreshed = inbox.view()
    assert refreshed["unread"] == 0 and all(r["readAt"] for r in refreshed["items"])
    assert not next(x for x in refreshed["items"] if x["kind"] == "daily")["partial"]


@pytest.mark.parametrize("clock_text", ["09:30 МСК", "9 часов 30 минут"])
def test_weekday_group_overnight_draft_is_frozen_and_only_runs_at_edited_time(
    users, monkeypatch, clock_text
):
    from app import task_runner

    stamp = at("2027-01-04 09:00")
    monkeypatch.setattr(identity, "now", lambda: stamp)
    text = f"Каждый будний день в {clock_text} сравнивай овернайт на 50 млн ₽ у основных конкурентов. Сообщай, если Альфа выпадет из тройки."
    task = tasks.draft(tasks.Prompt(text=text))
    group = next(r for r in tasks.directory(team="")["groups"] if r["id"] == "key")
    assert group["banks"] == ["alfa", "sber", "tbank", "tochka", "vtb", "psb"]
    manual = Task(
        title=text[:110],
        goal=text,
        products=["overnight"],
        banks=group["banks"],
        group=group["name"],
        terms={"amount": 50000000},
        when={"kind": "weekly", "clock": "09:30", "days": list(range(5))},
        condition={"kind": "rank", "bank": "alfa", "threshold": 3},
    )
    assert task == manual
    saved = tasks.update(tasks.Save(action="draft", task=task))
    key = saved["id"]
    assert not task_runner.dispatch()
    task.when.clock = "10:00"
    result = tasks.update(tasks.Save(action="confirm", task=task, id=key, version=1))
    assert result["next"] == at("2027-01-04 10:00")
    assert result["task"]["group"] == group["name"]
    stamp = at("2027-01-04 09:30")
    assert not task_runner.dispatch()
    stamp = at("2027-01-04 10:00")
    queries = []

    def read(req):
        queries.append(req)
        return dict(summary="Нет подтверждения", items=[], count=0, measurements={})

    monkeypatch.setattr(research, "read", read)
    assert task_runner.dispatch()
    drain()
    assert not task_runner.dispatch()
    assert len(queries) == 1
    assert queries[0].banks == group["banks"] and queries[0].scenario.amount == 50000000
    assert len(tasks.get(key)["history"]) == 1
    assert tasks.get(key)["next"] == at("2027-01-05 10:00")


def test_cohorts_dont_substitute_a_different_bank_for_the_target():
    task = interpret(
        "Следи за ставкой ВТБ по депозиту выше 10,5% у ключевых конкурентов",
        at("2027-01-05 07:15"),
    )
    assert task.banks[0] == "alfa" and task.condition.bank == "vtb"
    assert (
        task.condition.threshold == Decimal("10.5")
        and task.group == "Ключевые конкуренты"
    )
    for name, code in [
        ("цифровых банков", "modul"),
        ("банков маркетплейсов", "ozon"),
        ("всех банков", "hlynov"),
    ]:
        task = interpret("Сравни овернайт у " + name, at("2027-01-05 07:15"))
        assert code in task.banks and task.group
    with pytest.raises(ValueError):
        interpret(
            "Отслеживай ставки ВТБ по депозиту выше 10% у банков маркетплейсов",
            at("2027-01-05 07:15"),
        )


def test_personal_index_job_does_not_silently_replace_two_regions_or_the_customer():
    now = at("2027-01-01 21:15")
    task = interpret(
        "Каждое утро покажи индекс стоимости РКО для ИП в Севастополе", now
    )
    req = next(task.requests(now))
    assert req.area == req.portfolio.terms.region == "Севастополь"
    assert req.portfolio.terms.customer == "existing"
    explicit = interpret(
        "Проверь индекс РКО для нового клиента в Московской области", now
    )
    assert explicit.area == explicit.portfolio.terms.region == "Московская область"
    assert explicit.portfolio.terms.customer == "new"
    national = interpret("Сравни индекс РКО по всей России", now)
    assert national.area == national.portfolio.terms.region == "Россия"
    for prompt in (
        "индекс РКО для Москвы и Казани",
        "тарифы РКО в Севастополе и в Краснодарском крае",
    ):
        with pytest.raises(ValueError, match="один регион"):
            interpret(prompt, now)
    with pytest.raises(identity.AccessError, match="один регион") as feedback:
        tasks.draft(tasks.Prompt(text="Сравни индекс РКО между Москвой и Казанью"))
    assert feedback.value.status == 422
    with pytest.raises(ValueError, match="регион индекса"):
        interpret("Сравни индекс РКО в несуществующей области", now)
    with pytest.raises(ValueError, match="Регион задания"):
        Task.model_validate(task.model_dump() | {"area": "Москва"})


@pytest.mark.parametrize(
    ("clock", "expected"),
    [
        ("09:30", "09:30"),
        ("8 часов 10 минут", "08:10"),
        ("11", "11:00"),
        ("7 вечера", "19:00"),
    ],
)
def test_moscow_time_does_not_change_a_requested_city(clock, expected):
    now = at("2027-01-02 21:15")
    task = interpret(
        f"Каждый день в {clock} по Москве проверь индекс РКО в Казани", now
    )
    assert task.when.clock == expected and task.when.zone == "Europe/Moscow"
    assert task.area == task.portfolio.terms.region == "Казань"
    assert interpret("Сравни индекс РКО по Москве в 08:10", now).area == "Москва"
    assert not interpret(f"Каждый день в {clock} по Москве сравни овернайт", now).area


def test_fee_watch_scheduled_delivery_keeps_last_quote_and_requires_explicit_confirmation(
    users, monkeypatch
):
    from app import inbox, research_tools, task_runner

    stamp = at("2027-01-04 09:00")
    monkeypatch.setattr(identity, "now", lambda: stamp)
    spec = tasks.draft(
        tasks.Prompt(
            text="Сообщи, если комиссия ВТБ за перевод физическому лицу в Москве превысит 0,2%."
        )
    )
    assert spec.banks == ["vtb"] and spec.area == "Москва"
    key = tasks.update(tasks.Save(action="draft", task=spec))["id"]
    assert not task_runner.dispatch()
    tasks.update(tasks.Save(action="confirm", task=spec, id=key, version=1))
    monkeypatch.setattr(
        research_tools.store, "now", lambda: "2027-01-04T09:00:00+03:00"
    )
    price = None

    def active(s, day, region, segment):
        assert region == "Москва" and day == "2027-01-04"
        if price is None:
            return []
        return [
            dict(
                bank="vtb",
                sourceType="book",
                source="https://example.org/terms.pdf",
                plan="Старт",
                region=region,
                variant="Обычный",
                segment="ИП",
                period="операция",
                currency="RUB",
                service="person",
                amount=price,
                approved=True,
                quote=f"Условия · {price} %",
                loc="Стр. 1",
                unit="%",
                start="2026-12-01",
            )
        ]

    monkeypatch.setattr(research_tools.store, "active_rows", active)
    for i, price in enumerate(["0.1", None, "0.3", "0.3"]):
        stamp = at("2027-01-04 09:00") + i * 3600
        assert task_runner.dispatch()
        drain()
    runs = list(reversed(tasks.get(key)["history"]))
    assert [r["alert"] for r in runs] == [False, False, True, False]
    assert runs[1]["status"] == "partial" and "комиссий" in runs[1]["message"]
    assert "0,1 → 0,3 %" in runs[2]["message"] and "ВТБ" in runs[2]["message"]
    notices = [i for i in inbox.view()["items"] if i["kind"] == "task"]
    assert len(notices) == 1 and notices[0]["run"] == runs[2]["id"]


@pytest.mark.parametrize("team", [None, "rko"])
def test_one_bank_boundary_delivery_and_retargeting(users, monkeypatch, team):
    from app import inbox, task_runner, task_signals

    stamp = at("2027-01-04 09:00")
    monkeypatch.setattr(identity, "now", lambda: stamp)
    goal = "Сравни депозиты Альфы и ВТБ. Уведоми, если ставка ВТБ не ниже 10,5%."
    task = tasks.draft(tasks.Prompt(text=goal))
    task.steps = 1
    assert task.banks == ["alfa", "vtb"]
    key = tasks.update(tasks.Save(action="confirm", team=team, task=task))["id"]

    def compare(req):
        assert req.banks == ["alfa", "vtb"] and req.tool == "placement"
        rows = [
            dict(
                kind="quote",
                bank=b,
                comparable=True,
                title="Депозит",
                text="Расчёт",
                url="https://example.org/" + b,
                rate=rate,
            )
            for b, rate in rates.items()
            if rate is not None
        ]
        return dict(
            summary="Расчёт",
            items=rows,
            count=len(rows),
            measurements=task_signals.measurements(rows, req.banks),
        )

    monkeypatch.setattr(research, "read", compare)
    for i, (a, v) in enumerate(
        [("10", "10"), ("11", "10"), ("11", None), ("11", "10.50"), ("11", "11")]
    ):
        rates = {"alfa": a, "vtb": v}
        stamp = at("2027-01-04 09:00") + i * 3600
        assert task_runner.dispatch()
        drain()
    runs = list(reversed(tasks.get(key)["history"]))
    assert [r["alert"] for r in runs] == [False, False, False, True, False]
    assert runs[2]["status"] == "partial" and "ВТБ" in runs[3]["message"]
    assert "не ниже 10,5 %" in runs[3]["message"]
    assert len([i for i in inbox.view()["items"] if i["kind"] == "task"]) == 1
    task.condition.bank = "alfa"
    task.condition.kind = "rate_at_most"
    tasks.update(tasks.Save(action="confirm", team=team, task=task, id=key, version=1))
    rates = {"alfa": "8", "vtb": "11"}
    stamp += 3600
    assert task_runner.dispatch()
    drain()
    last = tasks.get(key)["history"][0]
    assert not last["alert"] and "Первое наблюдение" in last["message"]


def test_market_condition_requires_a_registered_target_even_without_bank_filter(users):
    task = interpret(
        "Сообщи, если ВТБ войдёт в тройку по овернайту", at("2027-01-05 09:00")
    )
    assert not task.banks
    task.condition.bank = "unregistered"
    with pytest.raises(identity.AccessError, match="из реестра"):
        tasks.update(tasks.Save(action="confirm", task=task))
    assert tasks.directory(team="")["items"] == []
