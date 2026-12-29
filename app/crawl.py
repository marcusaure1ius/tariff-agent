"""One crawl per bank. Discovery and ingestion are independent so crashes can be retried."""

import hashlib
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from . import publications, supplement
from .browser import Browser, valid_url
from .catalog import category
from .collect import error_text, fetch, trusted
from .documents import clean
from .sources import CATALOGS, COLLECTIONS, DIRECT, EXTRA, PRESS, registry

DOC = re.compile(
    r"\.(?:pdf|xlsx?)(?:$|[?#])|/links/tariffs/|/documents/businesstariffs", re.I
)
SKIP = re.compile(
    "архив|архивн|archive|прошлые редакции|политик|персональных данных|лицензи|кредитных организац|согласи[ея]|заявлени[яе]|cookie|анкета|анкет[ыу]|войти|инструкци|доверенност|реквизит|обработк[иа] данных|положени[ея] о",
    re.I,
)
TERMS = re.compile(
    "тариф|сборник|полные условия|подробные условия|стоимость услуг|условия пакет|приложение|комисси|условия (?:акц|обслуживания|предоставления)|tarif|rates|рко|стоимость обслуживания|условия пользования|правила акци",
    re.I,
)
NEWS = re.compile("новост|novosti|news|release|press|article|blog|/help/", re.I)
PRODUCT = re.compile(
    "business|biznes|sme|s_m_|rko|msb|предпринимат|бизнес|юрлиц|ип$|сч[её]т|сервис|пакет услуг",
    re.I,
)


def banking_links(html, base, domains, press=False, cards=None):
    soup = BeautifulSoup(html, "html.parser")
    if tag := soup.select_one("base[href]"):
        proposed = urljoin(base, tag["href"])
        if trusted(proposed, domains):
            base = proposed
    for a in soup.select("a[href],iframe[src],embed[src],object[data]"):
        raw = a.get("href") or a.get("src") or a.get("data")
        if not raw or raw.startswith("#"):
            continue
        href = urldefrag(urljoin(base, raw)).url
        if not valid_url(href) or not trusted(href, domains) or href == base:
            continue
        title = clean(
            a.get_text(" ", strip=True) or a.get("title", "") or a.get("aria-label", "")
        )[:260]
        path = urlsplit(href).path
        if "/cashservice/business/" in path or (
            "tbank.ru" in base
            and "/business/" in base
            and not ("/business/" in path or DOC.search(href))
        ):
            continue
        if SKIP.search(title + " " + path):
            continue
        if DOC.search(href) or a.has_attr("download"):
            if (
                TERMS.search(title + " " + path.split("/")[-1])
                or "/links/tariffs/" in href
                or a.name != "a"
                or (len(title) > 12 and category(title) != "other")
            ):
                yield "file", href, title or path.split("/")[-1]
        elif (
            NEWS.search(href)
            and len(title) > 26
            and not re.search("все новости|все статьи", title, re.I)
        ):
            if cards is not None:
                cards.setdefault(href, {}).update(publications.card(a))
            yield "news", href, title
        elif not press and len(title) > 2 and len(title) < 150:
            if TERMS.search(title) or re.search(
                "standard.*tarif|/tariff[s]?/?$|/rates/?$|/doc(uments)?/?$", path, re.I
            ):
                yield "terms", href, title
            elif (
                PRODUCT.search(path)
                or not re.search(
                    r"/(personal|private|fiz|retail|about|mortgage|mobile-operator|invest|premium)/",
                    path,
                )
            ) and (category(title) != "other" or PRODUCT.search(title)):
                if not re.search(
                    "^(как |что |все |подробнее|помощь|открыть |стать |подключить|оформить|войти)",
                    title,
                    re.I,
                ):
                    yield "product", href, title


def collect(bank, state, save, progress=lambda *a: None):
    label, roots = registry(state)[bank]
    configured = [s for s in state.get("sources", []) if s["bank"] == bank]
    domains = [urlsplit(u).hostname.removeprefix("www.") for u in roots] + EXTRA.get(
        bank, []
    )

    files = {DIRECT[bank]: "Полный сборник"} if bank in DIRECT else {}
    files.update(COLLECTIONS.get(bank, {}))
    pages = {u: "page" for u in roots}
    if bank in CATALOGS:
        pages[CATALOGS[bank]] = "catalog"
    if bank in PRESS:
        pages[PRESS[bank]] = "press"
    for s in configured:
        if s["kind"] == "file":
            files[s["url"]] = s["name"]
            pages.pop(s["url"], None)
        else:
            pages[s["url"]] = s["kind"]
    pending = state.get("checks", {}).get(bank, {}).get("pending", [])
    for kind, u, title in pending:
        if not trusted(u, domains):
            continue
        if kind == "file":
            files.setdefault(u, title)
        else:
            pages.setdefault(u, kind)
    logs = []
    products = {}
    news = {}
    deferred = []
    saved = set()
    failed = []
    found = {}
    htmltables = []
    references = {}

    def record(url, msg, error=False):
        logs.append([url, msg])
        if error:
            failed.append(url)
        progress(bank, msg)

    def accept(u, body, title):
        if u in saved:
            return
        msg = save(bank, u, body, title)
        saved.add(u)
        record(u, msg)

    def data(u):
        for attempt in range(2):
            try:
                return fetch(u, domains)
            except Exception as e:
                if attempt or "HTTP 4" in str(e):
                    raise
                time.sleep(0.5)

    def scan(html, u, kind):
        if isinstance(html, bytes):
            html = html.decode("utf-8", "replace")
        if item := supplement.extract(bank, u, html):
            references[item["url"]] = item
        if kind in ("terms", "page") and "<table" in html.lower():
            for i, t in enumerate(BeautifulSoup(html, "html.parser").select("table")):
                content = "\n".join(
                    " | ".join(
                        clean(td.get_text(" ", strip=True)) for td in tr.select("th,td")
                    )
                    for tr in t.select("tr")
                )
                if (
                    re.search("₽|%|руб", content)
                    and TERMS.search(content)
                    and len(content) > 80
                ):
                    htmltables.append((u, i, content[:120000]))
        cards = {}
        for typ, link, title in banking_links(html, u, domains, kind == "press", cards):
            if typ == "news":
                entry = news.setdefault(
                    link, dict(url=link, title=title, source=label, bank=bank)
                )
                entry.update(cards[link])
            elif typ == "file":
                files.setdefault(link, title)
            elif typ in ("product", "terms"):
                found.setdefault(link, (typ, title))
                if typ == "product" or category(title) not in ("rko", "other"):
                    products.setdefault(
                        link,
                        dict(
                            bank=bank,
                            url=link,
                            title=title,
                            category=category(title, link),
                            source=u,
                        ),
                    )

    def process(u, kind, render, profile=None):
        profile = profile or {}
        success = False
        message = ""
        try:
            body, final = data(u)
            if body.startswith((b"%PDF", b"PK", b"\xd0\xcf")):
                accept(u, body, "Документ")
                return
            scan(body, final, kind)
            success = True
        except Exception as e:
            message = error_text(e)
        if render or not success or profile.get("region") or profile.get("segment"):
            try:
                html, final, attachments = browser.visit(
                    u, profile.get("region", ""), profile.get("segment", "")
                )
                scan(html, final, kind)
                for link, content in attachments.items():
                    accept(link, content, "Документ из браузера")
                message = "Chromium"
                success = True
            except Exception as e:
                message = ("HTTP доступен · " if success else "") + error_text(e)
                if profile.get("region") or profile.get("segment"):
                    success = False
            message += " " + " ".join(
                filter(None, [profile.get("region"), profile.get("segment")])
            )
        record(u, message.strip() or "HTTP · проверено", not success)

    with Browser(domains) as browser:
        initial = set(pages)
        maxpages = int(os.getenv("CRAWL_PAGES", "12"))
        maxfiles = int(os.getenv("CRAWL_FILES", "16"))
        for i, (u, kind) in enumerate(pages.items()):
            if i >= maxpages:
                deferred.append([kind, u, ""])
                continue
            profiles = [s for s in configured if s["url"] == u]
            for profile in profiles or [{}]:
                process(
                    u,
                    kind,
                    kind in ("catalog", "press", "page") or bank == "sber",
                    profile,
                )
        budget = max(0, maxpages - len(initial))
        while True:
            new = sorted(
                (typ, u, t) for u, (typ, t) in found.items() if u not in initial
            )
            if not new:
                break
            typ, u, t = min(
                new, key=lambda a: (a[0] != "terms", "тариф" not in a[2].lower(), a[1])
            )
            initial.add(u)
            if budget <= 0:
                deferred.extend([k, v, n] for k, v, n in new)
                break
            budget -= 1
            process(u, typ, False)
        order = {v: i for i, (k, v, n) in enumerate(pending) if k == "file"}
        for i, u in enumerate(
            sorted(
                files,
                key=lambda u: (
                    u != DIRECT.get(bank) and u not in COLLECTIONS.get(bank, {}),
                    order.get(u, 9999),
                    "полн" not in files[u].lower(),
                    "тариф" not in files[u].lower(),
                ),
            )
        ):
            if i >= maxfiles:
                deferred.append(["file", u, files[u]])
                continue
            try:
                body, _ = data(u)
                accept(u, body, files[u])
            except Exception as e:
                try:
                    html, final, attachments = browser.visit(u)
                    if not attachments:
                        raise ValueError("Нет документа")
                    for link, content in attachments.items():
                        accept(link, content, files[u])
                except Exception:
                    record(u, error_text(e), True)
    return dict(
        count=len(saved),
        logs=logs,
        failed=failed,
        skipped=len(deferred),
        pending=deferred,
        products=list(products.values()),
        press=list(news.values()),
        tables=htmltables,
        references=list(references.values()),
        found=list(files),
        downloaded=list(saved),
    )


# Reproducible local acquisition spool for inspecting a first run before importing it.
if __name__ == "__main__":
    from concurrent.futures import ThreadPoolExecutor

    from .sources import BANKS

    root = Path("data/acquisition")
    root.mkdir(exist_ok=True, parents=True)

    def probe(key):
        manifest = []

        def save(bank, url, body, title):
            if not body.startswith((b"%PDF", b"PK", b"\xd0\xcf")):
                raise ValueError("Нет PDF или Excel")
            sha = hashlib.sha256(body).hexdigest()
            (root / sha).write_bytes(body)
            manifest.append([url, sha, title])
            return "Получен файл"

        res = collect(key, {}, save)
        res.update(
            manifest=manifest, date=datetime.now(ZoneInfo("Europe/Moscow")).isoformat()
        )
        (root / (key + ".json")).write_text(json.dumps(res, ensure_ascii=False))
        print(
            key,
            res["count"],
            len(res["products"]),
            len(res["press"]),
            len(res["pending"]),
            flush=True,
        )

    with ThreadPoolExecutor(3) as pool:
        list(pool.map(probe, BANKS))
