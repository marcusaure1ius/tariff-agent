"""Locate verifiable terms without collapsing the header, rate and exceptions."""

import re
from collections import defaultdict
from decimal import Decimal
from urllib.parse import urldefrag

from . import documents, regions
from .fingerprints import sheet

CURRENCY = r"(?:руб(?:л(?:ь|я|ей))?\.?|₽)"
FIGURES = r"\d+(?: \d{3})*(?:[.,]\d+)?"
LIMIT = re.compile(
    r"\bлимит(?:\s+до)?\s*(?:[:|—-]\s*){0,2}("
    + FIGURES
    + r")\s*("
    + CURRENCY
    + r"|шт\.?|платеж\w*)",
    re.I,
)
PLAN = re.compile(
    r"(?:тарифн\w* план|(?:тарифный )?пакет(?: услуг)?|тариф)\s*(?:[:|]\s*)?[«\"]([^»\"]{1,100})[»\"]",
    re.I,
)
AREA = regions.EXPLICIT
TYPE = re.compile(
    r"^(?:сегмент|клиенты|тип клиента)\s*[:|—-]\s*(ИП|ЮЛ|Все|Юридические лица|Индивидуальные предприниматели)\b",
    re.I,
)
TRANSFER = re.compile(
    r"перевод\w* .{0,105}(?:физическим лицам|физическому лицу|на счета физических лиц|физлиц\w*|на сч[её]т физического лица|в пользу физическ\w+ лиц)",
    re.I,
)
FEE = re.compile(r"(?<![\d.,-])(" + FIGURES + r")\s*%")
CLAUSE = re.compile(r"^\s*(\d+(?:\.\d+){1,6})\.?(?:\s|$)")
NOTE = re.compile(r"^(?:[| ]*)?(\*{1,4}|\(\d{1,3}\))\s*(.{3,})")
COND = re.compile(
    r"при (?:наличии|условии|превышении)|за исключением|только |не менее|не более|если |льгот|для новых|миним[ау]|максим[ау]|подписк|перв(?:ый|ые) месяц",
    re.I,
)


def scalar(number):
    value = Decimal(number.replace(" ", "").replace(",", "."))
    if not value.is_finite() or value > 10**12:
        return None
    return int(value) if value == int(value) else float(value)


def anchor(doc, row):
    """Stable internal link for PDF viewers and exact text / sheet anchor for others."""
    url = doc["url"]
    loc = row["loc"]
    pdf = re.fullmatch(r"Стр\. (\d+)", loc)
    fragment = "#page=" + pdf[1] if pdf and doc["kind"] == "pdf" else ""
    ref = dict(
        document=doc["id"],
        digest=doc["hash"],
        locator=loc,
        quote=row["quote"],
        file="/api/file/" + doc["id"] + fragment,
        source=(urldefrag(url).url + fragment if fragment else url),
        kind=doc["kind"],
    )
    if row.get("cell"):
        ref["cell"] = row["cell"]
        ref["cellText"] = row.get("cellText", "")
    return ref


def discover(pages):
    hints = defaultdict(list)
    notes = defaultdict(list)
    by_sheet = defaultdict(list)
    for loc, content in pages.items():
        group = sheet(loc)
        for line in content.splitlines():
            clean = documents.clean(line)
            if not clean:
                continue
            by_sheet[group].append((loc, clean))
            if n := NOTE.match(clean):
                notes[group, n[1]].append((loc, n[2]))
            if len(clean) > 320:
                continue
            if p := PLAN.search(clean):
                hints["plan"].append((p[1], loc, clean))
            if p := AREA.match(clean):
                hints["region"].append((p[2].strip(), loc, clean))
            if p := TYPE.match(clean):
                t = p[1].casefold()
                segment = (
                    "ЮЛ" if t.startswith("ю") else "ИП" if t.startswith("и") else "Все"
                )
                hints["segment"].append((segment, loc, clean))
    return hints, notes, by_sheet


def constraints(row, notes, lines, positions):
    text = row["quote"]
    loc = row["loc"]
    if row.get("cell"):
        return
    notes_inline = []
    # An explicitly labelled limit or footnote in the very next row belongs
    # to this charge. Do not pick arbitrary numbers from the document.
    line_nr = positions.get((loc, documents.clean(text)))
    if line_nr is not None:
        for next_loc, following in lines[line_nr + 1 : line_nr + 3]:
            if not (LIMIT.match(following) or NOTE.match(following)):
                break
            if LIMIT.match(following):
                row.setdefault("supplements", []).append(
                    dict(loc=next_loc, quote=following)
                )
                text += "\n" + following
            else:
                notes_inline.append(NOTE.match(following)[1])
                break
    if limits := list(LIMIT.finditer(text)):
        if len(limits) == 1:
            row["limit"] = scalar(limits[0][1])
            row["limitUnit"] = (
                "₽" if re.fullmatch(CURRENCY, limits[0][2], re.I) else "шт."
            )
        else:
            row["needsContext"] = "Несколько разных лимитов в одной строке"
    references = list(
        dict.fromkeys([*re.findall(r"\*{1,4}|\(\d{1,3}\)", text), *notes_inline])
    )
    for marker in references:
        matches = notes[sheet(loc), marker]
        if len(matches) != 1:
            row["needsContext"] = "Не найдена однозначная сноска " + marker
        else:
            where, note = matches[0]
            row.setdefault("footnotes", []).append(
                dict(loc=where, marker=marker, quote=note)
            )
    if row.get("footnotes"):
        row["exception"] = "\n".join(x["quote"] for x in row["footnotes"])
    if COND.search(text) and not row.get("exception"):
        row["needsContext"] = "В тексте есть дополнительное условие"
    if m := CLAUSE.match(text):
        row.setdefault("clause", m[1])


def single_transfer(loc, line):
    if not TRANSFER.search(line) or len(line) > 650:
        return None
    percentages = list(FEE.finditer(line))
    if not percentages:
        return None
    rate = scalar(percentages[0][1]) if len(percentages) == 1 else None
    r = dict(
        loc=loc,
        quote=line,
        service="person",
        approved=False,
        amount=rate,
        unit="%",
        period="операция",
        plan="",
    )
    if (
        rate is None
        or rate > 100
        or re.search(
            "сво[йе]|собственн|свыше|\\bдо \\d|\\+|\\bот \\d|за месяц", line, re.I
        )
    ):
        r.update(amount=None, needsContext="Проверьте диапазоны и получателя перевода")
    return r


def enrich(bank, pages, rows, plan="", ocr=None, profile=None):
    hints, notes, groups = discover(pages)
    positions = {
        (loc, text): i
        for lines in groups.values()
        for i, (loc, text) in enumerate(lines)
    }
    section_rows = []
    if bank in ("vtb", "uralsib"):
        from .verification import WORKBOOKS

        section_rows = list(WORKBOOKS[bank].packages(pages, profile))
        if section_rows:
            covered = {x["loc"] for x in section_rows}
            rows[:] = [r for r in rows if r["loc"] not in covered]
    if bank == "raif":
        from .city_packages import packages as city_rates

        section_rows = list(city_rates(pages, profile))
        if section_rows:
            # The older extractor knew only Moscow and put it in the plan name.
            rows[:] = [
                r
                for r in rows
                if not (
                    r.get("loc") == "Стр. 5"
                    and r.get("service") == "monthly"
                    and r.get("plan", "").endswith(" · Москва")
                )
            ]
    packed = {r["loc"] for r in section_rows if r.get("cell")}
    if bank == "bspb":
        from .workbook import packages

        charges = packages(pages, notes)
        packed = {x["loc"] for x in charges}
        rows[:] = [r for r in rows if r["loc"] not in packed]
        rows.extend(charges)
    for lines in groups.values():
        for loc, line in lines:
            if loc in packed or loc.startswith(("Содержание ·", "Лист изменений ·")):
                continue
            if row := single_transfer(loc, line):
                rows.append(row)
    for row in rows:
        loc = row["loc"]
        if (
            row.get("service") in ("cash", "withdraw")
            and not row.get("period")
            and row.get("amount") is not None
        ):
            row["period"] = "операция"
        if row.get("service") == "opening" and not row.get("period"):
            row["period"] = "открытие"
        if not row.get("plan") and plan:
            row["plan"] = plan
        for key, choices in hints.items():
            if not row.get(key) and len({x[0] for x in choices}) == 1:
                value, where, quote = choices[0]
                row[key] = value
                row.setdefault("context", []).append(
                    dict(field=key, loc=where, quote=quote)
                )
        if not row.get("cell"):
            constraints(row, notes, groups[sheet(loc)], positions)
        if (ocr or {}).get(loc, {}).get("status") == "read":
            row.update(method="ocr", ocr=ocr[loc])
            row["needsContext"] = "Проверьте число по изображению скана"
        if loc.startswith(("Содержание ·", "Лист изменений ·")):
            row["needsContext"] = "Сверьте с действующей таблицей тарифов"
    return [
        item
        for row in rows
        for item in regions.expand(row, hints.get("region", []), profile)
    ] + section_rows


def evidence_text(row):
    return "\n".join([row["quote"], *(x["quote"] for x in row.get("supplements", ()))])
