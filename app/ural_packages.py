"""Read the current Uralsib basic package sheet, keeping the branch and billing cycle."""

import re
from datetime import date

from . import fingerprints as fp
from . import sources, terms
from .capture_contract import identity

METHOD = "uralsib-branch-packages-v1"
CHECKED = ("branch", "billing_cycle", "workbook_cell")
PROMPT = "Сверьте ячейку, пакет, примечание и подразделение банка"
BOOK = re.compile(
    r"https://uralsib\.ru/api/directory-engine/files/rates/102-661_([12])_[a-z0-9]+\.xlsx"
)
SHEET = "1.1 Пакеты услуг_основные · строка "
TITLE = "Титул.лист · строка "
COVER = TITLE + "6"
ORDER = TITLE + "5"
CENTRAL = ("Москва", "Московская область", "Санкт-Петербург", "Ленинградская область")
OUTSIDE = "Прочие подразделения Уралсиба"
# The complete title sheet identifies the audience and branch group. The
# publication order and start date have their own two cells.
COVERS = {
    "2e345b488799ed69a4f7d0907c31f8b32b9cb6456450baf8c5347bd53d7dd5fa": "1",
    "6f0ac49fd0be1b5f13223a40110cb4b050f6b53a5c4e35f543b7106ca099982d": "2",
}
# New footnote 6 excludes the digital payroll service. Do not backdate this
# exception to the previous sheet even though all eight amounts coincide.
PRESENT = "8bf2cd146e13e03622b6917d47597f932811fbd72297e8455686d4f1afb685dc"
PREVIOUS = "7022f56d31c433fae3a22986a7af71b9bedd0b5000fd01e913e95aaa4f35ab2c"
AMOUNT = r"([1-9]\d{0,2}(?: \d{3})*) руб\."
PRICES = {
    4: (re.compile(AMOUNT), (4, 6, 8)),
    5: (re.compile(r".+ - " + AMOUNT), (2,)),
    13: (re.compile("свыше - " + AMOUNT), (2, 4, 6, 8)),
}
COLUMNS = {2: "Стартовый", 4: "Удобный", 6: "Разумный", 8: "Максимальный"}


def loc(n):
    return SHEET + str(n)


def title(pages):
    return fp.digest(
        {
            k: v
            for k, v in pages.items()
            if k.startswith(TITLE) and k not in (ORDER, COVER)
        }
    )


def layout(pages):
    lines = {k: v for k, v in pages.items() if k.startswith(SHEET)}
    for n, (pattern, cols) in PRICES.items():
        cells = lines.get(loc(n), "").split(" | ")
        for i in cols:
            if i >= len(cells) or not (m := pattern.fullmatch(cells[i])):
                return ""
            a, b = m.span(1)
            cells[i] = cells[i][:a] + "СУММА" + cells[i][b:]
        lines[loc(n)] = " | ".join(cells)
    return fp.digest(lines)


def edition(pages):
    branch = COVERS.get(title(pages))
    if not branch:
        return None
    issued = re.fullmatch(
        r"(?: \| ){6}от (\d{2}\.\d{2}\.20\d{2}) №\d+-Э", pages.get(ORDER, "")
    )
    effective = re.fullmatch(
        r"(?: \| ){6}ВВЕДЕНО В ДЕЙСТВИЕ с (\d{2}\.\d{2}\.20\d{2})", pages.get(COVER, "")
    )
    if not issued or not effective:
        return None
    try:
        day = terms.parse_day(effective[1])
        if terms.parse_day(issued[1]) > day:
            return None
    except (ValueError, IndexError):
        return None
    signature = layout(pages)
    if signature == PREVIOUS and day == "2026-11-02":
        return branch, day, "2026-11-29"
    if signature == PRESENT and day >= "2026-11-30":
        return branch, day, ""
    return None


def col(n, i, pages):
    return pages[loc(n)].split(" | ")[i]


def amount(n, i, pages):
    raw = PRICES[n][0].fullmatch(col(n, i, pages))[1]
    return int(raw.replace(" ", ""))


def packages(pages, profile=None):
    if any((profile or {}).values()) or not (version := edition(pages)):
        return
    group, start, end = version
    inside = group == "1"
    area = TITLE + ("19" if inside else "14")
    audience = TITLE + ("15" if inside else "14")

    def excerpt(where, **parts):
        return dict(loc=where, quote=pages[where], **parts)

    def refs(*numbers):
        return [excerpt(loc(x)) for x in numbers]

    scope = (
        "Для подразделений Москвы, Московской области, Санкт-Петербурга и Ленинградской области."
        if inside
        else "Для подразделений за пределами Москвы, Московской области, Санкт-Петербурга и Ленинградской области."
    )
    cycle = "Расчётный месяц начинается в число подключения пакета. Если такого числа нет, применяются правила примечания 5."
    for i, plan in COLUMNS.items():
        letter = chr(65 + i)
        entry = dict(
            readerRule=METHOD,
            plan=plan,
            start=start,
            end=end,
            endSource="replacement" if end else "",
            regionSource="branch",
            currency="RUB",
            segment="Все",
            approved=False,
            variant="Основной пакет РКО в рублях",
            context=[
                excerpt(audience, field="segment"),
                excerpt(area, field="region"),
                excerpt(loc(2), field="plan"),
                excerpt(COVER, field="edition"),
            ],
        )

        def charge(
            n,
            service,
            unit,
            period,
            clause,
            value,
            caption,
            details,
            adjacent,
            notes,
            **other,
        ):
            return dict(
                **entry,
                service=service,
                unit=unit,
                period=period,
                clause=clause,
                amount=value,
                loc=loc(n),
                cell=letter + str(n),
                cellText=col(n, i, pages),
                quote=pages[loc(n)],
                note=caption,
                exception=" ".join(details),
                supplements=refs(*adjacent),
                footnotes=refs(*notes),
                packagePrice=dict(
                    kind="branch", caption=caption, details=[scope, *details]
                ),
                **other,
            )

        first = i == 2
        n = 5 if first else 4
        if first:
            caption = "С 7-го месяца, если нет льготы"
            details = [
                "Первые шесть месяцев без платы. Затем плата не взимается, если в предыдущем расчётном месяце средний остаток или сумма зачислений достигли 10 000 ₽.",
                "Новый клиент подключает пакет при открытии первого счёта. У действующего клиента должен быть только один рублёвый расчётный счёт.",
                cycle,
            ]
        else:
            caption = "Цена за один месяц"
            details = [
                "Предоплата за 3, 6 и 12 месяцев соответственно "
                + ", ".join(col(x, i, pages) for x in (6, 7, 8)),
                cycle,
            ]
        monthly = charge(
            n,
            "monthly",
            "₽/мес.",
            "месяц",
            "1.1 · п. 1.1",
            amount(n, i, pages),
            caption,
            details,
            [3, 4] if first else [3, 6, 7, 8],
            [79, 80, 82, 83] if first else [80, 83],
        )
        count = int(col(12, i, pages).split(" ")[1])
        options = []
        for m, label in (
            (70, "Ещё 10 платежей"),
            (71, "Ещё 25 платежей"),
            (72, "Безлимитные платежи"),
        ):
            if col(m, i, pages) != "услуга не предоставляется":
                options.append(label + " — " + col(m, i, pages))
        details = [
            "За один внешний рублёвый перевод через ДБО после исчерпания пакета. Для переводов в бюджет, фонды и таможенные органы плата не предусмотрена.",
            "Переводы физлицам могут дополнительно облагаться комиссией по п. 4.",
            "Платежи через «Цифровую зарплату» исключены из этого правила."
            if not end
            else "В этой редакции примечание 6 без отдельного исключения для «Цифровой зарплаты».",
            cycle,
            "В базовый лимит не включены платные опции. " + ". ".join(options) + ".",
        ]
        payment = charge(
            13,
            "payment",
            "₽/платёж",
            "операция",
            "1.1 · п. 2.1",
            amount(13, i, pages),
            f"Свыше {count} платежей за расчётный месяц",
            details,
            [10, 11, 12, 14, 68, 69, 70, 71, 72],
            [80, 83, 84, 85, 104, 106],
            limit=count,
            limitUnit="шт./расчётный месяц",
        )
        opening = charge(
            25,
            "opening",
            "₽",
            "открытие",
            "1.1 · п. 5.1",
            0,
            "Открытие рублёвого счёта",
            ["Открытие расчётного счёта в рублях в рамках пакета без комиссии."],
            [23, 24],
            [79, 80] if first else [80],
        )
        for region in CENTRAL if inside else (OUTSIDE,):
            for row in (monthly, payment, opening):
                yield dict(row, region=region)


def publication(state, doc, pages):
    if doc.get("bank") != "uralsib" or not (
        matched := BOOK.fullmatch(doc.get("url") or "")
    ):
        return None
    version = edition(pages)
    if not version:
        return None
    branch, start, end = version
    capture = doc.get("capture") or {}
    digest = doc.get("hash") or ""
    if (
        matched[1] != branch
        or doc.get("kind") != "xlsx"
        or not doc.get("active")
        or doc.get("duplicateOf")
        or doc.get("referenceOnly")
        or doc.get("ocr")
        or doc.get("channel") in ("news", "press", "rss", "catalog")
        or doc.get("plan")
        or any((doc.get("profile") or {}).values())
        or doc.get("start") not in (None, "", start)
        or doc.get("end") not in (None, "", end)
        or not re.fullmatch("[0-9a-f]{64}", digest)
        or not capture.get("id")
        or capture.get("areaEvidence")
        or capture.get("revision")
        != identity("revision.v1", "uralsib", doc["url"], "", "", digest)
    ):
        return None
    heading = " ".join((doc.get("title") or "").split())
    bounds = re.findall(r"\b(с|до) (\d{2}\.\d{2}\.20\d{2})", heading, re.I)
    if end:
        if not heading.startswith("Тарифы РКО") or bounds != [("до", "30.11.2026")]:
            return None
    elif "архив" in heading.casefold() or any(
        k.lower() != "с" or v != date.fromisoformat(start).strftime("%d.%m.%Y")
        for k, v in bounds
    ):
        return None

    specs = sources.inventory(state, "uralsib")
    link = doc["url"]
    parents = {s["url"] for s in specs if s["kind"] in ("page", "terms")}
    direct = any(s["url"] == link and s["kind"] == "file" for s in specs)
    ref = capture.get("parent")
    receipt = capture["id"]
    if not direct and ref not in parents:
        # Older captures did not retain a parent. An identical current
        # revision has to be linked from one of the configured bank pages.
        latest = state.get("checks", {}).get("uralsib", {})
        ref = latest.get("fileOrigins", {}).get(link)
        receipt = latest.get("captureId")
        matches = [r for r in latest.get("files", []) if r.get("url") == link]
        if (
            not receipt
            or ref not in parents
            or len(matches) != 1
            or matches[0].get("parent") != ref
            or matches[0].get("id") != receipt
            or matches[0].get("revision") != capture["revision"]
        ):
            return None
        for target in (ref, link):
            outcomes = {
                x["state"]
                for x in latest.get("attempts", [])
                if x.get("url") == target
                and x.get("channel") == "tariffs"
                and not x.get("region")
                and not x.get("segment")
            }
            if outcomes != {"ok"}:
                return None
    proof = dict(
        loc="Титул.лист · G6",
        quote=pages[COVER].split(" | ")[-1],
        receipt=receipt,
        branch=branch,
        day=start,
    )
    if end:
        proof["until"] = heading
    if ref in parents:
        proof["parent"] = ref
    return proof


def confirmed(row, expected):
    origin = expected.get(terms.signature(row))
    if not origin or any(row.get(k) != v for k, v in origin.items() if k != "approved"):
        return False
    if (
        row.get("status") != "review"
        or row.get("method") != "parser"
        or any(
            row.get(k)
            for k in ("tiers", "ocr", "individual", "needsContext", "reusedFrom")
        )
        or any(
            row.get(k) is not None for k in ("fixed", "percent", "maximum", "minimum")
        )
    ):
        return False
    if row["service"] == "opening":
        return (
            row["amount"] == 0
            and row["cellText"] == "не тарифицируется"
            and row.get("limit") is None
        )
    value = re.search(r"([1-9]\d{0,2}(?: \d{3})*) руб\.$", row["cellText"])
    if not value or int(value[1].replace(" ", "")) != row["amount"]:
        return False
    return (
        row.get("limit") is None
        if row["service"] == "monthly"
        else any(
            f"до {row['limit']} шт. в месяц включительно" in x["quote"]
            for x in row["supplements"]
        )
    )
