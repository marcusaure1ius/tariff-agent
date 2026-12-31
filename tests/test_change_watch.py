"""Monitor the event identity, independently of date order or regional grouping."""

from copy import deepcopy

import pytest
from test_assignments import at, drain
from test_assignments import users as users
from test_change_notes import pair

from app import (
    assignments,
    change_watch,
    identity,
    research,
    research_tools,
    snapshots,
    task_runner,
    task_signals,
)
from app.fingerprints import digest
from app.task_spec import Condition, Task

NOW = at("2026-12-31 09:00")


def event(number, *, plan=None, region="Москва", **extra):
    docs, one = pair()
    return {
        **one,
        "source": docs[1]["url"],
        "region": region,
        "plan": plan or f"Тест {number}",
        "eventKey": digest(["example", number]),
        **extra,
    }


def history(monkeypatch, count=0):
    docs, _ = pair()
    data = dict(
        sources=[], docs=docs, history=[event(i) for i in range(count)], checks={}
    )
    monkeypatch.setattr(snapshots, "read", lambda *a, **kw: data)
    return data


def run(old=None, bank=None, area="", watch=True):
    request = research_tools.Read(
        question="Динамика РКО",
        product="rko",
        banks=["bspb", "sber"],
        tool="changes",
        area=area,
        changeWatch=change_watch.Cursor(bank=bank, known=(old or {}).get("rkoEvents"))
        if watch
        else None,
    )
    return dict(
        research_tools.execute(
            research_tools.Read.model_validate_json(request.model_dump_json())
        ),
        tool="changes",
    )


def observe(old, step, *extras):
    return task_signals.evaluate(Condition(kind="changed"), old, [step, *extras])


@pytest.mark.parametrize("team", [None, "rko"])
def test_late_story_with_two_sources_in_assignment(users, monkeypatch, team):
    data = history(monkeypatch, 21)
    now = NOW
    monkeypatch.setattr(identity, "now", lambda: now)
    task = Task(
        title="История",
        goal="Динамика РКО",
        products=["rko"],
        sources=["changes"],
        banks=["bspb"],
        condition={"kind": "changed"},
        when={"kind": "event", "interval": 60},
        steps=1,
    )
    key = assignments.update(assignments.Save(action="confirm", team=team, task=task))[
        "id"
    ]

    def tick(alert):
        nonlocal now
        now = assignments.get(key)["next"]
        assert task_runner.dispatch()
        drain()
        current = assignments.get(key)["history"][0]
        assert current["status"] == "done" and current["alert"] == alert
        report = research.details(current["studies"][0]["study"])
        assert "changeDelta" not in str(report) and "rkoEvents" not in str(current)
        return report["outputs"][0]

    first = tick(False)
    assert len(first["items"]) == 12 and first["count"] == 21
    data["history"].append(event(42, start="2026-12-18"))
    found = tick(True)
    assert found["newTransitions"] == 1 and found["count"] == 22
    example = found["items"][0]
    assert example["newTransition"] and example["date"] == "2026-12-18"
    assert "Тест 42" in example["text"]
    assert example["analysis"]["before"]["doc"] == data["docs"][0]["id"]
    assert example["analysis"]["after"]["doc"] == data["docs"][1]["id"]
    data["history"].reverse()
    assert tick(False)["newTransitions"] == 0
    late = data["history"].pop(0)
    assert tick(False)["newTransitions"] == 0
    data["history"].append(late)
    assert tick(False)["newTransitions"] == 0


def test_regional_transition_added_to_existing_group(monkeypatch):
    state = history(monkeypatch, 1)
    old = observe(None, run())[0]
    state["history"].extend(
        [
            event(1, plan="Тест 0", region="Казань"),
            event(2, plan="Тест 0", region="Пермь"),
        ]
    )
    outcome = run(old)
    assert outcome["count"] == outcome["newTransitions"] == 1
    assert outcome["items"][0]["addedRegions"] == ["Казань", "Пермь"]
    updated, alert, _, gap = observe(old, outcome)
    assert alert and not gap and len(updated["rkoEvents"]) == 3
    state["history"].reverse()
    assert observe(updated, run(updated))[1::2] == (False, False)


def test_empty_baseline_and_independent_filters(monkeypatch):
    state = history(monkeypatch)
    old, hit, _, gap = observe(None, run())
    assert old["rkoEvents"] == [] and not hit and not gap
    state["history"].extend([event(1), event(2, region="Казань")])
    assert run(old, bank="sber")["newTransitions"] == 0
    assert run(old, area="Казань")["newTransitions"] == 1
    assert run(old, area="Пермь")["newTransitions"] == 0
    assert "changeDelta" not in run(watch=False)


@pytest.mark.parametrize(
    "case",
    [
        "upload",
        "unapproved",
        "missing",
        "warning",
        "no_id",
        "no_url",
        "warning_doc",
        "wrong_unit",
        "wrong_amount",
    ],
)
def test_no_alert_until_confirmed(monkeypatch, case):
    data = history(monkeypatch)
    old = observe(None, run())[0]
    item = event(0)
    url = item["source"]
    data["history"].append(item)
    if case == "upload":
        item["sourceType"] = "upload"
    if case == "unapproved":
        item["approved"] = False
    if case == "missing":
        item.pop("previous")
    if case == "warning":
        item["warning"] = True
    if case == "no_id":
        item["eventKey"] = "bad"
    if case == "no_url":
        item.pop("source")
    if case == "warning_doc":
        data["checks"] = {
            "bspb": {
                "date": "2026-12-28",
                "attempts": [dict(url=url, state="error", reason="тест")],
            }
        }
    if case == "wrong_unit":
        item["unit"] = "RUB"
    if case == "wrong_amount":
        item["amount"] = 48
    saved, hit, _, gap = observe(old, run(old))
    assert not hit and saved["rkoEvents"] == []
    if case not in {"upload", "unapproved"}:
        assert gap
    data["checks"] = {}
    data["history"] = [event(0)]
    assert observe(saved, run(saved))[1::2] == (True, False)


@pytest.mark.parametrize("n", [13, 42, 123])
def test_group_count_and_report_overflow(monkeypatch, n):
    data = history(monkeypatch)
    old = observe(None, run())[0]
    data["history"] = [event(i) for i in range(n)]
    step = run(old)
    assert step["newTransitions"] == n
    assert len(step["items"]) == 12
    assert len(step["transitionMore"]) == min(n, change_watch.DETAILS) - 12
    baseline, hit, _, gap = observe(old, step)
    assert not gap and hit and len(baseline["rkoEvents"]) == n
    next_ = run(baseline)
    assert not next_["newTransitions"] and not next_["transitionMore"]


@pytest.mark.parametrize(
    "case", ["truncated", "wrong_flag", "extra", "empty", "overflow", "duplicate"]
)
def test_malformed_scan_cannot_reset_cursor(monkeypatch, case):
    data = history(monkeypatch, 1)
    old = observe(None, run())[0]
    data["history"].append(event(5))
    if case == "overflow":
        monkeypatch.setattr(change_watch, "LIMIT", 1)
    step = run(old)
    if case == "truncated":
        step["items"].pop()
    if case == "wrong_flag":
        step["items"][0]["newTransition"] = False
    if case == "extra":
        step["transitionMore"].append(deepcopy(step["items"][0]))
    if case == "empty":
        step.pop("changeDelta")
    if case == "duplicate":
        step["changeDelta"]["added"] *= 2
    saved, hit, _, gap = observe(old, step)
    assert not hit and gap and saved == old


def test_shift_to_full_window_and_combined_news(monkeypatch):
    data = history(monkeypatch, 17)
    legacy = observe(None, run(watch=False))[0]
    ref, hit, note, gap = observe(legacy, run(legacy))
    assert not hit and not gap and len(ref["rkoEvents"]) == 17
    data["history"].append(event(88))
    news = dict(
        tool="news",
        items=[dict(bank="sber", url="https://example.org/test", title="Сообщение")],
    )
    new, hit, note, gap = observe(ref, run(ref), news)
    assert hit and not gap and "2" in note and len(new["rkoEvents"]) == 18
    assert not observe(new, run(new), news)[1]


def test_latest_location_links_to_its_own_pair_even_in_earlier_group(monkeypatch):
    data = history(monkeypatch, 1)
    old = observe(None, run())[0]
    prior = dict(deepcopy(data["docs"][0]), id="c" * 32)
    data["docs"].append(prior)
    data["history"].append(
        event(45, region="Тула", plan="Тест 0", previous=prior["id"])
    )
    step = run(old)
    assert step["count"] == 1
    assert step["items"][0]["analysis"]["before"]["doc"] == prior["id"]
    assert step["items"][0]["addedRegions"] == ["Тула"]


def test_old_annotation_cannot_stand_in_for_deleted_original(monkeypatch):
    data = history(monkeypatch, 1)
    data["history"][0]["analysis"] = run()["items"][0]["analysis"]
    data["docs"].pop(0)
    missing = run()
    assert missing["gaps"] and missing["count"] == 0


def test_uralsib_branch_rule_requires_checked_document(monkeypatch):
    from app import ural_packages

    data = history(monkeypatch)
    for doc in data["docs"]:
        doc.update(bank="uralsib")
    row = event(
        0,
        bank="uralsib",
        region=ural_packages.OUTSIDE,
        regionSource="branch",
        readerRule=ural_packages.METHOD,
        proof={"checked": ["branch"]},
    )
    data["history"].append(row)

    def read(area):
        q = research_tools.Read(
            tool="changes",
            question="РКО",
            banks=["uralsib"],
            area=area,
            product="rko",
            changeWatch={},
        )
        return research_tools.execute(q)["count"]

    assert read("Казань") == 1 and read("Москва") == 0
    row["proof"] = {}
    assert read("Казань") == 0
