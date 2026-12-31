from functools import lru_cache
from urllib.parse import urlsplit

from .source_map import (
    BOOK_INDEX,
    BUSINESS_NEWS,
    EXPANSION,
    NEWSROOMS,
    OZON_BOOK,
    PLACEMENT_FILES,
    PLACEMENT_PAGES,
    PLACEMENTS,
    PRODUCT_PAGES,
)
from .supplement import HELP

BANKS = {
    "alfa": (
        "Альфа-Банк",
        [
            "https://alfabank.ru/sme/rko/tariffs/fulltariffs/",
            "https://alfabank.ru/sme/tariffs/",
            "https://alfabank.ru/sme/tariffs/compare/?tid=6&tid=2&tid=5&tid=4",
            "https://alfabank.ru/sme/tariffs/subscription/",
        ],
    ),
    "sber": (
        "Сбер",
        [
            "https://www.sberbank.ru/ru/s_m_business/open-accounts",
            "https://www.sberbank.ru/ru/s_m_business/actions",
        ],
    ),
    "tbank": (
        "Т-Банк",
        [
            "https://www.tbank.ru/business/tariffs/",
            "https://www.tbank.ru/business/account/",
        ],
    ),
    "tochka": ("Точка", ["https://tochka.com/tariffs/", "https://tochka.com/promo/"]),
    "vtb": ("ВТБ", ["https://www.vtb.ru/malyj-biznes/otkryt-schet/?from=main-page"]),
    "psb": (
        "ПСБ",
        [
            "https://www.psbank.ru/business/cashservice/rates",
            "https://www.psbank.ru/business/offers",
        ],
    ),
    "ozon": ("Озон Банк", ["https://finance.ozon.ru/business/rko#landing-tariffs"]),
    "wb": ("ВБ Банк", ["https://wb-bank.ru/business/account"]),
    "modul": ("Модульбанк", ["https://modulbank.ru/#tariffs"]),
    "raif": ("Райффайзенбанк", ["https://www.raiffeisen.ru/business/rko/accounts/"]),
}
FEEDS = {
    "Банк России": "https://www.cbr.ru/rss/eventrss",
    "Ведомости": "https://www.vedomosti.ru/rss/news",
    "ТАСС": "https://tass.ru/rss/v2.xml",
}

# These pages serve the PDF directly even though the path has no extension.
DIRECT = {
    "modul": "https://modulbank.ru/fs/common/Modulbank_tariffs.pdf",
    "sber": "https://www.sberbank.ru/common/img/uploaded/mmb/tariffs/package.pdf",
    "delo": "https://delo.ru/documents/tariffs_officialy.pdf",
    "tbank": "https://cdn.tbank.ru/static/documents/business-tariffs-all.pdf",
    "ozon": OZON_BOOK,
    "raif": "https://www.raiffeisen.ru/static/common/business/tariff_book.pdf",
}
EXTRA = {"alfa": ["alfabank.st"], "ozon": ["ozon.ru", "ozone.ru"]}

CATALOGS = {
    "alfa": "https://alfabank.ru/sme/",
    "sber": "https://www.sberbank.ru/ru/s_m_business",
    "tbank": "https://www.tbank.ru/business/",
    "tochka": "https://tochka.com/",
    "vtb": "https://www.vtb.ru/malyj-biznes/",
    "psb": "https://www.psbank.ru/business",
    "ozon": "https://finance.ozon.ru/business",
    "wb": "https://wb-bank.ru/business",
    "modul": "https://modulbank.ru/",
    "raif": "https://www.raiffeisen.ru/business/",
}
PRESS = {
    "alfa": "https://alfabank.ru/news/t/release/",
    "sber": "https://www.sberbank.ru/ru/sberpress/business",
    "tbank": "https://secrets.tbank.ru/novosti/",
    "tochka": "https://tochka.com/news/",
    "vtb": "https://www.vtb.ru/about/press/",
    "psb": "https://www.psbank.ru/bank/press/news",
    "ozon": "https://finance.ozon.ru/blog/b2b/news",
    "wb": "https://wb-bank.ru/news",
    "modul": "https://delo.modulbank.ru/rubric/news",
    "raif": "https://www.raiffeisen.ru/about/press/news/",
}
BANKS.update({key: (name, [url]) for key, (name, url) in EXPANSION.items()})
PRESS.update(NEWSROOMS)
for _key, _index in BOOK_INDEX.items():
    if _index not in BANKS[_key][1]:
        BANKS[_key][1].append(_index)
    if _key in PRODUCT_PAGES:
        BANKS[_key][1].append(PRODUCT_PAGES[_key])
EXTRA.update(vtb=["vtb.ru"], sber=["sberbank.com"], psb=["psbank.ru", "psb.ru"])


def registry(state):
    result = {k: [label, list(urls)] for k, (label, urls) in BANKS.items()}
    for source in state.get("sources", []):
        if source.get("kind") == "rss":
            continue
        item = result.setdefault(source["bank"], [source["name"], []])
        if source["url"] not in item[1]:
            item[1].append(source["url"])
    return result


BANKS["modul"][1].extend(HELP)
BANKS["modul"][1].extend(
    [
        "https://modulbank.ru/documents_for_ip/",
        "https://modulbank.ru/rko/tariffs/",
    ]
)

BANKS["psb"][1].append("https://www.psbank.ru/business/cashservice/moskva")
EXTRA["alfa"].append("alfabank.servicecdn.ru")
COLLECTIONS = {
    "psb": {
        "https://www.psbank.ru/qpstorage/psb/images/business/cashservice/rates/rko_msb_prostym_yazikom.pdf": "Краткое описание тарифов РКО"
    },
    "alfa": {
        "https://alfabank.servicecdn.ru/site-upload/" + path + ".pdf": "Тарифы РКО · "
        + plan
        for path, plan in {
            "d2/aa/2319/SP397": "Высокие обороты",
            "de/ce/2319/SP384": "Ноль за обслуживание",
            "8d/9a/2319/SP188": "Все, что надо",
            "b1/7e/2319/SP308": "Удачный выбор",
            "91/fd/2319/SP385": "Уверенное начало",
            "65/95/2319/SP377": "Быстрое развитие",
            "a8/ed/2319/SP383": "Простой",
            "82/df/2319/SP313": "Специальный выбор",
        }.items()
    },
}


def feeds(state):
    return {
        **FEEDS,
        **{
            r["name"]: r["url"]
            for r in state.get("sources", [])
            if r.get("kind") == "rss"
        },
    }


# These supporting publications have reviewed cells and pages for the calculator.
# Keep unrelated sections of the 5,000+ row workbook out of paid bulk extraction.
SUPPORT = {
    "vtb": (
        "https://www.vtb.ru/media-files/vtb.ru/sitepages/tarify/korporativnym-klientam/2026-12-14-sbornik-tarifov_smb.xlsx",
        "Тарифы МСБ от 14.12.2026 · перевод физлицам",
        "fc3dd02c449b604f7d0267d443f043dacb5e76cc26615d8e7648170de429c5a9",
    ),
    "sber": (
        "https://www.sberbank.ru/common/img/uploaded/mmb/tariffs/prilozhenie_k_tarifam.pdf",
        "Бизнес Прайм · стоимость лимитов",
        "59195355a16b3421264dc27547b208589aa6c06b7e572648ab7c9bbd4c5f58f5",
    ),
}
for _bank, (_url, _title, _) in SUPPORT.items():
    COLLECTIONS.setdefault(_bank, {})[_url] = _title


COLLECTIONS.update(
    hlynov={
        "https://www.bank-hlynov.ru/upload/iblock/59d/gd36j3r3x2z4rseg10o4l4q12kihntax.pdf": "Тарифы РКО"
    },
    ubrr={
        "https://www.ubrr.ru/sites/default/files/pril.3_tarify_v_rublyah_s_25.12.2026.pdf": "Тарифы в рублях с 25.12.2026"
    },
    uralsib={
        "https://uralsib.ru/api/directory-engine/files/rates/102-661_1_pdvo7qc3.xlsx": "Тарифы РКО ЮЛ и ИП с 30.11.2026"
    },
    fora={
        "https://www.forabank.ru/user-upload/rko-fayly/tarif-fora-vse-vklyucheno.pdf": "Фора · Всё включено",
        "https://www.forabank.ru/user-upload/rko-fayly/tarif-fora-udachny.pdf": "Фора · Удачный",
    },
    sovcom={"https://sovcombank.ru/document/17708": "Тарифный план Базовый"},
)

TITLES = {
    "press": "Пресс-центр",
    "file": "Документ",
    "page": "Тарифы",
    "terms": "Раздел сборников",
    "catalog": "Каталог продуктов",
}


def canonical(url):
    """Anchors / tracking codes are not new sources. Keep business query parameters."""
    from urllib.parse import parse_qsl, urlencode

    p = urlsplit(url)
    params = [
        (k, v)
        for k, v in parse_qsl(p.query, keep_blank_values=True)
        if not k.lower().startswith("utm_")
    ]
    return (p.hostname, p.path.rstrip("/"), urlencode(params))


DIRECTIONS = {
    "savings": "Накопительный счёт",
    "deposit": "Депозиты",
    "tax": "Налоговая копилка",
    "overnight": "Овернайт",
}


@lru_cache(maxsize=64)
def _placement_map(bank):
    result = {}
    for product, url in PLACEMENTS.get(bank, {}).items():
        result.setdefault(canonical(url), []).append(product)
    for url, products in PLACEMENT_PAGES.get(bank, {}).items():
        result.setdefault(canonical(url), []).extend(products)
    for url, (_, products) in PLACEMENT_FILES.get(bank, {}).items():
        result.setdefault(canonical(url), []).extend(products)
    if bank == "alfa":
        for url in COLLECTIONS[bank]:
            result.setdefault(canonical(url), []).extend(("tax", "savings"))
    return {key: tuple(dict.fromkeys(value)) for key, value in result.items()}


def placement_topics(bank, url):
    if not url:
        return ()
    return _placement_map(bank).get(canonical(url), ())


def shared_rko(bank, url):
    """General tariff indexes and multi-product books still feed RKO."""
    key = canonical(url)
    if bank == "ozon" and key == canonical(OZON_BOOK):
        return True
    return key == canonical(BOOK_INDEX.get(bank, "")) or (
        bank == "alfa" and any(key == canonical(u) for u in COLLECTIONS[bank])
    )


def placement_only(doc):
    """Route a known edition or its HTML tables away from the RKO parser.

    Also works on old captures without direction metadata. The general
    tariff index may serve both RKO and deposits.
    """
    bank, url = doc.get("bank"), doc.get("url")
    return bool(placement_topics(bank, url) and not shared_rko(bank, url))


def inventory(state, bank):
    """One roster for the collector, the analyst, and the read-only agent."""
    result = {}

    def add(url, kind, title="", scope=None):
        if not url:
            return
        profile = scope or {}
        region, segment = profile.get("region", ""), profile.get("segment", "")
        result.setdefault(
            (canonical(url), region, segment),
            dict(
                url=url,
                kind=kind,
                title=title or TITLES[kind],
                region=region,
                segment=segment,
            ),
        )

    if bank in BANKS:
        for url in BANKS[bank][1]:
            add(url, "terms" if url == BOOK_INDEX.get(bank) else "page")
        add(DIRECT.get(bank), "file", "Сборник тарифов")
        for url, title in COLLECTIONS.get(bank, {}).items():
            add(url, "file", title)
        for url in (*PLACEMENTS.get(bank, {}).values(), *PLACEMENT_PAGES.get(bank, {})):
            labels = [DIRECTIONS[p] for p in placement_topics(bank, url)]
            add(url, "page", " · ".join(labels))
        for url, (title, _) in PLACEMENT_FILES.get(bank, {}).items():
            add(url, "file", title)
        add(CATALOGS.get(bank), "catalog")
        add(PRESS.get(bank), "press")
        for url in BUSINESS_NEWS.get(bank, []):
            add(url, "press", "Новости для бизнеса")
    for item in state.get("sources", []):
        if item["bank"] == bank and item.get("kind") != "rss":
            add(item["url"], item.get("kind", "page"), scope=item)
    for row in result.values():
        if products := placement_topics(bank, row["url"]):
            row["directions"] = list(products)
    return list(result.values())


def owner(state, url):
    """Do not register aliases of an existing bank as new banks."""
    from .collect import trusted

    for key, (_, urls) in registry(state).items():
        root = urlsplit(urls[0]).hostname.removeprefix("www.")
        if trusted(url, [root, *EXTRA.get(key, [])]):
            return key
    return None
