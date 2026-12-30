"""VTB SMB. A native cell is only a candidate until tied to a dated official listing.

The publication date, the bank's roster, the capture receipt and the workbook
are independently required. Only an unchanged structure may reprice itself.
"""

import hashlib
import re
from datetime import date

from . import official_pages, sources, terms
from .capture_contract import identity

METHOD = "vtb-account-packages-v1"
INDEX = "https://www.vtb.ru/malyj-biznes/tarify-i-komissii/"
BOOK = re.compile(
    r"https://www\.vtb\.ru/media-files/vtb\.ru/sitepages/tarify/korporativnym-klientam/"
    r"(20\d\d-\d{2}-\d{2})-sbornik-tarifov_smb\.xlsx"
)
COVER = "Titl · строка 36"
TEMPLATE = "f7b713c898084a531382f36479d1f9c0e7525efab20dff30c9434900a30df441"
# Physical rows in the reviewed grid. Do not extrapolate the first three
# months of the promotional package or the commission on turnover.
CELLS = {
    140: ("17.1.3.", "Самое важное"),
    208: ("17.1.4.", "Всё включено"),
    276: ("17.1.5.", "Большие обороты"),
    794: ("17.2.2.", "Самое важное. Юг"),
    890: ("17.2.3.", "Всё включено. Юг"),
    986: ("17.2.4.", "Большие обороты. Юг"),
}
RATE = re.compile(r"([1-9]\d{0,2}(?: \d{3})*) руб\. в месяц")
OVER = re.compile(r"([1-9]\d{0,2}) руб\. за каждый расчетный документ")
SOUTH = "Зона «Юг» по регистрации"
MAIN = "Вне зоны «Юг» по регистрации"
AREA = (
    "Республика Крым",
    "Севастополь",
    "Луганская Народная Республика",
    "Донецкая Народная Республика",
    "Запорожская область",
    "Херсонская область",
)


def location(n):
    return f"1_17 · строка {n}"


def layout(pages):
    # Include all unmasked cells, the exceptions, empty rows, notes, labels,
    # price units and monthly allowances. Ignore only the two prices per plan.
    if pages.get(location(1512)) != " | 17.5. |  | Архивные пакеты услуг и опции":
        return ""
    lines = [pages.get(location(n), "") for n in range(1, 1512)]
    for n in CELLS:
        for pos, pattern in ((n, RATE), (n + 28, OVER)):
            cells = lines[pos - 1].split(" | ")
            if len(cells) != 5 or not pattern.fullmatch(cells[4]):
                return ""
            lines[pos - 1] = lines[pos - 1].rsplit(" | ", 1)[0] + " | СУММА"
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def cover_date(pages):
    if (
        pages.get("Titl · строка 17") != " | за услуги, оказываемые Банком ВТБ (ПАО)"
        or pages.get("Titl · строка 18") != " | клиентам среднего и малого бизнеса"
    ):
        return None
    match = re.fullmatch(r" \| (20\d\d-\d{2}-\d{2}) 00:00:00", pages.get(COVER, ""))
    if match:
        try:
            return date.fromisoformat(match[1])
        except ValueError:
            pass
    return None


def packages(pages, profile=None):
    day = cover_date(pages)
    if not day or any((profile or {}).values()) or layout(pages) != TEMPLATE:
        return

    def text(n):
        return pages[location(n)]

    def excerpt(n, **kwargs):
        return dict(loc=location(n), quote=text(n), **kwargs)

    for n, (section, plan) in CELLS.items():
        alternate = section.startswith("17.2.")
        zone = SOUTH if alternate else MAIN
        zone_line = 1082 if alternate else 691
        fee = text(n).split(" | ")[4]
        transfer = text(n + 28).split(" | ")[4]
        count = int(text(n + 27).split(" | ")[3].split()[0])
        context = [
            excerpt(3, field="segment"),
            excerpt(n - 1, field="plan"),
            excerpt(zone_line, field="region"),
            dict(loc=COVER, quote=pages[COVER], field="edition"),
        ]
        eligibility = "По адресу регистрации клиента. " + (
            "Для территорий из примечания к п. 17.2."
            if alternate
            else "Кроме территорий из примечания к п. 17.1."
        )
        common = dict(
            readerRule=METHOD,
            approved=False,
            start=day.isoformat(),
            currency="RUB",
            plan=plan,
            region=zone,
            regionSource="registration",
            segment="Все",
            variant="Обычный расчётный счёт МСБ",
            context=context,
        )

        def price(caption, notes, group=zone):
            return dict(
                kind="registration",
                caption=caption,
                registration=dict(zone=group, listed=alternate, areas=list(AREA)),
                details=[eligibility, *notes],
            )

        label = "Базовая плата за полный месяц"
        details = [
            "За один месяц обычного обслуживания. При подключении с 15-го числа включительно в первом месяце действует скидка 50%.",
            "За авансовую оплату 3–5 месяцев скидка 5%, за 6–11 месяцев — 10%, за 12 месяцев — 15%. Скидки в базовую плату не включены.",
            "Для отдельных видов счетов и при наличии неоплаченных документов действуют ограничения на подключение.",
        ]
        yield dict(
            **common,
            service="monthly",
            unit="₽/мес.",
            period="месяц",
            amount=int(fee.split(" руб.")[0].replace(" ", "")),
            clause=section + "1.",
            loc=location(n),
            cell=f"E{n}",
            cellText=fee,
            quote=text(n),
            note=label,
            exception=" ".join(details),
            supplements=[excerpt(i) for i in range(n + 1, n + 5)],
            footnotes=[excerpt(i) for i in (1475, 1476, 1480, 1481, 1482)],
            packagePrice=price(label, details),
        )
        label = f"Свыше {count} платежей за месяц"
        details = [
            "За каждый расчётный документ в рублях при переводе через ДБО на счёт в другом банке.",
            "Платежи в бюджет и взносы в фонды не расходуют лимит. Переводы свыше 100 млн ₽ и частичные платежи при нехватке денег оплачиваются отдельно и тоже не расходуют лимит.",
        ]
        yield dict(
            **common,
            service="payment",
            unit="₽/платёж",
            period="операция",
            amount=int(transfer.split()[0]),
            clause=section + "3. · 1.5.2.1.1.",
            loc=location(n + 28),
            cell=f"E{n + 28}",
            cellText=transfer,
            limit=count,
            limitUnit="шт./мес.",
            quote=text(n + 28),
            note=label,
            exception=" ".join(details),
            supplements=[
                excerpt(n + 8),
                excerpt(n + 20),
                *[excerpt(i) for i in range(n + 24, n + 28)],
            ],
            footnotes=[excerpt(i) for i in (1084, 1085, 1086)],
            packagePrice=price(label, details),
        )


def publication(state, doc, pages):
    """Recover the link from the *same* verified check, never from a file name."""
    match = BOOK.fullmatch(doc.get("url", ""))
    day = cover_date(pages)
    if (
        not match
        or doc.get("bank") != "vtb"
        or doc.get("kind") != "xlsx"
        or not day
        or day.isoformat() != match[1]
        or doc.get("start") not in (None, "", match[1])
        or not doc.get("active")
        or doc.get("duplicateOf")
        or doc.get("referenceOnly")
        or doc.get("channel") in ("news", "press", "rss", "catalog")
        or doc.get("plan")
        or any((doc.get("profile") or {}).values())
        or doc.get("end")
        or doc.get("ocr")
    ):
        return None
    latest = state.get("checks", {}).get("vtb", {})
    cid = latest.get("captureId")
    if not cid or not any(
        row["url"] == INDEX and row["kind"] in ("terms", "page")
        for row in sources.inventory(state, "vtb")
    ):
        return None
    url = doc["url"]
    digest = doc["hash"]
    revision = identity("revision.v1", "vtb", url, "", "", digest)
    if (
        not re.fullmatch(r"[a-f0-9]{64}", digest)
        or (doc.get("capture") or {}).get("revision") != revision
        or latest.get("fileOrigins", {}).get(url) != INDEX
    ):
        return None
    matches = [f for f in latest.get("files", []) if f.get("url") == url]
    if len(matches) != 1 or any(
        matches[0].get(k) != v
        for k, v in (("id", cid), ("parent", INDEX), ("revision", revision))
    ):
        return None
    for target in (url, INDEX):
        attempts = [
            x
            for x in latest.get("attempts", [])
            if x.get("url") == target
            and x.get("channel") == "tariffs"
            and not x.get("region")
            and not x.get("segment")
        ]
        if not any(x["state"] == "ok" for x in attempts) or any(
            x["state"] in ("parse_error", "deferred") for x in attempts
        ):
            return None
    links = [
        p
        for p in state.get("official_pages", [])
        if p.get("bank") == "vtb"
        and p.get("active")
        and p.get("source") == p.get("url") == INDEX
        and p.get("id") in latest.get("pageIds", [])
        and p.get("last") == latest.get("date")
        and p.get("latestCheck") == cid
        and not p.get("segment")
        and not p.get("region")
    ]
    if len(links) != 1:
        return None
    page = links[0]
    try:
        lines = official_pages.read_text(page).splitlines()
    except (OSError, KeyError, ValueError):
        return None
    expected = f"Действует с {day:%d.%m.%Y}"
    hits = [
        i
        for i, line in enumerate(lines)
        if i
        and line == expected
        and lines[i - 1].startswith("Сборник тарифов")
        and lines[i - 1].endswith("для обслуживания клиентов СМБ")
        and "ВТБ (ПАО)" in lines[i - 1]
    ]
    if len(hits) != 1:
        return None
    i = hits[0]
    return dict(
        loc="Страница тарифов ВТБ и Titl · B36",
        quote=expected,
        title=lines[i - 1],
        source=INDEX,
        page=page["id"],
        pageDigest=page["hash"],
        receipt=cid,
        documentDate=pages[COVER],
        row=i + 1,
    )


def confirmed(row, expected):
    candidate = expected.get(terms.signature(row))
    if not candidate or any(
        row.get(k) != value for k, value in candidate.items() if k != "approved"
    ):
        return False
    if (
        row.get("status") != "review"
        or row.get("method") != "parser"
        or any(
            row.get(k)
            for k in ("end", "tiers", "ocr", "individual", "needsContext", "reusedFrom")
        )
        or any(
            row.get(k) is not None for k in ("fixed", "percent", "maximum", "minimum")
        )
    ):
        return False
    # Independently re-read the physical amount and unit, and check the
    # charged document threshold against the included transfer count.
    monthly = row["service"] == "monthly"
    cell = row["quote"].split(" | ")[4]
    match = (RATE if monthly else OVER).fullmatch(cell)
    if not match or int(match[1].replace(" ", "")) != row["amount"]:
        return False
    if monthly:
        return row.get("limit") is None
    return f"свыше {row['limit']} шт. в месяц" in row["quote"]


def reconcile(state):
    """The capture processor saves books before it commits the matching index."""
    from . import store, verification

    count = 0
    for doc in reversed(state["docs"]):
        if (
            doc.get("bank") != "vtb"
            or not doc.get("active")
            or doc.get("referenceOnly")
        ):
            continue
        todo = [
            r
            for r in doc["rows"]
            if r.get("readerRule") == METHOD
            and r.get("status") == "review"
            and not r.get("approved")
        ]
        if not todo:
            continue
        try:
            pages = store.pages(doc)
        except (OSError, KeyError, ValueError):
            continue
        count += verification.approve_verified(state, doc, pages, todo)
    return count
