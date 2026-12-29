"""Source discovery. Each document still needs a scope and dates of validity."""

from urllib.parse import quote

EXPANSION = {
    "sovcom": (
        "Совкомбанк",
        "https://sovcombank.ru/business/raschetno-kassovoe-obsluzhivanie/msb-tarifnie-plani",
    ),
    "gpb": ("Газпромбанк", "https://www.gazprombank.ru/business/rko-tariffs-compare/"),
    "delo": ("Делобанк", "https://delo.ru/checking"),
    "mkb": ("МКБ", "https://mkb.ru/business/smb/package"),
    "uralsib": ("Уралсиб", "https://uralsib.ru/business/rko/ooo"),
    "rshb": ("Россельхозбанк", "https://www.rshb.ru/business/special/tariff"),
    "ubrr": (
        "УБРиР",
        "https://www.ubrr.ru/dlya-biznesa/tarify-dlya-biznesa/tarify-na-raschetno-kassovoe-obsluzhivanie-yuridicheskih-lic",
    ),
    "bspb": (
        "Банк «Санкт-Петербург»",
        "https://www.bspb.ru/business/settlement-service/tariffs",
    ),
    "fora": ("ФОРА-БАНК", "https://www.forabank.ru/business/uslugi-i-tarify/"),
    "hlynov": ("Хлынов", "https://www.bank-hlynov.ru/business/rko-dlya-biznesa/"),
}

PLACEMENTS = {
    "alfa": {
        "savings": "https://alfabank.ru/sme/rko/nakoplenie/",
        "deposit": "https://alfabank.ru/sme/deposits/",
        "tax": "https://alfabank.ru/sme/rko/kopilka/",
    },
    "sber": {
        "deposit": "https://www.sberbank.ru/ru/s_m_business/deposits",
        "tax": "https://www.sberbank.ru/ru/s_m_business/deposits/moneybox",
    },
    "tbank": {"deposit": "https://www.tbank.ru/business/deposit/"},
    "tochka": {
        "deposit": "https://tochka.com/business-deposits/",
        "overnight": "https://tochka.com/business-deposits/avtomaticheskiy-overnight/",
    },
    "vtb": {
        "savings": "https://www.vtb.ru/malyj-biznes/razmeshchenie-sredstv-v-depozitah/nakopitelnyj-schet/"
    },
    "psb": {"deposit": "https://www.psbank.ru/business/deposits"},
    "ozon": {"savings": "https://help-bank.ozon.ru/business/income_account"},
    "wb": {"deposit": "https://wb-bank.ru/documents/business"},
    "modul": {"deposit": "https://modulbank.ru/depozity/"},
    "raif": {"tax": "https://www.raiffeisen.ru/business/dist/piggy-bank/"},
    "sovcom": {"overnight": "https://sovcombank.ru/business/depoziti-msb/avtoovernait"},
    "gpb": {"overnight": "https://www.gazprombank.ru/business/overnight/"},
    "delo": {"savings": "https://delo.ru/nakopitelny_schet"},
    "mkb": {"deposit": "https://mkb.ru/business/smb/deposit"},
    "uralsib": {"deposit": "https://uralsib.ru/business/depozity/upravlyaemiy"},
    "rshb": {"deposit": "https://www.rshb.ru/business/deposits/small"},
    "ubrr": {"deposit": "https://www.ubrr.ru/dlya-biznesa/depozity"},
    "bspb": {"deposit": "https://www.bspb.ru/business/deposits"},
    "fora": {"deposit": "https://www.forabank.ru/business/deposits/"},
    "hlynov": {"deposit": "https://www.bank-hlynov.ru/business/deposits/"},
}

# Older static editions are useful for testing. They must not be a live fallback.
ARCHIVES = {
    "ozon": [
        "https://ir-20.ozone.ru/s3/ob-landing/static/docs/ecom/products/rules/"
        + quote(
            "2025.05.19 - Тарифы «Ozon Счёт для бизнеса» (вступают в силу 01 июня 2025 года).pdf"
        )
    ],
    "ubrr": ["https://www.ubrr.ru/dlya-biznesa/tarify-dlya-biznesa/arhiv-tarifov-rko"],
    "wb": [
        "https://wb-bank.ru/documents/product-percent-rates-for-business-deposits-do-2026-04-26.pdf"
    ],
    "sber": [
        "https://www.sberbank.ru/common/img/uploaded/legal/docs/assets/usl_nso_deistvuet_s_25082026.pdf"
    ],
}

BUSINESS_NEWS = {
    "sber": ["https://www.sberbank.ru/ru/s_m_business/news"],
    "tbank": ["https://www.tbank.ru/about/business/news/"],
    "raif": ["https://www.raiffeisen.ru/business/promo/news/"],
    "bspb": ["https://www.bspb.ru/news?client_type_id=9"],
}

NEWSROOMS = {
    "sovcom": "https://sovcombank.ru/about/press-center",
    "gpb": "https://www.gazprombank.ru/press/press/",
    "delo": "https://delo.ru/news/news",
    "mkb": "https://ir.mkb.ru/press-center",
    "uralsib": "https://uralsib.ru/blog",
    "rshb": "https://www.rshb.ru/news/",
    "ubrr": "https://www.ubrr.ru/o-banke/press-centr/novosti-banka",
    "bspb": "https://www.bspb.ru/about/press-center",
    "fora": "https://www.forabank.ru/news/",
    "hlynov": "https://www.bank-hlynov.ru/journal/news/",
}

# A bank may publish full terms as downloads on its package page.
BOOK_INDEX = {
    "alfa": "https://alfabank.ru/sme/rko/tariffs/pdftariffs/",
    "sber": "https://www.sberbank.ru/ru/s_m_business/bankingservice/rko/tariffs",
    "tbank": "https://www.tbank.ru/business/tariffs/",
    "tochka": "https://tochka.com/documents-list/",
    "vtb": "https://www.vtb.ru/malyj-biznes/tarify-i-komissii/",
    "psb": "https://www.psbank.ru/business/cashservice/rates",
    "ozon": "https://finance.ozon.ru/business/rko#landing-tariffs",
    "wb": "https://wb-bank.ru/documents/business",
    "modul": "https://modulbank.ru/documents/",
    "raif": "https://www.raiffeisen.ru/business/rko/accounts/",
    "sovcom": "https://sovcombank.ru/pages/tarifi-dlya-yul-i-ip-",
    "gpb": "https://www.gazprombank.ru/business/account-open/",
    "delo": "https://delo.ru/checking",
    "mkb": "https://mkb.ru/business/smb/package",
    "uralsib": "https://uralsib.ru/tarify/business",
    "rshb": "https://www.rshb.ru/business/special/tariff",
    "ubrr": EXPANSION["ubrr"][1],
    "bspb": EXPANSION["bspb"][1],
    "fora": "https://www.forabank.ru/business/uslugi-i-tarify/",
    "hlynov": "https://www.bank-hlynov.ru/business/rko-dlya-biznesa/",
}

PRODUCT_PAGES = {
    "sber": "https://www.sberbank.ru/ru/s_m_business/bankingservice/rko",
    "rshb": "https://www.rshb.ru/business/rko-smb",
    "ubrr": "https://www.ubrr.ru/dlya-biznesa/rasschetno-kassovoe-obsluzhivanie/tarify-rko",
    "bspb": "https://www.bspb.ru/business/settlement-service/tariffs/delovoy-standard",
    "fora": "https://www.forabank.ru/landings/rko/",
    "uralsib": "https://uralsib.ru/business/vse-tarify-rko",
}
