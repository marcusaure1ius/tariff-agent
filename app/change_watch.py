"""Follow confirmed RKO transitions even if they enter an older part of the archive."""

import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import change_notes, regions, watch_context

LIMIT = 32000
WINDOW = 12
DETAILS = 120
Code = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class Cursor(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bank: str | None = Field(default=None, max_length=100)
    known: list[Code] | None = Field(default=None, max_length=LIMIT)


class Delta(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    initial: bool
    events: int = Field(ge=0, le=LIMIT)
    added: list[Code] = Field(max_length=LIMIT)


def context(c, study, lease):
    condition, baseline = watch_context.active(c, study, lease)
    if condition.get("kind") != "changed":
        return None
    return Cursor(bank=condition.get("bank"), known=baseline.get("rkoEvents"))


def key(event):
    value = event.get("eventKey")
    if isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value):
        return value
    return None


def prepare(data, scoped, cursor, public_url):
    """Re-read both versions before grouping. Make the new location the representative."""
    docs = {d["id"]: d for d in data["docs"] if d.get("id")}
    known = set(cursor.known or ())
    verified = []
    omitted = 0
    for event in scoped:
        if not event.get("approved") or event.get("sourceType") == "upload":
            continue
        proof = change_notes.explain(data, docs, event)
        if (
            not key(event)
            or not proof
            or proof.get("warning")
            or event.get("warning")
            or not public_url(event.get("source"))
            or (event.get("amount") is None and not proof.get("bandSummary"))
        ):
            omitted += 1
            continue
        checked = dict(event, analysis=proof)
        checked.pop("areas", None)
        verified.append(checked)
    verified.sort(key=lambda e: e["eventKey"] in known)
    return regions.group_events(verified), omitted


def unavailable():
    return dict(
        summary="Не удалось сверить всю историю РКО. Уточните банк, регион или услугу.",
        items=[],
        count=0,
        gaps=True,
        unavailable=True,
        changeIncomplete=True,
    )


def scan(pairs, cursor, skipped):
    """The caller has already checked the evidentiary basis of each regional row."""
    initial = cursor.known is None
    known = set(cursor.known or ())
    seen = set()
    added = set()
    rows = []
    changed = 0
    for item, event in pairs:
        areas = event.get("areas") or [event]
        if any(not key(a) for a in areas) or item.get("warning"):
            skipped += 1
            continue
        unique = {key(a): a.get("region") for a in areas if key(a) not in seen}
        if not unique:
            continue
        seen.update(unique)
        previous = len(added)
        added.update(set(unique) - known)
        if len(known) + len(added) > LIMIT:
            return unavailable()
        fresh = not initial and len(added) > previous
        if fresh:
            changed += 1
        areas = (
            sorted({v for k, v in unique.items() if v and k not in known})
            if fresh
            else []
        )
        rows.append(dict(item, newTransition=fresh, addedRegions=areas))
    rows.sort(key=lambda i: (i["newTransition"], i["date"]), reverse=True)
    summary = f"Изменений РКО с обеими редакциями · {len(rows)}."
    if initial:
        summary += " Первая проверка."
    elif changed:
        summary += f" Новых для задания · {changed}. Они показаны первыми."
    else:
        summary += " Новых подтверждённых изменений нет."
    if skipped:
        summary += f" Требуют отдельной сверки · {skipped}."
    if changed > DETAILS:
        summary += (
            f" Показаны первые {DETAILS} изменений. Уточните банк, регион или услугу."
        )
    return dict(
        summary=summary,
        items=rows[:WINDOW],
        count=len(rows),
        transitionMore=rows[WINDOW : min(DETAILS, changed)],
        newTransitions=changed,
        unverifiedTransitions=skipped,
        gaps=bool(skipped),
        changeDelta=Delta(
            initial=initial, events=len(seen), added=sorted(added)
        ).model_dump(),
    )


def merge(step, previous):
    """A malformed or partial response must never clear stored event identities."""
    if step.get("unavailable") or step.get("changeIncomplete"):
        return None
    try:
        delta = Delta.model_validate(step.get("changeDelta"))
        known = set(previous or ())
        added = set(delta.added)
        grouped = step["count"]
        fresh = step["newTransitions"]
        items = step["items"]
        more = step["transitionMore"]
        shown = items + more
        if (
            delta.initial != (previous is None)
            or type(grouped) is not int
            or type(fresh) is not int
            or not 0 <= fresh <= grouped <= delta.events
            or bool(grouped) != bool(delta.events)
            or not len(added) <= delta.events <= len(known) + len(added) <= LIMIT
            or len(delta.added) != len(added)
            or not known.isdisjoint(added)
            or len(items) != min(WINDOW, grouped)
            or len(more) != max(0, min(fresh, DETAILS) - WINDOW)
            or fresh > len(added)
            or (delta.initial and fresh)
            or (not delta.initial and bool(fresh) != bool(added))
            or any(
                i.get("newTransition") is not (n < fresh)
                or i.get("warning")
                or not i.get("analysis")
                or not i.get("url")
                for n, i in enumerate(shown)
            )
        ):
            return None
        return sorted(known | added), fresh, grouped
    except (ValidationError, TypeError, KeyError, AttributeError):
        return None
