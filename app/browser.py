"""Public HTTP(S) pages only. Keep page state isolated between banks."""

import ipaddress
import os
import re
import socket
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from playwright.sync_api import Error, sync_playwright

from . import bank_tls
from .documents import MAX_BYTES


def valid_url(url):
    try:
        p = urlsplit(url)
        return bool(
            p.scheme == "https"
            and p.hostname
            and "." in p.hostname
            and p.username is None
            and p.password is None
            and not re.search(r"[\\%\s]", p.netloc)
            and p.port in (None, 443)
            and not p.hostname.endswith((".local", ".internal", ".localhost"))
        )
    except ValueError:
        return False


def public(url):
    if not valid_url(url):
        raise ValueError("Нужен публичный HTTPS-адрес")
    addresses = socket.getaddrinfo(urlsplit(url).hostname, 443, type=socket.SOCK_STREAM)
    if not addresses or any(
        not ipaddress.ip_address(a[4][0]).is_global for a in addresses
    ):
        raise ValueError("Адрес исключён из сбора")


class Browser:
    def __init__(self, domains):
        self.domains = domains
        self.manager = None
        self.bank_client = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        if self.manager:
            self.manager.stop()
        if self.bank_client:
            self.bank_client.close()

    def verified(self, route):
        """Fetch bank resources through the same checked TLS client as direct downloads."""
        from urllib.parse import urljoin

        from .collect import trusted

        request = route.request
        if not self.bank_client:
            self.bank_client = httpx.Client(
                verify=bank_tls.context(True), follow_redirects=False, timeout=10
            )
        headers = {
            k: v
            for k, v in request.headers.items()
            if k.lower() in ("user-agent", "accept", "accept-language", "range")
        }
        try:
            with self.bank_client.stream(
                request.method, request.url, headers=headers
            ) as response:
                if response.is_redirect:
                    target = urljoin(request.url, response.headers.get("location", ""))
                    if not valid_url(target) or not trusted(target, self.domains):
                        return route.abort()
                    public(target)
                body = bytearray()
                for chunk in response.iter_bytes(65536):
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        return route.abort()
                fields = {
                    k: v
                    for k, v in response.headers.items()
                    if k.lower()
                    not in (
                        "transfer-encoding",
                        "content-length",
                        "content-encoding",
                        "connection",
                        "keep-alive",
                        "set-cookie",
                    )
                }
                return route.fulfill(
                    status=response.status_code, headers=fields, body=bytes(body)
                )
        except (httpx.HTTPError, ValueError, OSError):
            return route.abort()

    def start(self):
        from .collect import trusted

        self.manager = sync_playwright().start()
        installs = list(
            Path.home().glob(
                "Library/Caches/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell"
            )
        )
        binary = os.getenv("CHROMIUM") or (str(installs[-1]) if installs else None)
        self.browser = self.manager.chromium.launch(
            headless=True, executable_path=binary
        )
        self.ctx = self.browser.new_context(
            locale="ru-RU", timezone_id="Europe/Moscow", service_workers="block"
        )

        @lru_cache(maxsize=256)
        def permitted(host):
            try:
                public("https://" + host)
                return True
            except (OSError, ValueError):
                return False

        def guard(route):
            r = route.request
            if (
                r.method not in ("GET", "HEAD")
                or r.resource_type in ("font", "image", "media", "websocket")
                or not valid_url(r.url)
                or not permitted(urlsplit(r.url).hostname)
                or (r.is_navigation_request() and not trusted(r.url, self.domains))
            ):
                return route.abort()
            if trusted(r.url, self.domains) and bank_tls.enabled_for(r.url):
                return self.verified(route)
            route.continue_()

        self.ctx.route("**/*", guard)

    def visit(self, url, region="", segment=""):
        from .collect import trusted

        public(url)
        if not trusted(url, self.domains):
            raise ValueError("Неизвестный домен")
        if not self.manager:
            self.start()
        p = self.ctx.new_page()
        downloads = []
        captures = []
        p.set_default_timeout(2200)

        def handle(r):
            if (
                trusted(r.url, self.domains)
                and r.ok
                and re.search(
                    "application/(pdf|.*excel|.*spreadsheet|.*wordprocessingml)",
                    r.headers.get("content-type", ""),
                )
            ):
                captures.append(r)

        p.on("response", handle)
        p.on("download", lambda d: downloads.append(d))
        try:
            try:
                res = p.goto(url, wait_until="domcontentloaded", timeout=19000)
            except Error:
                p.wait_for_timeout(500)
                if not downloads and not captures:
                    raise
                res = None
            if downloads:
                d = downloads[0]
                if (
                    trusted(d.url, self.domains)
                    and (path := d.path())
                    and path.stat().st_size <= MAX_BYTES
                ):
                    return "", url, {d.url: path.read_bytes()}
            if captures and captures[0].request.is_navigation_request():
                r = captures[0]
                if int(r.headers.get("content-length", "0")) <= MAX_BYTES:
                    try:
                        data = r.body()
                    except Error:
                        response = self.ctx.request.get(
                            r.url, max_redirects=0, timeout=17000
                        )
                        data = response.body() if response.ok else b""
                    if data and len(data) <= MAX_BYTES:
                        return "", url, {r.url: data}
            if res and res.status >= 400:
                raise ValueError(f"Chromium HTTP {res.status}")
            p.wait_for_timeout(1600)
            if re.search(
                "проверяем браузер|access denied|antibot challenge|captcha",
                p.title() + " " + p.locator("body").inner_text()[:250],
                re.I,
            ):
                raise ValueError("Проверка браузера на сайте")
            for name in (region, segment):
                if not name:
                    continue
                choices = p.locator("select")
                changed = False
                for i in range(min(choices.count(), 10)):
                    if name in choices.nth(i).locator("option").all_inner_texts():
                        choices.nth(i).select_option(label=name)
                        changed = True
                        break
                if not changed:
                    if name == region:
                        toggle = p.get_by_role(
                            "button", name=re.compile("город|регион|Москва", re.I)
                        ).first
                        if toggle.is_visible():
                            toggle.click()
                    p.get_by_text(name, exact=True).first.click()
                p.wait_for_timeout(800)
            for loc in (
                p.locator("summary,button,[role=tab],[aria-expanded=false]")
                .filter(
                    has_text=re.compile(
                        r"^(?:все |полные )?(?:документы|условия тарифов|тарифы|сборники|тарифные сборники|скачать тарифы)\s*$",
                        re.I,
                    )
                )
                .all()[:6]
            ):
                try:
                    if (
                        loc.is_visible()
                        and loc.get_attribute("aria-expanded") != "true"
                    ):
                        loc.click(timeout=1000)
                except Error:
                    pass
            p.wait_for_timeout(700)
            files = {}
            for d in downloads:
                if (
                    trusted(d.url, self.domains)
                    and (path := d.path())
                    and path.stat().st_size <= MAX_BYTES
                ):
                    files[d.url] = path.read_bytes()
            for r in captures:
                try:
                    if (
                        int(r.headers.get("content-length", "0")) <= MAX_BYTES
                        and r.status == 200
                    ):
                        content = r.body()
                        if len(content) <= MAX_BYTES:
                            files[r.url] = content
                except (ValueError, Error):
                    pass
            return p.content(), p.url, files
        finally:
            p.close()
