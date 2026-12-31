"""Monitor every applicable RKO price, independent of the sample shown in a study."""

from math import isfinite
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import (
    fingerprints,
    observations,
    progressive_changes,
    resolution,
    transfer_answers,
    watch_context,
)
from .documents import SERVICES

WINDOW, DETAILS, LIMIT = 12, 120, 8192
Code = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Price(Strict):
    rule: Code
    value: str = Field(min_length=1, max_length=480)
    doc: str = Field(pattern=r"^[0-9a-f]{32}$")
    location: str = Field(max_length=160)


Book = Annotated[dict[Code, Price], Field(max_length=LIMIT)]


class Cursor(Strict):
    bank: str | None = Field(default=None, max_length=100)
    known: Book | None = None


class Delta(Strict):
    prior: Code
    updates: Book
    checked: int = Field(ge=0, le=LIMIT)


def context(c, study, lease):
    condition, baseline = watch_context.active(c, study, lease)
    if condition.get("kind") == "changed":
        return Cursor(bank=condition.get("bank"), known=baseline.get("rateSeen"))


def scale(row):
    fmt = progressive_changes.format_number
    bands = ". ".join(
        f"{transfer_answers.interval(t)} · {fmt(t['percent'])} %" for t in row["tiers"]
    )
    return (
        f"Месячный объём переводов. {bands}. "
        "Ставка на часть суммы в пределах ступени, верхняя граница включена. "
        "Предел комиссии по пункту · 3 млн ₽ в месяц."
    )


def price(row):
    amount, unit = row.get("amount"), row.get("unit")
    if amount is None:
        if not progressive_changes.checked(row):
            return None
        return scale(row)
    if not (type(amount) in (int, float) and isfinite(amount) and unit):
        return None
    return f"{progressive_changes.format_number(amount)} {unit}"


def select(data, rows, selected, cursor, service, current, public_url):
    banks = set(selected)
    if cursor.bank:
        banks.intersection_update([cursor.bank])

    def relevant(row):
        return row.get("bank") in banks and (
            not service or row.get("service") == service
        )

    scoped = [r for r in rows if relevant(r)]
    progressive = [r for r in scoped if r.get("amount") is None]
    if progressive:
        progressive = transfer_answers.eligible_rows(
            data, progressive, observations.instant(current)
        )
    candidates = [r for r in scoped if r.get("amount") is not None] + progressive
    checked = []
    skipped = 0
    for r in candidates:
        if (
            r.get("sourceType") not in {"book", "page"}
            or not r.get("approved")
            or r.get("status") in ("rejected", "superseded")
            or r.get("warning")
            or not public_url(r.get("source")).startswith("https://")
            or not (value := price(r))
        ):
            skipped += 1
            continue
        try:
            fact = Price(
                rule=fingerprints.rule(r),
                value=value,
                doc=r.get("doc"),
                location=str(r.get("cell") or r.get("loc") or "")[:160],
            )
        except ValidationError:
            skipped += 1
            continue
        checked.append((r, fact))
    return checked, skipped, banks


def report(data, selected, cursor, service, current, area, segment, public_url, cite):
    rows, conflicts = resolution.view(data, current[:10], area, segment)
    verified, skipped, monitored = select(
        data, rows, selected, cursor, service, current, public_url
    )
    skipped += sum(
        row.get("bank") in monitored and (not service or service == row.get("service"))
        for row in conflicts
    )
    evidence = []
    for row, fact in verified:
        dimension = " · ".join(
            v
            for v in (
                row.get("plan"),
                row.get("segment"),
                row.get("variant") if row.get("variant") != "Стандарт" else "",
                row.get("region"),
            )
            if v
        )
        item = cite(
            row["bank"],
            SERVICES.get(row.get("service"), [row.get("service", "Услуга")])[0],
            f"{dimension} · {fact.value}",
            row["source"],
            "rate",
            row.get("start") or row.get("date"),
            fact.location,
            effective=row.get("start") or "",
            end=row.get("end") or "",
            warning=False,
        )
        evidence.append((item, row, fact))
    return scan(evidence, skipped, monitored, cursor)


def differences(old, updates):
    if old is None:
        return set()
    return {k for k, p in updates.items() if k not in old or old[k].rule != p.rule}


def marker(old, new):
    def ref(p):
        return p.model_dump(exclude={"rule"}) if p else None

    return dict(
        before=ref(old),
        after=ref(new),
        kind="new" if not old else "terms" if old.value == new.value else "price",
    )


def fail():
    return dict(
        summary="Не удалось разделить все ставки РКО. Уточните банк, регион или услугу.",
        gaps=True,
        unavailable=True,
        count=0,
        items=[],
        rateIncomplete=True,
    )


def scan(rows, skipped, banks, cursor):
    """Keep the latest proof per economic series. A missing series is never a cancellation."""
    previous = cursor.known or {}
    seen = {}
    items = {}
    for item, row, fact in rows:
        key = fingerprints.digest(resolution.scope(row["bank"], row))
        if key in seen or len(seen) >= LIMIT:
            return fail()
        seen[key] = fact
        items[key] = item
    if len(set(previous) | seen.keys()) > LIMIT:
        return fail()
    updates = {k: v for k, v in seen.items() if previous.get(k) != v}
    changes = differences(cursor.known, updates)
    order = sorted(items, key=lambda k: (k in changes, items[k]["date"]), reverse=True)
    visible = []
    for key in order[: max(WINDOW, min(DETAILS, len(changes)))]:
        item = items[key]
        if key in changes:
            item = dict(
                item, rateKey=key, rateChange=marker(previous.get(key), seen[key])
            )
        visible.append(item)
    missing = len(previous.keys() - seen.keys())
    uncovered = sorted(banks - {i["bank"] for i in items.values()})
    gaps = bool(missing or skipped or uncovered or not seen)
    summary = f"Проверено условий РКО · {len(seen)}."
    if seen and cursor.known is None:
        summary += " Первое наблюдение."
    if changes:
        summary += f" Новых или изменившихся · {len(changes)}. Они показаны первыми."
    if len(changes) > DETAILS:
        summary += (
            f" В отчёте первые {DETAILS} изменений. Уточните банк, регион или услугу."
        )
    if gaps:
        summary += " Часть условий подтвердить не удалось."
    return dict(
        count=len(seen),
        summary=summary,
        items=visible[:WINDOW],
        rateMore=visible[WINDOW:],
        rateChanges=len(changes),
        missingRates=missing,
        uncheckedRates=skipped,
        unconfirmedBanks=uncovered,
        gaps=gaps,
        rateDelta=Delta(
            prior=fingerprints.digest(cursor.model_dump()["known"]),
            updates=updates,
            checked=len(seen),
        ).model_dump(),
    )


def merge(step, known):
    """Validate the actual changes and the prior assignment version before advancing."""
    try:
        delta = Delta.model_validate(step.get("rateDelta"))
        old = Cursor(known=known).known
        previous = old or {}
        merged = {**(known or {}), **delta.model_dump()["updates"]}
        changes = differences(old, delta.updates)
        rows, more = step["items"], step["rateMore"]
        shown = rows + more
        size = min(DETAILS, len(changes))
        if (
            step.get("unavailable")
            or fingerprints.digest(known) != delta.prior
            or len(merged) > LIMIT
            or not len(delta.updates) <= delta.checked <= len(merged)
            or delta.checked != step["count"]
            or step["missingRates"] != len(merged) - delta.checked
            or step["rateChanges"] != len(changes)
            or len(rows) != min(WINDOW, delta.checked)
            or len(more) != max(0, size - WINDOW)
            or any(
                not item.get("url") or item.get("warning") or item.get("kind") != "rate"
                for item in shown
            )
            or any("rateChange" in item for item in shown[size:])
        ):
            return None
        found = set()
        for item in shown[:size]:
            key = item["rateKey"]
            if (
                key not in changes
                or key in found
                or item["rateChange"] != marker(previous.get(key), delta.updates[key])
                or item["location"] != delta.updates[key].location
            ):
                return None
            found.add(key)
        gaps = bool(
            step["gaps"]
            or step["missingRates"]
            or step["uncheckedRates"]
            or step["unconfirmedBanks"]
        )
        return merged, delta.checked, changes, gaps
    except (AttributeError, KeyError, TypeError, ValidationError):
        return None
