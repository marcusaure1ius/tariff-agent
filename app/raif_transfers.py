"""Read the two progressive transfer tables of the reviewed Raiffeisen SMB book.

A native text transcript loses row/column spans. Keep proposed ranges separate
from a geometric reread of the original PDF before certifying any rate.
"""

import hashlib
import re
from contextlib import closing

from . import documents

# Native text line intervals are half-open. The last band crosses the page
# boundary in I.1. Its first footnote is on the previous page in I.2.
TABLES = {
    1: ((6, 26, 55), (7, 1, 3)),
    2: ((10, 14, 35),),
}
RULES = {1: ((8, 6, 17),), 2: ((11, 42, 45), (12, 1, 9))}
CLAUSE = {1: "1.1.11", 2: "1.2.10"}
LAYOUT = "99bfa4199db0b41443cd36bc27d2c23adb19dfb1cd8bf1dc68a3211f70b812a3"
PERCENT = re.compile(r"(?<![\d.,+-])(\d{1,2}(?:[.,]\d{1,3})?)\s?%")
INTERVAL = re.compile(r"от ([\d ]+) до ([\d ]+) рублей включительно")
NO_FEE = "комиссия не взимается"


def mask(loc, text):
    """All wording, eligibility, free bands, limits and bank examples stay fixed."""
    for spans in TABLES.values():
        for page, first, last in spans:
            if loc == f"Стр. {page}":
                lines = text.splitlines()
                lines[first:last] = [PERCENT.sub("RATE", x) for x in lines[first:last]]
                return "\n".join(lines)
    return text


def snippets(pages, sections):
    for page, first, last in sections:
        loc = f"Стр. {page}"
        yield dict(loc=loc, quote="\n".join(pages[loc].splitlines()[first:last]))


def number(s):
    return float(s.replace(",", "."))


def extract(pages, part):
    parts = list(snippets(pages, TABLES[part]))
    quote = " ".join("\n".join(s["quote"] for s in parts).split())
    if (
        not quote.startswith(
            CLAUSE[part] + ". Перечисление денежных средств на счета физических лиц,"
        )
        or quote.count(NO_FEE) != 4
    ):
        return
    spans = [
        tuple(int(v.replace(" ", "")) for v in pair) for pair in INTERVAL.findall(quote)
    ]
    if (
        len(spans) != 5
        or spans[0][0]
        or any(lo >= hi for lo, hi in spans)
        or any(b != c for (_, b), (c, _) in zip(spans, spans[1:]))
        or spans[-1][1] != 6000000
        or "свыше 6 млн. рублей за календарный месяц" not in quote
    ):
        return
    values = [number(m[1]) for m in PERCENT.finditer(quote)]
    if len(values) != 9 or any(v <= 0 or v >= 100 for v in values):
        return
    # Reading order in this edition differs from row-major order. The
    # independent reader below addresses each physical cell by column.
    opt_a, max_a, max_b, opt_b, zero_a, zero_b, max_last, opt_last, zero_last = values
    # The bank's example for Оптимум fixes three paid percentages. A changed
    # example invalidates the layout and an inconsistent rate fails here.
    if (opt_a, opt_b, opt_last) != (2.5, 4.5, 10):
        return
    schedules = (
        ((1, 0), (2, max_a), (4, max_b), (5, max_last)),
        ((0, 0), (2, opt_a), (4, opt_b), (5, opt_last)),
        ((2, 0), (3, zero_a), (4, zero_b), (5, zero_last)),
    )
    bounds = [b for _, b in spans] + [None]
    result = []
    for column in schedules:
        lower = 0
        tiers = []
        for index, rate in column:
            upper = bounds[index]
            tiers.append(dict(lower=lower, upper=upper, percent=rate))
            lower = upper
        result.append(tiers)
    return result


def transfer(common, pages, part, column, schedules):
    main, *continued = snippets(pages, TABLES[part])
    tiers = schedules[column]
    cap = "До " + f"{tiers[0]['upper']:,}".replace(",", " ") + " ₽ в месяц без комиссии"
    details = [
        "Для ИП и юридических лиц, кроме кредитных организаций, с договором с 06.04.2022. Важен город обслуживания, включая дистанционное.",
        "Каждая ставка действует только на часть суммы в своём диапазоне. Учитываются предыдущие переводы за календарный месяц. Общий предел комиссии по этому пункту — 3 млн ₽ в месяц.",
        "Включены переводы через СБП. В последний день месяца операции СБП после 19:40 по Москве учитываются в следующем месяце.",
        "Исключены зарплатная ведомость и другие выплаты по соглашению о перечислении средств и предоставлении карт. Для внешнего платежа отдельно проверьте лимит поручений.",
    ]
    return dict(
        **common,
        service="person",
        period="операция",
        unit="%",
        amount=None,
        tiers=[dict(t) for t in tiers],
        **main,
        clause=CLAUSE[part],
        note=cap,
        supplements=continued,
        footnotes=list(snippets(pages, RULES[part])),
        exception=" ".join(details),
        packagePrice=dict(
            kind="progressive",
            caption=cap,
            details=details,
            section=part,
            capRub=3000000,
        ),
    )


# PDF points measured from the upper left. Preserve the continued row on
# page 7 and the vertical spans in the three distinct package columns.
X = {1: (423, 553, 681, 808), 2: (461, 595, 716, 830)}
SECTIONS = {
    1: ((6, (360, 391, 423, 455, 486, 517)), (7, (35, 65))),
    2: ((10, (239, 266, 295, 324, 351, 378, 400)),),
}
CAPTIONS = {1: (5, 201), 2: (9, 131)}
BREAKS = (
    (0, 1, 2, 3, 5, 6),
    (0, 1, 3, 5, 6),
    (0, 3, 4, 5, 6),
)
LIMITS = (500000, 700000, 1500000, 3000000, 6000000, None)


def native(text, left, top, right, bottom):
    return " ".join(
        text.get_text_bounded(
            left, text.page.get_height() - bottom, right, text.page.get_height() - top
        ).split()
    )


def separator(image, left, right, y):
    """A horizontal grid line crosses the cell, unlike the top of a digit."""
    start = 2 * (left + 5)
    end = 2 * (right - 5)
    for j in range(2 * y - 2, 2 * y + 3):
        if all(image.getpixel((i, j)) < 180 for i in range(start, end, 4)):
            return True
    return False


def geometry(pdf, part, plans):
    """Rebuild the bands from visual row dividers, independent of text order."""
    page_num, y = CAPTIONS[part]
    x = X[part]
    with closing(pdf[page_num - 1]) as page, closing(page.get_textpage()) as text:
        if any(
            native(text, lo + 3, y - 6, hi - 3, y + 6) != f"«{plan.upper()}»"
            for lo, hi, plan in zip(x, x[1:], plans)
        ):
            return
    results = [[], [], []]
    start = 0
    for page_num, ys in SECTIONS[part]:
        with closing(pdf[page_num - 1]) as page, closing(page.get_textpage()) as text:
            if (
                abs(page.get_width() - 842.4) > 0.1
                or abs(page.get_height() - 595.2) > 0.1
            ):
                return
            for j, (a, b) in enumerate(zip(ys, ys[1:]), start):
                caption = native(text, 76 if part == 1 else 100, a + 1, x[0] - 2, b - 1)
                if j == 5:
                    if not caption.endswith("свыше 6 млн. рублей за календарный месяц"):
                        return
                else:
                    interval = INTERVAL.search(caption)
                    if not interval or tuple(
                        int(v.replace(" ", "")) for v in interval.groups()
                    ) != (LIMITS[j - 1] if j else 0, LIMITS[j]):
                        return
            with closing(page.render(scale=2, grayscale=True)) as bitmap:
                image = bitmap.to_pil()
                for col, (left, right) in enumerate(zip(x, x[1:])):
                    breaks = [
                        i for i, y in enumerate(ys) if separator(image, left, right, y)
                    ]
                    if breaks != [
                        i for i in range(len(ys)) if i + start in BREAKS[col]
                    ]:
                        return
                    for a, b in zip(breaks, breaks[1:]):
                        value = native(text, left + 2, ys[a] + 2, right - 2, ys[b] - 2)
                        if value == NO_FEE:
                            rate = 0
                        elif match := PERCENT.fullmatch(value):
                            rate = number(match[1])
                        else:
                            return
                        lo = LIMITS[start + a - 1] if start + a else 0
                        hi = LIMITS[start + b - 1]
                        # The first column splits two adjacent free bands.
                        if (
                            rate == 0
                            and results[col]
                            and results[col][-1]["percent"] == 0
                        ):
                            results[col][-1]["upper"] = hi
                        else:
                            results[col].append(dict(lower=lo, upper=hi, percent=rate))
        start += len(ys) - 1
    return results


def evidence(doc, pages, plans):
    import pypdfium2 as pdfium

    from . import store

    digest = doc.get("hash", "")
    if not re.fullmatch(r"[a-f0-9]{64}", digest):
        return {}
    source = store.ROOT / "files" / (digest + ".pdf")
    try:
        if source.is_symlink() or source.stat().st_size > documents.MAX_BYTES:
            return {}
        raw = source.read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest or not raw.startswith(b"%PDF"):
            return {}
        if documents.read_file(raw) != ("pdf", pages):
            return {}
        with documents.PDF_LOCK, pdfium.PdfDocument(raw) as pdf:
            return {part: geometry(pdf, part, plans) for part in SECTIONS}
    except (OSError, ValueError, IndexError, RuntimeError, pdfium.PdfiumError):
        return {}
