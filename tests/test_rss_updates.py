"""RSS capture, review, duplicate handling and read receipts on a stable URL."""

from copy import deepcopy
from datetime import datetime
from xml.sax.saxutils import escape

import pytest
from pydantic import ValidationError

from app import (
    collect,
    collector,
    feed,
    inbox,
    jobs,
    main,
    process_capture,
    publications,
    rss_updates,
    store,
)
from app.capture_contract import Check, Request

SOURCE = "ТАСС"
FEED = "https://tass.ru/rss/v2.xml"
URL = "https://tass.ru/ekonomika/100"
TITLE = "ЦБ изменил комиссии за переводы бизнеса в цифровых рублях"
PUB = "Mon, 28 Dec 2026 09:00:00 GMT"
FIRST = "2026-12-28T13:10:00+03:00"
EDIT = "2026-12-30T14:05:00+03:00"


def entry(title=TITLE, text="В январе", url=URL, published=PUB):
    date = f"<pubDate>{published}</pubDate>" if published else ""
    return (
        f"<item><title>{escape(title)}</title><link>{escape(url)}</link>"
        f"<description>{escape(text)}</description>{date}</item>"
    )


def listing(*items):
    return (
        '<rss version="2.0"><channel>' + "".join(items) + "</channel></rss>"
    ).encode()


def collected(monkeypatch, job, *items):
    def fetch(url, domains):
        assert url == FEED and domains == ["tass.ru"]
        return listing(*items), url

    monkeypatch.setattr(collect, "fetch", fetch)
    monkeypatch.setattr(
        collect, "classify", lambda *_: pytest.fail("No model in collector")
    )
    req = process_capture.request_for(job, SOURCE, store.load())
    report = collector.acquire(
        Request.model_validate_json(req.model_dump_json()),
        lambda *_: pytest.fail("No materials"),
    )
    return Check.model_validate_json(report.model_dump_json()).matches(req)


def save(result):
    return process_capture.project(result, lambda *_: pytest.fail("No files"))


def alert(state):
    rows = list(inbox.public_changes(state))
    assert len(rows) == 1 and rows[0]["kind"] == "market"
    return rows[0]


def test_rss_correction_roundtrip_in_place_with_single_new_inbox_event(monkeypatch):
    first = collected(monkeypatch, "1", entry(url=URL + "?utm_source=old"))
    assert first.report["count"] == 1 and save(first) == 0
    initial = store.load()
    old = initial["news"][0]
    seen = alert(initial)
    second = collected(
        monkeypatch,
        "2",
        entry(
            title=TITLE + " с 1 февраля",
            text="Новые сроки",
            url=URL + "/?utm_source=new#here",
            published="Tue, 29 Dec 2026 12:00:00 GMT",
        ),
    )
    report = second.report
    assert report["count"] == 0
    assert report["rssWindow"] == dict(
        examined=1, new=0, changed=1, dated=0, unchanged=0, skipped=0
    )
    assert report["press"][0]["rssPrior"] == rss_updates.version(old)
    assert save(second) == 0 and save(second) == 0
    state = store.load()
    assert not state["history"] and not state["docs"]
    assert len(state["news"]) == 1 and len(state["check_history"]) == 2
    n = state["news"][0]
    for key in ("id", "url", "source", "observed", "date"):
        assert old[key] == n[key]
    assert "rssPrior" not in n and not n.get("duplicate")
    assert n["novelty"] == "update" and n["title"].endswith("с 1 февраля")
    assert n["rssEdit"] == dict(
        number=1,
        at=state["checks"][SOURCE]["date"],
        title=old["title"],
        summary=old["summary"],
    )
    note = alert(state)
    assert note["id"] != seen["id"] and note["article"] == seen["article"]
    assert note["title"].startswith("Уточнение · ") and note["at"] == inbox.moment(
        n["rssEdit"]["at"]
    )
    assert main.check_history(SOURCE, True)[0]["rssWindow"] == report["rssWindow"]
    again = collected(
        monkeypatch, "3", entry(title=TITLE + " с 1 февраля", text="Новые сроки")
    )
    assert again.report["rssWindow"]["unchanged"] == 1 and not again.report["press"]
    assert save(again) == 0
    assert store.load()["news"] == state["news"] and alert(store.load()) == note


def test_no_false_notifications_on_moving_dates_html_and_campaign_links(monkeypatch):
    save(collected(monkeypatch, "start", entry()))
    stable = alert(store.load())
    same = collected(
        monkeypatch,
        "same",
        entry(
            title=TITLE.upper(),
            text="<p>В   январе</p>",
            url=URL + "/?utm_medium=rss#title",
            published="Tue, 29 Dec 2026 11:00:00 GMT",
        ),
        entry(text="Тираж", url=URL + "#other"),
        entry(title=""),
        entry(url="https://another.ru/path"),
        entry(url="https://tass.ru:9000/fake"),
        entry(url="https://tass.ru:wrong-port/skip"),
        entry(url="https://tass.ru/ekonomika/new", title="Погода"),
    )
    c = same.report["rssWindow"]
    assert c == dict(examined=7, new=1, changed=0, dated=0, unchanged=1, skipped=5)
    assert sum(v for k, v in c.items() if k != "examined") == c["examined"]
    save(same)
    assert stable == alert(store.load())


def test_deck_change_without_date_then_silent_date_repair(monkeypatch):
    save(collected(monkeypatch, "a", entry(published=None)))
    initial = store.load()
    assert initial["news"][0]["undated"]
    save(collected(monkeypatch, "b", entry(text="В марте", published=None)))
    second = store.load()
    correction = alert(second)
    assert correction["id"] != alert(initial)["id"]
    assert correction["published"] is None
    row = second["news"][0]
    assert row["rssEdit"]["summary"] == "В январе" and row["summary"] == "В марте"
    date = collected(monkeypatch, "date", entry(text="В марте"))
    assert (
        date.report["rssWindow"]["dated"] == 1
        and not date.report["rssWindow"]["changed"]
    )
    save(date)
    result = store.load()
    assert not result["news"][0]["undated"] and result["news"][0]["dateSource"] == "rss"
    assert alert(result)["id"] == correction["id"] and alert(result)["published"]
    missing = collected(monkeypatch, "later", entry(text="В марте", published=None))
    assert not missing.report["press"] and missing.report["rssWindow"]["unchanged"] == 1
    save(missing)
    assert result["news"] == store.load()["news"]


def test_bad_window_does_not_advance_success(monkeypatch):
    save(collected(monkeypatch, "valid", entry()))
    old = store.load()["checks"][SOURCE]
    bad = collected(
        monkeypatch,
        "unreadable",
        entry(url="https://external.example/item"),
        entry(title=""),
    )
    assert bad.report["failed"] == [FEED] and "rssWindow" not in bad.report
    assert save(bad) == 1
    new = store.load()["checks"][SOURCE]
    assert new["freshness"]["news"]["status"] == "failed"
    assert new["lastSuccess"] == old["lastSuccess"]


def test_old_collector_request_and_per_source_fingerprints(monkeypatch):
    save(collected(monkeypatch, "start", entry()))
    s = store.load()
    request = process_capture.request_for("u", SOURCE, s)
    assert len(request.known_rss) == 1
    assert TITLE not in request.model_dump_json()
    assert not process_capture.request_for("v", "Ведомости", s).known_rss
    assert not process_capture.request_for("w", "sber", s).known_rss
    old = Request.model_validate(request.model_dump(exclude={"known_rss"}))
    assert old.id == request.id
    assert not collector.acquire(old, lambda *_: None).report["press"]
    with pytest.raises(ValidationError):
        Request.model_validate(dict(old.model_dump(), known_rss={"url": "title"}))


def article(**kwargs):
    return dict(
        dict(
            title=TITLE,
            source=SOURCE,
            rss=True,
            url=URL,
            summary="В январе",
            date=FIRST,
        ),
        **kwargs,
    )


def test_correction_with_matching_prior_only_and_no_stale_classification():
    s = dict(news=[], sources=[])
    feed.merge(s, [article()], at=FIRST)
    row = s["news"][0]
    row.update(
        model="Jev",
        bank="alfa",
        confidence=0.98,
        rawTopic="market",
        topic="market",
        duplicate="old",
    )
    original = deepcopy(row)
    patch = article(
        title="Сбер запустил сервис для ИП", rssPrior=rss_updates.version(row)
    )
    for altered in (
        dict(source="Другой"),
        dict(rss=False),
        dict(rssPrior="0" * 64),
        dict(url=URL + "?id=123"),
        dict(title=""),
    ):
        feed.merge(s, [dict(patch, **altered)], at=EDIT)
        assert s["news"] == [original]
    feed.merge(s, [patch], at=EDIT)
    assert row["title"] == patch["title"] and row.get("bank") != "alfa"
    assert not {"confidence", "rawTopic", "duplicate"} & row.keys()
    assert row["model"] != "Jev" and row["rssEdit"]["number"] == 1
    assert publications.release_time(row) == datetime.fromisoformat(EDIT)
    feed.merge(s, [dict(patch, title="Устаревшее исправление")], at=EDIT)
    assert row["title"] == patch["title"] and row["rssEdit"]["number"] == 1
    other = dict(news=[], sources=[])
    feed.merge(other, [article(bank="sber", rss=False)], at=FIRST)
    official = deepcopy(other["news"])
    feed.merge(other, [patch], at=EDIT)
    assert other["news"] == official


def test_when_original_changes_topic_the_other_report_remains_visible():
    s = dict(news=[], sources=[])
    feed.merge(s, [article(), article(url=URL + "b"), article(url=URL + "c")], at=FIRST)
    row, left, right = s["news"]
    assert left["duplicate"] == right["duplicate"] == row["url"]
    feed.merge(
        s,
        [article(summary="Обновлённое сообщение", rssPrior=rss_updates.version(row))],
        at=EDIT,
    )
    assert (
        not row.get("duplicate")
        and left["duplicate"] == right["duplicate"] == row["url"]
    )
    feed.merge(
        s,
        [
            article(
                title="Руководство представило обзор", rssPrior=rss_updates.version(row)
            )
        ],
        at=EDIT,
    )
    assert not left.get("duplicate") and right["duplicate"] == left["url"]
    assert len(s["news"]) == 3 and row["rssEdit"]["number"] == 2
    feed.merge(s, [article(rssPrior=rss_updates.version(row))], at=EDIT)
    assert row["duplicate"] == left["url"] and not left.get("duplicate")


def test_article_date_cannot_invent_an_rss_edit(monkeypatch):
    save(collected(monkeypatch, "1", entry(published=None)))
    publications.apply_updates(
        {URL: dict(date=FIRST, undated=False, title="Версия на сайте", summary="Сайт")}
    )
    n = store.load()["news"][0]
    assert n["title"] == TITLE and n["summary"] == "В январе" and not n["undated"]
    assert not collected(monkeypatch, "2", entry(published=None)).report["press"]


def test_background_classifier_never_overwrites_correction(monkeypatch):
    save(collected(monkeypatch, "1", entry()))

    def in_flight(n, banks):
        save(collected(monkeypatch, "2", entry(text="Февраль")))
        return {"model": "Jev", "meaning": "Устарело"}

    monkeypatch.setattr(feed, "classify", in_flight)
    assert feed.enrich() == 0
    row = store.load()["news"][0]
    assert (
        row["summary"] == "Февраль"
        and row["model"] != "Jev"
        and row.get("meaning") != "Устарело"
    )


def test_legacy_runner_skips_classification_when_only_date_or_whitespace_changed(
    monkeypatch,
):
    counter = []
    monkeypatch.setattr(
        collect, "classify", lambda text: counter.append(text) or ("product", "Clef")
    )
    for body in (
        entry(published=None),
        entry(),
        entry(title=TITLE.upper()),
        entry(text="С 1 марта"),
    ):
        monkeypatch.setattr(collect, "fetch", lambda *_: (listing(body), FEED))
        assert jobs.run_one(SOURCE) == 0
    assert len(counter) == 2
    (n,) = store.load()["news"]
    assert n["summary"] == "С 1 марта" and n["rssEdit"]["number"] == 1


def sequence(start, end):
    return [
        entry(title="Запись " + str(i), url=URL + "/" + str(i))
        for i in range(start, end)
    ]


def test_repeat_finds_every_new_link_past_sixty_but_doesnt_import_older_tail(
    monkeypatch,
):
    first = collected(monkeypatch, "one", *sequence(103, 303))
    assert first.report["count"] == 60
    save(first)
    next_read = collected(monkeypatch, "two", *sequence(0, 200))
    assert next_read.report["rssWindow"] == dict(
        examined=163, new=103, changed=0, dated=0, unchanged=60, skipped=0
    )
    save(next_read)
    assert len(store.load()["news"]) == 163
    assert collected(monkeypatch, "three", *sequence(0, 200)).report["press"] == []


@pytest.mark.parametrize("size", [100, 500])
def test_disjoint_list_warns_and_bounds_work_and_never_counts_unavailable_items(
    monkeypatch, size
):
    save(collected(monkeypatch, "one", *sequence(1000, 1060)))
    outcome = collected(monkeypatch, "two", *sequence(0, size))
    stats = outcome.report["rssWindow"]
    assert stats["noOverlap"]
    assert bool(stats.get("limited")) == (size > collect.RSS_LIMIT)
    assert stats["examined"] == stats["new"] == min(size, collect.RSS_LIMIT)
    assert not stats["skipped"] and "возможен пропуск" in outcome.report["logs"][0][1]
    save(outcome)
    last = store.load()["checks"][SOURCE]
    assert last["freshness"]["news"]["status"] == "checked"
    assert main.check_history(SOURCE, True)[0]["rssWindow"]["noOverlap"]
    repeat = collected(monkeypatch, "three", *sequence(0, size))
    assert (
        not repeat.report["rssWindow"].get("noOverlap") and not repeat.report["press"]
    )


def test_pinned_header_does_not_hide_the_end_of_a_rotated_feed(monkeypatch):
    save(collected(monkeypatch, "one", entry(), *sequence(301, 401)))
    outcome = collected(monkeypatch, "two", entry(), *sequence(0, 89))
    stats = outcome.report["rssWindow"]
    assert stats["examined"] == 90 and stats["new"] == 89 and stats["unchanged"] == 1
    assert not stats.get("noOverlap")
