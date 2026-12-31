"""Render independent pages separately and do not lose JavaScript-only news."""

from types import SimpleNamespace

import httpx
import pytest

from app import browser, crawl, sources


def test_browser_disposes_driver_and_cookies_on_success_and_failure(monkeypatch):
    stopped = []
    calls = []

    def read(self, url, region, segment):
        assert self.manager is None
        assert not self.bank_client.cookies
        self.bank_client.cookies.set("region", region)
        calls.append((url, region, segment))
        self.manager = SimpleNamespace(stop=lambda: stopped.append(url))
        self.ctx, self.browser = object(), object()
        if region == "Москва":
            raise TimeoutError
        return region, url, {}

    monkeypatch.setattr(browser.Browser, "_visit", read)
    with browser.Browser(["example.org"]) as test:
        client = test.bank_client = httpx.Client()
        for page in ("first", "middle", "last"):
            url = "https://example.org/" + page
            if page == "middle":
                with pytest.raises(TimeoutError):
                    test.visit(url, "Москва")
            else:
                assert test.visit(url, "Омск", "ИП") == ("Омск", url, {})
            assert test.ctx is test.browser is test.manager is None
            assert not client.cookies
    assert stopped == [r[0] for r in calls] and len(stopped) == 3
    assert calls[-1][1:] == ("Омск", "ИП")
    assert client.is_closed


def listing(n, dated=True):
    time = '<time datetime="2026-12-30T12:00:00+03:00"></time>' if dated else ""
    return (
        "<main>Новости"
        + "".join(
            f'<a href="/novosti/rates-{i}"><h2>Изменение тарифов на оплату услуг для предпринимателей №{i}</h2>{time}</a>'
            for i in range(n)
        )
        + "</main>"
    ).encode()


@pytest.mark.parametrize(
    "num,dated,redirect,render",
    [
        (10, True, False, False),
        (9, True, False, True),
        (12, False, False, True),
        (10, True, True, True),
        (0, True, False, True),
    ],
)
def test_static_journal_keeps_its_own_fallback_and_separate_bank_press_centre(
    monkeypatch, num, dated, redirect, render
):
    journal = sources.PRESS["tbank"]
    business = sources.BUSINESS_NEWS["tbank"][0]
    seen = []

    def fetch(u, domains):
        if u == journal:
            return listing(num, dated), journal + "new/" if redirect else journal
        return listing(0), u

    def render_page(self, u, *args):
        seen.append(u)
        page = listing(11)
        if u == business:
            page = page.replace(b"/novosti/", b"/about/business/news/")
        return page, u, {}

    monkeypatch.setattr(crawl, "fetch", fetch)
    monkeypatch.setattr(crawl.Browser, "visit", render_page)
    monkeypatch.setattr(
        crawl,
        "inventory",
        lambda *args: [dict(url=u, kind="press") for u in [journal, business]],
    )
    result = crawl.collect("tbank", {}, lambda *args: pytest.fail("unexpected file"))
    assert seen == ([journal, business] if render else [business])
    first, second = result["attempts"]
    assert first["method"] == ("Chromium" if render else "HTTP")
    assert first["storyLinks"] == (max(num, 11) if render else num)
    assert second["storyLinks"] == 11 and second["method"] == "Chromium"
    assert not result["failed"] and len(result["press"]) == first["storyLinks"] + 11


def test_custom_sources_and_undated_links_never_disable_the_browser():
    u = sources.PRESS["tbank"]
    rows = {
        i: dict(date="2026-12-28", title="Заголовок", dateSource="card")
        for i in range(20)
    }
    assert not crawl.complete_newsroom("custom", u, u, rows)
    assert not crawl.complete_newsroom("tbank", u + "archive/", u + "archive/", rows)
    rows[0]["dateSource"] = "headline"
    assert not crawl.complete_newsroom("tbank", u, u, rows)


def test_step_updates_follow_real_transports_and_omit_credentials(monkeypatch):
    other = "https://example.org/novosti/"
    doc = "https://example.org/terms.pdf"

    def read(u, domains):
        if u == doc:
            raise ValueError("HTTP 503")
        return listing(2), u

    def render(self, u, *args):
        return ("", u, {u: b"%PDF-1.4"}) if u == doc else (listing(2), u, {})

    monkeypatch.setattr(crawl, "fetch", read)
    monkeypatch.setattr(crawl.Browser, "visit", render)
    log = []
    state = dict(
        sources=[
            dict(bank="demo", name="Demo", kind=k, url=u)
            for k, u in [("press", other), ("file", doc)]
        ]
    )
    result = crawl.collect(
        "demo", state, lambda *args: "Сохранён", on_step=lambda *args: log.append(args)
    )
    assert not result["failed"]
    assert log == [
        ("press", "HTTP"),
        ("press", "Chromium"),
        ("file", "HTTP"),
        ("file", "Chromium"),
    ]


def test_progress_storage_error_is_retriable_not_a_source_failure(monkeypatch):
    from app import collector, process_capture

    request = process_capture.request_for(
        "testing", "tbank", dict(sources=[], checks={}, news=[])
    )

    def broken(*args):
        raise RuntimeError("DB offline")

    monkeypatch.setattr(crawl, "fetch", lambda *args: pytest.fail("unexpected fetch"))
    with pytest.raises(RuntimeError, match="DB offline"):
        collector.acquire(request, lambda *a: None, on_step=broken)


@pytest.mark.parametrize(
    "delay,reason,retry",
    [
        (24, httpx.ConnectTimeout("connection"), False),
        (12, httpx.ReadTimeout("read"), False),
        (1, httpx.ConnectTimeout("connection"), True),
        (2, ValueError("HTTP 403"), False),
        (2, ValueError("HTTP 503"), True),
    ],
)
def test_preserve_short_retry_without_waiting_twice(monkeypatch, delay, reason, retry):
    calls = []

    def download(url, domains):
        calls.append(url)
        if len(calls) == 1:
            raise reason
        return b"ok", url

    ticks = iter([23, 23 + delay, 49])
    monkeypatch.setattr(
        crawl,
        "time",
        SimpleNamespace(monotonic=lambda: next(ticks), sleep=lambda t: None),
    )
    monkeypatch.setattr(crawl, "fetch", download)
    if retry:
        assert crawl.fetch_retry("first", []) == (b"ok", "first")
    else:
        with pytest.raises(type(reason)):
            crawl.fetch_retry("first", [])
    assert calls == ["first"] * (1 + int(retry))
    assert crawl.fetch_retry("second", []) == (b"ok", "second")


def test_do_not_read_or_render_refusal_body():
    class Denied(httpx.SyncByteStream):
        def __iter__(self):
            raise AssertionError("should not read an error page")

    def refusal(req):
        return httpx.Response(403, stream=Denied())

    req = SimpleNamespace(method="GET", url="https://tochka.com/test", headers={})
    route = SimpleNamespace(request=req, fulfill=lambda **kw: kw)
    with browser.Browser(["tochka.com"]) as b:
        b.bank_client = httpx.Client(transport=httpx.MockTransport(refusal))
        assert b.verified(route) == dict(status=403, body=b"")
        assert b.remaining == 2 * browser.MAX_BYTES


def test_limits_apply_to_combined_transfers_and_reset_on_next_page(monkeypatch):
    def content(req):
        return httpx.Response(200, content=b"12345")

    monkeypatch.setattr(browser, "MAX_BYTES", 5)
    req = SimpleNamespace(method="GET", url="https://tochka.com/test", headers={})
    route = SimpleNamespace(request=req, fulfill=lambda **kw: kw, abort=lambda: None)
    with browser.Browser(["tochka.com"]) as b:
        b.bank_client = httpx.Client(transport=httpx.MockTransport(content))
        assert all(b.verified(route)["status"] == 200 for _ in range(2))
        assert b.verified(route) is None and b.truncated
        b._begin_page()
        assert b.verified(route)["body"] == b"12345"
        b.deadline = 0
        assert b.verified(route) is None and b.truncated

        def fail(*args):
            b.truncated = True
            return "partial", req.url, {}

        monkeypatch.setattr(b, "_visit", fail)
        with pytest.raises(ValueError, match="лимит загрузки"):
            b.visit(req.url)
