import ssl
from types import SimpleNamespace

import httpx
import pytest

from app import bank_tls, browser, collect


def test_scoped_tls_and_redirects(monkeypatch, tmp_path):
    monkeypatch.delenv("RADAR_BANK_TLS", raising=False)
    assert not bank_tls.enabled_for("https://sberbank.ru")
    monkeypatch.setenv("RADAR_BANK_TLS", "1")
    assert bank_tls.enabled_for("https://www.sberbank.ru/news")
    for u in (
        "http://sberbank.ru",
        "https://bad-sberbank.ru/",
        "https://sberbank.ru.example.net",
        "https://example.net",
        "https://key@sberbank.ru",
        "https://tochka.com:8080/",
    ):
        assert not bank_tls.enabled_for(u)
    assert bank_tls.context(True).verify_mode == ssl.CERT_REQUIRED
    assert bank_tls.context(True).check_hostname
    assert bank_tls.context(True) is not bank_tls.context(False)
    bad = tmp_path / "bad.crt"
    bad.write_text(bank_tls.ROOT.read_text() * 2)
    monkeypatch.setattr(bank_tls, "ROOT", bad)
    with pytest.raises(ValueError):
        bank_tls.checked_root()


def test_browser_verified_download_limits(monkeypatch):
    monkeypatch.setattr(browser, "public", lambda u: None)
    request = SimpleNamespace(
        method="GET",
        url="https://tochka.com/test",
        headers={"Authorization": "fake", "Accept": "text/plain"},
    )
    response_headers = {"Content-Type": "text/plain", "Set-Cookie": "hidden"}

    def handle(req):
        assert "Authorization" not in req.headers
        return httpx.Response(200, content=b"tested text", headers=response_headers)

    route = SimpleNamespace(
        request=request, abort=lambda: None, fulfill=lambda **kwargs: kwargs
    )
    with browser.Browser(["tochka.com"]) as b:
        b.bank_client = httpx.Client(transport=httpx.MockTransport(handle))
        res = b.verified(route)
        assert res["body"] == b"tested text"
        assert res["headers"] == {"content-type": "text/plain"}
        monkeypatch.setattr(browser, "MAX_BYTES", 2)
        assert b.verified(route) is None
    with browser.Browser(["tochka.com"]) as b:
        b.bank_client = httpx.Client(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    302, headers={"Location": "http://127.0.0.1"}
                )
            )
        )
        assert b.verified(route) is None
    assert "сертификат" in collect.error_text(
        httpx.ConnectError("CERTIFICATE_VERIFY_FAILED")
    )
