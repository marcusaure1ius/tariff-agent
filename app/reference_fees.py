"""Non-comparable fee references in a matrix gap. No cost, rank or monthly conversion."""

import re
from datetime import date
from typing import NamedTuple

from . import fingerprints, sber_scan, sources, store, terms
from .capture_contract import identity
from .catalog import category

ROOT = "https://www.forabank.ru/user-upload/rko-fayly/"
ALL = ROOT + "tarif-fora-vse-vklyucheno.pdf"
LUCKY = ROOT + "tarif-fora-udachny.pdf"
PRICE = re.compile(r"(?<![\d.,])([1-9]\d{0,2}(?: \d{3})*) руб\.")
STAMP = re.compile(r"Дата актуализации (\d{2}\.\d{2}\.\d{4}) г\.")


class Layout(NamedTuple):
    plan: str
    pages: int
    amounts: tuple[int, ...]
    fingerprint: str
    note: str


# Only the fee fields and the refresh date may vary. Keep every other line,
# including date labels, payment counts and restrictions, in the fingerprint.
FORMS = {
    ALL: Layout(
        "Фора-Всё включено",
        5,
        (15, 27, 46, 50),
        "c93f8c112dab06a8a9cad02a85d9df02863fe2583897d8be46ba4db00f3a6ee7",
        "Стоимость за месяц. Банк также указывает предоплату за несколько месяцев. При закрытии счёта или смене тарифа комиссия не возвращается.",
    ),
    LUCKY: Layout(
        "Удачный",
        4,
        (8,),
        "78c92ef5cdfb943ba30881406fd225fd03393713d69c8943e230b15abdaac6c2",
        "Авансовая плата за месяц с даты открытия счёта или подключения пакета. Стоимость услуг за пределами пакета зависит от подразделения.",
    ),
}


def inspect(pages, form):
    if set(pages) != {f"Стр. {p}" for p in range(1, form.pages + 1)}:
        raise ValueError("Структура издания изменилась")
    body = [pages[f"Стр. {p}"].splitlines() for p in range(1, form.pages + 1)]
    price = []
    for line in form.amounts:
        row = body[0][line - 1]
        (amount,) = PRICE.findall(row)
        price.append(int(amount.replace(" ", "")))
        body[0][line - 1] = PRICE.sub("{amount} руб.", row)
    match = STAMP.fullmatch(body[-1][-1])
    if not match:
        raise ValueError("Нет даты актуализации")
    updated = terms.parse_day(match[1])
    body[-1][-1] = STAMP.sub("Дата актуализации {stamp} г.", body[-1][-1])
    return fingerprints.digest(body), price, updated


def read(doc, form, day):
    try:
        pages = store.pages(doc)
        signature, amounts, updated = inspect(pages, form)
        if signature != form.fingerprint or date.fromisoformat(
            updated
        ) > date.fromisoformat(day):
            return
    except (IndexError, KeyError, ValueError, TypeError, OSError):
        return
    start = form.amounts[0] - 1
    rule = f"Стр. {form.pages}"
    return dict(
        plan=form.plan,
        loc="Стр. 1",
        service="monthly",
        amount=amounts[0],
        unit="₽/мес.",
        quote="\n".join(pages["Стр. 1"].splitlines()[start : start + 4]),
        note=form.note,
        rule=rule,
        exclusions=dict(loc=rule, quote=pages[rule].splitlines()[-1]),
        prepaid=[
            dict(months=n, amount=v, loc="Стр. 1")
            for n, v in zip((3, 6, 12), amounts[1:])
        ],
        updatedOn=updated,
        kind="printed",
        comparable=False,
        region="",
        segment="",
        start="",
        doc=doc["id"],
        digest=doc["hash"],
        source=doc["url"],
    )


CLOSED_LINK = "https://sovcombank.ru/document/17708"
CLOSED_LAYOUT = "e9e1284edd3cb6251ed5b0779a7a5499d9661170929caeaae5063222dfb61221"
CLOSED_SINCE = "2025-02-03"
AMOUNT = r"([1-9]\d{0,2}(?: \d{3})*)"


def annual_layout(pages):
    """The general terms and the service table independently quote a yearly fee."""
    if set(pages) != {f"Стр. {p}" for p in range(1, 60)}:
        raise ValueError("Неполное издание")
    first = pages["Стр. 1"].splitlines()
    table = pages["Стр. 4"].splitlines()
    start = re.fullmatch(r"Дата ввода в действие: (\d{2}\.\d{2}\.\d{4})", first[0])
    fixed = re.fullmatch(
        r"2\.1\. Абонентская плата за ведение счетов Клиента составляет "
        + AMOUNT
        + r" рублей в год\. Оплата производится на",
        first[12],
    )
    price = re.fullmatch(AMOUNT + " рублей ежегодно", table[23])
    if not start or not fixed or not price or fixed[1] != price[1]:
        raise ValueError("Несогласованная дата или годовая плата")
    checked = dict(pages)
    checked["Стр. 1"] = (
        checked["Стр. 1"]
        .replace(start[1], "{stamp}", 1)
        .replace(fixed[1] + " рублей в год", "{amount} рублей в год", 1)
    )
    checked["Стр. 4"] = checked["Стр. 4"].replace(
        price[1] + " рублей ежегодно", "{amount} рублей ежегодно", 1
    )
    return (
        fingerprints.digest(checked),
        int(price[1].replace(" ", "")),
        terms.parse_day(start[1]),
    )


def closed_fee(doc, day):
    try:
        pages = store.pages(doc)
        signature, fee, effective = annual_layout(pages)
        if (
            signature != CLOSED_LAYOUT
            or not CLOSED_SINCE <= effective <= date.fromisoformat(day).isoformat()
        ):
            return
    except (IndexError, KeyError, ValueError, TypeError, OSError):
        return
    first = pages["Стр. 1"].splitlines()
    return dict(
        plan="Базовый",
        service="monthly",
        loc="Стр. 4",
        amount=fee,
        unit="₽/год",
        quote="\n".join(pages["Стр. 4"].splitlines()[21:24]),
        note="Только для действующих клиентов филиала «Корпоративный» на этом плане. Плата за год не зависит от количества счетов. В документе также есть особые условия для смены пакета.",
        rule="Стр. 1",
        allowance=dict(loc="Стр. 1", quote="\n".join(first[12:17])),
        exclusions=dict(loc="Стр. 1", quote="\n".join(first[:9])),
        publishedStart=effective,
        closedSince=CLOSED_SINCE,
        kind="closed",
        comparable=False,
        region="",
        segment="",
        start="",
        doc=doc["id"],
        digest=doc["hash"],
        source=doc["url"],
    )


def received(doc, check, link, *, image_digest=None):
    if (
        doc.get("kind") != "pdf"
        or doc.get("plan")
        or doc.get("region")
        or doc.get("segment")
        or (doc.get("hash") != image_digest if image_digest else doc.get("ocr"))
        or any((doc.get("profile") or {}).values())
        or doc.get("start")
        or doc.get("end")
        or not re.fullmatch("[0-9a-f]{64}", doc.get("hash", ""))
        or any(row.get("status") == "rejected" for row in doc.get("rows", ()))
    ):
        return False
    return current_receipt(doc, check, link) and (
        (doc.get("capture") or {}).get("revision")
        == identity("revision.v1", doc["bank"], link, "", "", doc["hash"])
    )


def current_receipt(doc, check, link, *, parent=""):
    """One successful unscoped file in this check, identified by URL and content."""
    visits = [
        r
        for r in check.get("attempts", ())
        if r["url"] == link and r.get("channel") == "tariffs"
    ]
    receipts = [r for r in check.get("files", ()) if r["url"] == link]
    if len(visits) != 1 or len(receipts) != 1 or not check.get("captureId"):
        return False
    visit, file = visits[0], receipts[0]
    revision = identity("revision.v1", doc["bank"], link, "", "", doc["hash"])
    return (
        visit.get("state") == "ok"
        and not visit.get("region")
        and not visit.get("segment")
        and not file.get("parseFailure")
        and (file.get("parent") or "") == parent
        and file.get("id") == check["captureId"]
        and file.get("revision") == revision
    )


def add_offers(out, state, day, q):
    if day != store.now()[:10]:
        return
    if q.service in ("", "monthly", "payment"):
        check = state.get("checks", {}).get("sber", {})
        link = sber_scan.LINK
        if (
            check.get("captureId")
            and check.get("date", "")[:10] == day
            and sources.DIRECT.get("sber") == link
        ):
            docs = [
                d
                for d in state["docs"]
                if d.get("active")
                and d.get("bank") == "sber"
                and d.get("url") == link
                and not d.get("duplicateOf")
            ]
            if len(docs) == 1 and received(
                docs[0], check, link, image_digest=sber_scan.DIGEST
            ):
                sber_scan.add(out, docs[0], check["date"], day, q)
    if (
        q.service not in ("", "monthly")
        or q.category
        and q.category != category(terms.SERVICES["monthly"][0])
        or q.segment not in ("", "ИП", "ЮЛ")
    ):
        return
    references(out, state, day, "fora", FORMS)
    references(out, state, day, "sovcom", {CLOSED_LINK: None})


def references(out, state, day, bank, forms):
    check = state.get("checks", {}).get(bank, {})
    if check.get("date", "")[:10] != day or not check.get("captureId"):
        return
    listed = {
        v["url"]
        for v in sources.inventory(state, bank)
        if v["kind"] == "file" and not v.get("region") and not v.get("segment")
    }
    for link, form in forms.items():
        if link not in listed:
            continue
        docs = [
            d
            for d in state["docs"]
            if d.get("active")
            and d.get("bank") == bank
            and d.get("url") == link
            and not d.get("duplicateOf")
        ]
        if len(docs) != 1 or not received(docs[0], check, link):
            continue
        row = read(docs[0], form, day) if form else closed_fee(docs[0], day)
        if row:
            row["observed"] = check["date"]
            out.setdefault(bank, {}).setdefault("monthly", []).append(row)
