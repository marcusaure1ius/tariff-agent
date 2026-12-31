"""Read a complete business deposit table as an indication, never as booked income."""

import re
from datetime import date
from decimal import Decimal

from .source_map import UBRR_DETAIL, UBRR_PROMOTION

DETAIL, PROMOTION = UBRR_DETAIL, UBRR_PROMOTION

SITE = "На сайте банка"
PROMO_HASH = "76a660442abced7dad915eae0a543682a8b69f1bc6398e056318c3af9f370f5d"
BOUNDS = (100000, 500000, 1000000, 10000000, 30000000)
HEADERS = ("100–500 тыс.", "500 тыс. – 1 млн", "1–10 млн", "10–30 млн", "От 30 млн")
HEAD = (
    "Срок депозита 100-500 тыс. ₽ 500 тыс. - 1 млн ₽ 1-10 млн ₽ 10-30 млн ₽ от 30 млн ₽"
)
TITLE = "«айДепозит» с открытием онлайн"
RATE = r"(?:0|[1-9]\d?)(?:[,.]\d{1,3})?"
CATALOG = re.compile(
    r"^айДепозит\nОнлайн депозит без пополнения и изъятия\n"
    r"Сумма\nот 100 000 ₽\nСрок\nот 1 до 180 дней\nСтавка\nдо ("
    + RATE
    + r")% годовых$",
    re.M,
)
DESCRIPTION = re.compile(
    r"^от 100 000 ₽\nот 1 до 180 дней\nдо (" + RATE + r")% годовых\n"
    r"Условия депозита\nОформление\nв интернет-банке\nПополнение\nне предусмотрено\n"
    r"Изъятие\nне предусмотрено\nВыплата процентов\nежемесячно Доступно для юридических лиц\n"
    r"или в конце срока\nСтавка по депозиту\nРассчитывается исходя из срока и суммы размещения$",
    re.M,
)
ROW = re.compile(r"([1-9]\d{0,2})-([1-9]\d{0,2}) (?:дня|дней)((?: " + RATE + r"%){5})")
PROMO = re.compile(
    r"^Свои в прибыли\nСпециальная ставка для новых клиентов УБРиР\nСумма\nот 1 млн ₽\n"
    r"Срок\nот 1 до 30 дней\nСтавка\n12,65% годовых$",
    re.M,
)


def rate(value):
    return Decimal(value.rstrip("%").replace(",", "."))


def unique(pattern, text):
    hits = list(pattern.finditer(text))
    return hits[0] if len(hits) == 1 else None


def parse_table(text, ceiling):
    description = unique(DESCRIPTION, text)
    if not description or rate(description[1]) != ceiling:
        return None
    lines = text.splitlines()
    if (
        lines.count(TITLE) != 1
        or lines.count(HEAD) != 1
        or text.count("Срок депозита ") != 1
    ):
        return None
    first = lines.index(HEAD)
    if lines.index(TITLE) >= first or not text.startswith(
        description[0] + "\n" + HEAD, description.start()
    ):
        return None
    # A rate table may be surrounded by navigation, but never bridged over a
    # gap in the retained text. Require every day and an explicit next section.
    rows = []
    previous = 0
    highest = Decimal("0")
    for line in lines[first + 1 :]:
        if line == "Ваши деньги застрахованы государством":
            break
        match = ROW.fullmatch(line)
        if not match:
            return None
        start, end = int(match[1]), int(match[2])
        if start != previous + 1 or end < start or end > 180 or len(rows) >= 64:
            return None
        values = [rate(v) for v in match[3].split()]
        if min(values) <= 0:
            return None
        previous = end
        highest = max(highest, max(values))
        rows.append(dict(start=start, end=end, values=values))
    else:
        return None
    if (
        previous != 180
        or highest != ceiling
        or sum(bool(ROW.fullmatch(line)) for line in lines) != len(rows)
    ):
        return None
    excerpt = "\n".join(lines[first : first + 1 + len(rows)])
    return dict(headers=HEADERS, rows=rows), description[0], excerpt


def table(page, ceiling):
    if not page or page.bank != "ubrr":
        return None
    parsed = parse_table(page.blocks.get(SITE, ""), ceiling)
    if not parsed:
        return None
    grid, description, excerpt = parsed
    return grid, [page.evidence(SITE, description), page.evidence(SITE, excerpt)]


def catalogue(text):
    hit = unique(CATALOG, text)
    if not hit or text.splitlines().count("айДепозит") != 1 or rate(hit[1]) <= 0:
        return None
    return hit


def selection(grid, amount, days):
    """Do not infer which of two touching amount ranges contains the boundary."""
    row = next(
        (i for i, r in enumerate(grid["rows"]) if r["start"] <= days <= r["end"]), None
    )
    if row is None or amount < BOUNDS[0]:
        return dict(note="Сумма или срок выходят за пределы опубликованной таблицы.")
    if amount in BOUNDS[1:]:
        right = BOUNDS.index(amount)
        return dict(
            row=row,
            adjacent=[right - 1, right],
            note="Сумма на границе двух диапазонов. Банк не указал, какую ставку применять.",
        )
    column = sum(amount > v for v in BOUNDS[1:])
    return dict(row=row, column=column, annual=grid["rows"][row]["values"][column])


def special(page, book, now):
    """Do not reuse the account-opening deadline as the end of the promotion."""
    if (
        not book
        or book.bank != "ubrr"
        or book.item["hash"] != PROMO_HASH
        or book.item.get("ocr")
        or not date(2026, 12, 1) <= now.date() <= date(2027, 1, 15)
    ):
        return None
    headline = unique(PROMO, page.blocks.get(SITE, ""))
    if not headline or page.blocks[SITE].splitlines().count("Свои в прибыли") != 1:
        return None
    body = book.blocks.get("Стр. 1", "")
    proof = [page.evidence(SITE, headline[0])]
    for pattern in (
        r"не имеющее\(-ий\) открытый расчетный счет в Банке по\s+состоянию на 30\.11\.2026\.",
        r"открывших расчетный счет в Банке в период с\s+01\.12\.2026 по 30\.12\.2026 \(включительно\)",
        r"срок депозита – от 1 до 30 дней;\s+. валюта депозита – российский рубль;\s+. ставка – 12,65% годовых;\s+. минимальная сумма размещения – 1 000 000 рублей;",
        r"Период проведения Акции: с 01\.12\.2026 по 15\.01\.2027 \(включительно\)",
        r"с даты поступления Акционного предложения – путем самостоятельного оформления\s+заявки",
        r"Акция не распространяется на Клиентов, в отношении которых введена любая из\s+процедур, применяемых в деле о банкротстве",
    ):
        hit = unique(re.compile(pattern), body)
        if not hit:
            return None
        proof.append(book.evidence("Стр. 1", hit[0]))
    window = (
        "Открыть счёт для участия можно с 1 по 30 декабря 2026 года."
        if now.date() <= date(2026, 12, 30)
        else "Приём новых участников завершён. Подходит счёт, открытый с 1 по 30 декабря 2026 года."
    )
    return (
        "По акции «Свои в прибыли» банк указывает 12,65% на 1–30 дней от 1 млн ₽. "
        + window
        + " Внести деньги по акции можно по 15 января 2027 года включительно. На 30 ноября 2026 года у клиента не должно быть расчётного счёта в банке. Проверьте приглашение для онлайн-заявки и ограничения по статусу клиента.",
        proof,
    )


def notice(page, detail, promo, now):
    text = page.blocks.get(SITE, "")
    hit = catalogue(text)
    if not hit:
        return None
    raw = hit[1].replace(".", ",")
    proof = [page.evidence(SITE, hit[0])]
    result = dict(
        title="айДепозит · ставка зависит от суммы и срока",
        summary=f"До {raw}% годовых на 1–180 дней. От 100 тыс. ₽, без пополнения и снятия.",
        action="Уточните ставку для своей суммы и срока. Максимум из каталога в расчёт дохода не входит.",
        proof=proof,
        observed=page.last,
    )
    if detailed := table(detail, rate(hit[1])):
        result["grid"], fragments = detailed
        result["action"] = (
            "Ставки в таблице даны для сравнения. Доход и дату возврата нужно сверить с условиями договора."
        )
        proof.extend(fragments)
    if invitation := special(page, promo, now):
        result["campaign"], fragments = invitation
        proof.extend(fragments)
    return result
