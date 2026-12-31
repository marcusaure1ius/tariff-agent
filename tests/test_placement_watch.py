"""The report is limited to twelve rows. The assignment is not."""

from copy import deepcopy

import pytest
from test_assignments import at, drain
from test_assignments import users as users

from app import (
    assignments,
    identity,
    placement_watch,
    placements,
    research,
    research_plan,
    research_tools,
    snapshots,
    sources,
    task_runner,
    task_signals,
)
from app.task_spec import Condition, Task

BANKS = list(sources.BANKS)
WHEN = at("2026-12-31 09:00")


def fixture(monkeypatch):
    rows = [
        dict(
            offer=dict(
                bank=bank,
                title="Тест " + bank,
                code=bank + "-offer",
                comparable=True,
                proof=[dict(url="https://example.org/" + bank)],
            ),
            result=dict(
                availableForPlacement=True,
                returned="2027-02-01",
                income="10.00",
                rate="10.55",
            ),
            rank=1,
            insight=dict(summary="Учебный расчёт"),
        )
        for bank in BANKS
    ]
    monkeypatch.setattr(snapshots, "read", lambda *a, **kw: {"sources": []})
    monkeypatch.setattr(
        placements,
        "comparison",
        lambda data, req: dict(
            rows=rows, compared=sum(r["offer"]["comparable"] for r in rows)
        ),
    )
    return rows


def spec(product="deposit", bank=None):
    return Task(
        title="Сравнить",
        goal="Что изменилось в условиях?",
        products=[product],
        sources=["placement"],
        banks=BANKS,
        steps=1,
        when={"kind": "event", "interval": 60},
        condition={"kind": "changed", "bank": bank},
    )


def run(old=None, bank=None, product="deposit", watch=True):
    job = next(spec(product, bank).requests(WHEN))
    cursor = (
        placement_watch.Cursor(
            bank=bank, known=(old or {}).get("placementSeen", {}).get(product)
        )
        if watch
        else None
    )
    read = research_tools.Read(
        tool="placement",
        question=job.question,
        banks=job.banks,
        product=product,
        scenario=job.scenario,
        placementWatch=cursor,
    )
    # The interpreter and the worker communicate over JSON.
    result = research_tools.execute(
        research_tools.Read.model_validate_json(read.model_dump_json())
    )
    return dict(result, tool="placement")


def observe(old, *steps, bank=None):
    return task_signals.evaluate(Condition(kind="changed", bank=bank), old, steps)


@pytest.mark.parametrize("team", [None, "rko"])
def test_real_worker_compares_twentieth_bank_when_report_only_shows_twelve(
    users, monkeypatch, team
):
    now = WHEN
    monkeypatch.setattr(identity, "now", lambda: now)
    rows = fixture(monkeypatch)
    key = assignments.update(
        assignments.Save(action="confirm", team=team, task=spec())
    )["id"]

    def cycle(hit, partial=False):
        nonlocal now
        now = assignments.get(key)["next"]
        assert task_runner.dispatch()
        drain()
        past = assignments.get(key)["history"][0]
        assert past["status"] == ("partial" if partial else "done")
        assert past["alert"] is hit
        report = research.details(past["studies"][0]["study"])
        assert "placementBook" not in str(report) and "placementSeen" not in str(past)
        return report["outputs"][0]

    first = cycle(False)
    assert first["monitoredQuotes"] == 20 and len(first["items"]) == 12
    assert BANKS[-1] not in {x["bank"] for x in first["items"]}
    rows[-1]["result"]["rate"] = "11.00"
    late = cycle(True)
    assert late["quoteChanges"] == 1
    change = late["items"][0]
    assert change["bank"] == BANKS[-1] and change["url"].endswith(BANKS[-1])
    detail = change["quoteChange"]
    assert (
        detail["fields"] == ["rate"]
        and detail["before"]["rate"] == "10.55"
        and detail["after"]["rate"] == "11.00"
    )
    rows[-1]["result"]["rate"] = "11.0"
    rows[-1]["offer"]["proof"][0]["url"] = "https://example.org/new-edition"
    rows.reverse()
    assert cycle(False)["quoteChanges"] == 0
    rows[0]["offer"]["comparable"] = False
    assert cycle(False, True)["missingQuotes"] == 1
    rows[0]["offer"]["comparable"] = True
    assert cycle(False)["quoteChanges"] == 0
    rows[0]["result"]["rate"] = "10.55"
    assert cycle(True)["quoteChanges"] == 1
    assert cycle(False)["quoteChanges"] == 0


@pytest.mark.parametrize(
    ("product", "field", "value", "tag"),
    [
        ("tax", "transferred", "600", "reserve"),
        ("savings", "income", "11", "income"),
        ("overnight", "rate", "12", "rate"),
        ("deposit", "rateHigh", "15", "high"),
        ("savings", "rateLow", "7", "low"),
    ],
)
def test_changes_in_calculations_beyond_the_visible_window(
    monkeypatch, product, field, value, tag
):
    rows = fixture(monkeypatch)
    old, hit, note, gap = observe(None, run(product=product))
    assert not hit and not gap and "20" in note
    rows[-1]["result"][field] = value
    step = run(old, product=product)
    assert step["items"][0]["quoteChange"]["fields"] == [tag]
    assert observe(old, step)[1:] == (
        True,
        "Новых или изменившихся материалов · 1.",
        False,
    )


def test_unmonitored_questions_and_thresholds_have_no_private_cursor(monkeypatch):
    fixture(monkeypatch)
    output = run(watch=False)
    assert "placementBook" not in output and "quoteChanges" not in output
    assert len(output["measurements"]) == 20 and len(output["items"]) == 12


def test_bank_constraint_before_window_and_recovery_from_empty_pool(monkeypatch):
    rows = fixture(monkeypatch)
    bank = BANKS[-1]
    first = run(bank=bank)
    assert first["count"] == 1 and first["items"][0]["bank"] == bank
    old, hit, _, _ = observe(None, first, bank=bank)
    assert not hit
    rows[0]["result"]["rate"] = "19"
    assert not observe(old, run(old, bank), bank=bank)[1]
    rows[-1]["result"]["income"] = None
    same, hit, _, gap = observe(old, run(old, bank), bank=bank)
    assert same == old and gap and not hit
    rows[-1]["result"]["income"] = "15"
    assert observe(old, run(old, bank), bank=bank)[1]


def test_rank_requires_same_complete_group(monkeypatch):
    rows = fixture(monkeypatch)
    old = observe(None, run())[0]
    rows[-1]["rank"] = 2
    assert run(old)["items"][0]["quoteChange"]["fields"] == ["rank"]
    rows[1]["offer"]["comparable"] = False
    step = run(old)
    assert step["missingQuotes"] == 1 and step["quoteChanges"] == 0
    assert observe(old, step)[1::2] == (False, True)


def test_distinct_products_keep_independent_observations(monkeypatch):
    rows = fixture(monkeypatch)
    other = run(product="overnight")
    old = observe(None, run(), other)[0]
    rows[15]["result"]["income"] = "19"
    deposit = run(old)
    rows[15]["result"]["income"] = "10.00"
    overnight = run(old, product="overnight")
    updated, hit, note, gap = observe(old, deposit, overnight)
    assert hit and "· 1." in note and not gap
    assert old["placementSeen"]["overnight"] == updated["placementSeen"]["overnight"]
    assert old["placementSeen"]["deposit"] != updated["placementSeen"]["deposit"]


def test_rollout_does_not_call_hidden_unchanged_offers_new(monkeypatch):
    fixture(monkeypatch)
    old = observe(None, run(watch=False))[0]
    new, hit, note, gap = observe(old, run(old))
    assert not hit and not gap and "первая полная" in note
    assert len(new["placementSeen"]["deposit"]) == 20


@pytest.mark.parametrize(
    "damage", ["hidden", "size", "marker", "scope", "format", "collision", "limit"]
)
def test_failed_or_truncated_scan_does_not_overwrite_the_previous_book(
    monkeypatch, damage
):
    rows = fixture(monkeypatch)
    old = observe(None, run())[0]
    rows[-1]["result"]["rate"] = "12"
    if damage == "collision":
        rows.append(deepcopy(rows[-1]))
    if damage == "limit":
        monkeypatch.setattr(placement_watch, "LIMIT", 19)
    result = run(old)
    if damage == "hidden":
        result.pop("placementBook")
    if damage == "size":
        result["count"] = 10
    if damage == "marker":
        result["items"][0].pop("quoteChange")
    if damage == "scope":
        result["scenario"]["product"] = "tax"
    if damage == "format":
        result["placementBook"]["quotes"] = {}
    kept, hit, _, gap = observe(old, result)
    assert gap and not hit and kept == old


def test_large_change_sets_count_all_and_link_first_twelve(monkeypatch):
    rows = fixture(monkeypatch)
    old = observe(None, run())[0]
    for row in rows:
        row["result"]["rate"] = "13.05"
    now = run(old)
    assert now["quoteChanges"] == 20 and len(now["items"]) == 12
    assert [x["bank"] for x in now["quoteMore"]] == BANKS[12:]
    assert research_plan.report([now])["sources"] == 20
    assert (
        research_plan.compact(1, "placement", now, dict(started=1, attempts=1), 2)[
            "sources"
        ]
        == 20
    )
    broken = deepcopy(now)
    broken["quoteMore"].pop()
    assert observe(old, broken)[1::2] == (False, True)
    new, hit, note, gap = observe(old, now)
    assert hit and "20" in note and not gap
    assert not observe(new, run(new))[1]


@pytest.mark.parametrize("tamper", ["bank", "amount", "duplication", "currency"])
def test_visible_signal_must_match_private_history(monkeypatch, tamper):
    rows = fixture(monkeypatch)
    old = observe(None, run())[0]
    for row in rows[:2]:
        row["result"]["rate"] = "12.45"
    step = run(old)
    first = step["items"][0]
    if tamper == "bank":
        first["bank"] = BANKS[-1]
    if tamper == "amount":
        first["quoteChange"]["after"]["rate"] = "12.44"
    if tamper == "currency":
        first["quoteChange"]["currency"] = "CNY"
    if tamper == "duplication":
        step["items"][1] = first
    kept, hit, _, gap = observe(old, step)
    assert kept == old and gap and not hit


def test_missing_bank_does_not_hide_other_confirmed_changes(monkeypatch):
    rows = fixture(monkeypatch)
    old = observe(None, run())[0]
    rows[0]["offer"]["proof"] = []
    rows[-1]["result"]["income"] = "21"
    step = run(old)
    assert step["gaps"] and step["unconfirmedBanks"] == [BANKS[0]]
    new, hit, _, gap = observe(old, step)
    assert new != old and hit and gap
    assert observe(new, run(new))[1::2] == (False, True)
    rows[0]["offer"]["proof"] = [dict(url="https://example.org/new")]
    assert observe(new, run(new))[1::2] == (False, False)


def test_unverified_first_offer_becomes_available_later(monkeypatch):
    rows = fixture(monkeypatch)
    rows[-1]["offer"]["comparable"] = False
    known, hit, note, gap = observe(None, run())
    assert not hit and gap
    rows[-1]["offer"]["comparable"] = True
    step = run(known)
    assert step["items"][0]["quoteChange"]["fields"] == ["offer"]
    assert step["items"][0]["quoteChange"]["before"] is None
    assert observe(known, step)[1::2] == (True, False)
