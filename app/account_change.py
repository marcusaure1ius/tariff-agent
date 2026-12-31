"""Official changes to business account schedules, with both editions as evidence."""

import re
from datetime import timedelta
from decimal import Decimal

from . import (
    account_answers,
    balance_answers,
    delo_balance,
    observations,
    psb_balance,
    store,
)
from . import account_editions as ed
from .balance_inputs import amount_label, numbers
from .deposit_answers import normal

EXCLUDE = re.compile(
    r"://|www\.|новост|market\s*watch|пресс[- ]релиз|сми\b|анонс|по рынку|конкурент|выгодн|лучше|"
    r"загруз|ошибк|жалоб|сбой|недоступ|свежест|источник|почему не|сайт|страниц|"
    r"подписк|вклад|овернайт|депозит|кредит|налог|\bрко\b|расчетн\w+ счет|копилк|"
    r"за последн|динамик|истори|график|индекс|прошл\w+ (?:год|месяц|недел)"
)
CHANGE = re.compile(
    r"измен|поменя|меня[ею]|смен\w* редакц|пересмотр|сниз|повыс|вырос|выраст|разниц|отлич|"
    r"нов\w+ редакц|редакци\w* (?:с |от )?\d|сравн\w* (?:две )?редакци|январск\w+ редакци"
)
# Keep an amount like «11,01 млн» separate from the effective day.
DAY = re.compile(
    r"(?<![\w./-])(?:"
    r"(?P<year>20\d{2})-(?P<month>\d\d)-(?P<day>\d\d)|"
    r"(?P<dd>\d{1,2})[./](?P<mm>\d\d)(?:[./](?P<yyyy>\d{4}))?|"
    r"(?P<first>\d{1,2}) января(?: (?P<jan>20\d{2})(?: г(?:ода|\.)?)?)?"
    r")(?!\w|[./]\d|\s*(?:тыс|млн|млрд|₽|руб|%))"
)
JANUARY = re.compile(
    r"\b(?:в январе|с января|за январь|на январь|январск\w+)(?: (20\d\d)(?: г(?:ода|\.)?)?)?\b"
)
RETAIL = re.compile(
    r"рознич|физик|физ(?:ическ\w* )?лиц|частн\w+ лиц|для населения|граждан|b2c"
)
NOT_BASE = re.compile(
    r"приветств|промо|\bакци|надбав|вэд|итогов|заработ|доход|получу|оформ|нов\w+ клиент|партнер|льгот|бонус|"
    r"капитализац|выплат|как начис|ежемесячн|подключ|комисс|откры(?:л|т|вал)\w* (?:счет )?(?:до|с|в) \d"
)
MISSING = "Нужны обе редакции из одной свежей проверки. Проверьте загрузку обоих сборников в разделе «Источники»."
AMOUNT = "Укажите один точный остаток в рублях или запросите сравнение всех диапазонов."
PACKAGE = "Для сравнения укажите один пакет из справочника — «ДелоЛайт», «ДелоПро» или «ДелоУльтра»."
BASIS = "Здесь можно сравнить только базовые годовые ставки. Для других условий нужна отдельная проверка."


def intent(q, banks):
    if len(banks) != 1 or banks[0] not in ed.PAIRS:
        return ""
    q = normal(q)
    bank = banks[0]
    if EXCLUDE.search(q) or not account_answers.matches(bank, q):
        return ""
    if CHANGE.search(q) or re.search(r"\bс (?=\d)", q) and DAY.search(q):
        return bank
    return ""


def strip_day(q, start, today):
    matches = list(DAY.finditer(q)) + list(JANUARY.finditer(q))
    if len(matches) > 1:
        raise ValueError
    if matches:
        match = matches[0]
        if match.re is DAY:
            value = match.groupdict()
            year = value["year"] or value["yyyy"] or value["jan"]
            month = int(value["month"] or value["mm"] or 1)
            day = int(value["day"] or value["dd"] or value["first"])
            if (month, day) != (start.month, start.day):
                raise ValueError
            if re.search(
                r"(?:откры\w*|договор\w*|заключ\w*)(?: счет\w*)?(?: с| от| до)? $",
                q[: match.start()],
            ):
                raise ValueError
        else:
            year = match[1]
        if (year and int(year) != start.year) or (
            not year
            and not start - timedelta(days=60) <= today <= start + timedelta(days=60)
        ):
            raise ValueError
        q = q[: match.start()] + " " + q[match.end() :]
    elif not start - timedelta(days=30) <= today <= start + timedelta(days=30):
        raise ValueError
    if balance_answers.OTHER_DAY.search(q) or re.search(
        r"\bсегодня|следующ|позавчера|послезавтра|\bна недел", q
    ):
        raise ValueError
    return q


def select_package(q):
    names = [
        p
        for p in delo_balance.PACKAGES
        if re.search(r"\bдело[- ]?" + p[4:].casefold() + r"\b", q)
    ]
    if len(names) > 1 or re.search(
        r"\bдело[- ]?(?:лайт|про|ультра)(?:(?: |-)?(?:плюс|премиум|plus)\b|\+)|"
        r"\bдело(?!банк|лайт\b|про\b|ультра\b)[а-яa-z]+",
        q,
    ):
        raise ValueError
    if not names and re.search(
        r"по пакету|на пакете|с пакетом|по тарифу|на тарифе|пакет [«\"]|пакет (?!при|без|для)\w+",
        q,
    ):
        raise ValueError
    return names[0] if names else None


def band(bank, amount):
    if amount is None:
        return None
    if bank == "psb":
        if amount in psb_balance.BOUNDS:
            raise ValueError
        return sum(amount > d for d in psb_balance.BOUNDS)
    if amount == 50000000:
        raise ValueError
    return next(
        i
        for i, d in enumerate(delo_balance.CEILINGS)
        if d is None or amount <= Decimal(d)
    )


def read(state, bank, now):
    check = state["checks"][bank]
    start = ed.START[bank]
    at = observations.instant(check["date"]).astimezone(store.TZ)
    ed.require(check.get("key", bank) == bank and check.get("captureId"))
    ed.require(at <= now and not observations.age(check["date"], now))
    ed.require((at.date() < start) == (now.date() < start))
    basis, proof = ed.pair_evidence(bank, check, state["docs"], at)
    refs = balance_answers.references(bank, "savings", proof, now)
    ed.require(tuple(r["url"] for r in refs) == ed.PAIRS[bank])
    ed.require(all(observations.instant(p["last"]) <= at for p in proof))
    refs[0]["title"] = "Предыдущая редакция · " + refs[0]["title"]
    refs[1]["title"] = f"Редакция с {start:%d.%m.%Y} · " + refs[1]["title"]
    return ed.render(basis["values"], bank), refs, at


def compare(group, index):
    name, rows = group["name"], group["rows"]
    if index is None:
        count = group["changed"]
        detail = (
            f"изменились ставки в {count} из {len(rows)} диапазонов"
            if count
            else "все ставки совпали"
        )
    else:
        row = rows[index]
        before, after = row["before"], row["after"]
        detail = (
            f"{before} → {after}" if row["changed"] else f"{before} (без изменений)"
        )
    return f"• {name} — {detail}."


def answer(state, bank, question, now):
    if intent(question, [bank]) != bank or not bank:
        return "Уточните банк и накопительный счёт.", []
    q = normal(question)
    start = ed.START[bank]
    now = now.astimezone(store.TZ)
    if RETAIL.search(q):
        return (
            "Сравнение относится к счетам бизнеса. Для частных лиц нужна отдельная проверка.",
            [],
        )
    if balance_answers.FOREIGN.search(q):
        return "Сравнить можно только условия в рублях.", []
    if account_answers.OTHER_BASIS.search(q) or NOT_BASE.search(q):
        return BASIS, []
    try:
        q = strip_day(q, start, now.date())
    except ValueError:
        return (
            f"Доступно сравнение двух редакций на {start:%d.%m.%Y}. Уточните дату смены условий.",
            [],
        )
    try:
        amount, share = numbers(q)
        if share is not None:
            return BASIS, []
    except ValueError:
        return AMOUNT, []
    try:
        index = band(bank, amount)
    except ValueError:
        return (
            f"Ровно {amount_label(amount)} — граница диапазонов. Применимую ставку нужно уточнить у банка.",
            [],
        )
    try:
        package = select_package(q) if bank == "delo" else None
    except ValueError:
        return PACKAGE, []
    try:
        groups, refs, at = read(state, bank, now)
    except (*ed.INVALID, OverflowError):
        return MISSING, []
    published = now.date() < start
    phase = (
        "Банк опубликовал будущие условия"
        if published
        else "Сверены обе редакции после перехода"
    )
    title = f"{'ПСБ' if bank == 'psb' else 'Делобанк'} · {ed.PRODUCT[bank]} · редакция с {start:%d.%m.%Y}. {phase}."
    if published:
        title += " До этой даты новые ставки не применяются."
    check = f"Обе редакции проверены {at:%d.%m.%Y в %H:%M} МСК."
    label = "Базовые годовые ставки"
    if amount is not None:
        label += f" для остатка {amount_label(amount)}"
    lines = [compare(g, index) for g in groups if not package or g["name"] == package]
    scope = ed.SCOPE[bank]
    if index is None:
        scope += " Укажите точный остаток, чтобы увидеть ставки до и после."
    return "\n\n".join(
        (title, f"{label} [1] → [2]\n" + "\n".join(lines), scope, check)
    ), refs
