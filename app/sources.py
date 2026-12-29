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
    "tbank": "https://cdn.tbank.ru/static/documents/business-tariffs-all.pdf",
    "ozon": "https://finance.ozon.ru/documents/businesstariffs",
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
    "modul": "https://delo.modulbank.ru/help",
    "raif": "https://www.raiffeisen.ru/about/press/news/",
}
BANKS["sber"][1].append(
    "https://www.sberbank.ru/ru/s_m_business/bankingservice/rko/tariffs"
)
BANKS["alfa"][1].append("https://alfabank.ru/sme/rko/tariffs/pdftariffs/")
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
        "https://modulbank.ru/documents/",
        "https://modulbank.ru/documents_for_ip/",
        "https://modulbank.ru/rko/tariffs/",
    ]
)
BANKS["wb"][1].append("https://wb-bank.ru/documents/business")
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
BANKS["vtb"][1].append("https://www.vtb.ru/malyj-biznes/tarify-i-komissii/")
