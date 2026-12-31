"""Source discovery. Each document still needs a scope and dates of validity."""

from urllib.parse import quote

from . import bspb_rules, raif_register

TOPIC = {
    "savings": r"накопительн\w*\s+сч[её]т\w*|сч[её]т-?копилк\w*",
    "deposit": r"(?<!\w)(?:депозит(?:ы|а|ам|ами|ах|е|ом|у|ов)?|депозитн\w+\s+сч[её]т\w*|срочн\w+\s+вклад\w*)(?!\w)",
    "overnight": r"овернайт\w*|overnight",
    "tax": r"налогов\w*\s+копилк\w*|(?:резерв(?:ировани\w*)?|копилк\w*)\s+(?:для|на|под)\s+(?:уплату\s+)?налог\w*|автоматическ\w*\s+(?:откладыва\w+|резервир\w+)\s+(?:деньги\s+|средства\s+)?на\s+налог\w*",
}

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

# Candidate sources by direction. A listing does not prove product availability.
PLACEMENTS = {
    "alfa": {
        "savings": "https://alfabank.ru/sme/rko/nakoplenie/",
        "deposit": "https://alfabank.ru/sme/deposits/",
        "tax": "https://alfabank.ru/sme/rko/kopilka/",
        "overnight": "https://alfabank.ru/sme/deposits/online/?tab=overnajt",
    },
    "sber": {
        "deposit": "https://www.sberbank.ru/ru/s_m_business/deposits",
        "overnight": "https://www.sberbank.ru/ru/s_m_business/deposits",
        "tax": "https://www.sberbank.ru/ru/s_m_business/deposits/moneybox",
        "savings": "https://www.sberbank.ru/ru/s_m_business/deposits/moneybox",
    },
    "tbank": {
        "deposit": "https://www.tbank.ru/business/deposit/",
        "overnight": "https://www.tbank.ru/business/overnight/",
        "tax": "https://www.tbank.ru/business/cashbox/",
    },
    "tochka": {
        "deposit": "https://tochka.com/business-deposits/",
        "overnight": "https://tochka.com/business-deposits/avtomaticheskiy-overnight/",
        "tax": "https://tochka.com/questions/chto-takoe-kopilka-na-nalogi-i-kak-eyo-podklyuchit/",
    },
    "vtb": {
        "deposit": "https://www.vtb.ru/malyj-biznes/razmeshchenie-sredstv-v-depozitah/",
        "savings": "https://www.vtb.ru/malyj-biznes/razmeshchenie-sredstv-v-depozitah/nakopitelnyj-schet/",
        "overnight": "https://www.vtb.ru/malyj-biznes/razmeshchenie-sredstv-v-depozitah/overnayt/",
    },
    "psb": {
        "deposit": "https://www.psbank.ru/business/deposits",
        "savings": "https://www.psbank.ru/business/deposits/nakopitelnyj-schet",
    },
    "ozon": {"savings": "https://help-bank.ozon.ru/business/income_account"},
    "wb": {
        "deposit": "https://wb-bank.ru/documents/business",
        "overnight": "https://wb-bank.ru/documents/business",
    },
    "modul": {"deposit": "https://modulbank.ru/depozity/"},
    "raif": {
        "tax": "https://www.raiffeisen.ru/business/dist/piggy-bank/",
        "deposit": raif_register.REGISTER,
    },
    "sovcom": {
        "overnight": "https://sovcombank.ru/business/depoziti-msb/avtoovernait",
        "deposit": "https://sovcombank.ru/business/depoziti-msb/depoziti-dlya-biznesa",
        "savings": "https://sovcombank.ru/business/depoziti-msb/nakopitelnii-schet",
    },
    "gpb": {
        "overnight": "https://www.gazprombank.ru/business/overnight/",
        "deposit": "https://www.gazprombank.ru/business/depozit-all/",
    },
    "delo": {
        "savings": "https://delo.ru/nakopitelny_schet",
        "deposit": "https://delo.ru/services/online_deposit",
    },
    "mkb": {"deposit": "https://mkb.ru/business/smb/deposit"},
    "uralsib": {
        "deposit": "https://uralsib.ru/business/depozity/upravlyaemiy",
        "overnight": "https://uralsib.ru/business/depozity",
    },
    "rshb": {"deposit": "https://www.rshb.ru/business/deposits/small"},
    "ubrr": {
        "deposit": "https://www.ubrr.ru/dlya-biznesa/depozity",
        "savings": "https://www.ubrr.ru/dlya-biznesa/rasschetno-kassovoe-obsluzhivanie/nachislenie-procentov-na-ostatki-na-schetah",
    },
    "bspb": {
        "deposit": "https://www.bspb.ru/business/deposits",
        "tax": bspb_rules.SERVICE,
    },
    "fora": {"deposit": "https://www.forabank.ru/business/deposits/"},
    "hlynov": {
        "deposit": "https://www.bank-hlynov.ru/business/deposits/",
        "overnight": "https://www.bank-hlynov.ru/business/deposits/biznes-overnayt/",
    },
}

URAL_CLASSIC = "https://uralsib.ru/business/depozity/klassicheskiy"
URAL_CONDITIONS = (
    "https://uralsib.ru/api/directory-engine/files/rates/uslovia-depozity_sayyu8ny.pdf"
)
UBRR_DETAIL = "https://www.ubrr.ru/dlya-biznesa/depozity/bez-popolneniya-i-chastichnogo-izyatiya/idepozit"
UBRR_PROMOTION = (
    "https://www.ubrr.ru/sites/default/files/ue/akciya-svoi-v-pribyli-po-15.01.2027.pdf"
)
TOCHKA_AUTO_RULES = "https://tochka.com/links/autoplacement"
SOVCOM_SAVINGS_RULES = "https://sovcombank.ru/document/18111"

# Product help and individual product pages complement (never replace) the catalogue.
PLACEMENT_PAGES = {
    "tochka": {PLACEMENTS["tochka"]["deposit"]: ["overnight"]},
    "uralsib": {URAL_CLASSIC: ["deposit"]},
    "ubrr": {UBRR_DETAIL: ["deposit"]},
    "tbank": {
        "https://www.tbank.ru/business/deposit/rates/": ["deposit"],
        "https://www.tbank.ru/business/deposites/": ["deposit"],
    },
    "sber": {
        "https://www.sberbank.ru/ru/s_m_business/assetsandinvestment/assets": [
            "deposit"
        ]
    },
    "modul": {"https://sup.modulbank.ru/deposit": ["deposit"]},
    "bspb": {
        bspb_rules.REGISTER: ["tax", "deposit", "overnight"],
        "https://www.bspb.ru/business/deposits/classic": ["deposit"],
        "https://www.bspb.ru/business/deposits/classic-p": ["deposit"],
        "https://www.bspb.ru/business/deposits/universal": ["deposit"],
        "https://www.bspb.ru/business/deposits/individual": ["deposit"],
    },
}

# Several products may share an edition. Download it just once per scope.
DELO_REFERENCE = "https://delo.ru/documents/" + quote(
    "Тарифный_справочник_ПАО_Банк_Синара.pdf"
)
DELO_JANUARY = "https://cdn.sinara.ru/files/tarifnyj_spravochnik_01012027.pdf"
PSB_FOLDER = (
    "https://www.psbank.ru/qpstorage/psb/images/business/deposits/dengi_v_dele/"
)
PSB_DECEMBER = PSB_FOLDER + "tarify_s_28122026.docx"
PSB_JANUARY = PSB_FOLDER + "tarify_s_11012027.docx"
OZON_BOOK = "https://finance.ozon.ru/documents/businesstariffs"
PLACEMENT_FILES = {
    "ozon": {
        OZON_BOOK: [
            "Сборник РКО · накопительный счёт и срочные депозиты",
            ["savings", "deposit"],
        ],
    },
    "raif": {
        raif_register.RULES: [
            "Срочные депозиты для организаций и ИП · общие условия",
            ["deposit"],
        ],
        raif_register.TIMES: ["Сроки подачи заявок на депозит по городам", ["deposit"]],
    },
    "sovcom": {
        SOVCOM_SAVINGS_RULES: [
            "Накопительный счёт · порядок начисления и выплаты процентов",
            ["savings"],
        ]
    },
    "psb": {
        PSB_DECEMBER: ["«Деньги в деле» с 28 декабря 2026 года", ["savings"]],
        PSB_JANUARY: ["«Деньги в деле» с 11 января 2027 года", ["savings"]],
    },
    "tochka": {
        TOCHKA_AUTO_RULES: ["Правила автоматического размещения средств", ["overnight"]]
    },
    "delo": {
        DELO_REFERENCE: ["Справочник Банка Синара · Приложение 12", ["savings"]],
        DELO_JANUARY: [
            "Справочник Банка Синара с 01.01.2027 · Приложение 12",
            ["savings"],
        ],
    },
    "ubrr": {
        UBRR_PROMOTION: ["Условия акции «Свои в прибыли»", ["deposit"]],
        "https://www.ubrr.ru/sites/default/files/ds_k_dbs_ezhednevn.pdf": [
            "Проценты на ежедневный остаток · соглашение к договору банковского счёта",
            ["savings"],
        ],
        "https://www.ubrr.ru/sites/default/files/ds_k_dkbo_ezhednevn_.pdf": [
            "Проценты на ежедневный остаток · соглашение к договору комплексного обслуживания",
            ["savings"],
        ],
    },
    "sber": {
        "https://www.sberbank.ru/common/img/uploaded/legal/docs/assets/usloviya-depozita-do-vostrebovaniya-kopilka.pdf": [
            "Вклад до востребования «Копилка»",
            ["savings", "tax"],
        ],
        "https://www.sberbank.ru/common/img/uploaded/legal/docs/assets/usl_depo.pdf": [
            "Условия размещения средств во вклад",
            ["deposit"],
        ],
        "https://www.sberbank.ru/common/img/uploaded/legal/docs/assets/obsh_usl.pdf": [
            "Общие условия размещения средств",
            ["deposit"],
        ],
    },
    "tbank": {
        "https://cdn.tbank.ru/static/documents/business-tariff-tpd-classic-cny.pdf": [
            "Депозиты для бизнеса в китайских юанях",
            ["deposit"],
        ],
        "https://cdn.tbank.ru/static/documents/43d45d85-75f9-4b72-9e53-e976b765be7f.pdf": [
            "Общие условия для бизнеса, раздел о вкладе овернайт",
            ["overnight"],
        ],
        "https://cdn.tbank.ru/static/documents/business-tariff-deposit.pdf": [
            "Условия размещения депозитов",
            ["deposit"],
        ],
        "https://cdn.tbank.ru/static/documents/business-tariff-deposit-overnight.pdf": [
            "Тарифы овернайт",
            ["overnight"],
        ],
    },
    "bspb": {
        bspb_rules.DEPOSITS: [
            "Правила депозитных операций и автоовернайта",
            ["deposit", "overnight"],
        ],
        bspb_rules.RULES: [
            "Правила РКО · приложение 5 о налоговой копилке",
            ["tax"],
        ],
        bspb_rules.APPENDIX: [
            "Условия услуги «Налоговая копилка»",
            ["tax"],
        ],
    },
    "uralsib": {
        URAL_CONDITIONS: [
            "Условия размещения депозитов",
            ["deposit"],
        ]
    },
    "wb": {
        "https://wb-bank.ru/documents/obshchie-usloviya-dogovora-razmeshcheniya-denezhnyh-sredstv.pdf": [
            "Общие условия размещения средств",
            ["deposit", "overnight"],
        ],
        "https://wb-bank.ru/documents/product-percent-rates-for-business-deposits-30-12-2026.pdf": [
            "Ставки по депозитам с 30 декабря по 10 января",
            ["deposit", "overnight"],
        ],
        "https://wb-bank.ru/documents/product-percent-rates-for-business-deposits.pdf": [
            "Ставки по депозитам для бизнеса",
            ["deposit", "overnight"],
        ],
        "https://wb-bank.ru/documents/deposit-overnight.pdf": [
            "Депозит овернайт",
            ["overnight"],
        ],
        "https://wb-bank.ru/documents/deposit-classic.pdf": [
            "Классический депозит",
            ["deposit"],
        ],
    },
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
