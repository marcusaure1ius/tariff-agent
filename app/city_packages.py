"""Explicit geographic package tables in the small business tariff book.

Only a native table whose layout, conditions and surrounding book match a
reviewed publication can qualify. The title date, monthly fees and supported
transfer percentages can change. Never generalize the remote-service residual zone to Russia.
"""

import hashlib
import re

from . import raif_transfers, regions, terms

LABELS = ("Максимум", "Оптимум", "Суперноль")
HEADER = "«МАКСИМУМ» «ОПТИМУМ» «СУПЕРНОЛЬ»"
TITLE = "Ежемесячная плата за обслуживание по Пакету"
FEE = r"(\d{1,3}(?: \d{3})*|\d+) руб\."
MONTHLY = re.compile(r"1\.([12])\.1\. " + TITLE + " " + " ".join([FEE] * 3))
FROZEN = "c524bde2004703e554787bda4571f740825b4c575d118e30d2bdb818a5f222b8"
METHOD = "city-package-v1"


def page(n):
    return f"Стр. {n}"


def template(pages, *, transfers=False):
    clean = []
    for loc, text in pages.items():
        if loc == page(1):
            text = re.sub(
                r"(?m)^(?:Решением Тарифного комитета\n)?АО «Райффайзенбанк» от \d{1,2} [а-я]+ 20\d\d г\.$",
                "COMMITTEE",
                text,
            )
            text = re.sub(
                r"(?m)^Вступает в силу \d{1,2} [а-я]+ 20\d\d г\.$", "EFFECTIVE", text
            )
        elif loc in (page(5), page(9)):
            text = "\n".join(
                ("MONTH_" + m[1]) if (m := MONTHLY.fullmatch(line)) else line
                for line in text.splitlines()
            )
        if transfers:
            text = raif_transfers.mask(loc, text)
        clean.extend([loc, text])
    return hashlib.sha256("\x00".join(clean).encode()).hexdigest()


def section(text, part):
    scope = text.split("№\n", 1)[0].strip()
    if not all(s in scope for s in ("I." + str(part) + ".", "городах:", "2022 г.")):
        return None
    tail = ", а также Клиентов" if part == 1 else ", заключивших Договор"
    if tail not in scope:
        return None
    cities = scope.split("городах:", 1)[1].split(tail, 1)[0]
    cities = re.sub(r"города, относящиеся к Московской области \(", "", cities).replace(
        ")", ""
    )
    names = list(dict.fromkeys(regions.canonical(x) for x in cities.split(",")))
    if not names or not all(
        re.fullmatch(r"[А-ЯЁ][а-яА-ЯёЁ -]+", name) for name in names
    ):
        return None
    return scope, names


def snippet(loc, lines, first, last=None):
    return dict(loc=loc, quote="\n".join(lines[first : last or first + 1]))


def packages(pages, profile=None):
    if (profile or {}).get("segment") not in (None, "", "Все"):
        return
    region = regions.canonical((profile or {}).get("region"))
    cover = pages.get(page(1), "")
    day = terms.effective(cover)
    if not day or not all(
        s in cover
        for s in (
            "ТАРИФНАЯ КНИГА",
            "юридических лиц",
            "индивидуальных предпринимателей",
            "АО «Райффайзенбанк»",
        )
    ):
        return
    base = template(pages) == FROZEN
    transfers = template(pages, transfers=True) == raif_transfers.LAYOUT
    if not base and not transfers:
        return
    for part, first in [(1, 5), (2, 9)]:
        loc = page(first)
        text = pages[loc]
        info = section(text, part)
        if not info or HEADER not in text.splitlines():
            continue
        scope, names = info
        schedules = raif_transfers.extract(pages, part) if transfers else None
        label = f"1.{part}."
        line = next(
            (
                line
                for line in text.splitlines()
                if line.startswith(label + "1. " + TITLE)
            ),
            "",
        )
        monthly = MONTHLY.fullmatch(line)
        if not monthly or int(monthly[1]) != part:
            continue
        audience = dict(
            field="segment", loc=page(1), quote="\n".join(cover.splitlines()[2:6])
        )
        contexts = [
            audience,
            dict(field="plan", loc=loc, quote=HEADER),
            dict(field="region", loc=loc, quote=scope),
        ]
        if part == 2:
            contexts.append(dict(field="region", loc=loc, quote=text.splitlines()[-1]))
        notes_loc = page(first + 2)
        notes = pages[notes_loc].splitlines()
        a, b = (27, 39) if part == 1 else (10, 22)
        active = [
            snippet(notes_loc, notes, a, a + 2),
            snippet(notes_loc, notes, b, b + 5),
        ]
        pay_loc = page(first + 1)
        payments = pages[pay_loc].splitlines()
        if part == 1:
            pay = snippet(pay_loc, payments, 11, 17)
            limits = snippet(pay_loc, payments, 1, 11)
            rule_page, offset = page(8), 1
        else:
            pay = snippet(pay_loc, payments, 1, 5)
            limits = snippet(loc, text.splitlines(), 31, 40)
            rule_page, offset = page(11), 37
        rule = snippet(rule_page, pages[rule_page].splitlines(), offset, offset + 3)
        size = [int(x) for x in re.findall(r"(\d+) платежей", limits["quote"])]
        prices = [int(x) for x in re.findall(r"(\d+) руб\.", pay["quote"])]
        # The first two plans share a physical cell on page 6. Page 10 has three.
        if len(size) != 2 or len(prices) != part + 1 or prices[-1] != 0:
            continue
        if part == 1:
            prices.insert(0, prices[0])
        basis = (
            "Договор с 06.04.2022. ИП и юридические лица, кроме кредитных организаций."
        )
        for column, plan in enumerate(LABELS):
            amount = int(monthly[column + 2].replace(" ", ""))
            for city in names:
                if region and city != region:
                    continue
                common = dict(
                    plan=plan,
                    approved=False,
                    start=day,
                    region=city,
                    segment="Все",
                    currency="RUB",
                    context=contexts,
                    regionSource="section",
                    variant="Договор с 06.04.2022",
                    readerRule=METHOD,
                )
                if schedules:
                    yield raif_transfers.transfer(
                        common, pages, part, column, schedules
                    )
                # Only the percentages can vary in this alternative layout.
                # The contract rechecks the complete changed grid below.
                if not base and not schedules:
                    continue
                caption = "Полный месяц с движением по счёту"
                if column == 2:
                    caption += " · зачисления оплачиваются отдельно"
                details = [
                    basis,
                    "Плата одна за все счета. В первый месяц учитывается число оставшихся дней. Без списаний и зачислений плата не взимается.",
                    "При закрытии последнего счёта за месяц не платят. Если заявление подано в последний рабочий день, списывается вся сумма.",
                    "Для помесячной оплаты. Авансовые периоды и переход между пакетами регулируются отдельно.",
                ]
                yield dict(
                    **common,
                    service="monthly",
                    period="месяц",
                    amount=amount,
                    unit="₽/мес.",
                    loc=loc,
                    quote=line,
                    clause=label + "1",
                    note=caption,
                    footnotes=active,
                    exception=" ".join(details),
                    packagePrice=dict(
                        kind="calendar", caption=caption, details=details, section=part
                    ),
                )
                if column == 2:
                    # No finite allowance in this column. A zero overage price would mislead.
                    continue
                count = size[column]
                caption = f"Свыше {count} платежей в месяц"
                details = [
                    basis,
                    "Рублёвые переводы через «Банк-Клиент» на счета в других банках. СБП и обязательные платежи в бюджет и фонды в лимит не входят.",
                    "Неиспользованные платежи на следующий месяц не переносятся.",
                ]
                yield dict(
                    **common,
                    service="payment",
                    amount=prices[column],
                    period="операция",
                    unit="₽/платёж",
                    limit=count,
                    limitUnit="шт./мес.",
                    loc=pay_loc,
                    quote=pay["quote"],
                    clause=label + "8",
                    note=caption,
                    supplements=[limits],
                    footnotes=[rule],
                    exception=" ".join(details),
                    packagePrice=dict(
                        kind="overage", caption=caption, details=details, section=part
                    ),
                )


def contract(doc, pages):
    """Reconstruct evidence independently of candidate labels, amounts and flags."""
    if (
        doc.get("bank") != "raif"
        or doc.get("kind") != "pdf"
        or doc.get("end")
        or any(s.get("status") == "read" for s in (doc.get("ocr") or {}).values())
    ):
        return {}
    expected = {}
    transfer_cells = None
    changed = template(pages) != FROZEN
    reread = {}
    for r in packages(pages, doc.get("profile")):
        if (doc.get("start") and r["start"] != doc["start"]) or not r.get("quote"):
            continue
        # A second reader verifies numeric order from the physical header or the
        # two-column span and rejects even a plausible price in the wrong package.
        labels = re.findall(r"«([^»]+)»", r["context"][1]["quote"])
        pos = labels.index(r["plan"].upper())
        if changed or r["service"] == "person":
            if transfer_cells is None:
                transfer_cells = raif_transfers.evidence(doc, pages, LABELS)
            section = r["packagePrice"]["section"]
            grid = transfer_cells.get(section)
            if not grid:
                continue
            if changed:
                if section not in reread:
                    reread[section] = raif_transfers.extract(pages, section)
                if grid != reread[section]:
                    continue
        if r["service"] == "person":
            if grid[pos] == r["tiers"]:
                expected[terms.signature(r)] = r
            continue
        values = r["quote"].splitlines()[-1].split("руб.")[:-1]
        if r["service"] == "monthly":
            values[0] = values[0].rsplit("Пакету", 1)[-1]
        else:
            allowances = r["supplements"][0]["quote"].splitlines()[-1].split("платежей")
            if int(allowances[pos].strip()) != r["limit"]:
                continue
            if len(values) == 2:
                pos = 0
        if int("".join(values[pos].split())) != r["amount"]:
            continue
        expected[terms.signature(r)] = r
    return expected


def confirmed(row, expected):
    if not expected:
        return False
    truth = expected.get(terms.signature(row))
    if not truth or any(
        row.get(k) != v for k, v in truth.items() if k not in ("approved",)
    ):
        return False
    return not (
        row.get("end")
        or (row.get("tiers") and "tiers" not in truth)
        or row.get("status") not in (None, "review")
        or row.get("reusedFrom")
        or row.get("cellText")
        or row.get("limitUnit") != truth.get("limitUnit")
        or row.get("supplements", []) != truth.get("supplements", [])
        or row.get("individual")
        or row.get("cell")
        or row.get("ocr")
        or row.get("needsContext")
        or row.get("method") != "parser"
        or row.get("product", "rko") != "rko"
        or any(
            row.get(k) is not None for k in ("fixed", "minimum", "maximum", "percent")
        )
        or row.get("limit") != truth.get("limit")
    )
