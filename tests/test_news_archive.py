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
