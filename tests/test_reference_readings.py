"""An article can be old even when it was read seconds ago."""

import json
from datetime import datetime

import pytest

from app import assistant, crawl, market, store, supplement

URL = next(iter(supplement.HELP))
WHEN = "2026-12-30T10:00:00+03:00"
NOW = datetime.fromisoformat("2026-12-30T18:00:00+03:00")


def article(prefix="Дата обновления публикации: 16 января 2024", url=URL):
    return supplement.extract(
        "modul",
        url,
        f"<h1>Комиссия за обслуживание</h1><p>{prefix}. Правила продления с 5 июля 2025.</p>",
    )


def material(**kw):
    return dict(article(), observed=WHEN, active=True) | kw


def check(state, at, **kw):
    stamp = "2026-12-30T" + at + ":00+03:00"
    visit = (
        dict(url=URL, state=state, at=stamp, channel="tariffs", reason="HTTP 403") | kw
    )
    return dict(key="modul", date=stamp, attempts=[visit])


def test_date_of_update_is_not_publication_and_an_unrelated_date_is_not_promoted():
    info = supplement.describe({}, material(), NOW)
    assert info["updatedOn"] == "2024-01-16" and info["publishedOn"] is None
    assert info["status"] == "read" and info["note"] == ""
    item = material(
        content="Дата публикации: 1 февраля 2024. Тариф действует с 15 июля 2024."
    )
    info = supplement.describe({}, item, NOW)
    assert info["publishedOn"] == "2024-02-01" and info["updatedOn"] is None
    item["bank"] = "psb"
    assert supplement.describe({}, item, NOW)["publishedOn"] is None


@pytest.mark.parametrize(
    "content",
    [
        "Дата публикации: 29 февраля 2025",
        "Дата публикации: 12 мая 2027",
        "Дата публикации: 3 января 2024. Дата обновления публикации: 15 марта 2026",
        "Дата начала действия: 13 мая 2026",
        "Подробнее. Дата публикации: 3 января 2024",
        "Дата публикации 2024",
        "Дата публикации: 2 января 202400",
    ],
)
def test_ambiguous_or_impossible_dates_are_left_blank(content):
    info = supplement.describe({}, material(content=content), NOW)
    assert not info["publishedOn"] and not info["updatedOn"]


def test_moscow_boundary_and_unknown_time():
    row = material(
        content="Дата публикации 30 декабря 2026", observed="2026-12-29T22:30:00Z"
    )
    assert supplement.describe({}, row, NOW)["publishedOn"] == "2026-12-30"
    row["observed"] = "2026-12-29T15:00:00+00:00"
    assert supplement.describe({}, row, NOW)["status"] == "stale"
    for stamp in ("2026-12-31", "invalid", None):
        assert (
            supplement.describe({}, material(observed=stamp), NOW)["status"]
            == "unknown"
        )


def test_stale_receipt_survives_a_different_success_and_a_deferral():
    actual = check("error", "11:00", url=URL + "/?utm_campaign=foo#top")
    same = check("deferred", "12:00")
    for other in [
        check("ok", "13:00", channel="news"),
        check("ok", "13:00", kind="press"),
        check("ok", "13:00", kind="file"),
        check("ok", "13:00", region="Москва"),
        check("ok", "13:00", segment="ИП"),
        check("ok", "13:00", url=URL + "?period=all"),
        check("ok", "13:00") | {"key": "alfa"},
        check("ok", "23:00"),
    ]:
        state = dict(checks={"modul": other}, check_history=[same, actual])
        info = supplement.describe(state, material(), NOW)
        assert info["status"] == "error" and "ограничил" in info["note"]
        assert (
            info["attemptedAt"] == actual["date"] and info["deferredAt"] == same["date"]
        )
        assert not supplement.describe(
            state, material(observed="2026-12-30T14:00:00+03:00"), NOW
        )["note"]
    assert (
        supplement.describe({"check_history": [same]}, material(), NOW)["status"]
        == "deferred"
    )


def test_region_query_is_never_relabelled_as_the_federal_help_page():
    assert not article(url=URL + "?region=vrn")
    assert article(url=URL + "?utm_medium=test#help")["url"] == URL


def test_truncated_page_is_not_a_replacement():
    html = "<h1>Комиссия за обслуживание</h1><p>Дата публикации 3 мая 2024.</p>Читайте также"
    assert not supplement.extract("modul", URL, html)


@pytest.mark.parametrize("scope", [{}, {"region": "Мурманск"}, {"segment": "ИП"}])
def test_collection_keeps_the_federal_reference_separate(monkeypatch, scope):
    html = "<h1>Комиссия за обслуживание</h1><p>Дата публикации 3 мая 2024. Пример правил.</p>".encode()
    monkeypatch.setattr(
        crawl, "inventory", lambda *_: [dict(url=URL, kind="page", **scope)]
    )
    monkeypatch.setattr(crawl, "fetch", lambda *_: (html, URL))
    monkeypatch.setattr(crawl.Browser, "visit", lambda *_: (html, URL, {}))
    result = crawl.collect("modul", {}, lambda *_: pytest.fail("unexpected file"))
    assert len(result["attempts"]) == 1 and result["attempts"][0]["state"] == "ok"
    assert result["references"] == (
        [] if scope else [supplement.extract("modul", URL, html)]
    )


def test_reading_a_changed_layout_is_not_reading_the_text(monkeypatch):
    monkeypatch.setattr(store, "now", lambda: NOW.isoformat())
    state = dict(
        references=[material()], docs=[], checks={"modul": check("ok", "11:00")}
    )
    (row,) = supplement.active(state)
    info = row["reading"]
    assert info["status"] == "notExtracted" and "повторно" in info["note"]
    assert row["observed"] == WHEN and "reading" not in state["references"][0]
    refs = []
    search = next(
        t for t in assistant.tools_for(state, refs) if t.tool_name == "search_documents"
    )
    (answer,) = json.loads(search("продления", "modul"))
    assert answer["reading"] == info and answer["verified"] is False
    assert refs[0]["date"] == "2024-01-16" and "обновления" in refs[0]["loc"]
    assert answer["observed"] == WHEN and refs[0]["url"] == URL
    state["references"][0] = material(content="Порядок продления услуг")
    (answer,) = json.loads(search("продления", "modul"))
    assert not answer["date"] and not refs[-1]["date"]
    assert "не указана" in refs[-1]["loc"]


def test_observation_order_uses_instants_even_at_different_offsets():
    state = {}
    supplement.merge(state, [article()], WHEN)
    supplement.merge(state, [article()], "2026-12-30T07:30:00Z")
    supplement.merge(state, [article()], "2026-12-30T10:05:00+03:00")
    assert len(state["references"]) == 1 and state["references"][0][
        "observed"
    ].endswith("07:30:00Z")


def test_success_after_a_failure_changes_only_the_reading_time(monkeypatch):
    monkeypatch.setattr(store, "now", lambda: NOW.isoformat())
    store.initialize()
    for status, hour, include in [
        ("ok", "10:00", True),
        ("error", "11:00", False),
        ("ok", "12:00", True),
    ]:
        entry = check(status, hour)
        entry["attempts"][0].update(kind="page")
        market.save_check(
            "modul",
            dict(entry, count=0, logs=[], references=[article()] if include else []),
        )
        state = store.load()
        (row,) = supplement.active(state)
        assert len(state["references"]) == 1
        assert row["reading"]["updatedOn"] == "2024-01-16"
        assert row["reading"]["status"] == ("read" if include else "error")
        assert row["observed"] == (entry["date"] if include else WHEN)
        assert not state["docs"] and not state["history"]
