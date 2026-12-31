"""Monitor active terms, including late packages, missing sources and regional tiers."""

from copy import deepcopy

import pytest
from test_assignments import at, drain
from test_assignments import users as users
from test_city_packages import book as book
from test_city_packages import editions as editions
from test_city_packages import grid as grid
from test_city_packages import tiered as tiered
from test_transfer_answers import NOW
from test_transfer_answers import data as data

from app import (
    assignments,
    identity,
    rate_watch,
    research,
    research_tools,
    snapshots,
    sources,
    store,
    task_runner,
    task_signals,
)
from app.fingerprints import digest
from app.task_spec import Condition, Task


def sample(banks=("alfa",), plans=1):
    return dict(
        docs=[
            dict(
                id=f"{i + 1:032x}",
                bank=bank,
                date="2026-12-01",
                hash=digest(bank),
                kind="xlsx",
                url=f"https://example.org/{bank}.xlsx",
                active=True,
                rows=[
                    dict(
                        id=store.uid(),
                        service="person",
                        amount=10,
                        period="операция",
                        currency="RUB",
                        plan=f"Пакет {j:04d}",
                        region="Москва",
                        variant="Стандарт",
                        segment="ЮЛ",
                        unit="₽",
                        approved=True,
                        cell=f"C{j + 1}",
                        loc="Переводы",
                        start="2026-12-01",
                    )
                    for j in range(plans)
                ],
            )
            for i, bank in enumerate(banks)
        ],
        checks={},
        sources=[],
        history=[],
    )


def run(monkeypatch, s, old=None, bank=None, watch=True, **opts):
    monkeypatch.setattr(snapshots, "read", lambda *a, **kw: s)
    monkeypatch.setattr(store, "now", lambda: NOW.isoformat())
    req = research_tools.Read(
        question="Условия РКО",
        product="rko",
        tool="rates",
        market=True,
        banks=list(dict.fromkeys(x["bank"] for x in s["docs"])),
        rateWatch=rate_watch.Cursor(bank=bank, known=(old or {}).get("rateSeen"))
        if watch
        else None,
        **opts,
    )
    return dict(
        tool="rates",
        **research_tools.execute(type(req).model_validate_json(req.model_dump_json())),
    )


def read(step, old=None, *other):
    return task_signals.evaluate(Condition(kind="changed"), old, [step, *other])


def test_late_bank_price_return_and_full_market(monkeypatch):
    s = sample(sorted(sources.BANKS))
    first = run(monkeypatch, s)
    assert "rateDelta" not in run(monkeypatch, s, watch=False)
    assert first["count"] == 20 and len(first["items"]) == 12
    old, alert, _, gap = read(first)
    assert not alert and not gap and len(old["rateSeen"]) == 20
    target = s["docs"][18]
    assert all(r["bank"] != target["bank"] for r in first["items"])
    row = target["rows"][0]
    for before, after in [(10, 0), (0, 10)]:
        row["amount"] = after
        result = run(monkeypatch, s, old)
        assert result["rateChanges"] == 1 and len(result["rateDelta"]["updates"]) == 1
        hit = result["items"][0]
        assert hit["bank"] == target["bank"]
        movement = hit["rateChange"]
        assert movement["kind"] == "price"
        for what, number in [("before", before), ("after", after)]:
            assert movement[what]["value"] == f"{number} ₽"
        old, alert, _, gap = read(result, old)
        assert alert and not gap
        stable = run(monkeypatch, s, old)
        assert stable["rateDelta"]["updates"] == {} and read(stable, old)[:2] == (
            old,
            False,
        )


@pytest.mark.parametrize("team", [None, "rko"])
def test_notified_once_and_private_refresh(users, monkeypatch, team):
    s = sample(plans=20)
    monkeypatch.setattr(snapshots, "read", lambda *a, **kw: s)
    monkeypatch.setattr(store, "now", lambda: NOW.isoformat())
    now = at("2026-12-15 08:00")
    monkeypatch.setattr(identity, "now", lambda: now)
    spec = Task(
        title="Условия",
        goal="Проверь РКО",
        products=["rko"],
        sources=["rates"],
        banks=["alfa"],
        condition={"kind": "changed"},
        when={"kind": "event", "interval": 60},
        steps=1,
    )
    key = assignments.update(assignments.Save(action="confirm", team=team, task=spec))[
        "id"
    ]

    def tick(expected):
        nonlocal now
        now = assignments.get(key)["next"]
        assert task_runner.dispatch()
        drain()
        entry = assignments.get(key)["history"][0]
        assert entry["status"] == "done" and entry["alert"] == expected
        report = research.details(entry["studies"][0]["study"])
        assert not any(
            v in str(report) or v in str(entry)
            for v in ("rateDelta", "rateSeen", "rateKey")
        )
        return report["outputs"][0]

    assert tick(False)["count"] == 20
    s["docs"][0]["rows"][18]["amount"] = 11
    result = tick(True)
    assert result["items"][0]["rateChange"]["after"]["value"] == "11 ₽"
    assert tick(False)["rateChanges"] == 0


def test_proof_renewal_is_quiet_but_qualifier_updates_are_not(monkeypatch):
    s = sample()
    old = read(run(monkeypatch, s))[0]
    doc = s["docs"][0]
    doc.update(id="f" * 32, url="https://example.org/reissue.xlsx")
    row = doc["rows"][0]
    row.update(cell="D18", start="2026-12-03", amount=10.0)
    revised, alert, _, gap = read(run(monkeypatch, s, old), old)
    assert revised != old and not alert and not gap
    row.update(limit=99)
    doc.update(id="e" * 32)
    step = run(monkeypatch, s, revised)
    movement = step["items"][0]["rateChange"]
    assert movement["kind"] == "terms"
    assert (
        movement["before"]["doc"] == "f" * 32
        and movement["before"]["location"] == "D18"
    )
    assert movement["after"]["doc"] == "e" * 32
    assert read(step, revised)[1]


@pytest.mark.parametrize(
    "reason",
    [
        "upload",
        "status",
        "approved",
        "news",
        "doc",
        "warning",
        "missing",
        "conflict",
        "future",
        "expired",
        "oversize",
        "bad-unit",
    ],
)
def test_uncertain_proof_does_not_reset_current(monkeypatch, reason):
    s = sample()
    old = read(run(monkeypatch, s))[0]
    doc = s["docs"][0]
    row = doc["rows"][0]
    row["amount"] = 19
    if reason == "upload":
        doc["url"] = ""
    elif reason == "news":
        doc["url"] = "https://example.org/news/release.pdf"
    elif reason == "status":
        row["status"] = "superseded"
    elif reason == "doc":
        doc["id"] = "../private"
    elif reason == "warning":
        row["warning"] = {"status": "failed"}
    elif reason == "approved":
        row["approved"] = False
    elif reason == "missing":
        doc["rows"] = []
    elif reason == "conflict":
        s["docs"].append(
            dict(doc, id="9" * 32, rows=[dict(row, id=store.uid(), amount=33)])
        )
    elif reason == "future":
        row["start"] = "2027-01-01"
    elif reason == "expired":
        row["end"] = "2026-12-05"
    elif reason == "oversize":
        row["unit"] = "я" * 500
    else:
        row["unit"] = ""
    result = run(monkeypatch, s, old)
    assert result["count"] == 0 and result["gaps"]
    saved, alert, _, gap = read(result, old)
    assert saved == old and not alert and gap


def test_progressive_proof_and_freshness(monkeypatch, data):
    def scan(old=None):
        return run(monkeypatch, data, old, area="Казань")

    initial = scan()
    rows = [r for r in initial["items"] if "объём переводов" in r["text"]]
    assert len(rows) == 3 and all(
        "None" not in r["text"] and "3 млн ₽" in r["text"] for r in rows
    )
    old = read(initial)[0]
    data["checks"] = {}
    stale = scan(old)
    assert stale["gaps"] and stale["missingRates"] >= 3
    assert not read(stale, old)[1]


def test_disjoint_filters_partial_coverage_and_genuine_new_series(monkeypatch):
    s = sample(["alfa", "tbank"], 2)
    first = run(monkeypatch, s, bank="tbank")
    assert first["count"] == 2 and {r["bank"] for r in first["items"]} == {"tbank"}
    old = read(first)[0]
    s["docs"][0]["rows"][0]["amount"] = 88
    assert not read(run(monkeypatch, s, old, bank="tbank"), old)[1]
    s["docs"][1]["rows"][-1].update(region="Омск")
    step = run(monkeypatch, s, old, bank="tbank")
    assert step["missingRates"] == 1 and step["items"][0]["rateChange"]["kind"] == "new"
    saved, alert, _, gap = read(step, old)
    assert alert and gap and len(saved["rateSeen"]) == 3


@pytest.mark.parametrize("size", [1, 12, 13, 120, 121, 320])
def test_many_updates_are_all_remembered(monkeypatch, size):
    s = sample(plans=size)
    old = read(run(monkeypatch, s))[0]
    for row in s["docs"][0]["rows"]:
        row["amount"] = 14
    step = run(monkeypatch, s, old)
    assert len(step["items"]) + len(step["rateMore"]) == min(size, 120)
    assert step["rateChanges"] == size
    saved, alert, _, gap = read(step, old)
    assert len(saved["rateSeen"]) == size and alert and not gap
    assert not read(run(monkeypatch, s, saved), saved)[1]


@pytest.mark.parametrize(
    "failure",
    [
        "omit",
        "key",
        "prior",
        "marker",
        "updates",
        "count",
        "detail",
        "warning",
        "missing",
    ],
)
def test_malformed_evidence_keeps_previous_observation(monkeypatch, failure):
    s = sample(plans=15)
    old = read(run(monkeypatch, s))[0]
    for row in s["docs"][0]["rows"]:
        row["amount"] = 14
    step = deepcopy(run(monkeypatch, s, old))
    delta = step["rateDelta"]
    if failure == "omit":
        step.pop("rateDelta")
    elif failure == "key":
        step["items"][0]["rateKey"] = "1" * 64
    elif failure == "prior":
        delta["prior"] = "5" * 64
    elif failure == "marker":
        step["items"][0]["rateChange"]["before"]["value"] = "0 ₽"
    elif failure == "updates":
        delta["updates"] = {}
    elif failure == "count":
        step["count"] = 1
    elif failure == "warning":
        step["items"][0]["warning"] = True
    elif failure == "missing":
        step["missingRates"] = 1
    else:
        step["rateMore"].pop()
    keep, hit, _, gap = read(step, old)
    assert gap and keep == old and not hit


def test_legacy_and_overflow(monkeypatch):
    s = sample(plans=3)
    legacy = {"seen": [], "current": {"key": ["item"]}}
    old, alert, _, gap = read(run(monkeypatch, s, legacy), legacy)
    assert not alert and not gap and len(old["rateSeen"]) == 3
    monkeypatch.setattr(rate_watch, "LIMIT", 3)
    s["docs"][0]["rows"].append(dict(s["docs"][0]["rows"][0], plan="Другой"))
    overflow = run(monkeypatch, s, old)
    assert overflow["unavailable"] and read(overflow, old)[0] == old
