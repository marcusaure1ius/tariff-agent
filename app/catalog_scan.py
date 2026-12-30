"""Public product indexes. Keep their checks separate from tariff downloads."""

import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from . import market, store
from .browser import Browser, valid_url
from .catalog import category
from .collect import error_text
from .documents import clean
from .product_catalog import LABELS, family
from .sources import CATALOGS

MAPS = {
    "alfa": "https://alfabank.ru/sitemap/",
    "sber": "https://www.sberbank.ru/common/img/uploaded/redirected/s_m_business/sitemap_only_body/",
}
HUBS = {
    "alfa": (
        "abp/services/",
        "rko/nomschet/",
        "abp/services/aysn/",
        "payservice/",
        "profits/",
        "specialoffer/",
        "ved/",
    ),
    "sber": (
        "nbs",
        "open-accounts",
        "credits",
        "ved",
        "bankingservice/acquiring_total",
        "bankingservice/business_cards",
        "deposits",
        "ecom",
        "nbs/ausn",
    ),
}
IGNORED = re.compile(
    r"/(?:pro_business|franchises|archive|help|articles|news[^/]*|promo|blog|lp|instructions|agreement|docs|faq|tariffs?|rules|newsroom|callback[^/]*|call_center|new_sbbol|actions|bonus)(?:/|$)|\.(?:pdf|zip|docx?|xlsx?)$",
    re.I,
)
ACTION = re.compile(
    r"^(?:подробнее|бесплатно|узнать|перейти|подключить|войти|заказать|открыть|на сайте|оформить|от \d+|\d+|смотреть|оставить заявку|начать|попробовать|купить)(?:\s|$)",
    re.I,
)
NON_PRODUCT = re.compile(
    r"^(?:как |что |все решения|все предложения|акции|тарифы|согласие|обработка|согласия|новости|реквизиты|правила|документы|калькулятор|резервирование|условия|поддержка|центр поддержки|полезное|карта сайта|контакты|помощь$|читать|для вас|скачать)|инструкци|для физических лиц|архив|^\+?\d",
    re.I,
)


def product_url(bank, base, href):
    """Upgrade only exact public bank hosts, never follow insecure links."""
    if not href or href.startswith(("#", "?")):
        return None
    try:
        parts = urlsplit(urljoin(base, href))
        root = urlsplit(CATALOGS[bank])
        domain = root.hostname.removeprefix("www.")
        if parts.scheme not in {"https", "http"} or parts.netloc.lower() not in {
            domain,
            "www." + domain,
        }:
            return None
        path = parts.path
        if not path.startswith(root.path.rstrip("/") + "/") or IGNORED.search(path):
            return None
        if path.rstrip("/") == root.path.rstrip("/") or re.search(
            r"[\\%\s]|/\.\.", path
        ):
            return None
        url = root._replace(path=path, query="", fragment="").geturl()
        return url if valid_url(url) else None
    except ValueError:
        return None


def anchor_title(a):
    title = clean(
        a.get_text(" ", strip=True) or a.get("aria-label") or a.get("title", "")
    )
    if not title or ACTION.search(title):
        for parent in list(a.parents)[:5]:
            if (
                parent.name in ("html", "body")
                or len(parent.find_all("a", href=True, limit=2)) != 1
            ):
                break
            if h := parent.find(["h2", "h3", "h4"]):
                title = clean(h.get_text(" ", strip=True))
                break
    if not 3 <= len(title) <= 109 or NON_PRODUCT.search(title):
        return ""
    if ACTION.search(title) and not family(title):
        return ""
    return title


def links(bank, html, source):
    soup = BeautifulSoup(html, "html.parser")
    result = {}
    for a in soup.select("a[href]"):
        url = product_url(bank, source, a["href"])
        if not url or url.rstrip("/") == source.rstrip("/"):
            continue
        title = anchor_title(a)
        if not title:
            continue
        key = family(title)
        if url not in result or (key and not family(result[url]["title"])):
            result[url] = dict(
                bank=bank,
                url=url,
                title=title,
                source=source,
                category=LABELS[key][0] if key else category(title, url),
            )
    return {k: v for k, v in result.items() if market.product_ok(v)}


def collect(bank, browser, *, on_step=lambda *a: None):
    base = CATALOGS[bank].rstrip("/") + "/"
    urls = [MAPS[bank], *(base + slug for slug in HUBS[bank])]
    pages = {}
    logs = []
    failures = []
    for url in urls:
        on_step("catalog", "Chromium")
        try:
            html, final, _ = browser.visit(url)
            found = links(bank, html, final)
            if not found:
                raise ValueError("Нет ссылок на продукты")
            # Product menus on current pages supersede the more general site map.
            for link, item in found.items():
                old = pages.get(link)
                if old is None or (
                    family(item["title"])
                    and (not family(old["title"]) or old["source"] == MAPS[bank])
                ):
                    pages[link] = item
            logs.append([url, f"Ссылок в каталоге · {len(found)}"])
        except Exception as exc:
            failures.append(url)
            logs.append([url, error_text(exc)])
            if "403" in str(exc) or "Проверка браузера" in str(exc):
                break
    return dict(
        collector="catalog",
        products=list(pages.values()),
        logs=logs,
        failed=failures,
        planned=len(urls),
        date=store.now(),
    )


def fetch_catalog(bank, *, on_step=lambda *a: None):
    with Browser([urlsplit(CATALOGS[bank]).hostname.removeprefix("www.")]) as browser:
        return collect(bank, browser, on_step=on_step)


def refresh(bank):
    return save_catalog(bank, fetch_catalog(bank))


def save_catalog(bank, result):
    items = result.pop("products")
    result["found"] = len(items)
    for item in items:
        item["collector"] = "catalog"
    with store.LOCK:
        s = store.load("catalog_scans", "products", "events")
        previous = s.setdefault("catalog_scans", {}).get(bank, {})
        if result.get("captureId") and result["captureId"] == previous.get("captureId"):
            return previous
        result["lastSuccess"] = result["date"] if items else previous.get("lastSuccess")
        market.merge_products(
            s, bank, result, items, announce=bool(previous.get("lastSuccess"))
        )
        s["catalog_scans"][bank] = result
        store.commit(s)
    return result


if __name__ == "__main__":
    from . import config

    config.init()
    for bank in MAPS:
        info = refresh(bank)
        print(bank, info["found"], info["logs"], flush=True)
