"""One document attempt has a single outcome even after a second transport."""

import socket
from types import SimpleNamespace

import httpx
import pytest

from app import browser, collect, crawl, observations

URL = "https://example.org/tariff.pdf"


def simulate(monkeypatch, exc, fallback):
    profile = dict(bank="demo", name="Demo", kind="file", url=URL)

    def direct(*_):
        raise exc

    def visit(*_):
        if isinstance(fallback, Exception):
            raise fallback
        return "", URL, fallback

    monkeypatch.setattr(crawl, "fetch_retry", direct)
    monkeypatch.setattr(crawl.Browser, "visit", visit)
    result = crawl.collect("demo", dict(sources=[profile]), lambda *_: "Получен файл")
    result["date"] = "2026-12-30T12:00:00+03:00"
    (item,) = observations.sources(result, False)
    assert result["logs"] == [[URL, item["reason"]]]
    assert len(result["attempts"]) == 1
    return item, result


@pytest.mark.parametrize(
    "direct,fallback,summary,code",
    [
        (ValueError("HTTP 404"), {}, "HTTP 404. Браузер · Нет документа", "notFound"),
        (
            httpx.ReadTimeout("secret"),
            ValueError("Chromium HTTP 429"),
            "Тайм-аут. Браузер · HTTP 429",
            "limit",
        ),
        (
            ValueError("HTTP 503"),
            ValueError("Проверка браузера на сайте"),
            "HTTP 503. Браузер · Проверка браузера на сайте",
            "access",
        ),
        (
            socket.gaierror("secret"),
            httpx.ConnectError("secret"),
            "Не удалось определить сетевой адрес сайта. Браузер · Не удалось установить соединение с сайтом",
            "network",
        ),
        (
            ValueError("HTTP 502"),
            ValueError("Chromium HTTP 502"),
            "HTTP 502. Браузер · HTTP 502",
            "server",
        ),
        (
            ValueError("Превышен лимит загрузки"),
            ValueError("Превышен лимит вложений страницы"),
            "Превышен лимит загрузки. Браузер · Превышен лимит вложений страницы",
            "downloadLimit",
        ),
        (
            ValueError("Вместо документа получен ответ другого формата"),
            {},
            "Вместо документа получен ответ другого формата. Браузер · Нет документа",
            "responseFormat",
        ),
        (
            ValueError("https://example.org/?key=secret"),
            ValueError("Chromium HTTP 403 secret"),
            "Не удалось прочитать файл. Браузер · Не удалось прочитать файл",
            "transport",
        ),
        (
            TimeoutError(),
            browser.Error("browser secret net::ERR_CERT_INVALID"),
            "Тайм-аут. Браузер · Браузер не открыл страницу · ERR_CERT_INVALID",
            "certificate",
        ),
    ],
)
def test_record_both_causes_without_duplicate_failure(
    monkeypatch, direct, fallback, summary, code
):
    item, result = simulate(monkeypatch, direct, fallback)
    assert item["state"] == "error" and item["method"] == "HTTP + Chromium"
    assert item["reason"] == "Прямой запрос · " + summary and "secret" not in str(
        result
    )
    assert result["failed"] == [URL]
    (reason,) = observations.causes({"attempts": [item]}, "tariffs")
    assert reason["count"] == 1 and reason["code"] == code


def test_successful_fallback_not_counted_as_failure(monkeypatch):
    row, result = simulate(monkeypatch, ValueError("HTTP 503"), {URL: b"%PDF-a"})
    assert row["method"] == "Chromium" and row["state"] == "ok"
    assert row["reason"] == "Прямой запрос · HTTP 503. Браузер · Получен файл"
    assert observations.failure_cause(row) is None
    assert not result["failed"] and result["count"] == 1


def request(*, top=True, navigation=True):
    return SimpleNamespace(
        request=SimpleNamespace(
            method="GET",
            url=URL,
            headers={},
            frame=SimpleNamespace(parent_frame=None if top else "frame"),
            is_navigation_request=lambda: navigation,
        ),
        abort=lambda: False,
        fulfill=lambda **kw: kw,
    )


def run_with_failure(monkeypatch, b, exc, **scope):
    def handle(_):
        if isinstance(exc, httpx.Response):
            return exc
        raise exc

    b.bank_client = httpx.Client(transport=httpx.MockTransport(handle))

    def visit(*_):
        assert b.verified(request(**scope)) is False
        raise browser.Error("net::ERR_FAILED")

    monkeypatch.setattr(b, "_visit", visit)
    with pytest.raises((ValueError, TimeoutError, browser.Error)) as err:
        b.visit(URL)
    return err.value


@pytest.mark.parametrize(
    "failure,cause,delayed",
    [
        (httpx.ConnectError("CERTIFICATE_VERIFY_FAILED secret"), "certificate", False),
        (httpx.ConnectTimeout("secret"), "timeout", True),
        (httpx.ReadTimeout("secret"), "timeout", True),
        (httpx.RemoteProtocolError("secret"), "network", False),
        (
            httpx.Response(302, headers={"Location": "https://other.invalid/?secret"}),
            "redirectOrigin",
            False,
        ),
    ],
)
def test_route_abort_preserves_only_safe_reason(monkeypatch, failure, cause, delayed):
    with browser.Browser(["example.org"]) as b:
        error = run_with_failure(monkeypatch, b, failure)
        assert crawl.timed_out(error) == delayed
        assert "secret" not in str(error)
        assert (
            observations.failure_cause(
                dict(state="error", reason=collect.document_error(error))
            )
            == cause
        )
        assert b.navigation_failure is None


@pytest.mark.parametrize("params", [dict(top=False), dict(navigation=False)])
def test_failed_script_or_frame_cannot_replace_main_error(monkeypatch, params):
    with browser.Browser(["example.org"]) as b:
        e = run_with_failure(monkeypatch, b, httpx.ConnectTimeout("secret"), **params)
        assert isinstance(e, browser.Error)
        assert b.navigation_failure is None


def test_new_page_clears_navigation_failure(monkeypatch):
    with browser.Browser(["example.org"]) as b:
        b.navigation_failure = TimeoutError()

        def visit(*_):
            raise browser.Error("net::ERR_FAILED")

        monkeypatch.setattr(b, "_visit", visit)
        with pytest.raises(browser.Error):
            b.visit(URL)
