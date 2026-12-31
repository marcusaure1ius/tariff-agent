"""Facts published by banks which cannot be used as a payable yield.

An exact, contiguous paragraph can support a limit, a headline ceiling or a
published indication. No notice can produce an Offer, an accrual, or a rank.
"""

import hashlib
import json
import re
from decimal import Decimal

from . import deposit_grid, placement_original, tochka_grid
from .source_map import PLACEMENTS, SOVCOM_SAVINGS_RULES, URAL_CLASSIC, URAL_CONDITIONS
from .source_map import TOCHKA_AUTO_RULES as AUTO_RULES

SITE = "На сайте банка"
AUTO_DIGEST = "3e82f91592fa4f0186bb8b96cfe0e2b04cef63e0ea8af31d3a7630d9b5445b6d"
AUTO_TEXT = "2ded6bcc27b4aa10e3572d3cc8f1c88c800289c6e0d14b797d23f2ce10f0947d"
RATE = r"(0|[1-9]\d?(?:[,.]\d{1,3})?|0[,.]\d{1,3})"
AUTO = re.compile(
    r"^Условия размещения автоовернайта\nСтавка "
    + RATE
    + r"% годовых Независимо от суммы размещения\n"
    r"Сумма от 3 млн до 1 млрд ₽ Если сумма на счёте меньше, деньги не уйдут на депозит\n"
    r"Подходящий тариф «Развитие», «Селлер Про», «Корпоративный» и архивный тариф «Всё и сразу»$",
    re.M,
)
ELIGIBLE = re.compile(
    r"^Подключить автоматическое размещение могут:\nюридические лица и ИП;\n"
    r"только резиденты РФ;\nклиенты на тарифах «Развитие», «Корпоративный», «Селлер Про», «Всё и сразу»\.$",
    re.M,
)
FLOATING = re.compile(
    r"^До " + RATE + r"% годовых Для новых клиентов по депозиту с плавающей ставкой$",
    re.M,
)
PRIME = re.compile(
    r"^Открыть овернайт можно на срок от 1 до 6 дней\. Минимальная сумма:\n"
    r"500 000 ₽ — для клиентов СберБизнеса с любой платной подпиской СберБизнес Прайм,\n"
    r"10 млн ₽ — для всех остальных\.$",
    re.M,
)
SHORT = re.compile(
    r"^1\. Без пополнения и досрочного отзыва\n"
    r"На срок от 7 до 1096 дней — без ограничения по сумме\.\n"
    r"На срок от 1 до 6 дней — на сумму от 500 000 ₽ до 10 млн ₽ — с платной подпиской Бизнес Прайм; "
    r"более 10 млн ₽ — с любым тарифом на обслуживание счёта\.$",
    re.M,
)
ACTUAL = re.compile(
    r"1\.9\. Актуальная продуктовая ставка на дату размещения денег на депозите\s+"
    r"указана в интернет-банке в разделе «Авторазмещение»\."
)
SUPPORTED = {
    ("tochka", "overnight"): AUTO,
    ("sber", "deposit"): FLOATING,
    ("sber", "overnight"): PRIME,
}


def unique(pattern, text):
    hits = list(pattern.finditer(text))
    return hits[0] if len(hits) == 1 else None


def recent(files, product, url, now, kind):
    # Match the actual fetched target, not a redirected retail article, a
    # manual import or the most favourable of overlapping active revisions.
    matches = [
        m
        for m in files
        if m.kind == kind
        and m.url == url
        and product in m.topics
        and m.item.get("active")
    ]
    if len(matches) != 1:
        return None
    m = matches[0]
    return m if m.current_at(url, now) else None


# The posted form has no effective date. The two payment schedules are
# useful to an analyst but the bank reserves the right to change the
# welcome period and rates without updating this file.
SOVCOM_DOCX = "14d40b3c132d8eaea122c68716ced6a42ddbe369f12a7d1343492695186d9a9d"
SOVCOM_TEXT = "fc81ebf1e65fccf547b80b89ad353c4be99f65f8e99992a9feb8bdf467446b49"


def text_digest(blocks):
    raw = json.dumps(blocks, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def sovcom_savings(book):
    if (
        book is None
        or book.bank != "sovcom"
        or book.item.get("kind") != "docx"
        or book.item.get("hash") != SOVCOM_DOCX
        or book.item.get("ocr")
        or book.item.get("clipped")
        or text_digest(book.blocks) != SOVCOM_TEXT
    ):
        return None
    locations = [f"Абзац {i}" for i in (5, 13, 77, 78, 79, 80, 81, 86, 87)]
    if not all(book.blocks.get(loc) for loc in locations):
        return None
    return dict(
        title="Два варианта начисления по накопительному счёту",
        summary=(
            "В обоих вариантах банк считает проценты ежедневно по остатку на начало операционного дня. "
            "Для варианта «Каждый день» в документе указан один счёт с лимитом 10 млн ₽. "
            "Для «Каждый месяц» выплата приходится на число открытия счёта. "
            "Приветственная ставка предусмотрена только для первого счёта с таким начислением."
        ),
        action=(
            "В документе не заполнена дата начала действия. Проверьте применимую редакцию, "
            "ставку и срок приветственного периода у банка. Доход и место в сравнении не рассчитаны."
        ),
        proof=[book.evidence(loc, book.blocks[loc]) for loc in locations],
        observed=book.last,
    )


# The bank describes a target amount derived from accounting tasks. Navigation
# around the FAQ can change. Keep the entire uninterrupted explanation together.
TOCHKA_TASKS = "3d77417c17e0c7f2f3b944cca1151621a93e8c7263da053331f620668c185ec0"


def task_reserve(page):
    if not page or page.bank != "tochka":
        return None
    text = page.blocks.get(SITE, "")
    if page.item.get("hash") != hashlib.sha256(text.encode()).hexdigest():
        return None
    lines = text.splitlines()
    first = "Что такое Копилка на налоги"
    last = "Как подключить Копилку на налоги"
    if lines.count(first) != 1 or lines.count(last) != 1:
        return None
    section = lines[lines.index(first) : lines.index(last) + 1]
    if (
        len(section) != 39
        or "[…]" in section
        or hashlib.sha256("\n".join(section).encode()).hexdigest() != TOCHKA_TASKS
    ):
        return None
    return dict(
        title="Копилка на налоги · по предстоящим платежам",
        summary=(
            "Для ИП на УСН «Доходы» с платной Онлайн-бухгалтерией. "
            "Исключены тарифы с сотрудниками и АУСН. Точка учитывает доходные "
            "поступления и прекращает отчисления, когда собрана нужная сумма. "
            "За 14 дней до уплаты взносов сервис резервирует максимум доступных средств."
        ),
        reserveMode="tasks",
        action=(
            "Для расчёта нужны суммы и сроки платежей из Онлайн-бухгалтерии. "
            "Ставка на остаток по этому описанию не подтверждена."
        ),
        proof=[page.evidence(SITE, section[i]) for i in (11, 1, 3, 4, 12, 35, 37)],
        observed=page.last,
    )


# Only the ceiling is allowed to vary in the contiguous product block.
# A rate from section 6.2 (Online) or the demand clause is not the rate in 6.1.
URAL_TEMPLATE = "cbf31e4e38b97caab062690fd318186a8f0bd2645b5e3bc299b3c9e716fd8c30"
URAL_DIGEST = "eae72340d469000a44158b1fba080df43c6b19d95f08ac536197f206a051f9a3"
URAL_TEXT = "b9a0f781531060325e3743ea3c5d5df3ef99cb1b0f7065b942686e67e050c65f"


def classic_section(text):
    lines = text.splitlines()
    start, stop = "Депозит «Классический»", "Посмотреть все условия"
    if lines.count(start) != 1 or lines.count(stop) != 1:
        return None
    section = lines[lines.index(start) : lines.index(stop) + 1]
    if len(section) != 30 or "[…]" in section:
        return None
    match = re.fullmatch(r"до " + RATE + r"%", section[1])
    template = "\n".join([start, "RATE", *section[2:]])
    if (
        not match
        or not 0 < Decimal(match[1].replace(",", ".")) < 100
        or hashlib.sha256(template.encode()).hexdigest() != URAL_TEMPLATE
    ):
        return None
    return section, match[1].replace(".", ",")


def classic_deposit(page, book):
    if (
        not page
        or not book
        or page.bank != "uralsib"
        or book.bank != page.bank
        or book.item.get("kind") != "pdf"
        or book.item.get("hash") != URAL_DIGEST
        or book.item.get("ocr")
        or book.item.get("clipped")
        or text_digest(book.blocks) != URAL_TEXT
    ):
        return None
    text = page.blocks.get(SITE, "")
    if hashlib.sha256(text.encode()).hexdigest() != page.item.get("hash"):
        return None
    if not (found := classic_section(text)):
        return None
    section, rate = found
    seven = book.blocks.get("Стр. 7", "").splitlines()
    eight = book.blocks.get("Стр. 8", "").splitlines()
    if (
        len(seven) < 59
        or len(eight) < 8
        or not seven[40].startswith("6.1. ")
        or not eight[7].startswith("6.2. ")
    ):
        return None
    proof = [
        page.evidence(SITE, "\n".join(section[:7])),
        book.evidence("Стр. 7", seven[28].split(". В случае")[0] + "."),
        book.evidence("Стр. 7", "\n".join(seven[44:48])),
        book.evidence("Стр. 7", "\n".join(seven[51:55])),
        page.evidence(SITE, "\n".join(section[23:27])),
        book.evidence("Стр. 7", "\n".join(seven[57:59])),
        book.evidence("Стр. 8", "\n".join(eight[2:7])),
    ]
    return dict(
        title="Депозит «Классический» в рублях",
        summary=f"От 500 000 ₽ на срок от одного дня до 36 месяцев. На сайте указано до {rate}% годовых. Точную ставку фиксируют в заявке.",
        action="Проценты можно получать ежемесячно или в конце срока. Есть вариант с ежемесячной капитализацией.",
        program="uralsib-classic",
        proof=proof,
        observed=page.last,
    )


def classic_eligibility(scenario):
    """The accepted scenario range of 1–730 days is within the bank's 36 months."""
    reasons = []
    if scenario.amount < 500000:
        shortage = (
            f"{500000 - scenario.amount:,.2f}".replace(",", " ")
            .replace(".", ",")
            .removesuffix(",00")
        )
        reasons.append(f"До минимальной суммы не хватает {shortage} ₽.")
    if scenario.early:
        reasons.append("По условиям на сайте досрочное расторжение не предусмотрено.")
    if scenario.promo:
        reasons.append("Для выбранной акции нет подтверждённых условий.")
    return " ".join(reasons) if reasons else "Сумма и срок подходят."


def headline(pattern, text):
    found = unique(pattern, text)
    if not found:
        return None
    if pattern is not PRIME:
        raw = found[1].replace(".", ",")
        if not 0 < Decimal(raw.replace(",", ".")) < 100:
            return None
        if pattern is FLOATING:
            if (
                len(
                    re.findall(
                        r"^До .+? годовых Для новых клиентов по депозиту", text, re.M
                    )
                )
                != 1
            ):
                return None
        else:
            eligible = unique(ELIGIBLE, text)
            if (
                not eligible
                or text.count("Условия размещения автоовернайта") != 1
                or text.count("годовых Независимо от суммы размещения") != 1
            ):
                return None
    return found


def auto_original(book, check):
    try:
        return bool(
            placement_original.original(
                book, "tochka", AUTO_RULES, check or {}, (AUTO_DIGEST, AUTO_TEXT)
            )
        )
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        return False


def notice(bank, product, files, now, *, check=None):
    if bank == "bspb" and product in ("deposit", "overnight"):
        from . import bspb_deposits, bspb_rules

        return bspb_deposits.notice(
            product,
            recent(files, product, bspb_rules.REGISTER, now, "page"),
            recent(files, product, bspb_rules.DEPOSITS, now, "book"),
            check or {},
            now,
        )
    if (bank, product) == ("raif", "deposit"):
        from . import raif_deposits as raif

        return raif.notice(
            recent(files, product, raif.REGISTER, now, "page"),
            recent(files, product, raif.RULES, now, "book"),
            recent(files, product, raif.TIMES, now, "book"),
            check or {},
        )
    if (bank, product) == ("tochka", "deposit"):
        return tochka_grid.notice(recent(files, product, tochka_grid.URL, now, "page"))
    if (bank, product) == ("uralsib", "deposit"):
        return classic_deposit(
            recent(files, product, URAL_CLASSIC, now, "page"),
            recent(files, product, URAL_CONDITIONS, now, "book"),
        )
    if (bank, product) == ("tochka", "tax"):
        return task_reserve(
            recent(files, product, PLACEMENTS[bank][product], now, "page")
        )
    if (bank, product) == ("sovcom", "savings"):
        return sovcom_savings(recent(files, product, SOVCOM_SAVINGS_RULES, now, "book"))
    if bank == "alfa" and product in {"savings", "tax"}:
        from . import alfa_savings

        books = {
            url: recent(files, product, url, now, "book")
            for url in alfa_savings.book_urls()
        }
        return alfa_savings.notice(books, product, check or {}, now.date())
    if (bank, product) == ("psb", "savings"):
        from . import psb_balance

        books = {
            url: recent(files, product, url, now, "book")
            for url in psb_balance.EDITIONS
        }
        return psb_balance.notice(books, check or {}, now.date())
    if (bank, product) == ("ubrr", "deposit"):
        catalog = recent(files, product, PLACEMENTS[bank][product], now, "page")
        if not catalog or catalog.bank != bank:
            return None
        return deposit_grid.notice(
            catalog,
            recent(files, product, deposit_grid.DETAIL, now, "page"),
            recent(files, product, deposit_grid.PROMOTION, now, "book"),
            now,
        )
    pattern = SUPPORTED.get((bank, product))
    if not pattern:
        return None
    page = recent(files, product, PLACEMENTS[bank][product], now, "page")
    if not page or page.bank != bank:
        return None
    text = page.blocks.get(SITE, "")
    if not (found := headline(pattern, text)):
        return None
    proof = [page.evidence(SITE, found[0])]
    flags = {}
    if pattern is PRIME:
        if text.count("Открыть овернайт можно на срок") != 1:
            return None
        title = "Минимум зависит от подписки"
        summary = "От 500 тыс. ₽ с платной подпиской СберБизнес Прайм. Для остальных клиентов от 10 млн ₽. Срок от 1 до 6 дней."
        action = "Проверьте ставку на нужный срок и стоимость подписки."
        # The FAQ and the separate description of the non-callable deposit
        # differ at one boundary. They are not an offer for every tariff.
        if extra := unique(SHORT, text):
            proof.append(page.evidence(SITE, extra[0]))
            flags["checkThreshold"] = True
            summary += " В разделе о депозите без пополнения и досрочного отзыва для любого тарифа указано «более 10 млн ₽»."
            action = (
                "Для суммы ровно 10 млн ₽ без платной подписки уточните доступность у банка. "
                + action
            )
    else:
        raw = found[1].replace(".", ",")
        if pattern is FLOATING:
            title = "Плавающая ставка для новых клиентов"
            summary = f"Банк указывает верхнюю границу до {raw}% годовых."
            action = "Уточните формулу ставки, срок её действия и условия для нового клиента."
        else:
            eligible = unique(ELIGIBLE, text)
            proof.append(page.evidence(SITE, eligible[0]))
            title = "Автоматический овернайт"
            summary = f"На сайте указано {raw}% годовых для резидентов РФ. Диапазон от 3 млн до 1 млрд ₽ зависит от свободного остатка. Есть ограничения по тарифу."
            action = "Проверьте доступность на своём тарифе, точную ставку и лимит в интернет-банке."
            book = recent(files, product, AUTO_RULES, now, "book")
            if (
                book
                and book.bank == bank
                and book.item["hash"] == AUTO_DIGEST
                and not book.item.get("ocr")
            ):
                clause = unique(ACTUAL, book.blocks.get("Стр. 1", ""))
                if clause and auto_original(book, check):
                    flags["originalChecked"] = True
                    proof.append(book.evidence("Стр. 1", clause[0]))
                    action = "По п. 1.9 ставку на день размещения нужно проверить в интернет-банке в разделе «Авторазмещение»."
    result = dict(
        title=title,
        summary=summary,
        action=action,
        proof=proof,
        observed=page.last,
        **flags,
    )
    if pattern is AUTO:
        return tochka_grid.cross_check(
            result, recent(files, product, tochka_grid.URL, now, "page"), raw
        )
    return result
