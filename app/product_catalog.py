"""Comparable product families and dated, attributable evidence for each bank."""

import re
from collections import defaultdict
from datetime import datetime, timedelta
from functools import lru_cache
from urllib.parse import urljoin, urlsplit

from . import store
from .catalog import listings
from .collect import trusted
from .market_watch import editorial
from .sources import CATALOGS, registry

# Selected official pages found via public search when a full crawl was unavailable.
# Never count these as automated checks, publication dates or new launches.
INDEX_DATE = "2026-12-14"
INDEX = {
    "alfa": {
        "raschetnyj-schet/": "Расчётный счёт",
        "raschetnyj-schet/ip/": "Расчётный счёт для ИП",
        "cards/": "Бизнес-карты для ИП и ООО",
        "payservice/acquiring/": "Торговый эквайринг для ИП и ООО",
        "payservice/internet-acquiring/": "Интернет-эквайринг",
        "payservice/sbp/": "Приём оплаты по СБП",
        "start-ip/": "Регистрация ИП",
        "start-ooo/": "Регистрация ООО",
        "abp/bookkeeping/": "Альфа-Бухгалтерия для ИП и малого бизнеса",
        "salaryproject/": "Зарплатный проект",
        "profits/businesscredit/": "Кредит для бизнеса",
        "profits/overdraft/": "Овердрафт",
        "profits/creditsellers/": "Кредит для селлеров",
        "profits/factoring/": "Факторинг",
        "deposits/": "Депозиты для бизнеса",
        "ved/": "ВЭД",
        "ved/currency_control/": "Валютный контроль",
        "guarantee/": "Банковские гарантии",
        "rko/nomschet/": "Номинальный счёт для ИП и юридических лиц",
        "quick/docstariffs/": "Счёт эскроу для строительства — правила и заявления",
        "raschetnyj-schet/online-zayavka/": "Лизинг в разделе РКО",
        "start_marketplace/": "Бухгалтерия для селлеров",
        "abp/services/aysn/": "АУСН для ИП и ООО",
        "specialaccounts/": "Специальные счета для бизнеса",
        "tariffs/44fz/": "Спецсчёт для участия в закупках",
        "raschetnyj-schet/yur-lico/": "Расчётный счёт для юридических лиц",
        "raschetnyj-schet/yur-lico/valutnyi-schet/": "Валютный счёт для юридических лиц",
        "raschetnyj-schet/ip/valytnyi-schet/": "Валютный счёт для ИП",
        "ved/conversion/": "Обмен валюты для ИП и ООО",
        "profits/creditcard/": "Кредитная бизнес-карта Business One",
        "payservice/alfa-pay/": "Alfa Pay для бизнеса",
        "payservice/alfa-kassa/": "Онлайн-касса с эквайрингом",
        "payservice/oblachnaya-kassa/": "Облачная касса для ИП и ООО",
        "payservice/internet-acquiring/servis-platezhnyh-ssylok/": "Платёжные ссылки",
        "rko/nakoplenie/": "Накопительный счёт",
        "tariffs/": "Процент на остаток по тарифам РКО",
        "profits/creditline/": "Возобновляемая кредитная линия",
        "profits/kredit-na-popolnenie-oborotnyh-sredstv/": "Оборотный кредит",
        "profits/ekspress-kredit/": "Экспресс-кредит",
        "profits/kredit-s-zalogom/": "Кредит под залог для ИП и ООО",
        "profits/kredit-dlya-ip/": "Кредит для ИП",
        "profits/kredit-dlya-ooo/": "Кредит для ООО",
        "profits/autocredit/": "Автокредит для бизнеса",
        "profits/lgotnyjcredit/": "Кредит с господдержкой",
        "profits/kredit-investicionnyy/": "Инвестиционный кредит",
        "specialoffer/alfa-seller/": "Альфа-Селлер — аналитика маркетплейсов",
        "specialoffer/marketplace/": "Счёт для селлеров на маркетплейсах",
        "abp/services/business_liquidation/": "Закрытие ИП",
        "abp/services/law-advice/": "Юридические услуги для бизнеса",
        "rko/ukep/": "Квалифицированная электронная подпись",
        "abp/services/contragents-docs/": "Электронный документооборот с контрагентами",
        "abp/services/riski/": "Индикатор риска по 115-ФЗ",
        "rko/encashment/": "Инкассация наличных",
        "rko/encashmentcodes/": "Самоинкассация по коду",
        "rko/documentary/": "Аккредитивы",
        "rko/internet-bank/": "Интернет-банк Альфа-Бизнес Онлайн",
        "rko/abm/": "Мобильный банк Альфа-Бизнес",
        "rko/tamozhennye_karty/": "Таможенные платежи по таможенной карте",
        "rko/ved_konsalting/": "Бесплатная консультация по вопросам ВЭД",
        "abp/services/finanalytics/": "Финансовая аналитика для бизнеса",
        "abp/services/business_trip/": "Деловые поездки с Альфа-Командировками",
        "abp/services/police/": "Проверка штрафов ГАИ и их оплата",
        "abp/referral-business/": "Реферальная программа для бизнеса",
        "profits/business_insurance/": "Страхование кредита для бизнеса",
        "loyalty/": "Программа лояльности для бизнеса",
        "payservice/oblachnaya-kassa-vitrina/": "Оператор фискальных данных в составе тарифа кассы",
        "abp/services/svizm/": "Изменение данных ИП и ООО в ФНС",
        "abp/services/kurs-plus/": "Подписка Курс+",
        "/help/t/corp/alfaforbusiness/bukhgalteriya/obshchie-voprosi/mozhno-li-vipustit-kep-i-podat-otchyotnost-onlain/": "Электронная отчётность для ИП",
        "specialoffer/restaurants/": "Безналичные чаевые через Нетмонет",
        "payservice/mass-payments/": "Выплаты самозанятым для ИП и юридических лиц",
        "tariffs/subscription/": "Подписка на пакеты РКО",
        "specialoffer/subscriptions/": "Подписки для интернет-торговли и ресторанов",
        "/help/t/corp/services/dokumentooborot/servis-dokumentooborot/kak-sozdat-schyot-na-oplatu/": "Выставление счетов контрагентам",
        "/help/t/corp/services/kontragenti/proverka-kontragentov/kak-proverit-kontragenta-v-internet-banke/": "Проверка контрагентов",
    },
    "sber": {
        "open-accounts": "Расчётный счёт",
        "open-accounts/ip": "Расчётный счёт для ИП",
        "registraciya/otkryt-ip": "Регистрация ИП",
        "registraciya/gosudarstvennaya-registraciya-ooo": "Регистрация ООО",
        "nbs/accounting": "Онлайн-бухгалтерия для ИП и ООО",
        "bankingservice/business_cards": "Бизнес-карты",
        "bankingservice/cards/credit-businesscards": "Кредитная бизнес-карта",
        "bankingservice/cards/salaryproject": "Зарплатный проект для ИП и юридических лиц",
        "bankingservice/sberpay": "SberPay",
        "credits": "Кредит для бизнеса",
        "credits/credit-dlya-ip": "Кредит для ИП",
        "credits/overdraft": "Овердрафт",
        "credits/warranty": "Банковская гарантия",
        "credits/factoring": "Факторинг",
        "deposits": "Депозиты",
        "ved": "ВЭД",
        "nbs/ausn": "Переход на АУСН для ИП и ООО",
        "/ru/legal/bankingservice/spec-scheta/nominal-account": "Номинальный счёт юридического лица",
        "/ru/legal/bankingservice/spec-scheta": "Специальные счета",
        "eskrow-house": "Счёт эскроу для ИЖС",
        "bankingservice/acquiring_total": "Торговый эквайринг",
        "bankingservice/yookassa": "Интернет-эквайринг с ЮKassa",
        "bankingservice/sbp": "Приём оплаты через СБП",
        "bankingservice/sberpay-qr": "Оплата по QR-коду через SberPay",
        "deposits/moneybox": "Накопительный счёт для бизнеса",
        "credits/invest": "Инвестиционный кредит",
        "credits/oborot": "Оборотный кредит",
        "bankingservice/rko/contract": "Обмен валюты",
        "ved/currency_account": "Валютный счёт",
        "ecom": "Аналитика маркетплейсов в Селлви Бизнес",
        "nbs/card-website": "Конструктор сайтов с ИИ",
        "nbs/e-signature": "Электронная подпись",
        "nbs/e-invoicing": "Электронный документооборот",
        "nbs/lawyer": "Юридические услуги для бизнеса",
        "nbs/compliance": "Проверка рисков по 115-ФЗ",
        "bankingservice/rko/cash": "Самоинкассация через банкомат",
        "bankingservice/inkass": "Инкассация денежных средств",
        "nbs/sbertips": "Безналичные чаевые через СберЧаевые",
        "bankingservice/reestr": "Выплаты самозанятым",
        "kassa/buy": "Онлайн-касса Эвотор",
        "products/leasing": "Лизинг для бизнеса",
        "credits/gos_program": "Кредит с господдержкой",
        "open-accounts/seller": "Счёт для селлеров — опция «Селлер»",
        "new_sbbol": "Интернет-банк СберБизнес",
        "/mmb/ru/s_m_business/credits/seller": "Кредит для селлеров на маркетплейсах",
        "/help/business/sbbol/cred_mmb/100465": "Невозобновляемая кредитная линия для малого бизнеса и ИП",
    },
}

# A product page may document more than one distinct capability.
ALSO = {
    "alfa": {
        "cards/": ["Виртуальная карта для ИП и ООО"],
        "payservice/sbp/": ["Оплата по QR-коду через СБП"],
        "ved/": ["Валютный контроль", "Международные платежи"],
        "abp/services/business_liquidation/": ["Ликвидация ООО"],
        "abp/services/contragents-docs/": ["Конструктор документов по шаблонам"],
        "payservice/oblachnaya-kassa/": ["Маркировка товаров для ИП и ООО"],
        "specialoffer/alfa-seller/": ["Кабинет селлера"],
        "specialoffer/marketplace/": ["ИИ-помощник для продавцов на маркетплейсах"],
    },
    "sber": {
        "ved": ["Валютный контроль", "Международные платежи"],
        "open-accounts/ip": ["Подписка СберБизнес Прайм для ИП"],
    },
}


def indexed_pages(bank):
    for path, title in INDEX.get(bank, {}).items():
        url = urljoin(CATALOGS[bank].rstrip("/") + "/", path)
        for label in [title, *ALSO.get(bank, {}).get(path, [])]:
            yield url, label


# Match specific use cases before umbrella terms. Unclassified links stay in the
# source register. An anchor containing "карта сайта" is never evidence of a card.
RULES = [
    (
        "nominal",
        "rko",
        "Номинальный счёт",
        r"номинальн\w* (?:расчетн\w* )?счет|счет\w* номинальн",
    ),
    (
        "ausn",
        "services",
        "Сервисы для АУСН",
        r"\bаусн\b|\bавто ?усн\b|автоматизированн\w* упрощенн\w* систем",
    ),
    ("seller_account", "sellers", "Счёт для селлеров", "счет для селлеров"),
    ("customs", "trade", "Таможенные платежи", "таможенные платежи"),
    ("trade_advice", "trade", "Консультации по ВЭД", "консультаци.*вэд"),
    (
        "analytics",
        "services",
        "Бизнес-аналитика",
        r"^бизнес аналитика|финансовая аналитика для бизнеса",
    ),
    ("trips", "services", "Деловые поездки", "деловые поездки|альфа командировки"),
    ("fines", "payments", "Проверка автоштрафов", "проверка штрафов (гаи|гибдд)"),
    ("referral", "promo", "Реферальная программа", "^реферальная программа"),
    ("loyalty", "promo", "Программа лояльности", "^программа лояльности"),
    (
        "insurance",
        "services",
        "Страхование бизнеса",
        "^страхование (кредита )?для (малого )?бизнеса",
    ),
    ("b2b", "payments", "Приём B2B-платежей", "прием b2b платежей"),
    (
        "contract",
        "loan",
        "Финансирование контрактов",
        "^кредит на финансирование.*контрактов",
    ),
    (
        "restructuring",
        "loan",
        "Реструктуризация кредитов",
        "реструктуризаци[ия] кредитов",
    ),
    ("islamic_account", "rko", "Исламский расчётный счёт", "исламск.*расчетн.*счет"),
    ("balance", "deposit", "Процент на остаток", "процент на остаток"),
    (
        "account",
        "rko",
        "Расчётный счёт",
        r"расчетны[ей] счет|расчетно кассовое обслуживание|^рко\b|^счет для (?:ип|ооо|юридич)|открытие (?:первого |расчетного )?счета",
    ),
    ("special", "rko", "Специальный счёт", r"спец(?:иальны[ей] )?счет"),
    ("escrow", "rko", "Счёт эскроу", "счет эскроу"),
    ("business_card_credit", "card", "Кредитная бизнес-карта", "кредитн.*карт"),
    (
        "digital_card",
        "card",
        "Виртуальная карта",
        r"(?:виртуальная|цифровая) (?:бизнес )?карта",
    ),
    ("fuel", "card", "Топливная карта", "топливн.*карт"),
    (
        "card",
        "card",
        "Бизнес-карта",
        r"бизнес карт|корпоративн.*карт|карта с кэшбэком|карта бизнес|^карты$|дебетовая карта",
    ),
    ("islamic", "acquiring", "Исламский эквайринг", "исламск.*эквайринг"),
    ("web", "acquiring", "Интернет-эквайринг", "интернет эквайринг|онлайн эквайринг"),
    ("pos", "acquiring", "Торговый эквайринг", "торговый эквайринг"),
    ("sbp", "acquiring", "Приём оплаты по СБП", "прием.*сбп|сбп для бизнеса"),
    ("qr", "acquiring", "Оплата по QR-коду", r"(прием|оплата).*\bqr\b"),
    ("pay", "acquiring", "Оплата через Pay-сервис", "sberpay|t bank pay|alfa pay"),
    (
        "cashbox",
        "acquiring",
        "Онлайн-касса",
        r"онлайн касс|втб касса|^касса для (ип|ооо)|касса за",
    ),
    ("cloud", "acquiring", "Облачная касса", "облачн.*касс"),
    ("salary", "salary", "Зарплатный проект", "зарплатный проект"),
    ("deposit", "deposit", "Депозит", r"\bдепозит(?:ы|а)?\b"),
    ("savings", "deposit", "Накопительный счёт", "накопительный счет"),
    ("overdraft", "loan", "Овердрафт", "овердрафт"),
    ("gov_credit", "loan", "Кредитная линия под госконтракт", "кредитн.*госконтракт"),
    ("line", "loan", "Кредитная линия", "кредитн.*лини"),
    ("working", "loan", "Оборотный кредит", "оборотн.*кредит|кредит.*оборотн"),
    (
        "seller_credit",
        "sellers",
        "Кредит для селлеров",
        "кредит.*(?:селлер|маркетплейс)",
    ),
    ("express", "loan", "Экспресс-кредит", "экспресс кредит|срочный кредит"),
    ("secured", "loan", "Кредит под залог", "кредит.*под залог"),
    (
        "loan",
        "loan",
        "Кредит для бизнеса",
        r"^кредиты?(?: для (?:бизнеса|ип|ооо))?$|^кредит на развитие бизнеса|^онлайн кредит для малого",
    ),
    (
        "guarantee",
        "financing",
        "Банковская гарантия",
        r"банковск.*гаранти|^гарантии \d",
    ),
    ("factoring", "financing", "Факторинг", "факторинг"),
    ("lease", "financing", "Лизинг", "лизинг"),
    ("currency", "trade", "Валютный счёт", "валютный счет|счет в валюте"),
    ("control", "trade", "Валютный контроль", "валютный контроль"),
    ("exchange", "trade", "Обмен валюты", "покупка продажа валюты|обмен валюты"),
    (
        "foreign",
        "trade",
        "Международные платежи",
        "международные (расчеты|платежи)|платежи за границу",
    ),
    ("trade", "trade", "Сервисы ВЭД", r"^вэд$|услуги для вэд|экосистема вэд"),
    ("seller_book", "sellers", "Бухгалтерия для селлеров", "бухгалтер.*селлер"),
    ("seller_analysis", "sellers", "Аналитика маркетплейсов", "аналитик.*маркетплейс"),
    (
        "seller_ai",
        "sellers",
        "ИИ-ассистент селлера",
        "(?:ai|ии) (?:ассистент селлера|помощник для продавцов)",
    ),
    ("seller_cabinet", "sellers", "Кабинет селлера", "кабинет селлера"),
    ("docs", "services", "Конструктор документов", "конструктор документов"),
    ("ip", "services", "Регистрация ИП", r"регистраци\w* ип\b|открыть ип\b"),
    ("ooo", "services", "Регистрация ООО", r"регистраци\w* ооо\b|открыть ооо\b"),
    ("close_ip", "services", "Закрытие ИП", r"(?:ликвидаци|прекращени|закрыти).* ип\b"),
    ("book", "services", "Бухгалтерия", "бухгалтер"),
    (
        "legal",
        "services",
        "Юридические услуги",
        "юридические услуги|юридическая консультация",
    ),
    ("eds", "services", "Электронная подпись", "электронная подпись"),
    (
        "edo",
        "services",
        "Электронный документооборот",
        r"\bэдо\b|электронный документооборот",
    ),
    ("website", "services", "Конструктор сайтов", "конструктор сайт"),
    ("risk", "services", "Проверка рисков по 115-ФЗ", "115 фз"),
    ("self", "cash", "Самоинкассация", "самоинкассаци"),
    ("tips", "payments", "Безналичные чаевые", "безналичные чаевые|сберчаевые"),
    ("invoice", "payments", "Выставление счетов", "выставлени.*счет(ов|а)"),
    (
        "self_employed",
        "payments",
        "Выплаты самозанятым",
        "(?:расчеты|выплаты).*самозанят",
    ),
    ("subscription", "promo", "Подписки для бизнеса", r"^подписк[аи] (?!на справки)"),
    ("accreditive", "financing", "Аккредитивы", r"^аккредитив"),
    ("auto_loan", "loan", "Автокредит для бизнеса", r"^автокредит"),
    (
        "subsidized",
        "loan",
        "Кредиты с господдержкой",
        "кредит.*господдержк|льготный кредит",
    ),
    ("investment", "loan", "Инвестиционный кредит", "инвестиционный кредит"),
    ("collection", "cash", "Инкассация", "^инкассация"),
    ("online_bank", "services", "Интернет-банк", "^интернет банк|^онлайн банк"),
    ("close_ooo", "services", "Ликвидация ООО", "ликвидация ооо"),
    ("partner_check", "services", "Проверка контрагентов", "проверка контрагентов"),
    ("paylink", "acquiring", "Платёжные ссылки", "платежны[еах] ссылк"),
    ("crm", "services", "CRM для бизнеса", r"^sbercrm|^crm "),
    ("report", "services", "Электронная отчётность", "электронная отчетность"),
    (
        "registry",
        "services",
        "Изменение данных бизнеса в ФНС",
        "изменение данных .*фнс",
    ),
    ("atm", "cash", "Автоматическая депозитная машина", "депозитная машина"),
    (
        "mark",
        "services",
        "Маркировка товаров",
        "маркировке продукции|маркировка товаров",
    ),
    (
        "mobile_bank",
        "services",
        "Мобильный банк",
        "мобильное приложение сбербизнес|мобильный банк",
    ),
    (
        "posloan",
        "loan",
        "Кредитование покупателей",
        "кредитование ваших покупателей|кредит и рассрочка для клиентов",
    ),
    ("checkouts", "acquiring", "Касса самообслуживания", "касса самообслуживания"),
    (
        "assistant",
        "services",
        "ИИ-помощник для бизнеса",
        "ии помощник|ии ассистент предпринимателя",
    ),
    ("ofd", "acquiring", "Оператор фискальных данных", "оператор фискальных данных"),
]
RULES = [
    (key, category, label, re.compile(pattern))
    for key, category, label, pattern in RULES
]
LABELS = {k: (c, label) for k, c, label, _ in RULES}
# Priority while recognising text is different from the order on screen.
CATEGORY_ORDER = (
    "rko",
    "card",
    "acquiring",
    "salary",
    "deposit",
    "loan",
    "financing",
    "trade",
    "sellers",
    "services",
    "cash",
    "payments",
    "promo",
)
DISPLAY_ORDER = sorted(
    LABELS, key=lambda key: (CATEGORY_ORDER.index(LABELS[key][0]), key != "account")
)


def normalize(text):
    text = re.sub(
        r"[^а-яa-z0-9]+", " ", text.lower().replace("ё", "е").replace("\u2060", "")
    ).strip()
    return re.sub(r"\bавто ?усн\b", "аусн", text)


@lru_cache(maxsize=4096)
def family(title):
    text = normalize(title)
    return next((key for key, _, _, pattern in RULES if pattern.search(text)), None)


def segments(title):
    text = normalize(title)
    return [
        k
        for k, pat in (
            ("ИП", r"\bип\b|индивидуальн\w* предпринимател"),
            ("ЮЛ", r"\b(ооо|юл)\b|юрлиц|юридическ\w* лиц"),
        )
        if re.search(pat, text)
    ]


def msk(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
        return (dt.astimezone(store.TZ) if dt.tzinfo else dt).date()
    except ValueError:
        return None


def official(url, roots):
    domains = [
        urlsplit(u).hostname.removeprefix("www.") for u in roots if urlsplit(u).hostname
    ]
    return trusted(url, domains)


def launch(n):
    title = normalize(n["title"])
    return (
        n.get("topic") == "product"
        and not re.search(
            r"\b(не|планирует|может|запустит|готовится|закрыл|отменил|прекратил)\b",
            title,
        )
        and bool(
            re.search(
                r"\b(запустил[аи]?|представил[аи]?|появил(?:ся|ась|ись)|открыл[аи]?|новая услуга|новый продукт)\b",
                title,
            )
        )
    )


def entries(s, today, *, listed=None):
    banks = registry(s)
    known = set()
    captured = set()
    # Keep repeated labels and original order. The lookup can still select
    # the last full caption without rebuilding each URL and family twice.
    pages = {
        bank: [(url, title, family(title)) for url, title in indexed_pages(bank)]
        for bank in INDEX
        if today.isoformat() >= INDEX_DATE
    }
    index = {
        (bank, url.rstrip("/"), key): title
        for bank, rows in pages.items()
        for url, title, key in rows
    }
    for p in listings(s, listed):
        bank, url, title = p["bank"], p["url"], p["title"]
        link = (bank, url.rstrip("/"))
        if (
            bank not in banks
            or p.get("archived")
            or p.get("misses", 0)
            or not url.startswith("https://")
        ):
            known.add(link)
            continue
        if urlsplit(url).hostname == "sup.modulbank.ru" or re.search(
            r"^(условия|тарифы|ставки|документы|все о|всё о|сколько|как |подключение)|калькулятор|крупного бизнеса|инструкци",
            title,
            re.I,
        ):
            continue
        if key := family(title):
            captured.add((*link, key))
            # The live anchor may be abbreviated ("АУСН") while the product
            # page explicitly names the eligible customer groups.
            full = index.get((*link, key))
            if full and set(segments(full)) - set(segments(title)):
                title = full
            yield (
                key,
                dict(
                    bank=bank,
                    id=p["id"],
                    title=title,
                    url=url,
                    kind="catalog",
                    origin=p.get("source", ""),
                    date=p.get("seen"),
                    first=p.get("first"),
                    segments=segments(title),
                ),
            )

    for bank, rows in pages.items():
        if bank not in s.get("checks", {}):
            continue
        for url, title, key in rows:
            link = (bank, url.rstrip("/"))
            if link in known or not key:
                continue
            if (*link, key) not in captured:
                yield (
                    key,
                    dict(
                        bank=bank,
                        title=title,
                        url=url,
                        kind="index",
                        date=INDEX_DATE,
                        segments=segments(title),
                    ),
                )

    for n in s["news"]:
        bank = n.get("bank")
        day = msk(n.get("date"))
        if (
            bank not in banks
            or n.get("duplicate")
            or n.get("undated")
            or not day
            or not today - timedelta(days=89) <= day <= today
        ):
            continue
        if (
            launch(n)
            and not n.get("rss")
            and not editorial(n)
            and official(n.get("url", ""), banks[bank][1])
            and (key := family(n["title"]))
        ):
            yield (
                key,
                dict(
                    bank=bank,
                    id=n["id"],
                    title=n["title"],
                    url=n["url"],
                    kind="news",
                    date=n["date"],
                    segments=segments(n["title"]),
                    summary=n.get("summary", ""),
                ),
            )


def matrix(s, today, *, listed=None):
    grouped = defaultdict(lambda: defaultdict(list))
    for key, p in entries(s, today, listed=listed):
        grouped[key][p["bank"]].append(p)
    rows = []
    for key in DISPLAY_ORDER:
        category, label = LABELS[key]
        cells = grouped.get(key)
        if not cells:
            continue
        for items in cells.values():
            items.sort(key=lambda i: (i["kind"] == "news", len(i["title"])))
        rows.append(dict(key=key, category=category, label=label, cells=dict(cells)))
    return rows
