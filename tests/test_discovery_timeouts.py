"""Retry slow discoveries without blocking the primary registry indefinitely."""

from collections import Counter

import httpx
import pytest

from app import crawl, observations

ROOT = "https://bank.example/"
OTHER = "https://docs.bank.example/"


def test_pause_is_local_to_host_and_queue_and_keeps_registered_urls():
    direct = ROOT + "direct.pdf"
    carry = ROOT + "from-last-pass.pdf"
    limits = crawl.DiscoveryTimeouts(
        [dict(url=direct)], [("file", carry, ""), ("file", "https://[", "")]
    )
    for i in range(3):
        assert not limits.postpone("file", ROOT + str(i))
        limits.finish("file", ROOT + str(i), True)
    assert not limits.postpone("file", direct)
    assert not limits.postpone("page", ROOT + "terms")
    assert not limits.postpone("file", OTHER + "terms.pdf")
    assert limits.postpone("file", ROOT + "extra.pdf")
    # An older queued document gets a turn even behind three higher priorities.
    assert not limits.postpone("file", carry)
    limits.finish("file", carry, True)
    assert limits.postpone("file", ROOT + "again.pdf")
    limits.finish("file", direct, False)
    assert not limits.postpone("file", ROOT + "last.pdf")


def crawl_case(monkeypatch, pending, *, interrupt=None, kind="file"):
    suffix = ".pdf" if kind == "file" else "/"
    direct = ROOT + "mandatory" + suffix
    calls = []

    def http(u, domains):
        calls.append(u)
        if u.startswith(OTHER):
            return (b"%PDF-1.7" if kind == "file" else b"<p>ready</p>"), u
        if u == ROOT + "2" + suffix and interrupt == "http":
            raise ValueError("HTTP 404")
        raise httpx.ReadTimeout("test")

    def fallback(browser, u, *args):
        if u == ROOT + "2" + suffix:
            if interrupt == "browser":
                raise ValueError("content rejected")
            if interrupt == "success":
                return (
                    ("", u, {u: b"%PDF-1.7"})
                    if kind == "file"
                    else ("<p>ok</p>", u, {})
                )
        raise crawl.BrowserTimeout("test")

    monkeypatch.setattr(crawl, "fetch_retry", http)
    monkeypatch.setattr(crawl.Browser, "visit", fallback)
    monkeypatch.setenv("CRAWL_PAGES", "12")
    monkeypatch.setenv("CRAWL_FILES", "16")
    state = dict(
        sources=[dict(bank="demo", name="demo", url=direct, kind=kind)],
        checks={"demo": dict(pending=pending)},
    )
    r = crawl.collect("demo", state, lambda *a: "Сохранён")
    assert direct in calls
    r["date"] = "2026-12-30T13:00:00+03:00"
    observations.update(r, state["checks"]["demo"], is_feed=False, tables=0)
    return calls, r


@pytest.mark.parametrize("kind,suffix", [("file", ".pdf"), ("terms", "/")])
def test_repeated_timeouts_reduce_optional_requests_and_rotate_the_queue(
    monkeypatch, kind, suffix
):
    pending = [[kind, ROOT + str(i) + suffix, "Тарифы"] for i in range(8)]
    pending.append([kind, OTHER + "ok" + suffix, "Сборник"])
    calls, first = crawl_case(monkeypatch, pending, kind=kind)
    assert len(calls) == 5 and len(set(calls)) == 5
    assert first["skipped"] == 5
    assert len(first["failed"]) == 4
    assert first["pending"] == pending[3:8]
    assert first["followUp"]["requested"] == 4
    assert first["followUp"]["retained"] == 5
    assert first["timeoutDeferred"] == [x[1] for x in first["pending"]]
    assert Counter(a["state"] for a in first["attempts"]) == dict(
        ok=1, deferred=5, error=4
    )
    for a in first["attempts"]:
        if a["state"] == "deferred":
            assert a["url"] not in calls and "трёх тайм-аутов" in a["reason"]
    _, second = crawl_case(monkeypatch, first["pending"], kind=kind)
    assert second["pending"] == pending[6:8]
    assert second["followUp"]["requested"] == 3
    _, third = crawl_case(monkeypatch, second["pending"], kind=kind)
    assert not third["timeoutDeferred"] and not third["pending"]


@pytest.mark.parametrize("interrupt", ["http", "browser", "success"])
@pytest.mark.parametrize("kind,suffix", [("file", ".pdf"), ("terms", "/")])
def test_http_status_other_error_and_browser_recovery_break_streak(
    monkeypatch, interrupt, kind, suffix
):
    pending = [[kind, ROOT + str(i) + suffix, "Тарифы"] for i in range(5)]
    calls, first = crawl_case(monkeypatch, pending, interrupt=interrupt, kind=kind)
    assert len(calls) == 6
    assert not first["timeoutDeferred"]
    assert not first["pending"]


def test_link_budget_and_timeout_are_distinct(monkeypatch):
    pending = [["file", ROOT + str(i) + ".pdf", "Тарифы"] for i in range(22)]
    calls, first = crawl_case(monkeypatch, pending)
    assert len(calls) == 4
    assert len(first["timeoutDeferred"]) == 12
    assert first["skipped"] == 19
    attempts = {a["url"]: a for a in first["attempts"]}
    assert "тайм-аутов" in attempts[pending[3][1]]["reason"]
    assert "лимит ссылок" in attempts[pending[-1][1]]["reason"]
