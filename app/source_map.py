"""Curated candidates for coverage QA. A URL alone is not evidence of product terms."""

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

ARCHIVES = {
    "ubrr": ["https://www.ubrr.ru/dlya-biznesa/tarify-dlya-biznesa/arhiv-tarifov-rko"],
    "wb": [
        "https://wb-bank.ru/documents/product-percent-rates-for-business-deposits-do-2026-04-26.pdf"
    ],
    "sber": [
        "https://www.sberbank.ru/common/img/uploaded/legal/docs/assets/usl_nso_deistvuet_s_25082026.pdf"
    ],
}

BUSINESS_NEWS = {
    "sber": [
        "https://www.sberbank.ru/ru/s_m_business/news",
        "https://www.sberbank.ru/ru/s_m_business/bankingservice/rko",
    ],
}
