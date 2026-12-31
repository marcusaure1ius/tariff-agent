"""Match a *base* monthly price to the same plan column and every audited footnote.

Do not infer what a particular customer will pay. A changed applicability clause
invalidates the annotation even if the number in the fee cell remains the same.
"""

import hashlib
import re
from decimal import Decimal

from . import terms

SHEET = "Пакеты услуг · строка "
HEADER = SHEET + "6"
TITLE = "Лист изменений · строка 3"
PLANS = {
    "F": ("Деловой.Мобильный", "", 26),
    "G": ("Деловой.Лайт", "(4)", 14),
    "H": ("Деловой.Стандарт", "(8)", 14),
    "I": ("Деловой. Комплекс", "(9)", 14),
    "J": ("Деловой.Максимум", "(17)", None),
}
# Review scope is the exact wording, not an extract chosen by a model.
WORDS = {
    2: "80b5d1f81901d942ede24ed153d44c9437397c2219c346b089fbfaa28f3e2920",
    4: "84ed2c0ef014574cad28b856139570b25f4ed84876f470dbd7e2bebbad983cd8",
    8: "270f18d29e1e6e1f70d7049f536c66a8ea39b3f0ef7613a38a6c49397590d4bb",
    9: "840f6c71acc42de41b786ce5754a408d661a41278f7650ed4818971ff9158853",
    14: "f7524f954022c1e2dfaa50c51012f1b3dc37d6b56427b12bcea4b5ac78981126",
    17: "7d4b3d04bb05c21dea49622397fce20b735383e90984bd04c4d6c8b401e87178",
    26: "0ff265d199a00c9ef15e6017fad8a0a4f3b9dce2d6b7b6f2d387b0fc508b20c9",
    33: "e6b633b322880bd45bc4c87966223200485cd53cfdbb6d565d513008e742fee2",
}
DISCOUNTS = {
    "F": (600000, 100000, 150000, 5),
    "G": (600000, 100000, 150000, 5),
    "H": (1000000, 150000, 300000, 7),
    "I": (1500000, 200000, 450000, 12),
}
PRICE = re.compile(
    r"([1-9]\d{0,2}(?: \d{3}){1,2}|[1-9]\d{0,6}) рублей(?:\s*\((\d{1,2})\))?(, \(33\))?"
)
TITLE_PATTERN = re.compile(
    r"С \d{1,2} [а-я]+ 20\d{2} года вступают в силу изменения в тарифы в части комиссионного вознаграждения ПАО «Банк «Санкт-Петербург» за обслуживание клиентов – юридических лиц и индивидуальных предпринимателей \(для удобства изменения выделены цветом\):"
)


def text_source(pages, marker):
    matches = []
    for where, line in pages.items():
        if (
            where.startswith(SHEET)
            and (m := re.match(r"^\s*\|\s*\((\d+)\)\s*(.*)", line))
            and m[1] == str(marker)
        ):
            matches.append((where, m[2].strip()))
    if len(matches) != 1:
        return None
    loc, text = matches[0]
    if hashlib.sha256(text.encode()).hexdigest() != WORDS[marker]:
        return None
    return dict(loc=loc, marker=f"({marker})", quote=text)


def basis(column, service, extra):
    if service == "opening":
        return dict(kind="once", caption="Один раз при открытии в составе пакета")
    if service == "notifications":
        return dict(kind="sms", caption="SMS об операциях по счёту")
    if column == "J":
        return dict(kind="base", caption="Базовая плата за один месяц")
    balance, card, payroll, people = DISCOUNTS[column]
    return dict(
        kind="base",
        caption="Базовая плата. При выполнении условий — 1 ₽ в месяц.",
        preferential="1",
        priorMonth=dict(
            minOpeningBalance=balance,
            cardPurchases=card,
            payroll=payroll,
            accounts=people,
            payrollAgreementAfter="2024-07-01",
            match="any",
            excluded=["interest_on_balance", "procurement_account"],
        ),
        promotion=(
            "По акции из сноски 14 первые шесть месяцев могут быть бесплатными для первого счёта, открытого с 05.10.2026 по 31.12.2026."
            if column == "H"
            else "При переходе с трёхмесячного пакета возможна льгота по сноске 33."
            if extra
            else ""
        ),
    )


def confirm(row, pages):
    if row.get("service") not in {"monthly", "opening", "notifications"}:
        return None
    cell = row.get("cell") or ""
    if not re.fullmatch(r"(?:[F-J](?:7|11)|[FG]41)", cell):
        return None
    column = cell[0]
    index = ord(column) - ord("A")
    label, reference, discount = PLANS[column]
    loc = SHEET + cell[1:]
    raw = pages.get(loc, "")
    header = pages.get(HEADER, "").split(" | ")
    cells = raw.split(" | ")
    title = pages.get(TITLE, "")
    if (
        not TITLE_PATTERN.fullmatch(title)
        or loc != row.get("loc")
        or row.get("quote") != raw
        or len(cells) <= index
        or len(header) <= index
    ):
        return None
    expected_header = label + (" " if column == "I" else "") + reference
    if (
        header[index] != expected_header
        or row.get("plan") != label
        or cells[index] != row.get("cellText")
    ):
        return None
    if [c for c in row.get("context", []) if c["field"] == "plan"] != [
        dict(field="plan", loc=HEADER, quote=expected_header, column=column)
    ]:
        return None
    marks = [int(reference[1:-1])] if reference else []
    value = cells[index]
    extra = False
    if cell[1:] == "7":
        expected = ("monthly", "₽/мес.", "месяц")
        if cells[0] != "1.1.1.01.08" or not re.fullmatch(
            r"Стоимость Пакета услуг(?: РКО)? при внесении платы за 1 календарный месяц",
            cells[1],
        ):
            return None
        price = PRICE.fullmatch(value)
        if not price or (int(price[2]) if price[2] else None) != discount:
            return None
        amount = Decimal(price[1].replace(" ", ""))
        if discount:
            marks.append(discount)
        if price[3]:
            if column != "G":
                return None
            marks.append(33)
            extra = True
    elif cell[1:] == "11":
        expected = ("opening", "₽", "открытие")
        if cells[:2] != [
            "1.1.1.01.01",
            "Открытие расчетного счета в валюте РФ",
        ] or not re.fullmatch(r"Бесплатно\s*\(2\)", value):
            return None
        marks.append(2)
        amount = Decimal(0)
    else:
        expected = ("notifications", "₽/мес.", "месяц")
        if cells[:2] != [
            "1.1.9.09.61",
            "SMS – информирование о счетах и совершенных операциях по системе дистанционного банковского обслуживания",
        ]:
            return None
        amount_match = re.fullmatch(r"(\d{1,4}) рублей в месяц", value)
        if not amount_match:
            return None
        amount = Decimal(amount_match[1])
    if (row["service"], row.get("unit"), row.get("period")) != expected or row.get(
        "clause"
    ) != cells[0]:
        return None
    if row.get("amount") is None or Decimal(str(row["amount"])) != amount:
        return None
    notes = [text_source(pages, marker) for marker in marks]
    if not all(notes) or notes != row.get("footnotes", []):
        return None
    if "\n".join(n["quote"] for n in notes) != row.get("exception", ""):
        return None
    return basis(column, row["service"], extra)


def annotate(row, pages):
    if info := confirm(row, pages):
        row.update(segment="Все", packagePrice=info, note=info["caption"])
        row["context"].append(dict(field="segment", loc=TITLE, quote=pages[TITLE]))


def verified(row, doc, pages):
    if (
        doc.get("bank") != "bspb"
        or doc.get("kind") != "xlsx"
        or row.get("segment") != "Все"
        or row.get("variant") != "Стандарт"
    ):
        return False
    if row.get("method") != "parser" or row.get("individual") or row.get("supplements"):
        return False
    price = confirm(row, pages)
    return bool(
        price
        and price == row.get("packagePrice")
        and row.get("note") == price["caption"]
        and row.get("start") == terms.effective(pages[TITLE])
        and dict(field="segment", loc=TITLE, quote=pages[TITLE])
        in row.get("context", [])
    )
