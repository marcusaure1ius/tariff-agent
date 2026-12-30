"""Dated public prices for a matrix gap, outside regional comparison and ranking."""

import re
from datetime import date

from . import fingerprints as fp
from . import official_pages, sources, store, terms
from .capture_contract import identity
from .catalog import category
from .source_map import EXPANSION

INDEX = EXPANSION["ubrr"][1]
BOOK = re.compile(
    r"https://www\.ubrr\.ru/sites/default/files/pril\.3_tarify_v_rublyah_s_(\d{2}\.\d{2}\.\d{4})\.pdf"
)
# Page numbers are one-based. Line offsets follow the preserved text of each page.
# Only the amounts in these clauses are variable. A changed period, eligibility rule,
# allowance, note or other clause invalidates the layout until the new terms are checked.
BUNDLES = (
    ("Бизнес-Класс", ((2, 48), (2, 50), (3, 2), (3, 6)), (2, 42), (50, 77), 5),
    ("Премиум-Класс", ((3, 23), (3, 27), (3, 31), (3, 35)), (3, 15), None, 5),
    ("Комфорт-Класс", ((3, 48), (3, 50), (3, 52), (3, 54)), (3, 44), (30, 74), 6),
    ("Взлетай!", ((3, 66), (3, 68), (3, 70), (3, 72)), (3, 62), (10, 80), 6),
)
PRICE = re.compile(r"(?<!\d)([1-9]\d{0,2}(?: \d{3})*) руб\.")
LAYOUT = "a8ab9ae592a3fcd581f1685d8f1f7e860540644e4c73884c66913720f6001fc2"


def layout(pages):
    sections = {key: value.splitlines() for key, value in pages.items()}
    prices = {}
    cells = [loc for _, fees, *_ in BUNDLES for loc in fees]
    cells.extend((11, pay[1]) for _, _, _, pay, _ in BUNDLES if pay)
    for page, line in cells:
        part = sections[f"Стр. {page}"]
        amounts = PRICE.findall(part[line])
        if len(amounts) != 1:
            raise ValueError("Цена пакета не определена")
        prices[page, line] = int(amounts[0].replace(" ", ""))
        part[line] = PRICE.sub("{amount} руб.", part[line])
    return fp.digest(sections), prices


def read(pages):
    """Anchor the four monthly prices and three excess fees to the full document."""
    try:
        signature, prices = layout(pages)
    except (IndexError, KeyError, ValueError):
        return []
    if signature != LAYOUT:
        return []

    def passage(page, begin, n=1):
        key = f"Стр. {page}"
        return dict(
            loc=key, quote="\n".join(pages[key].splitlines()[begin : begin + n])
        )

    rows = []
    for plan, fees, (p, i), payment, note_page in BUNDLES:
        page, line = fees[0]
        fee = (
            passage(page, line - 2, 3)
            if plan == "Премиум-Класс"
            else passage(page, line)
        )
        limit = payment[0] if payment else None
        terms_note = (
            f"Включено {limit} электронных межбанковских платежей в месяц."
            if payment
            else "Без ограничения числа обычных электронных межбанковских платежей."
        )
        note = (
            terms_note + " Срочные платежи и переводы физлицам оплачиваются отдельно."
        )
        common = dict(plan=plan, rule=f"Стр. {note_page}", allowance=passage(p, i, 2))
        rows.append(
            dict(
                **common,
                **fee,
                service="monthly",
                amount=prices[page, line],
                unit="₽/мес.",
                prepaid=[
                    dict(months=months, amount=prices[loc], loc=f"Стр. {loc[0]}")
                    for months, loc in zip((3, 6, 12), fees[1:], strict=True)
                ],
                note=note
                + " Срок включает месяц подключения. Пакет продлевается автоматически при выполнении условий банка.",
            )
        )
        if payment:
            rows.append(
                dict(
                    **common,
                    **passage(11, payment[1] - 2, 3),
                    service="payment",
                    amount=prices[11, payment[1]],
                    limit=limit,
                    unit="₽/платёж",
                    note="Обычные электронные платежи в режиме Online. Для переводов физлицам, срочных платежей и платежей по валютному контракту в банк Индии действуют особые условия.",
                    exclusions=passage(19, 47),
                )
            )
    return rows


def edition(state, day):
    """Require the index, its unambiguous date and this same PDF in one completed visit."""
    check = state.get("checks", {}).get("ubrr", {})
    cid = check.get("captureId")
    if not cid or check.get("date", "")[:10] != day:
        return
    if not any(
        s["url"] == INDEX and s["kind"] in ("terms", "page")
        for s in sources.inventory(state, "ubrr")
    ):
        return
    links = [
        u
        for u, v in check.get("fileOrigins", {}).items()
        if v == INDEX and BOOK.fullmatch(u)
    ]
    if len(links) != 1:
        return
    link = links[0]
    printed = BOOK.fullmatch(link)[1]
    try:
        start = terms.parse_day(printed)
        if date.fromisoformat(start) > date.fromisoformat(day):
            return
    except (ValueError, IndexError):
        return
    for url in (INDEX, link):
        states = {
            x["state"]
            for x in check.get("attempts", [])
            if x.get("url") == url
            and x.get("channel") == "tariffs"
            and not x.get("region")
            and not x.get("segment")
        }
        if states != {"ok"}:
            return
    docs = [
        d
        for d in state["docs"]
        if d.get("bank") == "ubrr"
        and d.get("url") == link
        and d.get("active")
        and not d.get("duplicateOf")
    ]
    if len(docs) != 1:
        return
    doc = docs[0]
    if (
        doc.get("kind") != "pdf"
        or doc.get("plan")
        or any((doc.get("profile") or {}).values())
        or doc.get("ocr")
        or doc.get("start") not in ("", None, start)
        or doc.get("end")
        or not re.fullmatch("[0-9a-f]{64}", doc.get("hash", ""))
    ):
        return
    revision = identity("revision.v1", "ubrr", link, "", "", doc["hash"])
    files = [f for f in check.get("files", []) if f["url"] == link]
    if (
        len(files) != 1
        or files[0].get("parent") != INDEX
        or files[0].get("id") != cid
        or files[0].get("revision") != revision
        or files[0].get("parseFailure")
        or (doc.get("capture") or {}).get("revision") != revision
    ):
        return
    indices = [
        x
        for x in state.get("official_pages", [])
        if x.get("bank") == "ubrr"
        and x.get("active")
        and x.get("source") == INDEX
        and not x.get("segment")
        and not x.get("region")
    ]
    if len(indices) != 1:
        return
    page = indices[0]
    if (
        page.get("clipped")
        or page.get("url") != INDEX
        or page.get("id") not in check.get("pageIds", [])
        or page.get("latestCheck") != cid
        or page.get("last") != check.get("date")
    ):
        return
    try:
        lines = official_pages.read_text(page).splitlines()
        title = "Тарифы в рублях с " + printed
        if [x for x in lines if x.casefold().startswith("тарифы в рублях")] != [title]:
            return
        rows = read(store.pages(doc))
    except (KeyError, OSError, ValueError):
        return
    for row in rows:
        yield dict(
            **row,
            kind="published",
            region="",
            segment="ИП и ЮЛ",
            comparable=False,
            start=start,
            doc=doc["id"],
            digest=doc["hash"],
            source=link,
            index=INDEX,
            indexQuote=title,
            indexDigest=page["hash"],
            observed=check["date"],
        )


def add_offers(out, state, day, q):
    if (
        day != store.now()[:10]
        or q.service not in ("", "monthly", "payment")
        or q.segment not in ("", "ИП", "ЮЛ")
    ):
        return
    for row in edition(state, day):
        key = row["service"]
        if (
            q.service
            and q.service != key
            or q.category
            and category(terms.SERVICES[key][0]) != q.category
        ):
            continue
        out.setdefault("ubrr", {}).setdefault(key, []).append(row)
