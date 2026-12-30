"""Public HTTP(S) pages only. Keep page state isolated between banks."""

import ctypes
import gc
import ipaddress
import os
import re
import socket
import sys
import time
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx
from playwright.sync_api import Error, sync_playwright

from . import bank_tls
from .documents import MAX_BYTES

# Each intercepted body crosses the Playwright driver as base64, then the
# browser protocol. Several sessions may still be waiting for acknowledgement
# when another request arrives. Bound live payloads, not just each resource.
DRIVER_WINDOW = 8 * 1024**2
CGROUP = Path("/sys/fs/cgroup")


def _driver_room():
    """Conservative payload headroom in a limited cgroup v2 container."""
    try:
        limit = int((CGROUP / "memory.max").read_text())
        fields = dict(
            line.split() for line in (CGROUP / "memory.stat").read_text().splitlines()
        )
        # Count non-reclaimable allocations, not the page cache.
        used = sum(int(fields[k]) for k in ("anon", "shmem", "kernel"))
    except (KeyError, OSError, ValueError):
        return DRIVER_WINDOW
    # Reserve room for DOM/layout, V8 and the protocol's transient copies.
    return min(DRIVER_WINDOW, max(0, limit - used - 64 * 1024**2) // 24)


def _release_buffers():
    gc.collect()
    if sys.platform == "linux":
        # Give unused parser/HTTP buffers back to the OS before starting
        # Chromium. musl and other allocators may not offer malloc_trim.
        trim = getattr(ctypes.CDLL(None), "malloc_trim", None)
        if trim:
            trim(0)


def _main_request(request):
    try:
        return request.is_navigation_request() and request.frame.parent_frame is None
    except (Error, AttributeError):  # An initial navigation may have no frame yet.
        return False


def _top_document(request, status, data):
    if (
        status != 200
        or request.method != "GET"
        or not data.startswith(
            (b"%PDF-", b"PK\x03\x04", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
        )
    ):
        return False
    return _main_request(request)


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


def installer(url):
    """A link to a banking app is not the tariff annex (both use «приложение»)."""
    path = unquote(urlsplit(url).path).rstrip("/")
    return bool(
        re.search(
            r"\.(apk|apks|aab|xapk|ipa|dmg|pkg|exe|msi|msix|deb|rpm|appimage)(?:;[^/]*)?$",
            path,
            re.I,
        )
    )


def public(url):
    if not valid_url(url):
        raise ValueError("Нужен публичный HTTPS-адрес")
    if installer(url):
        raise ValueError("Установочные файлы исключены из сбора")
    addresses = socket.getaddrinfo(urlsplit(url).hostname, 443, type=socket.SOCK_STREAM)
    if not addresses or any(
        not ipaddress.ip_address(a[4][0]).is_global for a in addresses
    ):
        raise ValueError("Адрес исключён из сбора")


# The consumers use text, tables, links and their surrounding markup. Avoid
# copying inline JavaScript, CSS and data images back through the driver.
# Work on a detached, inert document. Never mutate the source browser page.
_SNAPSHOT = """(element, limit) => {
    const copy = document.implementation.createHTMLDocument().importNode(element, true);
    for (const node of copy.querySelectorAll("style, script")) node.remove();
    for (const node of copy.querySelectorAll("img, picture source")) {
        node.removeAttribute("src");
        node.removeAttribute("srcset");
    }
    const text = copy.outerHTML;
    return text.length <= limit && new Blob([text]).size <= limit ? text : null;
}"""


class Browser:
    def __init__(self, domains):
        self.domains = domains
        self.manager = None
        self.bank_client = None
        self._begin_page()

    def _begin_page(self):
        self.deadline = time.monotonic() + 40
        self.remaining = 2 * MAX_BYTES
        self.truncated = False
        self.direct = {}
        self.in_flight = 0
        self.reason = "Превышен лимит загрузки страницы"
        self.navigation_failure = None

    def _exhausted(self):
        if time.monotonic() >= self.deadline or self.remaining < 0:
            self.truncated = True
        return self.truncated

    def __enter__(self):
        return self

    def _retire(self):
        # Playwright keeps network bodies and JS state in its driver beyond
        # page.close(). Drop the driver between independent public pages.
        manager, self.manager = self.manager, None
        self.browser = self.ctx = None
        if manager:
            manager.stop()

    def __exit__(self, *args):
        try:
            self._retire()
        finally:
            if self.bank_client:
                self.bank_client.close()
                self.bank_client = None

    def verified(self, route):
        """Fetch bank resources through the same checked TLS client as direct downloads."""
        from urllib.parse import urljoin

        from .collect import trusted

        request = route.request
        if self._exhausted():
            return route.abort()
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
                        if _main_request(request):
                            self.navigation_failure = ValueError(
                                "Переадресация за пределы разрешённых источников"
                            )
                        return route.abort()
                    public(target)
                # A rejection is already a complete result. In particular, do
                # not retain or execute a large HTML error page in the driver.
                if response.status_code >= 400:
                    return route.fulfill(status=response.status_code, body=b"")
                buffer = BytesIO()
                direct = False
                room = _driver_room() - self.in_flight
                for chunk in response.iter_bytes(65536):
                    self.remaining -= len(chunk)
                    if self._exhausted() or buffer.tell() + len(chunk) > MAX_BYTES:
                        self.truncated = True
                        return route.abort()
                    if not buffer.tell():
                        direct = _top_document(request, response.status_code, chunk)
                    if not direct and buffer.tell() + len(chunk) > room:
                        self.reason = (
                            "Превышен лимит памяти браузера при загрузке ресурса"
                        )
                        self.truncated = True
                        return route.abort()
                    buffer.write(chunk)
                body = buffer.getvalue()
                buffer.close()
                if direct:
                    # We already have the complete checked file. Do not copy
                    # it through Node, a PDF renderer and the download API.
                    if request.url in self.direct and self.direct[request.url] != body:
                        self.reason = "При загрузке изменилось содержимое документа"
                        self.truncated = True
                        return route.abort()
                    self.direct[request.url] = body
                    if sum(map(len, self.direct.values())) > MAX_BYTES:
                        self.reason = "Превышен лимит вложений страницы"
                        self.truncated = True
                        return route.abort()
                    return route.fulfill(status=204, body=b"")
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
                self.in_flight += len(body)
                try:
                    return route.fulfill(
                        status=response.status_code, headers=fields, body=body
                    )
                finally:
                    self.in_flight -= len(body)
        except (httpx.HTTPError, ValueError, OSError) as exc:
            if _main_request(request):
                # Chromium reports a generic ERR_FAILED after route.abort().
                # Keep the safe reason, never a traceback or request object.
                from .collect import document_error

                self.navigation_failure = (
                    TimeoutError()
                    if isinstance(exc, (httpx.TimeoutException, TimeoutError))
                    else ValueError(document_error(exc))
                )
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
                self._exhausted()
                or r.method not in ("GET", "HEAD")
                or r.resource_type in ("font", "image", "media", "websocket")
                or not valid_url(r.url)
                or installer(r.url)
                or not permitted(urlsplit(r.url).hostname)
                or (r.is_navigation_request() and not trusted(r.url, self.domains))
            ):
                return route.abort()
            if trusted(r.url, self.domains) and bank_tls.enabled_for(r.url):
                return self.verified(route)
            route.continue_()

        self.ctx.route("**/*", guard)

    def visit(self, url, region="", segment=""):
        # Reclaim cycles left by the HTML parsers before starting Chromium.
        _release_buffers()
        self._begin_page()
        try:
            try:
                result = self._visit(url, region, segment)
            except Error as exc:
                if self.truncated:
                    raise ValueError(self.reason) from exc
                if self.navigation_failure is not None:
                    failure, self.navigation_failure = self.navigation_failure, None
                    raise failure from exc
                raise
            if self.truncated:
                raise ValueError(self.reason)
            return result
        finally:
            self.direct = {}
            self._retire()
            if self.bank_client:
                self.bank_client.cookies.clear()

    def _visit(self, url, region, segment):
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
                if self.direct:
                    return "", url, self.direct
                if self.truncated:
                    raise
                p.wait_for_timeout(500)
                if not downloads and not captures:
                    raise
                res = None
            if self.direct:
                return "", url, self.direct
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
                p.title()
                + " "
                + p.locator("body").evaluate("b => b.innerText.slice(0, 250)"),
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
            if self.truncated:
                raise ValueError(self.reason)
            files = dict(self.direct)
            left = MAX_BYTES - sum(map(len, files.values()))
            for d in downloads:
                if (
                    d.url not in files
                    and trusted(d.url, self.domains)
                    and (path := d.path())
                ):
                    if path.stat().st_size > left:
                        raise ValueError("Превышен лимит вложений страницы")
                    files[d.url] = path.read_bytes()
                    left -= len(files[d.url])
            for r in captures:
                if r.status != 200 or r.url in files:
                    continue
                try:
                    size = int(r.headers.get("content-length", "0"))
                except ValueError:
                    continue
                if size > left:
                    raise ValueError("Превышен лимит вложений страницы")
                try:
                    content = r.body()
                except Error:
                    continue
                if len(content) > left:
                    raise ValueError("Превышен лимит вложений страницы")
                files[r.url] = content
                left -= len(content)
            html = p.locator("html").evaluate(_SNAPSHOT, _driver_room())
            if html is None:
                raise ValueError("Превышен лимит памяти браузера при чтении страницы")
            return html, p.url, files
        finally:
            p.close()
