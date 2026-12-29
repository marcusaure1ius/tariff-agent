"""Short-lived, read-only fetch grants for isolated Browser Use jobs."""

import base64
import hashlib
import http.client
import os
import re
import secrets
import threading
import time
from contextlib import contextmanager
from urllib.parse import urldefrag, urljoin, urlsplit

import httpx
from fastapi import Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import bank_tls, browser, collect, public_http, sources


class Asset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(max_length=2400)
    kind: str = Field(pattern="^(Document|Script|Stylesheet|XHR|Fetch)$")


FILE = re.compile(r"\.(?:pdf|xls|xlsx|docx)$", re.I)
EXCLUDE = re.compile(
    r"(?:sso|log(?:in|out)|sign(?:in|up)|register|internetbank|personal|auth|oauth|callback|session|[?&](?:token|auth|key|code|sig|access_token)=)",
    re.I,
)
REGISTRY = {}
registry_lock = threading.Lock()
MAX_ASSET = 2_000_000
MAX_FILE = 6_000_000


def domains_for(bank):
    if bank not in sources.BANKS:
        return ()
    urls = sources.BANKS[bank][1]
    return tuple(
        sorted(
            {
                urlsplit(u).hostname.removeprefix("www.")
                for u in urls
                if browser.valid_url(u)
            }
            | set(sources.EXTRA.get(bank, []))
        )
    )


def permitted(url, domains):
    try:
        return (
            isinstance(url, str)
            and 0 < len(url) <= 2300
            and url.isascii()
            and not EXCLUDE.search(url)
            and not re.search(r"[\x00-\x20\\\x7f]", url)
            and browser.valid_url(url)
            and collect.trusted(url, domains)
        )
    except (ValueError, TypeError):
        return False


def resource(url, kind, domains, limit):
    if not permitted(url, domains):
        raise ValueError("address")
    u = urlsplit(url)
    conn = public_http.DirectHTTPS(
        u.hostname, 443, timeout=6, context=bank_tls.context(bank_tls.enabled_for(url))
    )
    try:
        path = (u.path or "/") + ("?" + u.query if u.query else "")
        conn.request(
            "GET",
            path,
            headers={
                "Accept": "*/*",
                "User-Agent": "Radar-Research/1",
                "Accept-Encoding": "identity",
            },
        )
        r = conn.getresponse()
        if r.status in (301, 302, 303, 307, 308) and kind != "File":
            target = urljoin(url, r.getheader("Location") or "")
            if target == url or not permitted(target, domains):
                raise ValueError("redirect")
            return dict(status=r.status, location=target, type="text/plain", body=b"")
        if (
            r.status != 200
            or r.getheader("Content-Encoding", "identity").lower() != "identity"
        ):
            raise ValueError("http-" + str(r.status) if r.status != 200 else "encoding")
        mime = r.getheader("Content-Type", "application/octet-stream")
        if len(mime) > 160 or re.search(r"[^\x20-\x7e]", mime):
            raise ValueError("type")
        if kind == "Document" and mime.split(";")[0].strip().lower() not in (
            "text/html",
            "application/xhtml+xml",
        ):
            raise ValueError("document")
        data = r.read(limit + 1)
        if not data or len(data) > limit:
            raise ValueError("size")
        return dict(status=200, type=mime, body=data)
    finally:
        conn.close()


class Grant:
    def __init__(self, domains, pages):
        self.domains = domains
        self.expires = time.monotonic() + 78
        self.pages = set(pages)
        self.received = set()
        self.failures = {}
        self.remaining = 36
        self.capacity = 12_000_000
        self.lock = threading.Lock()
        self.throttle = threading.BoundedSemaphore(3)

    def fetch(self, url, kind):
        try:
            return self._read(url, kind)
        except (http.client.HTTPException, ValueError, OSError) as exc:
            if kind == "Document" and url in self.pages:
                with self.lock:
                    self.failures[url] = explain(exc)
            raise

    def _read(self, url, kind):
        url = urldefrag(url).url
        with self.lock:
            if (
                self.remaining <= (0 if kind == "Document" else 3)
                or self.capacity <= 0
                or time.monotonic() > self.expires
                or not permitted(url, self.domains)
            ):
                raise ValueError("limit")
            if kind == "Document" and url not in self.pages:
                raise ValueError("entry")
            self.remaining -= 1
            limit = min(MAX_ASSET, self.capacity)
        with self.throttle:
            if time.monotonic() > self.expires:
                raise ValueError("expired")
            obj = resource(url, kind, self.domains, limit)
        payload = obj.pop("body")
        with self.lock:
            self.capacity -= len(payload)
            if self.capacity < 0 or time.monotonic() > self.expires:
                raise ValueError("expired")
            if kind == "Document":
                if obj.get("location"):
                    self.pages.add(urldefrag(obj["location"]).url)
                else:
                    self.received.add(urldefrag(url).url)
        return dict(obj, data=base64.b64encode(payload).decode())


@contextmanager
def issue(grant):
    key = secrets.token_urlsafe(32)
    with registry_lock:
        REGISTRY[key] = grant
    try:
        yield key
    finally:
        with registry_lock:
            REGISTRY.pop(key, None)
        grant.expires = 0


def get_asset(item: Asset, authorization: str = Header(default="")):
    with registry_lock:
        grant = (
            REGISTRY.get(authorization[7:])
            if authorization.startswith("Bearer ")
            else None
        )
    if grant is None:
        raise HTTPException(403, "Нет действующего разрешения")
    try:
        return grant.fetch(item.url, item.kind)
    except (http.client.HTTPException, ValueError, OSError):
        raise HTTPException(422, "Недоступный ресурс") from None


def entries(bank, product):
    inventory = sources.inventory({}, bank)
    terms = sorted(
        [r for r in inventory if r["kind"] in {"page", "terms", "catalog"}],
        key=lambda x: (
            not (product and product in x.get("directions", [])),
            x["kind"] != "terms",
            not re.search("document|tarif|dogovor|dokument", x["url"]),
        ),
    )
    return list(
        dict.fromkeys(
            urldefrag(r["url"]).url
            for r in terms
            if permitted(r["url"], domains_for(bank))
            and not FILE.search(urlsplit(r["url"]).path)
        )
    )[:3]


def explain(exc):
    code = str(exc)
    if re.fullmatch(r"http-\d{3}", code):
        number = code[5:]
        return {
            "403": "Сайт отклонил запрос (HTTP 403).",
            "404": "Файл или страница удалены (HTTP 404).",
            "429": "Сайт ограничил частоту запросов (HTTP 429).",
        }.get(number, f"Сервер ответил HTTP {number}.")
    return {
        "address": "Адрес вне разрешённого списка.",
        "redirect": "Переадресация за пределы разрешённых страниц.",
        "format": "Вместо файла пришёл другой формат.",
        "size": "Размер ответа превышает лимит.",
        "document": "Сервер вернул другой тип документа.",
        "limit": "Достигнут лимит запросов браузера.",
        "expired": "Время чтения истекло.",
    }.get(code, "Не удалось прочитать ответ по HTTPS.")


def visit(bank, product, log):
    address = os.environ.get("RADAR_BROWSER_URL")
    if not address:
        raise ValueError("offline")
    domains = domains_for(bank)
    pages = entries(bank, product)
    if not pages:
        raise ValueError("missing")
    grant = Grant(domains, pages)
    with issue(grant) as key:
        with httpx.Client(trust_env=False, timeout=86) as client:
            r = client.post(
                address.rstrip("/") + "/visit",
                json=dict(grant=key, domains=domains, pages=pages),
            )
            r.raise_for_status()
            cards = r.json()["pages"]
    for url in pages:
        success = any(
            c.get("entry") == url and urldefrag(c["url"]).url in grant.received
            for c in cards
        )
        log.append(
            dict(
                url=url,
                ok=success,
                reason="Страница открыта."
                if success
                else grant.failures.get(
                    url, "На странице не удалось прочитать раздел документов."
                ),
            )
        )
    return [
        c
        for c in cards
        if urldefrag(c["url"]).url in grant.received and c.get("entry") in pages
    ]


def confirm(url, domains):
    obj = resource(url, "File", domains, MAX_FILE)
    data = obj["body"]
    suffix = urlsplit(url).path.lower().split(".")[-1]
    magic = {
        "pdf": b"%PDF-",
        "xls": b"\xd0\xcf\x11\xe0",
        "xlsx": b"PK\x03\x04",
        "docx": b"PK\x03\x04",
    }
    if suffix not in magic or not data.startswith(magic[suffix]):
        raise ValueError("format")
    return hashlib.sha256(data).hexdigest(), len(data)


def recover(data, bank, product, log=None):
    """Only a matching digest proves that a moved URL points to an existing edition."""
    domains = domains_for(bank)
    if not domains:
        return [], 0
    log = [] if log is None else log
    pages = visit(bank, product, log)
    known = {sources.canonical(d["url"]) for d in sources.inventory(data, bank)}
    existing = {
        d.get("hash"): d
        for d in data["docs"]
        if d.get("bank") == bank and d.get("url") and d.get("hash")
    }
    available = {
        sources.canonical(d["url"])
        for d in existing.values()
        if permitted(d["url"], domains)
    }
    candidates = {}
    for page in pages:
        if not permitted(page["url"], domains):
            continue
        for href, title in page["links"][:500]:
            if not permitted(href, domains) or not FILE.search(urlsplit(href).path):
                continue
            url = urldefrag(href).url
            label = " ".join(str(title).split())[:180]
            name = label + " " + urlsplit(url).path
            if not re.search(
                r"тариф|сборник|услови|ставк|депозит|овернайт|рко|tarif|price|deposit|текущ|rates?|rko|сч[её]т",
                name,
                re.I,
            ):
                continue
            card = candidates.setdefault(
                url,
                dict(labels=[], via=page["url"], known=sources.canonical(url) in known),
            )
            if label and label not in card["labels"] and len(card["labels"]) < 5:
                card["labels"].append(label)
    results = []
    for url in sorted(candidates, key=lambda x: candidates[x]["known"])[:3]:
        try:
            digest, size = confirm(url, domains)
        except (ValueError, OSError, http.client.HTTPException) as exc:
            log.append(dict(url=url, ok=False, reason=explain(exc)))
            continue
        old = existing.get(digest)
        labels = candidates[url].pop("labels")
        candidates[url]["title"] = " · ".join(labels) or "Документ банка"
        candidates[url]["archived"] = sources.canonical(url) in available and bool(old)
        moved = bool(
            old
            and not candidates[url]["archived"]
            and sources.canonical(old["url"]) != sources.canonical(url)
        )
        results.append(
            dict(
                candidates[url],
                url=url,
                digest=digest,
                size=size,
                moved=moved,
                previous=old["url"] if moved else "",
            )
        )
    return results, len(pages)
