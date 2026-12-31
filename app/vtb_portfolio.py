"""Monthly index scenarios for dated VTB SME workbooks.

Admission requires the reviewed workbook, the actual listing and both effective
package rows. This is a paired city-of-service and registration scenario. It
never assumes that a customer registered outside the selected territory is
eligible. No inference from an unlabelled national price or from a PDF summary.
"""

import hashlib
from decimal import Decimal

from . import profiles, regions, resolution, scenarios, store, terms
from . import vtb_packages as book

EDITIONS = {
    "2026-12-21": "0412476198bacd434ce0edb08394938441a574713398fa2ce55a3ec88859a8ae",
    "2026-12-28": "e0264b9ddc05880b9e8d56c5cd5ae3bc7fd6a3ee31dc0ff95fe4839fc8ca67a9",
}
SECTIONS = "f9131c3348230ab176f4c1d6ba5a66117b9d926773f088a7e772ec3a01ea72ac"
MARK = "vtb-standard-month-v1"
# The auxiliary workbook linked in sources.SUPPORT covers a closed period
# in the bank's official SME archive. It cannot price subsequent profiles.
LEGACY_START = "2026-12-14"
LEGACY_END = "2026-12-20"
PREVIOUS_END = {"2026-12-21": "2026-12-27"}
ABOVE = "ВТБ · переводы физлицам свыше 150 000 ₽. Требуется сверка базы комиссии в п. 1.5.2.1.4."
ASSUMPTION = (
    "ВТБ · регистрация совпадает с регионом сравнения. Обычный счёт МСБ, полный месяц без смены пакета, "
    "оплата за один месяц. Одна физическая универсальная карта без льготы за ранее выпущенную карту."
)


def sections(pages):
    # Bind the separately stored text layer, including all exceptions and the tax note.
    return hashlib.sha256(
        "\n".join(
            pages.get(f"{sheet} · строка {i}", "")
            for sheet, stop in (("1_1", 292), ("1_4", 408), ("1_17", 1512))
            for i in range(1, stop)
        ).encode()
    ).hexdigest()


def edition(state, day):
    """A newer unknown publication or two conflicting books must stop pricing."""
    # The same-day check must bind both the dated workbook and its listing.
    if (state.get("checks", {}).get("vtb", {}).get("date") or "")[:10] != day:
        return
    by_date = {}
    docs = []
    for doc in state.get("docs", []):
        if doc.get("bank") != "vtb" or not doc.get("active") or doc.get("duplicateOf"):
            continue
        docs.append(doc)
        match = book.BOOK.fullmatch(doc.get("url", ""))
        if match and match[1] <= day:
            by_date.setdefault(match[1], []).append(doc)
    if not by_date:
        return
    start = max(by_date)
    if (
        start not in EDITIONS
        or len(by_date[start]) != 1
        or day > PREVIOUS_END.get(start, "9999")
    ):
        return
    (doc,) = by_date[start]
    if (
        doc.get("hash") != EDITIONS[start]
        or not doc.get("date")
        or doc["date"][:10] > day
        or any(r.get("status") == "rejected" for r in doc.get("rows", ()))
    ):
        return
    try:
        pages = store.pages(doc)
        if sections(pages) != SECTIONS or not book.publication(state, doc, pages):
            return
    except (KeyError, ValueError, OSError, TypeError):
        return
    expected = {terms.signature(row): row for row in book.packages(pages)}
    if len(expected) != 2 * len(book.CELLS):
        return
    # Use the same resolution rules as the tariff matrix, including conflicts.
    active, _ = resolution.view(dict(state, docs=docs), day)
    verified = {}
    for row in active:
        if row.get("doc") != doc["id"] or row.get("readerRule") != book.METHOD:
            continue
        proof = row.get("proof") or {}
        if (
            row.get("status") != "approved"
            or not row.get("approved")
            or row.get("warning")
            or proof.get("digest") != doc["hash"]
            or not set(book.CHECKED).issubset(proof.get("checked", []))
            or (proof.get("effective") or {}).get("source") != book.INDEX
            or not book.confirmed(dict(row, status="review"), expected)
        ):
            continue
        verified[row["cell"]] = row
    packages = []
    for n in book.CELLS:
        fee, extra = verified.get(f"E{n}"), verified.get(f"E{n + 28}")
        if (
            fee
            and extra
            and fee["plan"] == extra["plan"]
            and fee["region"] == extra["region"]
        ):
            packages.append((n, fee, extra))
    if packages:
        return doc, start, packages


def atm_charge(south):
    return ("1", 100) if south else ("2", 500)


def details(package):
    n, fee, extra = package
    south = fee["region"] == book.SOUTH
    free = extra["limit"]
    cash_limit = n == 276
    rate, minimum = atm_charge(south)
    if south:
        atm = f"1_17 · строки {n + 52}–{n + 53}"
    else:
        atm = (
            "1_17 · строки 340–342 и 366–369" if cash_limit else "1_4 · строки 212–213"
        )
    locs = [
        "Titl · B36",
        f"1_17 · строки {n - 1}–{n + 28}",
        "1_17 · строки 1082–1086, 1475–1482"
        if south
        else "1_17 · строки 691, 1084–1086, 1475–1482",
        "1_1 · строки 143–157, 172–183, 225–244",
        "1_4 · строки 199–204, 325–326 и 407",
        atm,
    ]
    cash_text = f"Одна операция в банкомате ВТБ. {rate}%, минимум {minimum} ₽."
    if cash_limit:
        cash_text = (
            "Одна операция в банкомате ВТБ до 150 000 ₽ включительно без комиссии."
        )
    return locs, dict(
        monthly="Пакет без аванса за несколько месяцев. Включены счёт в рублях и ВТБ Бизнес.",
        credit="Обычные безналичные поступления без СБП и эквайринга. Исключены специальные отраслевые условия.",
        transfers=f"Сначала обычные платежи ЮЛ через ДБО до 100 млн ₽ каждый. Включено {free}, далее {extra['amount']} ₽ за документ.",
        own="ИП переводит доход на собственный счёт физлица в ВТБ с совпадающим ИНН.",
        person="Обычный перевод в другой банк до 150 000 ₽. Поручение расходует оставшийся лимит платежей, сверх него оплачивается отдельно.",
        cash=cash_text
        + " Плата за карту включена в снятие один раз за месяц. 250 ₽ и 55 ₽ НДС.",
    )


def quote(profile, doc, start, package):
    """One ordinary month. The monthly ATM card charge includes VAT.

    Only the fixed built-in portraits are passed here. Each uses one ordinary
    personal payment (if present) and one ATM withdrawal. No payroll, SBP,
    advance payment, rush orders, subsidised cards or optional features.
    """
    n, fee, extra = package
    south = fee["region"] == book.SOUTH
    person = profile["person"]
    cash = profile["cash"]
    cash_limit_for_large = 150000
    if (
        person > 150000
        or n == 276
        and cash > cash_limit_for_large
        or not 0 < cash <= 300000
        or profile["person_count"] != 1
        or profile["own_count"] != 1
    ):
        return
    cash_limit = cash_limit_for_large if n == 276 else 0
    rate, minimum = atm_charge(south)
    withdrawal = (
        max(Decimal(minimum), scenarios.charge(cash, rate))
        if cash > cash_limit
        else Decimal(0)
    )
    card = Decimal(250) + scenarios.charge(250, "22")
    payments, free = profile["payments"], extra["limit"]
    cost = dict.fromkeys(profiles.LABELS, 0)
    cost.update(
        monthly=fee["amount"],
        transfers=max(0, payments - free) * extra["amount"],
        person=extra["amount"] if person and payments >= free else 0,
        cash=withdrawal + card,
    )
    locs, terms = details(package)
    return dict(
        bank="vtb",
        plan=fee["plan"],
        addon="",
        access="existing",
        limits=dict(transfers=free, own=None, person=150000, cash=cash_limit),
        total=sum(cost.values()),
        costs=cost,
        terms=terms,
        note=ASSUMPTION
        + " Учтены только проверенные пакеты с подтверждёнными ценами на дату.",
        evidence=[dict(doc=doc["id"], loc=loc) for loc in locs],
        registration=dict(start=start, zone=fee["region"], method=MARK),
    )


def registration_scope(registration):
    if registration.get("zone") == book.SOUTH:
        return list(book.AREA)
    if registration.get("zone") == book.MAIN:
        return [x for x in regions.REGISTRATION if x not in book.AREA]
    return []


def citation(doc, locations):
    return dict(
        doc=doc["id"],
        loc=" · ".join(locations),
        date=doc["date"][:10],
        title=doc.get("title") or "Сборник ВТБ для малого и среднего бизнеса",
        url=f"/api/file/{doc['id']}",
    )


class Schedule:
    """Only share a verified publication inside the current read transaction."""

    def __init__(self, state, day):
        self.day = day
        self.publication = edition(state, day) if day > LEGACY_END else None
        self.moscow = {}
        if self.publication:
            doc, start, packages = self.publication
            for package in packages:
                _, fee, _ = package
                if fee["region"] == book.MAIN:
                    self.moscow[fee["plan"]] = (doc, start, package)

    def coverage(self, state, presets, prices):
        if self.day <= LEGACY_END or not any(
            d.get("bank") == "vtb" for d in state.get("docs", ())
        ):
            return None
        if not self.moscow:
            return dict(
                status="missing",
                note="ВТБ · на дату расчёта нет подтверждённых условий пакета. Суммы из прошлых редакций исключены из сравнения.",
            )
        quoted = {r["profile"] for r in prices if r["bank"] == "vtb"}
        doc, start, _ = next(iter(self.moscow.values()))
        return dict(
            status="checked",
            start=start,
            document=citation(doc, ["Titl · B36", "1_17"]),
            missing={
                item["id"]: ABOVE
                if item["profile"]["person"] > 150000
                else "ВТБ · для этих операций нет полного проверенного расчёта."
                for item in presets
                if item["id"] not in quoted
            },
        )

    def offers(self, payments):
        for plan, (doc, start, package) in self.moscow.items():
            n, fee, extra = package
            free = extra["limit"]
            transfers = max(0, payments - free) * extra["amount"]
            yield dict(
                bank="vtb",
                plan=plan,
                monthly=fee["amount"],
                free=free,
                price=extra["amount"],
                credit=Decimal(0),
                transfers=transfers,
                total=Decimal(fee["amount"] + transfers),
                registration=dict(start=start, zone=book.MAIN, method=MARK),
                note="ВТБ · регистрация в Москве, действующий пакет, оплата за один месяц. Учтены обычные поручения до 100 млн ₽ каждое. Сборник от "
                + ".".join(reversed(start.split("-")))
                + ".",
                evidence=[
                    citation(doc, ["Titl · B36", f"1_17 · строки {n - 1}–{n + 28}"])
                ],
            )

    def rules(self, plan):
        doc, _, package = self.moscow[plan]
        locs, rules = details(package)
        for service in ("credit", "own", "person", "cash"):
            yield service, rules[service], [citation(doc, locs)]

    def portrait(self, plan, profile):
        doc, start, package = self.moscow[plan]
        if not any(x["profile"] == profile for x in profiles.presets()):
            return
        result = quote(profile, doc, start, package)
        if not result:
            return
        if profile["segment"] != "ИП":
            result["terms"].pop("own")
        active = [
            k
            for k, field in (
                ("credit", "income"),
                ("transfers", "payments"),
                ("own", "own"),
                ("person", "person"),
                ("cash", "cash"),
            )
            if profile[field]
        ]
        result.update(
            paid=[k for k in active if result["costs"][k]],
            active=len(active),
            estimate=False,
            evidence=[citation(doc, [e["loc"] for e in result["evidence"]])],
            note="Регистрация в Москве. Сборник ВТБ от "
            + ".".join(reversed(start.split("-")))
            + ". "
            + result["note"],
        )
        return result
