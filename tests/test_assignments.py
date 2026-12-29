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
