"""Independent checks before an extracted condition can affect a decision."""

import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from openpyxl.utils import column_index_from_string

from . import (
    city_packages,
    package_fees,
    reading,
    regions,
    resolution,
    terms,
    ural_packages,
    vtb_packages,
)
from . import fingerprints as fp
from .collect import trusted
from .sources import EXTRA, canonical, inventory, registry

WORKBOOKS = {"vtb": vtb_packages, "uralsib": ural_packages}
VERSION = "proof-1"
REVIEW = "Нужна проверка условий"
MISSING = "Уточнить область действия"
UNIT = {
    "person": ("%", "операция"),
    "payment": ("₽/платёж", "операция"),
    "monthly": ("₽/мес.", "месяц"),
    "opening": ("₽", "открытие"),
    "withdraw": ("%", "операция"),
    "cash": ("%", "операция"),
}
NUMBER = re.compile(
    r"(?<![\d.,-])(\d{1,3}(?:[ ]\d{3})+|\d+)([,.]\d+)?\s*(%|₽|руб(?:\.|лей|ля|ль)?)",
    re.I,
)
# A strict second reader interprets a complete clause. The candidate extractor
# may be more permissive and may also receive suggestions from a language model.
AMOUNT = r"\d+(?: \d{3})*(?:[.,]\d+)?"
FEE = AMOUNT + r"\s*%"
RUB = AMOUNT + r"\s*(?:₽|руб(?:\.|лей|ля|ль)?)"
SEPARATOR = r"\s*(?:[|:—–-]\s*){0,2}"
READER = {
    "person": r"(?:комиссия за )?перевод[ыа]? (?:денежных средств )?(?:физическим лицам|физическому лицу|на счета физических лиц|физлицам|в пользу физических лиц)"
    + SEPARATOR
    + FEE
    + r"(?: от суммы перевода)?",
    "payment": r"(?:платеж|перевод) (?:в другой банк|юридическому лицу в другой банк)(?: сверх лимита)?"
    + SEPARATOR
    + RUB
    + r"(?: за (?:один )?платеж|/платеж)?",
    "monthly": r"(?:ведение|обслуживание) (?:расчетного )?счета"
    + SEPARATOR
    + RUB
    + r"(?: в месяц|/мес[.]?| за месяц)",
    "opening": r"открытие (?:расчетного )?счета(?: в рублях)?" + SEPARATOR + RUB,
    "withdraw": r"(?:снятие|выдача) наличных(?: денежных средств)?" + SEPARATOR + FEE,
    "cash": r"(?:внесение|прием) наличных(?: денежных средств)?" + SEPARATOR + FEE,
}
RISK = re.compile(
    r"(?:\*|\(\d+\)|не менее|не более|исключен|при услов|начиная|для новых|льгот|уточн|кроме|надбав|индивидуал|минимум|максимум|привилег|не действует|при наличии|страхов|см\. |для клиентов с )",
    re.I,
)


def registered(state, d):
    kind = resolution.source_type(d)
    if kind not in ("book", "page") or not d.get("capture"):
        return False
    bank = d["bank"]
    banks = registry(state)
    if bank not in banks or not d.get("url"):
        return False
    url = d["url"]
    sources = inventory(state, bank)
    allowed = {
        canonical(item["url"])
        for item in sources
        if item["kind"] in ("file", "page", "terms")
    }
    if canonical(url) in allowed:
        return True
    if kind != "book":
        return False
    domains = [
        urlsplit(u).hostname.removeprefix("www.") for u in banks[bank][1]
    ] + EXTRA.get(bank, [])
    parent = d["capture"].get("parent") or d["capture"].get("areaEvidence", {}).get(
        "source"
    )
    return bool(parent and canonical(parent) in allowed and trusted(url, domains))


def amount_in(quote, unit):
    matches = list(NUMBER.finditer(quote))
    if len(matches) != 1:
        return None
    m = matches[0]
    if (unit == "%") != (m[3] == "%"):
        return None
    try:
        value = Decimal((m[1] + (m[2] or "")).replace(" ", "").replace(",", "."))
    except InvalidOperation:
        return None
    if value < 0 or value > (100 if unit == "%" else 10**12):
        return None
    return value


def independent(row, pages):
    """Verify the number actually charged, not an unrelated number on the same line."""
    service = row["service"]
    if service not in UNIT or (row.get("unit"), row.get("period")) != UNIT[service]:
        return False
    loc = row.get("loc", "")
    quote = row.get("quote", "")
    source = pages.get(loc, "")
    if not quote or fp.norm(quote) not in fp.norm(source):
        return False
    text = fp.norm(quote).casefold().replace("ё", "е")
    if row.get("cell"):
        # The corresponding column in the original header and the physical
        # cell in the original row must both agree with the proposed condition.
        m = re.fullmatch("([A-Z]{1,3})([0-9]+)", row["cell"])
        if not m or not loc.endswith(" · строка " + m[2]):
            return False
        col = column_index_from_string(m[1]) - 1
        cells = source.split(" | ")
        header = next(
            (x["loc"] for x in row.get("context", []) if x["field"] == "plan"), ""
        )
        labels = pages.get(header, "").split(" | ")
        if (
            fp.sheet(loc) != fp.sheet(header)
            or col >= len(cells)
            or col >= len(labels)
            or row["plan"] != labels[col].strip()
            or row.get("cellText") != cells[col].strip()
        ):
            return False
        text = cells[col].strip().lower()
        if not (
            service == "person"
            and "переводы со счета коммерческой корпоративной организации на счета физических лиц"
            in source
            and row.get("segment") == "ЮЛ"
            and row.get("variant") == "Внутри банка · коммерческие организации"
            and re.fullmatch(FEE + r" от суммы перевода", text)
        ):
            return False
        if not any(
            c["field"] == "variant"
            and "на счета, открытые в Банке" in pages.get(c["loc"], "")
            and "1.1.1.02.22" in pages.get(c["loc"], "")
            for c in row.get("context", [])
        ):
            return False
    else:
        if row.get("variant") != "Стандарт":
            return False
        if not any(fp.norm(line) == fp.norm(quote) for line in source.splitlines()):
            return False
        text = re.sub(r"^\d+(?:\.\d+)+\.?\s+", "", text).rstrip(". ")
        if not re.fullmatch(READER[service], text):
            return False
        # A condition below a split PDF line cannot be treated as a flat fee.
        lines = source.splitlines()
        for n, line in enumerate(lines):
            if fp.norm(line) == fp.norm(quote) and n + 1 < len(lines):
                following = fp.norm(lines[n + 1])
                if RISK.search(following) or re.match(
                    r"^(?:при |свыше |от [0-9]|до [0-9]|за исключением|но |если |и |плюс |за каждый|лимит|[+-]|\d+[,. ]*\d*\s*[%₽])",
                    following,
                    re.I,
                ):
                    return False
    value = amount_in(text, row["unit"])
    return (
        value is not None
        and row.get("amount") is not None
        and value == Decimal(str(row["amount"]))
    )


def applicability(row, d, pages):
    plan = row.get("plan", "")
    if (
        not plan
        or not row.get("region")
        or row.get("segment") not in ("ИП", "ЮЛ", "Все")
    ):
        return False
    if row.get("currency") != "RUB" or not row.get("start") or row.get("end"):
        return False
    header = "\n".join(list(pages.values())[:2])
    if re.search(
        r"(?:действу(?:ет|ют)|период|применя\w*)[^\n]{0,80}\b(?:по|до)\s+\d",
        header,
        re.I,
    ):
        return False
    if row["start"] != terms.effective(header):
        return False
    context = row.get("context", [])
    # A native price line is insufficient if the only date, region or plan came from a scan.
    evidence = {row.get("loc"), *list(pages)[:2], *(r.get("loc") for r in context)}
    if any(d.get("ocr", {}).get(loc, {}).get("status") == "read" for loc in evidence):
        return False
    profile = d.get("profile") or {}
    origin = d["capture"].get("areaEvidence") or {}
    region = regions.canonical(row["region"])
    supported = set()
    if origin and region in regions.declaration(origin["caption"], heading=True):
        supported.add("region")
    for item in context:
        loc, q = item["loc"], item["quote"]
        if q not in pages.get(loc, ""):
            continue
        if (
            item["field"] == "plan"
            and (p := reading.PLAN.fullmatch(q.strip()))
            and p[1] == plan
        ):
            supported.add("plan")
        if item["field"] == "region" and region in regions.declaration(q):
            supported.add("region")
        if item["field"] == "segment" and (a := reading.TYPE.fullmatch(q.strip())):
            segment = a[1].casefold()
            expected = (
                "ИП"
                if segment.startswith("и")
                else "ЮЛ"
                if segment.startswith("ю")
                else "Все"
            )
            if row["segment"] == expected:
                supported.add("segment")
    if (
        row.get("cell")
        and d["bank"] == "bspb"
        and (row["service"] == "person" or package_fees.verified(row, d, pages))
    ):
        supported.update({"segment", "plan"})
    if profile.get("region") and region != regions.canonical(profile["region"]):
        return False
    if profile.get("segment") and profile["segment"] != row["segment"]:
        return False
    return len(supported) == 3


def reason(row, d, pages, *, city_contract=None):
    if d.get("kind") == "docx":
        return "Сверьте оформление, приложения и сноски документа Word"
    if row.get("ocr") or row.get("method") in ("ocr", "vision"):
        return "Сверьте распознанное число со сканом"
    if row.get("needsContext"):
        return row["needsContext"]

    if row.get("readerRule") == city_packages.METHOD:
        if city_packages.confirmed(row, city_contract):
            return ""
        if row.get("service") == "person":
            return "Сверьте границы диапазонов и колонку пакета в оригинале PDF"
        return "Сверьте тарифную зону, колонку пакета и условия оплаты"
    if row.get("tiers") or any(
        row.get(k) is not None
        for k in ("limit", "fixed", "percent", "maximum", "minimum")
    ):
        return "Уточните лимиты и порядок применения диапазонов"
    if row.get("packagePrice"):
        if not package_fees.verified(row, d, pages):
            return "Проверьте колонку пакета и связанные сноски"
        return "" if applicability(row, d, pages) else MISSING
    if row.get("exception") or row.get("footnotes") or row.get("supplements"):
        return "Уточните, на кого распространяются условия и сноски"
    if row.get("note") or row.get("individual") or not applicability(row, d, pages):
        return MISSING
    if not independent(row, pages):
        return "Нужна отдельная сверка суммы, услуги и единицы измерения"
    return ""


def approve_verified(state, d, pages, rows=None):
    """Only the processor can attach capture provenance. Do not trust user or LLM flags."""
    from .store import remember

    linked = None
    workbook = WORKBOOKS.get(d["bank"])
    if workbook and workbook.BOOK.fullmatch(d.get("url") or ""):
        linked = workbook.publication(state, d, pages)
        if not linked:
            return 0
        # Older receipts can lack a parent. Only bind an identical revision
        # found in a later collection, leaving the original receipt intact.
        parent = linked.get("source") or linked.get("parent")
        bound = dict(d, capture=dict(d["capture"], parent=parent)) if parent else d
        if not registered(state, bound):
            return 0
    elif not registered(state, d):
        return 0
    header = "\n".join(list(pages.values())[:2])
    matches = [
        (k, terms.effective(v))
        for k, v in list(pages.items())[:2]
        if terms.effective(v)
    ]
    day = terms.effective(header)
    if linked:
        day = linked.get("day") or terms.effective(linked["quote"])
        matches = [(linked["loc"], day)]
        expected = {
            terms.signature(r): r for r in workbook.packages(pages, d.get("profile"))
        }
        if not expected:
            return 0
    if not day or not matches:
        return 0
    city_contract = city_packages.contract(d, pages) if d["bank"] == "raif" else None
    pending = defaultdict(list)
    for r in d["rows"]:
        if (
            not r.get("approved")
            and r.get("status") != "rejected"
            and r.get("start") == day
        ):
            pending[resolution.scope(d["bank"], r)].append(r)
    already = {
        resolution.scope(d["bank"], r)
        for r in d["rows"]
        if r["approved"] and r.get("start") == day
    }
    selected = {r["id"] for r in rows} if rows is not None else None
    total = 0
    for key, facts in pending.items():
        if key in already:
            continue
        candidates = [r for r in facts if selected is None or r["id"] in selected]
        if not candidates:
            continue
        if len({fp.rule(r) for r in facts}) > 1:
            for r in facts:
                r["needsContext"] = (
                    "В одном документе найдены разные условия для одного пакета"
                )
            continue
        for r in candidates:
            if linked:
                if not workbook.confirmed(r, expected):
                    if r.get("readerRule") == workbook.METHOD:
                        r["checkReason"] = workbook.PROMPT
                    continue
                effective = linked
            else:
                if issue := reason(r, d, pages, city_contract=city_contract):
                    r["checkReason"] = issue
                    continue
                loc = matches[0][0]
                date_evidence = next(
                    (
                        line
                        for line in pages[loc].splitlines()
                        if terms.effective(line) == day
                    ),
                    "",
                )
                if not date_evidence:
                    continue
                effective = dict(loc=loc, quote=date_evidence[:500])
            r.pop("checkReason", None)
            r["proof"] = dict(
                version=VERSION,
                checked=[
                    "origin",
                    "date",
                    "profile",
                    "quote",
                    "amount",
                    "unit",
                    "rules",
                ],
                effective=effective,
                digest=d["hash"],
            )
            if r.get("packagePrice"):
                r["proof"]["checked"].extend(
                    ["package_column", "linked_notes", "price_basis"]
                )
            if linked:
                r["proof"]["checked"].extend(workbook.CHECKED)
            if r.get("readerRule") == city_packages.METHOD:
                r["proof"]["checked"].extend(["regional_section", "contract_period"])
                if r["service"] == "person":
                    r["proof"]["checked"].extend(["pdf_grid", "progressive_bands"])
            remember(state, d, r, True)
            total += 1
            break
    return total


def reconcile(state, bank):
    """The capture processor saves books before it commits the matching index."""
    from . import store

    reader = WORKBOOKS[bank]

    count = 0
    for doc in reversed(state["docs"]):
        if doc.get("bank") != bank or not doc.get("active") or doc.get("referenceOnly"):
            continue
        todo = [
            r
            for r in doc["rows"]
            if r.get("readerRule") == reader.METHOD
            and r.get("status") == "review"
            and not r.get("approved")
        ]
        if not todo:
            continue
        try:
            pages = store.pages(doc)
        except (OSError, KeyError, ValueError):
            continue
        count += approve_verified(state, doc, pages, todo)
    return count
