"""Assignment-only Market Watch cursor. Publication dates can precede discovery."""

import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from . import market_watch, news_archive, rss_updates
from .fingerprints import digest

# Bound the worker/agent payload. Don't silently rotate old material into new hits.
LIMIT = 32000
WINDOW = 12
Code = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Selection(BaseModel):
    """Repeat the visible archive filters. Products and banks live on the assignment."""

    model_config = ConfigDict(extra="forbid", strict=True)
    phrase: str = Field(default="", max_length=160)
    topic: Literal[
        "main",
        "all",
        "tariff",
        "market",
        "product",
        "review",
        "ignore",
        "innovation",
        "partnership",
        "promo",
    ] = "main"

    @field_validator("phrase")
    @classmethod
    def usable(cls, value):
        value = value.strip()
        if value and (
            not news_archive.normalize(value) or any(ord(c) < 32 for c in value)
        ):
            raise ValueError("Уточните фразу для поиска публикаций")
        return value


class Cursor(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bank: str | None = Field(default=None, max_length=100)
    known: list[Code] | None = Field(default=None, max_length=LIMIT)


class Delta(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    initial: bool
    added: list[Code] = Field(max_length=LIMIT)


def context(c, study, lease):
    """Only the current running assignment may supply a baseline, never the prompt."""
    row = c.one(
        """SELECT a.spec,a.baseline FROM assignment_steps s
           JOIN research r ON r.id=s.study
           JOIN assignment_runs h ON h.id=s.run
           JOIN assignments a ON a.id=h.task AND a.version=h.version
           WHERE s.study=? AND r.lease=? AND r.status='running' AND h.status='running'""",
        (study, lease),
    )
    if not row:
        return None
    condition = json.loads(row["spec"]).get("condition") or {}
    if condition.get("kind") not in {"news", "changed"}:
        return None
    baseline = json.loads(row["baseline"]) if row["baseline"] else {}
    return Cursor(bank=condition.get("bank"), known=baseline.get("newsSeen"))


def fingerprint(item):
    ref = market_watch.identifier(item)
    edit = item.get("rssEdit") if item.get("rss") else None
    if edit and item.get("source"):
        ref = ("rss-edit", ref, edit["number"], rss_updates.version(item, dated=False))
    return digest(["news", ref])


def scan(rows, cursor):
    """Group across products by URL, count every match and show new ones first."""
    known = set(cursor.known or ())
    initial = cursor.known is None
    added = set()
    present = set()
    overflow = False

    def unique():
        nonlocal overflow
        for item in rows:
            if cursor.bank and item.get("bank") != cursor.bank:
                continue
            key = item.get("_newsKey") or fingerprint(item)
            if key in present:
                continue
            fresh = key not in known
            if fresh and len(added) + len(known) >= LIMIT:
                overflow = True
                break
            present.add(key)
            if fresh:
                added.add(key)
            candidate = dict(item, newPublication=fresh and not initial)
            candidate.pop("_newsKey", None)
            yield candidate

    items, count = news_archive.ranked(
        unique(), WINDOW, key=lambda x: (x["newPublication"], x["date"])
    )
    if overflow:
        return dict(
            summary="Слишком много публикаций для сверки. Сузьте выборку по банкам, продукту или фразе.",
            items=[],
            count=0,
            watchIncomplete=True,
            unavailable=True,
            gaps=True,
        )
    summary = f"Публикаций в выборке · {count}."
    if initial:
        summary += " Сохранена первая выборка."
    elif added:
        summary += f" Новых · {len(added)}. Они показаны первыми."
    else:
        summary += " Новых публикаций нет."
    if count > WINDOW:
        summary += f" В отчёте показано {WINDOW}."
    return dict(
        summary=summary + " Публикации не подтверждают ставку.",
        items=items,
        count=count,
        newPublications=0 if initial else len(added),
        newsDelta=Delta(initial=initial, added=sorted(added)).model_dump(),
    )


def merge(steps, old):
    """Return the union of all news steps, or preserve the last reliable baseline."""
    previous = (old or {}).get("newsSeen")
    known = set(previous or ())
    added = set()
    tracked = [s for s in steps if s["tool"] == "news"]
    if not tracked or (
        previous is None
        and not any("newsDelta" in s or s.get("watchIncomplete") for s in tracked)
    ):
        return None
    for step in tracked:
        if step.get("unavailable") or step.get("gaps"):
            return False
        try:
            delta = Delta.model_validate(step.get("newsDelta"))
        except ValidationError:
            return False
        seen = set(delta.added)
        size = step.get("count")
        if (
            delta.initial != (previous is None)
            or type(size) is not int
            or size < 0
            or size > LIMIT
            or len(seen) != len(delta.added)
            or not seen.isdisjoint(known)
            or not len(seen) <= size <= len(seen) + len(known)
            or len(step.get("items", [])) != min(WINDOW, size)
            or sum(item.get("newPublication") is True for item in step["items"])
            != (0 if delta.initial else min(WINDOW, len(seen)))
        ):
            return False
        added.update(seen)
        if len(known | added) > LIMIT:
            return False
    return sorted(known | added), (added - known if previous is not None else set())
