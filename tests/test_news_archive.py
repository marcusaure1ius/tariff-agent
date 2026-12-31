import json
from datetime import date, datetime, timedelta

import pytest
from pydantic_core import to_json

from app import db, feed, market_watch, read_cache, store
from app import news_archive as archive

NOW = datetime(2026, 12, 30, 10, 0, tzinfo=store.TZ)


def article(i, **fields):
    return dict(
        dict(
            id=str(i),
            bank="sample",
            url=f"https://news.example.org/business/{i}",
            date=NOW.isoformat(),
            title="Банк изменил тарифы для бизнеса",
            topic="tariff",
            directions=["rko"],
        ),
        **fields,
    )


def test_publication_context_keeps_exact_counts_and_all_analytical_windows(monkeypatch):
    monkeypatch.setattr(store, "now", lambda: NOW.isoformat())

    def ago(days):
        return (NOW - timedelta(days=days)).isoformat()

    rows = [article(i, topic="ignore", date=ago(1)) for i in range(archive.PREVIEW)]
    rows.extend(
        [
            article("hidden", duplicate="first"),
            article("now"),
            article("inside", date=ago(0.99)),
            article("bad", date=""),
            article("edge", date=ago(29)),
            article("past", date=ago(30)),
            article("launch", date=ago(89), topic="product"),
            article("expired", date=ago(90), topic="product"),
            article("retail", date=ago(89), topic="product", rss=True),
            article("edit", date=ago(108), rss=True, rssEdit={"at": ago(0.5)}),
            article("future", date=ago(-1)),
        ]
    )
    s = archive.preview({"news": list(map(to_json, rows))}, retain=True)
    assert s["_newsLastDay"] == 2 and s["_newsTotal"] == len(rows) - 1
    assert len(s["_newsPreview"]) == archive.PREVIEW + 3
    assert [n["id"] for n in s["_newsPreview"][-3:]] == ["now", "inside", "bad"]
    assert [n["id"] for n in s["news"][archive.PREVIEW :]] == [
        "now",
        "inside",
        "bad",
        "edge",
        "launch",
        "edit",
    ]
    assert len(s["_archive"]) == len(rows)
    assert "_archive" not in archive.preview({"news": rows})


def test_imported_repeat_cannot_pin_cursor_or_inflate_count():
    first = article("a")
    second = article("b", id="")
    rows = [
        {**first, "duplicate": True},
        first,
        {**first, "title": "Ещё одна запись"},
        second,
        second,
        article("c"),
    ]
    encoded = list(map(to_json, rows))
    preview = archive.preview({"news": encoded})
    assert preview["_newsTotal"] == 3
    assert len(list(archive.reviewed(encoded, {}, skip_duplicates=False))) == 6
    cursor = ""
    for url in [first["url"], second["url"], rows[-1]["url"]]:
        page = archive.select(
            archive.reviewed(encoded, {}), size=1, topic="all", after=cursor
        )
        assert page["total"] == 3 and page["items"][0]["url"] == url
        cursor = page["more"]
    assert cursor is None


def test_page_has_stable_boundary_after_insert_and_explicit_reset_after_removal():
    rows = [article(i) for i in range(7)]
    first = archive.select(rows, size=3)
    assert first["items"] == rows[:3] and first["total"] == 7 and not first["reset"]
    second = archive.select([article("new"), *rows], size=3, after=first["more"])
    assert second["items"] == rows[3:6] and second["total"] == 8
    last = archive.select(rows, size=3, after=second["more"])
    assert last["items"] == rows[6:] and last["more"] is None
    reset = archive.select(rows[3:], size=3, after=first["more"])
    assert reset == dict(items=[], total=4, more=None, reset=True)
    assert archive.select(rows, topic="market", story="6", size=1)["items"] == [rows[6]]
    assert archive.select(rows, story="missing", size=1)["total"] == 0


def test_multiple_filters_include_moscow_midnight_and_exclude_unknown_days():
    wanted = article(
        1, directions=["deposit"], event="promo", bank="b", date="2026-12-29T21:00:00Z"
    )
    rows = [
        wanted,
        *[
            dict(wanted, id=str(i + 2), **change)
            for i, change in enumerate(
                [
                    {"date": "2026-12-29T20:59:59Z"},
                    {"date": "2026-12-30T21:00:00Z"},
                    {"undated": True},
                    {"date": "unknown"},
                    {"bank": "c"},
                    {"directions": ["rko"]},
                    {"event": "innovation"},
                    {"duplicate": "first"},
                ]
            )
        ],
    ]
    day = date(2026, 12, 30)
    view = archive.select(
        archive.reviewed(rows, {}),
        topic="promo",
        bank="a,b",
        product="deposit",
        start=day,
        end=day,
        size=1,
    )
    assert view == dict(items=[wanted], total=1, more=None, reset=False)


def test_cache_rechecks_rules_text_and_sources_and_cannot_change_prior_decisions(
    monkeypatch,
):
    shared = read_cache.SharedReads()
    monkeypatch.setattr(db, "shared_reads", shared)
    old = article("old", rule="old", rulesRevision=1, model="Правила")
    paid = article("approved", rule="old", rulesRevision=1, model="Jev", topic="ignore")
    original = to_json(old)
    banks = {"sample": ["Банк", ["https://news.example.org"]]}
    calls = []
    annotate = feed.annotation

    def count(item, sources):
        calls.append(item["id"])
        return annotate(item, sources)

    monkeypatch.setattr(feed, "annotation", count)

    def current(raw=original):
        result, untouched = archive.reviewed([raw, to_json(paid)], banks)
        assert untouched == paid
        return result

    first = current()
    assert first["official"] and first["rulesRevision"] == market_watch.REVISION
    first["directions"].append("mutation")
    assert "mutation" not in current()["directions"]
    assert calls == ["old"]
    current(to_json(dict(old, summary="Обновление")))
    banks["sample"][1] = ["https://other.example.org"]
    assert not current()["official"]
    monkeypatch.setattr(market_watch, "REVISION", "next")
    assert current()["rulesRevision"] == "next"
    assert calls == ["old"] * 4
    assert to_json(old) == original
    for patch in shared.rule_labels.labels:
        assert not {"url", "title", "summary", "id", "model"}.intersection(
            json.loads(patch)
        )


def test_rule_cache_drops_stale_and_oversized_writes():
    cache = read_cache.RuleLabels(400)
    cache.get(b"ctx", b"key")
    cache.save(b"other", b"key", b"mismatch")
    cache.save(b"ctx", b"key", b"1" * 401)
    assert not cache.size
    cache.save(b"ctx", b"key", b"value")
    assert cache.get(b"ctx", b"key") == b"value" and cache.size <= cache.budget
    assert cache.get(b"ctx2", b"key") is None and cache.size == 0


@pytest.mark.parametrize("count", [0, 1, 1500])
def test_legacy_streamed_contract_survives_boundaries_and_escaping(count):
    rows = [article(i, summary='\\\n"Уточнение"') for i in range(count)]
    for fields in [None, {}, dict(today="2026-12-30", title="Все условия")]:
        parts = list(archive.fragments(iter(rows), fields=fields))
        decoded = json.loads(b"".join(parts))
        assert decoded == (dict(fields, news=rows) if fields is not None else rows)
        if count > 100:
            assert len(parts) > 3 and max(map(len, parts)) < 67000
    with pytest.raises(ValueError):
        list(archive.fragments([], fields={"news": []}))


def test_filtered_brief_includes_urgent_event_beyond_first_40(monkeypatch):
    monkeypatch.setattr(store, "now", lambda: NOW.isoformat())
    rows = [
        article(
            i,
            title=f"Итоги недели по банковским продуктам {i}",
            topic="market",
            rss=True,
            bank="tbank",
        )
        for i in range(70)
    ]
    notice = article(
        "later",
        title="С 31.12.2026 меняются комиссии за переводы",
        bank="tbank",
        url="https://www.tbank.ru/business/news/latest",
        date="2026-12-19T08:00:00+03:00",
    )
    rows.extend(
        [
            notice,
            dict(notice, id="copy"),
            dict(notice, id="expired", date="2026-11-01T00:00:00+03:00"),
        ]
    )
    result = archive.select(iter(rows), size=40, context={"sources": []})
    assert result["total"] == 73 and result["more"]
    assert len(result["highlights"]) == 5 and len(result["items"]) == 40
    assert not any(x["id"] == "later" for x in result["items"])
    pick = result["highlights"][0]
    assert (
        pick["id"] == "later"
        and pick["kind"] == "terms"
        and pick["effective"] == "2026-12-31"
    )
    assert all(x["id"] not in {"copy", "expired"} for x in result["highlights"])
    assert "highlights" not in archive.select(
        rows, size=20, after=result["more"], context={}
    )
    assert not archive.select(rows, size=1, context={}, bank="sber")["highlights"]
    assert not archive.select(rows, size=1, context={}, product="tax")["highlights"]
    assert (
        len(archive.select(rows, size=1, context={}, topic="tariff")["highlights"]) == 1
    )


def test_filtered_brief_preserves_a_saved_analyst_question(monkeypatch):
    from app import briefing

    monkeypatch.setattr(store, "now", lambda: NOW.isoformat())
    items = [
        article(i, title=f"Новость {i}", topic="market", rss=True) for i in range(9)
    ]
    target = list(briefing.stories({"news": items}, NOW.date()))[-1]
    notes = {
        briefing.fingerprint(target): dict(
            boost=70, question="Когда начнётся программа?"
        )
    }
    result = archive.select(items, size=4, context={"briefing": {"notes": notes}})
    assert result["highlights"][0]["question"] == "Когда начнётся программа?"
    assert result["highlights"][0]["id"] == "8"
    assert all("question" not in row for row in items)


def test_public_api_and_agent_keep_exact_totals_with_a_bounded_window():
    from app import exchange, research_tools

    rows = [article(i, bank="tbank", title=f"Событие {i}") for i in range(70)]
    with store.LOCK:
        s = store.load("news")
        s["news"] = rows
        store.commit(s)
    query = exchange.FeedQuery(topic="main", bank="tbank", limit=12, offset=55)
    result = exchange.stories(query)
    assert result.total == 70 and len(result.items) == 12 and result.next_offset == 67
    assert [r.id for r in result.items] == sorted(
        (r["id"] for r in rows), reverse=True
    )[55:67]
    end = exchange.stories(query.model_copy(update={"offset": 70}))
    assert end.total == 70 and not end.items and end.next_offset is None
    r = research_tools.execute(
        research_tools.Read(tool="news", question="Новости банков", banks=["tbank"])
    )
    assert r["count"] == 70 and len(r["items"]) == 12
    assert [v["title"] for v in r["items"]] == [v["title"] for v in rows[:12]]
    assert "70" in r["summary"]


def test_projection_needs_a_registry_and_does_not_hide_file_errors():
    from app import snapshots

    with pytest.raises(ValueError):
        snapshots.news_projection(lambda state: state["news"], "news")
