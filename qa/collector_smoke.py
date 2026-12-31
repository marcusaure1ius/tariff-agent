"""Real Chromium, synthetic website and no outbound bank requests."""

import os
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx

from app import browser

HOST = "bank.example.org"
SITE = "https://" + HOST
FILE = b"%PDF-1.7\n" + b"x" * 175000 + b"\n%%EOF"
PAGE = """
<html><head><style>h1{font-size:16px}</style></head>
<body><button>Документы</button>
<img src="data:image/gif;base64,AA==" alt="Логотип">
<h1>Новости</h1><div id="conditions"></div>
<script>document.querySelector("button").onclick = () => {
    document.querySelector("#conditions").innerHTML =
      '<table><tr><td>Ставка</td><td>10%</td></tr></table><a href="/terms.pdf">Тарифы для ИП</a>';
}</script></body></html>
"""


def public(url):
    if urlsplit(url).hostname != HOST:
        raise ValueError("Unexpected host")


def handle(req):
    public(str(req.url))
    if req.url.path == "/terms.pdf":
        return httpx.Response(
            200, content=FILE, headers={"content-type": "application/pdf"}
        )
    if req.url.path == "/heavy":
        return httpx.Response(200, html=PAGE + " " * 160000)
    if req.url.path == "/":
        return httpx.Response(200, html=PAGE)
    return httpx.Response(404)


def run():
    assert os.environ["CHROMIUM"]
    with (
        patch.object(browser, "public", public),
        patch.object(browser.bank_tls, "enabled_for", lambda url: True),
        patch.object(browser, "_driver_room", lambda: 120000),
        browser.Browser([HOST]) as worker,
    ):
        worker.bank_client = httpx.Client(transport=httpx.MockTransport(handle))
        url = SITE + "/terms.pdf"
        assert worker.visit(url) == ("", url, {url: FILE})
        assert not worker.direct and not worker.manager
        try:
            worker.visit(SITE + "/heavy")
        except ValueError as exc:
            assert "лимит памяти" in str(exc)
        else:
            raise AssertionError("Partial page was accepted")
        html, final, files = worker.visit(SITE + "/")
        assert not files and final == SITE + "/"
        assert all(
            s in html
            for s in (
                "Новости",
                "Тарифы для ИП",
                "Ставка",
                "<td>10%</td>",
                'href="/terms.pdf"',
            )
        )
        assert not any(s in html for s in ("<script", "<style", "base64,"))
    print(
        "Collector in Chromium · complete binary, oversized page, recovered JS table and link"
    )


if __name__ == "__main__":
    run()
