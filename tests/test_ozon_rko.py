"""Two Ozon publications. Synthetic receipts and no external files."""

import pytest

from app import extraction, knowledge, ozon_rko, rko_history, scenarios, store
from app.capture_contract import identity

STAMP = "2026-12-29T14:30:00+03:00"
URL = ozon_rko.OZON_BOOK
SHA = ozon_rko.REISSUE


@pytest.fixture
def state(monkeypatch):
    monkeypatch.setattr(store, "now", lambda: STAMP)
    capture = dict(
        id="read",
        url=URL,
        observed=STAMP,
        revision=identity("revision.v1", "ozon", URL, "", "", SHA),
    )
    current = dict(
        bank="ozon",
        id="next",
        url=URL,
        key="business",
        hash=SHA,
        title="Новая редакция",
        date=STAMP,
        active=True,
        capture=capture,
        kind="pdf",
        rows=[],
    )
    past = dict(
        current,
        id="prior",
        hash=scenarios.EDITIONS["ozon"],
        active=False,
        date="2026-12-15",
    )
    check = dict(
        key="ozon",
        date=STAMP,
        captureId="read",
        files=[capture.copy()],
        attempts=[dict(url=URL, kind="file", channel="tariffs", state="ok", at=STAMP)],
    )
    return {"docs": [past, current], "checks": {"ozon": check}}


def prices(state, day=None):
    return scenarios.calculate(state, scenarios.Scenario(), all_bases=True, as_of=day)[
        1
    ]


def test_reissue_without_local_original_does_not_quote(state, tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    assert not prices(state)


def test_indexes_and_evidence_include_publication_without_conferring_validity(
    state, monkeypatch
):
    monkeypatch.setattr(ozon_rko, "original", lambda *a: True)
    old, current = state["docs"]
    rows = prices(state)
    assert {x["plan"] for x in rows} == {"Начальный", "Основной", "Продвинутый", "PRO"}
    assert {e["doc"] for x in rows for e in x["evidence"]} == {"next"}
    assert not knowledge.comparison_coverage(state, ["ozon"])["ozon"][
        "revisionsToCheck"
    ]
    for d in old, current:
        assert extraction.portrait_task(d, {"loc": "Стр. 11"})
        assert not extraction.portrait_task(d, {"loc": "Стр. 2"})
    ref = rko_history.reference(current)
    assert (
        ref["issue"] == "2026-12-29" and not ref["start"] and ref["locs"] == ["Стр. 1"]
    )
    assert not prices(state, "2026-12-28")
    assert not prices(state, "2026-12-30")


@pytest.mark.parametrize(
    "override",
    [
        {"date": "2026-12-28T12:00:00+03:00"},
        {"date": "2026-12-30T12:00:00+03:00"},
        {"referenceOnly": True},
        {"active": False},
        {"duplicateOf": "other"},
        {"detached": True},
        {"url": URL + "-other"},
        {"end": "2026-12-28"},
        {"start": "2026-12-30"},
        {"bank": "other"},
        {"hash": "unreviewed"},
        {"profile": {"region": "Москва"}},
        {"segment": "ИП"},
        {"date": "bad"},
    ],
)
def test_invalid_reissue_stays_out_of_comparison(state, monkeypatch, override):
    monkeypatch.setattr(ozon_rko, "original", lambda *a: True)
    state["docs"][1].update(override)
    assert not prices(state)


@pytest.mark.parametrize("first", [True, False])
@pytest.mark.parametrize("digest", [scenarios.EDITIONS["ozon"], "unknown", SHA])
def test_two_active_books_have_no_winner_by_array_order(
    state, monkeypatch, first, digest
):
    monkeypatch.setattr(ozon_rko, "original", lambda *a: True)
    state["docs"][0].update(active=True, hash=digest)
    if first:
        state["docs"].reverse()
    assert not prices(state)


def test_last_check_must_match_current_unscoped_original(state, monkeypatch):
    monkeypatch.setattr(ozon_rko, "original", lambda *a: True)
    attempt = state["checks"]["ozon"]["attempts"][0]
    attempt["state"] = "error"
    assert not prices(state)
    attempt["state"] = "ok"
    monkeypatch.setattr(store, "now", lambda: "2026-12-30T14:30:00+03:00")
    assert not prices(state)
