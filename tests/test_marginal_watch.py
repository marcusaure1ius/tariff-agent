"""A marginal transfer rate is a separate task condition, never an estimated bill."""

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError
from test_assignments import users as users
from test_city_packages import book as book
from test_city_packages import editions as editions
from test_city_packages import grid as grid
from test_city_packages import tiered as tiered

from app import fee_watch, research_plan, research_tools, store, task_signals
from app.task_spec import Condition, interpret

ASK = "Сообщи, если в Казани у Райффайзенбанка по пакету «Максимум» комиссия за переводы физлицам в диапазоне для 800 000 ₽ в месяц превысит 2,5%"
WHEN = 1800000000


def supply(state, day):
    from test_transfer_answers import capture

    if not state["docs"]:
        return
    doc = next(doc for doc in state["docs"] if doc["start"] <= day)
    capture(state, doc, day + "T11:15:00+03:00")


def read_task(editions, monkeypatch, day):
    supply(editions, day)
    task = interpret(ASK, WHEN)
    monkeypatch.setattr(store, "now", lambda: day + "T12:00:00+03:00")
    monkeypatch.setattr(research_tools.snapshots, "read", lambda *args: editions)
    req = next(task.requests(WHEN))
    plan = research_plan.prepare(req, None)
    assert plan["forced"] == plan["plan"] == ["rates"]
    request = research_plan.read_request(req, plan, "rates")
    assert request.area == "Казань" and request.banks == ["raif"]
    assert request.fee.monthly_rub == 800000
    step = research_tools.execute(request)
    return dict(step, tool="rates")


def test_threshold_runs_across_two_approved_editions_once(editions, monkeypatch):
    c = interpret(ASK, WHEN).condition
    assert c.fee.plan == "Максимум" and c.threshold == Decimal("2.5")
    assert Condition.model_validate_json(c.model_dump_json()) == c
    old = read_task(editions, monkeypatch, "2026-11-30")
    current = read_task(editions, monkeypatch, "2026-12-01")
    for step, rate in [(old, 2), (current, 3.2)]:
        assert step["count"] == 1 and not step["gaps"]
        (item,) = step["items"]
        assert item["location"] == "Стр. 10" and item["url"].endswith(".pdf")
        assert Decimal(item["amount"]) == Decimal(str(rate))
        assert "Казань" in item["title"] and "800 000 ₽" in item["title"]
        assert "на часть суммы" in item["text"] and "700 000 ₽" in item["text"]
        assert "включительно" in item["text"]
    saved, alert, _, gap = task_signals.evaluate(c, None, [old])
    assert not alert and not gap
    assert task_signals.evaluate(c, saved, [])[:2] == (saved, False)
    stamp, alert, message, gap = task_signals.evaluate(c, saved, [current])
    assert alert and not gap and len(stamp["fees"]) == 1
    assert (
        "Ставка в диапазоне" in message
        and "выше 2,5 %" in message
        and "3,2 %" in message
        and "800 000 ₽" in message
    )
    assert task_signals.evaluate(c, stamp, [current])[:2] == (stamp, False)
    changed = c.model_copy(
        update={
            "fee": fee_watch.Selection(
                service="person", plan="Максимум", monthly_rub=800001
            )
        }
    )
    assert task_signals.evaluate(changed, saved, [current])[:2] == (saved, False)


def chosen(state):
    return next(
        r
        for r in store.active_rows(state, "2026-12-22", region="Казань")
        if r["plan"] == "Максимум" and r["service"] == "person"
    )


@pytest.mark.parametrize(
    "n,want",
    [
        (1, 0),
        (700000, 0),
        (700001, 3.2),
        (1500000, 3.2),
        (1500001, 3.9),
        (6000000, 3.9),
        (6000001, 10),
    ],
)
def test_exact_upper_boundary_is_inclusive(editions, n, want):
    spec = fee_watch.Selection(service="person", monthly_rub=n)
    row = chosen(editions)
    reading = fee_watch.quote(row, spec, date(2026, 12, 22))
    assert reading and Decimal(reading[0]) == Decimal(str(want))
    assert not fee_watch.value(row, spec, date(2026, 12, 22))
    assert not fee_watch.quote(
        row, fee_watch.Selection(service="person"), date(2026, 12, 22)
    )


@pytest.mark.parametrize("n", [True, 0, -1, 1.5, 1000000000000, "800000", ""])
def test_monthly_amount_strict(n):
    with pytest.raises(ValidationError):
        fee_watch.Selection(service="person", monthly_rub=n)


@pytest.mark.parametrize(
    "change",
    [
        {"warning": {"status": "error"}},
        {"proof": None},
        {"minimum": 1},
        {"limit": 10},
        {"end": "2026-12-02"},
        {"start": "2027-01-01"},
        {"product": "deposit"},
        {"quote": ""},
        {"loc": ""},
        {"exception": ""},
        {"individual": True},
        {"sourceType": "upload"},
        {"tiers": [], "amount": 4},
    ],
)
def test_missing_or_unrelated_evidence_is_not_a_quote(editions, change):
    row = chosen(editions)
    spec = fee_watch.Selection(service="person", monthly_rub=1)
    assert not fee_watch.quote(row | change, spec, date(2026, 12, 22))


def test_existing_fee_format_preserved_and_other_services_rejected():
    assert fee_watch.Selection(service="own").model_dump() == {
        "service": "own",
        "plan": "",
    }
    with pytest.raises(ValidationError):
        fee_watch.Selection(service="own", monthly_rub=500000)


@pytest.mark.parametrize(
    "text",
    [
        "для 800 000 ₽ в месяц",
        "при обороте в 800 000 ₽",
        "в диапазоне для 0 ₽ в месяц",
        "в диапазоне для 800 000 ₽ в день",
        "в диапазоне для 800 тыс ₽ в месяц",
        "в диапазоне для 800000 ₽ в месяц или 900000 ₽ в месяц",
        "в диапазоне для 800000 долларов за месяц",
        "в диапазоне для 800 000,50 ₽ за месяц",
        "в диапазоне для 1 000 000 000 000 ₽ за месяц",
    ],
)
def test_no_implicit_volume_or_total_cost_alarm(text):
    q = ASK.replace("в диапазоне для 800 000 ₽ в месяц", text)
    assert fee_watch.parse(q.casefold()) is None


@pytest.mark.parametrize("team", [None, "rko"])
def test_scheduled_band_across_gap_informs_only_owner_or_team(
    editions, users, monkeypatch, team
):
    from copy import deepcopy

    from test_assignments import drain

    from app import assignments, identity, inbox, research, task_runner

    store.initialize()
    stamp = WHEN
    day = "2026-11-30"
    monkeypatch.setattr(identity, "now", lambda: stamp)
    monkeypatch.setattr(store, "now", lambda: day + "T12:00:00+03:00")
    spec = assignments.draft(assignments.Prompt(text=ASK))
    draft = assignments.update(assignments.Save(action="draft", task=spec, team=team))
    assert not task_runner.dispatch()
    key = draft["id"]
    assignments.update(
        assignments.Save(
            action="confirm", id=key, version=draft["version"], team=team, task=spec
        )
    )
    for i in range(5):
        data = deepcopy(editions)
        if i == 2:
            data["docs"] = []
        if i >= 2:
            day = "2026-12-01"
        supply(data, day)
        with store.LOCK:
            store.commit(store.defaults(data))
        assert task_runner.dispatch()
        drain()
        stamp += 3600
    runs = assignments.get(key)["history"][::-1]
    assert [r["alert"] for r in runs] == [False, False, False, True, False]
    assert runs[2]["status"] == "partial"
    assert "Ставка в диапазоне" in runs[3]["message"]
    [result] = research.details(runs[3]["studies"][0]["study"])["outputs"]
    assert result["tool"] == "rates" and "800" in result["summary"]
    assert len(result["items"]) == 1 and "3,2 %" in result["items"][0]["text"]

    def alarms():
        return [a for a in inbox.view()["items"] if a["kind"] == "task"]

    assert len(alarms()) == 1 and alarms()[0]["task"] == key
    identity.current.set(users["observer"])
    assert len(alarms()) == int(bool(team))
    identity.current.set(users["other"])
    assert not alarms()


@pytest.mark.parametrize(
    "phrase",
    [
        "на ступени при объёме 800\u202f000 рублей за месяц",
        "в диапазоне для 800000₽ в месяц",
        "для диапазона при сумме 800 000 руб. в месяц",
    ],
)
def test_monthly_wording_and_currency(phrase):
    task = interpret(ASK.replace("в диапазоне для 800 000 ₽ в месяц", phrase), WHEN)
    assert task.condition.fee.monthly_rub == 800000
    assert task.condition.fee.plan == "Максимум"


@pytest.mark.parametrize(
    "other",
    [" и ещё 2 евро", " и 25$", " с 10000 ₽ на счету", " или для других платежей"],
)
def test_mixed_prompt_cannot_silently_monitor_a_single_band(other):
    assert fee_watch.parse((ASK + other).casefold()) is None
