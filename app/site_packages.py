"""Public RKO panels. Match a complete, reviewed section and compare like rows.

A headline is neither a contractual price nor a confirmed change. The template
includes every row and qualifier between the anchors. Only selected numbers
may vary. Inspect each panel independently of navigation and changing banners.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .fingerprints import digest

RUB = r"(?:0|[1-9][0-9]{0,2}(?: [0-9]{3}){1,2}|[1-9][0-9]{0,8})(?:[,.][0-9]{1,2})?"
NUM = re.compile(r"(?<![0-9.,])(" + RUB + r")(?![0-9.,])")
RATE = re.compile(r"(?:0|[1-9]?[0-9])(?:[,.][0-9]{1,2})?")


@dataclass(frozen=True)
class Panel:
    start: str
    end: str
    cells: tuple[tuple[str, str, int, int], ...]
    fingerprint: str


# Slot numbers are relative to the first heading, not the document.
# Consecutive rows of a single fee stay together (allowance, overage and step).
RAIF = Panel(
    "Тарифы и условия",
    "Документы для открытия и последующего обслуживания расчетного счета компании малого бизнеса",
    (
        ("Максимум", "Обслуживание", 3, 3),
        ("Оптимум", "Обслуживание", 5, 5),
        ("Оптимум", "Рублёвые платежи", 7, 8),
        ("Оптимум", "Переводы физлицам без комиссии, включая СБП", 11, 11),
        ("Оптимум", "Снятие наличных по карте", 16, 17),
        ("Оптимум", "Выпуск карты", 19, 19),
        ("Оптимум", "Пополнение наличными", 23, 24),
        ("Суперноль", "Обслуживание", 32, 32),
    ),
    "142a14aa832f26122925be655f56313cc42be1a4f2565524e6474fb58be84dee",
)
TOCHKA = Panel(
    "Развитие",
    "Выпуск и доставка пластиковых карт",
    (
        ("Развитие", "Переводы физлицам", 19, 20),
        ("Развитие", "Платежи ИП и юрлицам", 25, 26),
        ("Развитие", "Снятие наличных", 34, 35),
        ("Развитие", "Пополнение наличными или с карты другого банка", 37, 38),
    ),
    "302f1a0d2aa275c42ee8b16880bfe814068dee378958a11902e950edea4df843",
)
TBANK = Panel(
    "Тарифы на платежи, переводы и снятие наличных",
    "Тарифы на пополнения расчетного счета",
    tuple(
        (plan, label, offset + a, offset + b)
        for offset, plan in (
            (0, "Простой"),
            (23, "Продвинутый"),
            (46, "Профессиональный"),
        )
        for label, a, b in (
            ("ИП себе на дебетовую карту Т-Банка", 6, 6),
            ("ИП себе на кредитную карту Т-Банка", 8, 8),
            ("Переводы физлицам по номеру карты и снятие наличных", 10, 12),
            ("Платежи ИП и юрлицам в другие банки по номеру счёта", 17, 17),
        )
    ),
    "548f0fc17de6b9226ca18f51b704f14352446a8e45f49c84ad1a2f4d7016c643",
)
PANELS = {
    ("raif", "https://www.raiffeisen.ru/business/rko/accounts/"): RAIF,
    ("tochka", "https://tochka.com/tariffs/"): TOCHKA,
    ("tbank", "https://www.tbank.ru/business/tariffs/"): TBANK,
}


OUTSIDE = re.compile(
    r"для (?:физических лиц|физлиц|частных лиц)|архив(?:ный|ные|ная)? (?:вклад|депозит|условия|редакция)|пример расч[её]та|промоставк|условия акции|пример тарифа",
    re.I,
)


def same_scope(old, p):
    return not (
        not old
        or not p.get("siteReceipt")
        or p.get("source") != p["url"]
        or old.get("source") != old["url"]
        or p.get("bank") != old.get("bank")
        or not old.get("siteReceipt")
        or old["siteReceipt"] == p["siteReceipt"]
        or old["url"] != p["url"]
        or old["series"] != p["series"]
        or old["title"] != p["title"]
        or OUTSIDE.search(p["title"])
        or datetime.fromisoformat(p["last"]) <= datetime.fromisoformat(old["last"])
    )


def layout(panel, text):
    lines = text.splitlines()
    if lines.count(panel.start) != 1 or lines.count(panel.end) != 1:
        return None
    start, end = lines.index(panel.start), lines.index(panel.end)
    section = lines[start : end + 1]
    if len(section) <= max(last for _, _, _, last in panel.cells) or "[…]" in section:
        return None
    # Numeric slots are arrays of literal strings. A literal placeholder in
    # the page can never stand in for a number.
    shape = list(section)
    fields = []
    for plan, label, first, last in panel.cells:
        values = []
        for number in range(first, last + 1):
            line = section[number]
            pieces = NUM.split(line)
            if len(pieces) < 3:
                return None
            shape[number] = pieces[::2]
            for i, token in enumerate(pieces[1::2]):
                suffix = pieces[2 * i + 2]
                if suffix.startswith("%") and not RATE.fullmatch(token):
                    return None
                if suffix.startswith(
                    (" бесплатных платежей", " платежей в месяц бесплатно")
                ) and re.search(r"[,.]", token):
                    return None
                values.append(Decimal(token.replace(" ", "").replace(",", ".")))
        fields.append((plan, label, section[first : last + 1], tuple(values)))
    return digest(shape), fields


def read(panel, text):
    result = layout(panel, text)
    if not result or result[0] != panel.fingerprint:
        return None
    fields = result[1]
    # Do not announce a broken ladder or a zero-sized overage step.
    for _, _, _, values in fields:
        if (
            panel is TBANK
            and len(values) == 9
            and not (0 < values[2] < values[5] == values[8])
        ):
            return None
        if panel is TOCHKA and len(values) == 3 and not values[-1]:
            return None
    return fields


def published(bank, page, text):
    """Locate prices inside one intact section of the saved text.

    A clipped footer is acceptable. A gap between either heading, changed
    wording, or a redirect to a similar page invalidates the entire panel.
    Offsets are one-based in the retained text, never in the original DOM.
    """
    url = page.get("url")
    panel = PANELS.get((bank, url))
    if (
        not panel
        or page.get("source") != url
        or not page.get("title")
        or OUTSIDE.search(page["title"])
        or OUTSIDE.search(text)
        or "\r" in text
        or text.splitlines() != text.split("\n")
        or not (fields := read(panel, text))
    ):
        return []
    start = text.splitlines().index(panel.start)
    return [
        dict(plan=plan, service=label, line=start + first + 1, lines=lines)
        for (plan, label, lines, _), (_, _, first, _) in zip(
            fields, panel.cells, strict=True
        )
    ]


def edits(bank, url, old, new):
    panel = PANELS.get((bank, url))
    if not panel or OUTSIDE.search(old) or OUTSIDE.search(new):
        return []
    left, right = read(panel, old), read(panel, new)
    if not left or not right:
        return []
    changes = []
    for a, b in zip(left, right, strict=True):
        plan, label, before, original = a
        _, _, after, current = b
        if original != current:
            changes.append(dict(plan=plan, service=label, before=before, after=after))
    return changes


def summary(changes):
    first = changes[0]
    plan, service = first["plan"], first["service"]
    before, after = (" · ".join(first[k]) for k in ("before", "after"))
    count = len(changes) - 1
    noun = (
        "изменение"
        if count == 1
        else "изменения"
        if count in (2, 3, 4)
        else "изменений"
    )
    tail = f". Ещё {count} {noun}." if count else ""
    return f"РКО · {plan} · {service}", f"{before} → {after}{tail}"
