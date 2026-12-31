"""The FAQ explains the transfer rule without quoting a return or a fixed share."""

import hashlib
from datetime import datetime, timedelta

import pytest

from app import official_pages, placement_notices, placements, sources, store
from app.savings import Scenario
from app.source_map import PLACEMENTS

NOW = datetime(2026, 12, 30, 14, tzinfo=store.TZ)
AT = NOW.isoformat()
URL = PLACEMENTS["tochka"]["tax"]


def example(monkeypatch, *, edit=None, prefix="", suffix=""):
    # No captured site is needed in CI. Bind the same contract to an
    # artificial 39-paragraph FAQ and use the real page store and projection.
    section = [f"Пример правила {n}" for n in range(39)]
    section[0] = "Что такое Копилка на налоги"
    section[-1] = "Как подключить Копилку на налоги"
    digest = hashlib.sha256("\n".join(section).encode()).hexdigest()
    monkeypatch.setattr(placement_notices, "TOCHKA_TASKS", digest)
    if edit:
        edit(section)
    text = prefix + "\n".join(section) + suffix
    page = dict(
        url=URL,
        source=URL,
        text=text,
        clipped=True,
        region="",
        segment="",
        title="Условия",
        hash=hashlib.sha256(text.encode()).hexdigest(),
    )
    s = store.defaults({})
    (key,) = official_pages.merge(s, "tochka", [page], AT, "round-1")
    attempt = dict(url=URL, kind="page", state="ok", at=AT, channel="tariffs")
    s["checks"]["tochka"] = dict(
        date=AT, captureId="round-1", pageIds=[key], attempts=[attempt]
    )
    return s


def compare(s, product="tax", share="6.250000", day=0):
    scenario = Scenario(
        product=product,
        amount=1_000_000,
        days=2,
        share=share if product == "tax" else None,
        start=NOW.date() + timedelta(days=day),
    )
    return placements.comparison(
        s, placements.Comparison(scenario=scenario, banks=("tochka",)), NOW
    )


def test_reserve_uses_tasks_not_percentage_or_yield(monkeypatch):
    state = example(monkeypatch, prefix="Меню\n", suffix="\nКонтакты")
    assert sources.placement_topics("tochka", URL) == ("tax",)
    report = compare(state)
    assert not report["rows"] and not report["compared"] and not report["groups"]
    (notice,) = report["notices"]
    assert notice["reserveMode"] == "tasks" and "6,25%" in notice["action"]
    assert "платежей" in report["gaps"][0]["reason"]
    assert "14 дней" in notice["summary"] and "АУСН" in notice["summary"]
    assert not {"income", "rank", "rate", "transferred"}.intersection(notice)
    assert [p["quote"] for p in notice["proof"]] == [
        f"Пример правила {i}" for i in (11, 1, 3, 4, 12, 35, 37)
    ]
    assert all(
        p["url"] == URL and p["id"] == state["official_pages"][0]["id"]
        for p in notice["proof"]
    )
    assert "10%" in compare(state, share=10)["notices"][0]["action"]
    assert "6,25%" in notice["action"]
    assert not compare(state, day=-1)["notices"]
    assert not compare(state, day=1)["notices"]
    assert not compare(state, product="savings")["notices"]
    assert not state["history"]


@pytest.mark.parametrize(
    "edit",
    [
        lambda rows: rows.__setitem__(23, "Правило отменено"),
        lambda rows: rows.__setitem__(15, "[…]"),
        lambda rows: rows.append(rows[0]),
        lambda rows: rows.insert(8, rows[-1]),
        lambda rows: rows.pop(7),
    ],
)
def test_rule_change_missing_middle_or_duplicate_heading(monkeypatch, edit):
    state = example(monkeypatch, edit=edit)
    assert not compare(state)["notices"]


@pytest.mark.parametrize(
    "key,value",
    [
        ("active", False),
        ("url", URL + "?retail"),
        ("region", "Казань"),
        ("hash", "a" * 64),
        ("segment", "ИП"),
        ("latestCheck", "another"),
        ("last", (NOW - timedelta(seconds=1)).isoformat()),
    ],
)
def test_observation_must_cover_this_exact_page(monkeypatch, key, value):
    state = example(monkeypatch)
    state["official_pages"][0][key] = value
    assert not compare(state)["notices"]


def test_failed_fetch_and_empty_success_do_not_republish_the_previous_faq(monkeypatch):
    state = example(monkeypatch)
    check = state["checks"]["tochka"]
    check["attempts"][0]["state"] = "error"
    assert not compare(state)["notices"]
    check["attempts"][0]["state"] = "ok"
    assert compare(state)["notices"]
    check["pageIds"] = []
    assert not compare(state)["notices"]
    del check["pageIds"]
    assert not compare(state)["notices"]
    assert state["official_pages"][0]["active"]
    assert official_pages.read_text(state["official_pages"][0])


def test_agent_cites_faq_without_a_numeric_trigger(monkeypatch):
    from app import research_tools as tools

    state = example(monkeypatch)
    monkeypatch.setattr(tools.snapshots, "read", lambda *args: state)
    original = placements.comparison
    monkeypatch.setattr(placements, "comparison", lambda s, q: original(s, q, NOW))
    answer = tools.execute(
        tools.Read(
            tool="placement",
            question="Как Точка резервирует деньги на налоги?",
            banks=["tochka"],
            scenario=Scenario(
                product="tax", start=NOW.date(), amount=500000, share=8, days=1
            ),
        )
    )
    assert not answer["measurements"] and not answer["compared"]
    (item,) = answer["items"]
    assert not item["comparable"] and item["kind"] == "estimate"
    assert item["url"] == URL and "8%" in str(item)
    assert item["income"] is item["rank"] is item["rate"] is None
