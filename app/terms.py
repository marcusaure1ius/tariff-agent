"""Profile compatibility, tariff versioning and evidence checks."""

import re
from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from .catalog import category
from .documents import SERVICES, parse_amount

SERVICES.update(
    {
        "limit": ("Бесплатные внешние платежи", "шт./мес."),
        "closing": ("Закрытие счёта", "₽"),
        "person": ("Переводы физлицам", "%"),
        "own": ("Перевод ИП на собственный счёт", "%"),
        "credit": ("Зачисление средств на счёт", "%"),
        "notifications": ("Оповещения", "₽/мес."),
        "sbp": ("СБП", "%"),
        "collection": ("Инкассация", "%"),
        "issue": ("Выпуск бизнес-карты", "₽"),
        "card": ("Обслуживание бизнес-карты", "₽/мес."),
        "acquiring": ("Торговый эквайринг", "%"),
        "online": ("Интернет-эквайринг", "%"),
        "loan": ("Кредитование", "% годовых"),
        "overdraft": ("Овердрафт", "% годовых"),
        "deposit": ("Депозит", "% годовых"),
        "balance": ("Проценты на остаток", "% годовых"),
        "trade": ("Валютный контроль", "%"),
        "conversion": ("Конвертация", "%"),
        "swift": ("Международный перевод", "%"),
        "salary": ("Зарплатный проект", "%"),
        "factoring": ("Факторинг", "%"),
        "leasing": ("Лизинг", "%"),
        "guarantee": ("Гарантии", "%"),
        "services": ("Сервис для бизнеса", "₽/мес."),
        "sellers": ("Услуги для селлеров", "₽/мес."),
        "subscription": ("Подписка", "₽/мес."),
        "other": ("Другая услуга", "по условиям"),
    }
)
PROFILE = ("segment", "region", "currency", "unit", "period", "variant")
RULES = (
    "tiers",
    "limit",
    "minimum",
    "maximum",
    "exception",
    "individual",
    "fixed",
    "percent",
)


def signature(row):
    return tuple(row.get(k) for k in ("service", "plan", *PROFILE))


def valid_day(value):
    if not value:
        return ""
    return date.fromisoformat(value).isoformat()


MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
EFFECTIVE = re.compile(
    r"(?:действу[ею]т|вступа[ею]т в силу|вводится в действие|применя(?:ется|ются)|введены в действие|дата начала действия|тарифы)\s*(?:[:|]\s*)?(?:с\s+)?"
    r"(\d{1,2}[.]\d{1,2}[.]20\d\d|20\d\d-\d\d-\d\d|\d{1,2} [а-я]+ 20\d\d)"
    r"|\bс (\d{1,2} [а-я]+ 20\d\d|\d{1,2}[.]\d{1,2}[.]20\d\d)(?: года)? вступа[ею]т в силу",
    re.I,
)


def parse_day(value):
    raw = value.lower().strip()
    if "-" in raw:
        return valid_day(raw)
    parts = re.split(r"\.|\s+", raw)
    month = int(parts[1]) if parts[1].isdigit() else MONTHS.index(parts[1]) + 1
    return date(int(parts[2]), month, int(parts[0])).isoformat()


def effective(text):
    values = set()
    for m in EFFECTIVE.finditer(text):
        try:
            values.add(parse_day(m[1] or m[2]))
        except (ValueError, IndexError):
            continue
    return next(iter(values)) if len(values) == 1 else ""


def prepare(row, doc):
    from .regions import canonical

    if row.get("region"):
        row["region"] = canonical(row["region"])
    for k, v in dict(
        segment="",
        region="",
        currency="RUB",
        period="",
        variant="Стандарт",
        unit=SERVICES.get(row["service"], ["", ""])[1],
        category=category(SERVICES.get(row["service"], [""])[0]),
        start=doc.get("start", ""),
        end="",
        method="parser",
        confidence=None,
        tiers=[],
        exception="",
        individual=False,
        note="",
        clause="",
        status="approved" if row["approved"] else "review",
    ).items():
        row.setdefault(k, v)
    if not row["period"] and "/мес." in row["unit"]:
        row["period"] = "месяц"
    if not row["period"] and row["unit"] == "₽/платёж":
        row["period"] = "операция"
    if (
        not row["approved"]
        and row.get("amount") is None
        and re.search(r"индивидуально\b|индивидуальные условия", row["quote"], re.I)
    ):
        row["individual"] = True
        row["amount"] = None
    return row


def projection(state, day):
    from .resolution import view

    return view(state, day)[0]


def matches(row, segment="", region="", category="", service="", **kw):
    from .regions import matches_region

    return (
        (not segment or row.get("segment") in (segment, "Все"))
        and matches_region(row, region)
        and (not category or row.get("category") == category)
        and (not service or row["service"] == service)
    )


def comparable(a, b):
    if not a or not b or a["service"] != b["service"] or a["service"] == "other":
        return False
    for key in PROFILE:
        left, r = a.get(key), b.get(key)
        if not left or not r:
            return False
        if key == "segment" and "Все" in (left, r):
            continue
        if key == "region" and "Россия" in (left, r):
            continue
        if left != r:
            return False
    if not a.get("start") or not b.get("start"):
        return False
    if any(
        x.get("individual")
        or x.get("tiers")
        or x.get("packagePrice")
        or x.get("amount") is None
        for x in (a, b)
    ):
        return False
    return all(
        a.get(k) == b.get(k)
        for k in (
            "minimum",
            "maximum",
            "exception",
            "limit",
            "fixed",
            "percent",
            "note",
        )
    )


def charge_for(row, volume):
    """Only a straight RUB transfer with no unresolved rate conditions."""
    if (
        row.get("service") not in ("person", "payment")
        or row.get("currency") != "RUB"
        or row.get("unit")
        != {"person": "%", "payment": "₽/платёж"}.get(row.get("service"))
        or row.get("period") != "операция"
        or not row.get("approved")
        or not row.get("plan")
        or not comparable(row, row)
        or any(row.get(k) not in ("", None, False, []) for k in (*RULES, "note"))
    ):
        return None
    if row["service"] == "payment":
        if volume != int(volume):
            return None
        return str(
            (volume * Decimal(str(row["amount"]))).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        )
    return str(
        (volume * Decimal(str(row["amount"])) / 100).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    )


def compare(rows, plan="", volume=None):
    # Keep duplicate bases. Two matching prices must still yield no delta.
    bases = defaultdict(list)
    for row in rows:
        if (
            row["bank"] == "alfa"
            and (not plan or row["plan"] == plan)
            and comparable(row, row)
        ):
            bases[row["service"]].append(row)
    result = []
    for r in rows:
        possible = [a for a in bases.get(r["service"], ()) if comparable(a, r)]
        delta = None
        if len(possible) == 1:
            delta = float(
                Decimal(str(r["amount"])) - Decimal(str(possible[0]["amount"]))
            )
        result.append(
            dict(r, delta=delta, base=possible[0]["id"] if len(possible) == 1 else None)
        )
        if volume is not None:
            result[-1]["chargeRUB"] = charge_for(r, volume)
    return result


def number_in(text, value):
    if value is None:
        return False
    if value == 0 and re.search(r"бесплатно|не взимается", text, re.I):
        return True
    # In a complete interval the currency and inclusive endpoint belong to
    # the upper bound, even if its final group looks like a separate fee.
    text = re.sub(
        r"\b(от \d{1,3}(?: \d{3})* до )(\d{1,3}(?: \d{3})+)(?= рублей\s+включительно\b)",
        lambda m: m[1] + m[2].replace(" ", ""),
        text,
        flags=re.I,
    )
    # PDF tables can put a boundary and a three-digit fee into adjacent columns.
    text = re.sub(
        r"(свыше|более|до) (\d{1,3}(?: \d{3})+) (\d{3})(?= руб| ₽)",
        r"\1 \2 | \3",
        text,
        flags=re.I,
    )
    return any(
        Decimal(x.replace(" ", "").replace(",", ".")) == Decimal(str(value))
        for x in re.findall(r"(?<!\d)\d+(?: \d{3})*(?:[.,]\d+)?", text)
    )


def template(row):
    return re.sub(
        r"\d+(?: \d{3})*(?:[.,]\d+)?", "{value}", row["quote"].lower().replace("ё", "е")
    ).strip()


def automatic(old, row):
    if not old or not row.get("start") or row["start"] < old.get("start", ""):
        return False
    if (
        not comparable(old, row)
        or signature(old) != signature(row)
        or old.get("note")
        or row.get("method") != "parser"
    ):
        return False
    return (
        template(row) == template(old)
        and template(row).count("{value}") == 1
        and parse_amount(row["quote"], row["service"]) == row["amount"]
        and parse_amount(old["quote"], old["service"]) == old["amount"]
        and all(old.get(k) == row.get(k) for k in (*RULES, "end"))
    )


def event(old, row):
    from .fingerprints import rule

    # A catalogued successor can close the index interval of an old book.
    # This alone says nothing about the economic terms of the service.
    if (
        old
        and old.get("endSource") == "replacement"
        and not row.get("end")
        and old.get("end")
        and row.get("start")
    ):
        from datetime import timedelta

        if date.fromisoformat(row["start"]) - date.fromisoformat(
            old["end"]
        ) == timedelta(days=1):
            old = dict(old, end="")
    if old is None or (rule(old) == rule(row) and old.get("end") == row.get("end")):
        return None
    if row["amount"] != old["amount"]:
        return "Ставка" if "%" in row.get("unit", "") else "Стоимость"
    if row.get("limit") != old.get("limit"):
        return "Лимит"
    if any(row.get(k) != old.get(k) for k in (*RULES, "note", "end")):
        return "Условия"
    return None


def verified_numbers(row, quote):
    values = [
        row.get(k)
        for k in ("amount", "minimum", "maximum", "fixed", "percent", "limit")
    ]
    for tier in row.get("tiers", []):
        values.extend(
            tier.get(k)
            for k in ("lower", "upper", "minimum", "maximum", "fixed", "percent")
        )
    return all(number_in(quote, value) for value in values if value is not None)


def mapping_key(bank, row):
    from .fingerprints import digest

    return "service-v2/" + digest(
        [
            bank,
            row.get("plan", ""),
            [row.get(k, "") for k in PROFILE],
            row.get("name", ""),
            row.get("clause", ""),
            template(row),
        ]
    )


def mapped(s, bank, row):
    return s["aliases"].get(mapping_key(bank, row))
