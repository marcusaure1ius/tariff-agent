from datetime import datetime

import pytest

from app import crawl, market, observations, store

BEFORE = "2026-12-14T18:06:37+03:00"
NOW = "2026-12-18T06:04:00+03:00"
URL = "https://example.org/terms.pdf"


def row():
    return next(i for i in market.live_coverage(store.load()) if i["bank"] == "tochka")


def test_failed_attempts_do_not_refresh_prices_but_news_can_be_current(monkeypatch):
    monkeypatch.setattr(store, "now", lambda: NOW)
    market.save_check(
        "tochka",
        dict(count=1, logs=[], date=BEFORE, files=[dict(url=URL, observed=BEFORE)]),
    )
    for day in (15, 16, 17, 18):
        market.save_check(
            "tochka",
            dict(
                date=NOW.replace("-18T", f"-{day}T"),
                logs=[[URL, "HTTP 403"]],
                failed=[URL],
                count=0,
                skipped=1,
                pending=[("page", "https://example.org/rko", "РКО")],
                attempts=[
                    dict(url="https://example.org/news", kind="press", state="ok")
                ],
            ),
        )
    info = row()
    assert info["lastSuccess"] == BEFORE and info["date"] == NOW
    assert info["stale"] and not info["attemptStale"] and info["update"] == "failed"
    assert info["pending"] == 1 and info["errors"] == 1
    assert info["reasons"] == [dict(reason="HTTP 403", count=1)]
    assert info["freshness"]["news"]["lastSuccess"] == NOW
    assert info["freshness"]["tariffs"]["deferred"] == 1
    assert len(store.load()["check_history"]) == 5


def test_download_is_separate_from_parse_and_approval(monkeypatch):
    monkeypatch.setattr(store, "now", lambda: NOW)
    for _ in range(2):
        market.save_check(
            "tochka",
            dict(
                date=NOW,
                logs=[],
                count=1,
                files=[dict(url=URL, observed=NOW)],
                processingErrors=[[URL, "ValueError"]],
            ),
        )
    info = row()
    assert (
        not info["lastSuccess"]
        and info["update"] == "failed"
        and not info["lastVerified"]
    )
    assert info["parseErrors"] == 1 and info["errors"] == 0
    assert info["freshness"]["tariffs"]["lastReceived"] == NOW
    assert not market.digest(store.load(), datetime.fromisoformat(NOW))["comparisons"]


def test_partial_files_and_unchanged_rss_are_successful():
    data = dict(
        count=2,
        logs=[],
        date=NOW,
        files=[dict(url=URL), dict(url=URL + "2")],
        processingErrors=[[URL, "ParseError"]],
    )
    result = observations.update(data, {}, is_feed=False, tables=0)
    assert result["tariffs"]["status"] == "partial"
    assert result["tariffs"]["lastSuccess"] == NOW
    empty = dict(date=NOW, count=0, logs=[[URL, "Новых записей · 0"]])
    channel = observations.update(empty, {}, is_feed=True, tables=0)
    assert channel["news"]["status"] == "checked" and empty["lastSuccess"] == NOW
    assert channel["tariffs"]["lastSuccess"] is None


class FakeBrowser:
    def __init__(self, domains):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def visit(self, url, *args):
        return "", url, {}


def test_blank_and_blocked_html_cannot_be_successful_files(monkeypatch):
    monkeypatch.setattr(crawl, "Browser", FakeBrowser)
    monkeypatch.setattr(
        crawl, "fetch", lambda url, domains: (b"<html><script>1</script></html>", url)
    )
    result = crawl.collect(
        "demo",
        {
            "sources": [
                dict(bank="demo", name="Demo", kind=k, url=u)
                for k, u in (("file", URL), ("page", "https://example.org/"))
            ]
        },
        lambda *args: pytest.fail("bad PDF"),
    )
    assert result["count"] == 0 and len(result["failed"]) == 2 and not result["skipped"]
    assert {x["state"] for x in result["attempts"]} == {"error"}


def test_direct_file_keeps_scope_and_disabled_links_are_not_attempts(monkeypatch):
    monkeypatch.setattr(crawl, "Browser", FakeBrowser)
    monkeypatch.setattr(crawl, "fetch", lambda url, domains: (b"%PDF-test", url))
    monkeypatch.setenv("CRAWL_FILES", "1")
    scopes = []

    def save(*args, **kw):
        scopes.append(kw)
        return "OK"

    configured = [
        dict(bank="demo", name="Demo", kind="file", url=URL, region=r)
        for r in ("Москва", "Казань")
    ]
    result = crawl.collect(
        "demo", {"sources": [*configured, dict(configured[0], url=URL + "2")]}, save
    )
    assert scopes == [{"region": "Москва"}, {"region": "Казань"}]
    assert result["count"] == 2 and result["skipped"] == 1 and not result["failed"]
    result["date"] = NOW
    observations.update(result, {}, is_feed=False, tables=0)
    assert result["attempted"] == 2 and result["freshness"]["tariffs"]["deferred"] == 1


def test_legacy_and_scoped_html_tables_can_coexist():
    table = "Ведение счёта 490 руб."
    market.save_check(
        "tochka",
        dict(
            date=NOW,
            count=0,
            tables=[[URL, 0, table]],
            scopedTables=[[URL, 0, table, "Казань", "ИП"]],
            logs=[],
        ),
    )
    state = store.load()
    assert len(state["docs"]) == 2
    assert {i["profile"].get("region") for i in state["docs"]} == {None, "Казань"}
    assert row()["lastSuccess"] == NOW


def test_browser_reports_category_without_disclosing_request_contents():
    from app import collect

    assert (
        collect.error_text(
            collect.BrowserError("net::ERR_FAILED https://example.org/?query=sensitive")
        )
        == "Браузер не открыл страницу · ERR_FAILED"
    )
    assert "время" in collect.error_text(
        collect.BrowserTimeout("url with private request info")
    )


def test_distinct_failures_and_no_assumption_about_unfamiliar_status():
    from app import observations

    expected = {
        "HTTP 403": "access",
        "HTTP 404": "notFound",
        "HTTP 429": "limit",
        "Тайм-аут": "timeout",
        "HTTP 498": "transport",
        "На странице нет доступного текста · Истекло время ожидания": "emptyPage",
        "HTTP 403 · На странице нет доступного текста": "access",
        "На странице нет доступного текста · Chromium HTTP 403": "access",
        "Не подтверждён сертификат": "certificate",
        "Слишком много перенаправлений": "redirect",
    }
    for reason, key in expected.items():
        assert observations.failure_cause(dict(state="error", reason=reason)) == key
    for reason, key in (
        ("ZIP", "zip"),
        ("DOC старого формата", "legacy"),
        ("Некорректный формат", "parse"),
    ):
        assert (
            observations.failure_cause(dict(url="", state="parse_error", reason=reason))
            == key
        )
    assert observations.failure_cause(dict(state="deferred", reason="HTTP 403")) is None


def test_follow_up_counts_old_requests_not_successes_and_preserves_queue_on_failure():
    prior = dict(
        pending=[("file", u, "") for u in ("a", "b", "c", "d")],
        regionalLinks={"a": [dict(region="Омск")]},
    )
    interrupted = dict(count=0, failed=[URL], date=NOW)
    observations.update(interrupted, prior, is_feed=False, tables=0)
    assert interrupted["pending"] == prior["pending"]
    assert interrupted["regionalLinks"] == prior["regionalLinks"]
    assert interrupted["followUp"]["retained"] == 4
    assert interrupted["freshness"]["tariffs"]["errors"] == 1
    assert interrupted["freshness"]["tariffs"]["deferred"] == 4
    result = dict(
        count=1,
        pending=[("file", "c", ""), ("file", "z", "")],
        date=NOW,
        attempts=[
            dict(kind="file", url="a", state="ok"),
            dict(kind="file", url="b", state="error"),
            dict(kind="file", url="b", state="error", region="Уфа"),
        ],
    )
    observations.update(result, prior, is_feed=False, tables=0)
    assert result["followUp"] == dict(
        previous=4, requested=2, retained=1, removed=1, added=1, waiting=2
    )


@pytest.mark.parametrize(
    "first, rendered, expected",
    [([], [], 0), ([], [1], 1), ([1], [1], 1), ([1], [2], 2)],
)
def test_press_article_count_is_per_page_across_both_transports(
    monkeypatch, first, rendered, expected
):
    def listing(numbers):
        return (
            "<main>Пресс-центр"
            + "".join(
                f'<a href="/news/{n}">Изменения в тарифах на ведение счёта для малого бизнеса {n}</a>'
                for n in numbers
            )
            + "</main>"
        )

    url = "https://example.org/news/"
    monkeypatch.setattr(crawl, "fetch", lambda u, d: (listing(first).encode(), u))
    monkeypatch.setattr(
        crawl.Browser, "visit", lambda self, u, *a: (listing(rendered), u, {})
    )
    state = dict(sources=[dict(bank="demo", name="Demo", kind="press", url=url)])
    data = crawl.collect("demo", state, lambda *args: pytest.fail("file"))
    assert len(data["press"]) == expected
    assert not data["failed"]
    [attempt] = data["attempts"]
    assert attempt["storyLinks"] == expected
    assert attempt["state"] == "ok"
    data.update(date=NOW, pressCount=expected, attempts=[dict(attempt, at=NOW)])
    previous = dict(freshness={"news": dict(lastSuccess=BEFORE)})
    result = observations.update(data, previous, is_feed=False, tables=0)["news"]
    assert result["status"] == ("checked" if expected else "empty")
    assert result["lastSuccess"] == (NOW if expected else BEFORE)
    assert result.get("withoutArticles", 0) == int(not expected)
    assert not result["errors"]


def test_navigation_cannot_make_an_empty_press_page_fresh():
    from app import desk

    data = dict(
        date=NOW,
        count=0,
        pressCount=17,
        attempts=[
            dict(
                url="https://example.org/press", kind="press", state="ok", storyLinks=0
            ),
        ],
    )
    previous = dict(freshness={"news": dict(lastSuccess=BEFORE)})

    def check():
        observations.update(data, previous, is_feed=False, tables=0)
        return desk.channel(
            dict(checks=dict(demo=data)), ["demo"], "news", datetime.fromisoformat(NOW)
        )

    result = check()
    assert result["fresh"] == 0 and result["rows"][0]["lastSuccess"] == BEFORE
    assert result["withoutArticles"] == 1 and result["errors"] == 0
    data["attempts"].append(
        dict(
            url="https://example.org/business/news",
            kind="press",
            state="ok",
            storyLinks=1,
            at=NOW,
        )
    )
    result = check()
    assert result["fresh"] == result["partial"] == result["withoutArticles"] == 1
    assert (
        result["rows"][0]["withoutArticles"] == 1
        and result["rows"][0]["lastSuccess"] == NOW
    )
