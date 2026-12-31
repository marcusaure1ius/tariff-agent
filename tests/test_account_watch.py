"""Private and team subscriptions to official account handbooks, with real scheduling."""

from copy import deepcopy
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError
from test_account_change import ASK, DELO, PSB, supply
from test_account_editions import PRE, START
from test_assignments import drain
from test_assignments import users as users
from test_psb_balance import state as state

from app import (
    account_change,
    account_editions,
    identity,
    inbox,
    research,
    research_plan,
    store,
    task_runner,
    task_signals,
)
from app import assignments as tasks
from app import research_tools as tools
from app.task_spec import Condition, Task, interpret

BEFORE = START - timedelta(hours=2)
WATCH = "Уведоми, когда изменятся условия по накопительному счёту ПСБ с 11 января при остатке 1 млн ₽"
NO_AMOUNT = "Следи за изменениями по накопительному счёту ПСБ"


@pytest.mark.parametrize(
    "text,kind,clock,amount,notice",
    [
        (WATCH, "event", "09:00", 1000000, True),
        (NO_AMOUNT, "event", "09:00", None, True),
        (
            "Каждое утро в 9:15 проверяй, что изменилось у ПСБ по «Деньги в деле» с 11 января",
            "weekly",
            "09:15",
            None,
            False,
        ),
        (
            "По будням в 7 утра сообщай об изменениях по накопительному счету ПСБ с 11 января при остатке 500 тысяч ₽",
            "weekly",
            "07:00",
            500000,
            True,
        ),
        (
            "Сравни редакции по накопительному счёту ПСБ с 11.01.2027",
            "once",
            "09:00",
            None,
            False,
        ),
    ],
)
def test_draft_does_not_turn_effective_date_into_schedule_or_invent_terms(
    text, kind, clock, amount, notice
):
    task = interpret(text, int(BEFORE.timestamp()))
    assert (
        task.banks == ["psb"]
        and task.products == ["savings"]
        and task.sources == ["placement"]
    )
    assert task.edition.effective == START.date() and task.edition.amount == amount
    assert task.when.kind == kind and task.when.day is None and task.when.clock == clock
    assert bool(task.condition) == notice
    if notice:
        assert task.condition.kind == "changed"
    [req] = task.requests(int(BEFORE.timestamp()))
    assert req.scenario is None and req.independent and req.edition == task.edition
    prepared = research_plan.prepare(req, None)
    assert prepared["plan"] == ["placement"] and prepared["local"]
    assert (
        research_plan.read_request(req, prepared, "placement").edition == task.edition
    )
    assert Task.model_validate_json(task.model_dump_json()) == task


def test_handbook_package_and_date_are_preserved():
    q = "Следи за сменой редакции по накопительному счету Делобанка с 01.01.2027 по пакету «ДелоПро» при остатке 2,5 млн ₽"
    task = interpret(q, int(BEFORE.timestamp()))
    assert task.edition.package == "ДелоПро" and task.edition.amount == 2500000
    assert task.when.kind == "event" and task.query == ""
    assert task.edition.effective == account_editions.START["delo"]
    assert "2 500 000 ₽" in task.title and "ДелоПро" in task.title
    assert account_change.options()["delo"]["packages"] == [
        "ДелоЛайт",
        "ДелоПро",
        "ДелоУльтра",
    ]
    assert account_change.options()["psb"]["bounds"] == [10000, 1500000, 10000000]


@pytest.mark.parametrize(
    "q",
    [
        WATCH.replace("11 января", "12 января"),
        WATCH.replace("1 млн", "10 тыс."),
        WATCH.replace("1 млн", "1-2 млн"),
        NO_AMOUNT + " для частных лиц",
        "Сравни редакции по накопительному счету ПСБ в 12:30",
        DELO + " по пакету «ДелоПро+»",
    ],
)
def test_ambiguous_edition_has_no_silent_scenario(users, monkeypatch, q):
    monkeypatch.setattr(identity, "now", lambda: int(BEFORE.timestamp()))
    with pytest.raises(identity.AccessError):
        tasks.draft(tasks.Prompt(text=q))
    assert not tasks.directory(team="")["items"]


@pytest.mark.parametrize(
    "change",
    [
        dict(banks=["delo"]),
        dict(banks=[]),
        dict(sources=["news"]),
        dict(sources=["sites"]),
        dict(products=["deposit"]),
        dict(products=["savings", "tax"]),
        dict(terms={"amount": 25000}),
        dict(terms={"days": 12}),
        dict(browser=True),
        dict(model=True),
        dict(query="Другое"),
        dict(segment="ЮЛ"),
        dict(group="Группа"),
        dict(condition={"kind": "rate_below", "bank": "psb", "threshold": 12}),
        dict(condition={"kind": "news"}),
        dict(condition={"kind": "changed", "bank": "delo"}),
        dict(edition={"bank": "psb", "effective": "2027-01-01"}),
        dict(edition={"bank": "psb", "effective": "2027-01-11", "amount": "10000"}),
        dict(edition={"bank": "psb", "effective": "2027-01-11", "amount": "10.111"}),
        dict(edition={"bank": "psb", "effective": "2027-01-11", "package": "ДелоЛайт"}),
        dict(edition={"bank": "psb", "effective": "2027-01-11", "amount": 0}),
        dict(
            edition={"bank": "delo", "effective": "2027-01-01", "package": "Мой пакет"},
            banks=["delo"],
        ),
        dict(
            edition={"bank": "delo", "effective": "2027-01-01", "amount": 50000000},
            banks=["delo"],
        ),
    ],
)
def test_edition_is_not_a_calculation_or_arbitrary_source(change):
    draft = interpret(WATCH, int(BEFORE.timestamp())).model_dump()
    with pytest.raises(ValidationError):
        Task.model_validate({**draft, **change})


def test_research_and_tool_boundaries_check_bank_and_source():
    [req] = interpret(WATCH, int(BEFORE.timestamp())).requests(int(BEFORE.timestamp()))
    for params in [
        dict(banks=["delo"]),
        dict(market=True),
        dict(area="Казань"),
        dict(model=True),
        dict(readers=["news"]),
        dict(readers=[]),
    ]:
        with pytest.raises(ValidationError):
            research_plan.Request.model_validate({**req.model_dump(), **params})
    read = research_plan.read_request(
        req, research_plan.prepare(req, None), "placement"
    )
    for params in [
        dict(banks=["delo"]),
        dict(tool="news"),
        dict(market=True),
        dict(query="поиск"),
    ]:
        with pytest.raises(ValueError):
            tools.execute(read.model_copy(update=params))


def test_ask_proposes_private_inert_draft_only_when_pair_is_available(
    users, monkeypatch, state
):
    supply(state)
    monkeypatch.setattr(tools.snapshots, "read", lambda *a, **kw: state)
    reply = tools.edition_answer(ASK, "psb", now=PRE)
    rule = reply["watch"]
    assert rule["edition"]["amount"] == "1000000" and not rule["model"]
    assert not tasks.directory(team="")["items"]
    spec = tasks.Save(action="draft", task=rule, requestId="chat-watch")
    draft = tasks.update(spec)
    assert draft["status"] == "draft" and not draft["next"] and not draft["team"]
    assert tasks.update(spec)["id"] == draft["id"] and not task_runner.dispatch()
    identity.current.set(users["admin"])
    with pytest.raises(identity.AccessError):
        tasks.get(draft["id"])
    assert not tools.edition_answer(ASK, "psb", now=START)["watch"]
    assert not tools.edition_answer(PSB + " 10 тыс. ₽", "psb", now=PRE)["watch"]


@pytest.mark.parametrize("team", [None, "rko"])
def test_team_or_private_task_fires_once_after_confirmed_cutover(
    state, users, monkeypatch, team
):
    store.initialize()
    clock = BEFORE

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return clock.astimezone(tz)

    monkeypatch.setattr(identity, "now", lambda: int(clock.timestamp()))
    monkeypatch.setattr(tools, "datetime", Clock)
    task = tasks.draft(tasks.Prompt(text=WATCH))
    saved = tasks.update(tasks.Save(action="confirm", task=task, team=team))
    key = saved["id"]
    for i in range(6):
        supply(state, clock)
        if i in {2, 3}:
            state["checks"]["psb"]["files"].pop()
        with store.LOCK:
            store.commit(store.defaults(deepcopy(state)))
        assert task_runner.dispatch()
        drain()
        clock += timedelta(hours=1)
    runs = tasks.get(key)["history"][::-1]
    assert [r["status"] for r in runs] == [
        "done",
        "done",
        "partial",
        "partial",
        "done",
        "done",
    ]
    assert [r["alert"] for r in runs] == [False, False, False, False, True, False]
    assert (
        "Переход подтверждён" in runs[4]["message"]
        and "1 000 000 ₽" in runs[4]["message"]
    )
    assert "1 из 4" in runs[4]["message"]
    for i, r in enumerate(runs):
        info = research.details(r["studies"][0]["study"])
        [out] = info["outputs"]
        assert out["tool"] == "placement" and not out["measurements"]
        if i in {2, 3}:
            assert not out["items"] and not out["editionSignal"] and info["partial"]
        else:
            assert len(out["items"]) == 2 and out["editionSignal"]["phase"] == (
                "published" if i < 2 else "effective"
            )
            assert "3,2% → 5%" in out["summary"]

    def alarms():
        return [a for a in inbox.view()["items"] if a["kind"] == "task"]

    assert len(alarms()) == 1 and alarms()[0]["task"] == key
    identity.current.set(users["observer"])
    assert len(alarms()) == (1 if team else 0)
    identity.current.set(users["other"])
    assert not alarms()


def test_only_selected_cells_affect_comparison_and_alert(state, monkeypatch):
    supply(state)
    groups, refs, at = account_change.read(state, "psb", PRE)
    choice = account_change.select("psb", ASK, PRE.date())
    assert choice.amount == Decimal(1000000)
    monkeypatch.setattr(account_change, "read", lambda *_: (groups, refs, at))

    def step(old):
        _, _, signal = account_change.resolve(state, choice, PRE)
        row = tools.balance_result("psb", "savings", "Ответ", refs, True)
        row.update(editionSignal=signal, tool="placement")
        return task_signals.evaluate(Condition(), old, [row])

    baseline, active, _, gap = step(None)
    assert not active and not gap
    groups[0]["rows"][2]["after"] = "75%"
    assert step(baseline)[0] == baseline and not step(baseline)[1]
    groups[0]["rows"][1]["after"] = "76%"
    moved, active, _, gap = step(baseline)
    assert active and not gap and not step(moved)[1]
    groups[0]["rows"][1]["after"] = "5%"
    assert step(moved)[1] and step(moved)[0] == baseline


@pytest.mark.parametrize(
    "error",
    [
        "phase",
        "prices",
        "bank",
        "choice",
        "empty",
        "url",
        "count",
        "total",
        "changed",
        "duplicate",
    ],
)
def test_no_alert_from_invalid_reading(state, monkeypatch, error):
    supply(state)
    choice = account_change.select("psb", PSB, PRE.date())
    text, refs, signal = account_change.resolve(state, choice, PRE)
    item = tools.balance_result("psb", "savings", text, refs, True)
    item.update(tool="placement", editionSignal=signal)
    previous = task_signals.evaluate(Condition(), None, [item])[0]
    assert previous and signal["total"] == 16
    if error == "phase":
        signal["phase"] = "bad"
    if error == "prices":
        signal["prices"] = "new"
    if error == "bank":
        item["editionComparison"] = "delo"
    if error == "choice":
        signal["choice"]["bank"] = "delo"
    if error == "empty":
        item["editionSignal"] = None
    if error == "url":
        item["items"][0]["url"] = item["items"][1]["url"]
    if error == "count":
        item["count"] = 1
    if error == "total":
        signal["total"] = 12
    if error == "changed":
        signal["changed"] = True
    newer, alarm, _, gap = task_signals.evaluate(
        Condition(), previous, [item, item] if error == "duplicate" else [item]
    )
    assert newer == previous and not alarm and gap


def test_report_cannot_be_used_for_another_saved_balance(state):
    supply(state)
    a = account_change.select("psb", ASK, PRE.date())
    b = account_change.select("psb", PSB, PRE.date())
    text, refs, signal = account_change.resolve(state, a, PRE)
    step = tools.balance_result("psb", "savings", text, refs, True)
    step.update(tool="placement", editionSignal=signal)
    baseline, _, _, gap = task_signals.edition_update(Condition(), None, [step], a)
    assert not gap
    for previous in (None, baseline):
        stamp, alert, _, gap = task_signals.edition_update(
            Condition(), previous, [step], b
        )
        assert gap and not alert and stamp == previous
    for corrupt in (dict(baseline, phase="other"), dict(baseline, prices="")):
        stamp, alert, _, gap = task_signals.edition_update(
            Condition(), corrupt, [step], a
        )
        assert gap and not alert and stamp == corrupt
