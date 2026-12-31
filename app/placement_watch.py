"""Compare the whole eligible book before selecting examples for the report."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import watch_context
from .fingerprints import digest

# One active edition per offer code. Never evict older series to make room.
LIMIT = 512
WINDOW = 12
Code = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Number = Annotated[str, Field(pattern=r"^-?\d{1,30}(\.\d{1,30})?$")]
Product = Literal["deposit", "overnight", "tax", "savings"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Observation(Strict):
    rate: Number | None
    low: Number | None
    high: Number | None
    income: Number
    reserve: Number | None
    rank: int | None = Field(ge=1, le=20)
    cohort: Code | None


Pool = Annotated[dict[Code, Observation], Field(max_length=LIMIT)]


class Cursor(Strict):
    bank: str | None = Field(default=None, max_length=100)
    known: Pool | None = None


class Book(Strict):
    product: Product
    initial: bool
    quotes: Pool


def context(c, study, lease, product):
    condition, baseline = watch_context.active(c, study, lease)
    if condition.get("kind") != "changed":
        return None
    return Cursor(
        bank=condition.get("bank"), known=baseline.get("placementSeen", {}).get(product)
    )


def number(value):
    if value is None:
        return None
    return format(Decimal(str(value)), "f")


def read_quote(row, cohort):
    offer, calc = row["offer"], row["result"]
    if not (
        offer["comparable"]
        and calc["availableForPlacement"]
        and calc.get("income") is not None
    ):
        return None
    return Observation(
        rate=number(calc.get("rate")),
        low=number(calc.get("rateLow")),
        high=number(calc.get("rateHigh")),
        income=number(calc["income"]),
        reserve=number(calc.get("transferred")),
        rank=row.get("rank") if cohort else None,
        cohort=cohort,
    )


def edits(a, b):
    if a is None:
        return ["offer"]
    fields = []

    def numeric(x):
        return None if x is None else Decimal(x)

    for field in ("rate", "low", "high", "income", "reserve"):
        if numeric(getattr(a, field)) != numeric(getattr(b, field)):
            fields.append(field)
    if a.rank and b.rank and a.cohort and a.cohort == b.cohort and a.rank != b.rank:
        fields.append("rank")
    return fields


def changed(old, quotes):
    if old is None:
        return {}
    return {key: diff for key, q in quotes.items() if (diff := edits(old.get(key), q))}


def marker(previous, now, fields, currency):
    return {
        "before": previous.model_dump(exclude={"cohort"}) if previous else None,
        "after": now.model_dump(exclude={"cohort"}),
        "fields": fields,
        "currency": currency,
    }


def scan(report, rows, items, selected, cursor, product):
    """Rows align with cited offers. Unverified site notices are display-only."""
    known = cursor.known
    initial = known is None
    pool = {}
    keys = {}
    dates = {
        row["result"].get("returned") for row in rows if row["offer"]["comparable"]
    }
    banks = {row["offer"]["bank"] for row in rows if row["offer"]["comparable"]}
    complete = (
        len(dates) == 1
        and None not in dates
        and len(banks) > 1
        and set(selected) == banks
    )
    cohort = digest(sorted(banks)) if complete else None
    visible = [
        i
        for i, item in enumerate(items)
        if not cursor.bank or item["bank"] == cursor.bank
    ]
    incomplete = False
    for pos, row in enumerate(rows):
        item = items[pos]
        if cursor.bank and item["bank"] != cursor.bank:
            continue
        if not item.get("comparable") or item.get("warning") or not item.get("url"):
            continue
        quote = read_quote(row, cohort)
        if not quote:
            continue
        key = digest([product, item["bank"], row["offer"]["code"]])
        if key in pool or len(pool) >= LIMIT:
            incomplete = True
            break
        pool[key] = quote
        keys[pos] = key
    if incomplete or len(set(known or {}) | set(pool)) > LIMIT:
        return dict(
            summary="Не удалось разделить все предложения. Проверьте условия задания.",
            gaps=True,
            unavailable=True,
            items=[],
            count=0,
            placementIncomplete=True,
        )
    changes = changed(known, pool)

    def priority(pos):
        return (keys.get(pos) in changes, pos in keys)

    report["count"] = len(visible)
    report["items"] = []
    report["quoteMore"] = []
    for pos in sorted(visible, key=priority, reverse=True)[: max(WINDOW, len(changes))]:
        item = items[pos]
        key = keys.get(pos)
        if key in changes:
            item = dict(
                item,
                offerCode=rows[pos]["offer"]["code"],
                quoteChange=marker(
                    known.get(key),
                    pool[key],
                    changes[key],
                    report["scenario"]["currency"],
                ),
            )
        report["items" if len(report["items"]) < WINDOW else "quoteMore"].append(item)
    report["placementBook"] = Book(
        product=product, initial=initial, quotes=pool
    ).model_dump()
    report["quoteChanges"] = len(changes)
    report["monitoredQuotes"] = len(pool)
    report["missingQuotes"] = len(set(known or {}) - pool.keys())
    label = f" Проверено сопоставимых предложений · {len(pool)}."
    monitored = {cursor.bank} if cursor.bank else set(selected)
    covered = {items[pos]["bank"] for pos in keys}
    report["unconfirmedBanks"] = sorted(monitored - covered)
    if not pool or report["missingQuotes"] or report["unconfirmedBanks"]:
        report["gaps"] = True
        label += (
            " Часть условий подтвердить не удалось."
            if pool
            else " Изменения пока нельзя определить."
        )
    if initial and pool:
        label += " Первое наблюдение."
    if changes:
        label += f" Новых или изменившихся · {len(changes)}. Они показаны первыми."
    if len(visible) > WINDOW:
        label += f" В основной выборке {WINDOW} из {len(visible)}."
        if report["quoteMore"]:
            label += " Остальные изменения доступны в подробном отчёте."
    report["summary"] += label
    return report


def merge(step, known):
    """Cross-check the compact display against the server-held assignment state."""
    try:
        book = Book.model_validate(step.get("placementBook"))
        product = book.product
        previous = known.get(product)
        old = Cursor(known=previous).known
        differences = changed(old, book.quotes)
        values = {**(previous or {}), **book.model_dump()["quotes"]}
        rows = step["items"]
        more = step.get("quoteMore", [])
        marks = [x for x in rows + more if x.get("quoteChange")]
        if (
            book.initial != (old is None)
            or step["scenario"]["product"] != product
            or len(values) > LIMIT
            or type(step["count"]) is not int
            or len(book.quotes) > step["count"]
            or len(rows) != min(WINDOW, step["count"])
            or step["monitoredQuotes"] != len(book.quotes)
            or step["missingQuotes"] != len(set(previous or {}) - book.quotes.keys())
            or step["quoteChanges"] != len(differences)
            or len(more) != max(0, len(differences) - WINDOW)
            or len(marks) != len(differences)
            or any(
                not x.get("url") or not x.get("comparable") or x.get("warning")
                for x in marks
            )
        ):
            return None
        marked = set()
        for item in marks:
            key = digest([product, item["bank"], item["offerCode"]])
            if (
                key not in differences
                or key in marked
                or item["quoteChange"]
                != marker(
                    old.get(key),
                    book.quotes[key],
                    differences[key],
                    step["scenario"]["currency"],
                )
            ):
                return None
            marked.add(key)
        return product, values, len(book.quotes), set(differences)
    except (AttributeError, KeyError, TypeError, ValidationError):
        return None
