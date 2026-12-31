"""Narrow external views of Radar. Never serialize a raw database row or account state."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator

from . import (
    news_archive,
    progressive_changes,
    regions,
    resolution,
    snapshots,
    sources,
    store,
    terms,
)
from .model_gateway import Strict

Key = Annotated[str, Field(max_length=70, pattern=r"^[\w.-]*$")]
Label = Annotated[str, Field(max_length=160)]
Product = Literal["", "rko", "savings", "tax", "deposit", "overnight"]


class Page(Strict):
    limit: int = Field(40, ge=1, le=100)
    offset: int = Field(0, ge=0, le=1000000)
    bank: Key = ""


class TariffQuery(Page):
    """Filters use bank identifiers from the directory. The date is inclusive in Moscow."""

    as_of: date | None = None
    region: Label = ""
    segment: Literal["", "ИП", "ЮЛ", "Все"] = ""
    plan: Label = ""
    category: Label = ""
    service: Key = ""

    @field_validator("region")
    @classmethod
    def city(cls, value):
        return regions.canonical(value)


class Period(Page):
    start: date | None = None
    end: date | None = None

    @model_validator(mode="after")
    def dates(self):
        if self.start and self.end and self.end < self.start:
            raise ValueError("Конец периода раньше начала")
        return self

    def contains(self, day):
        return (not self.start and not self.end) or bool(
            day and str(self.start or "") <= day <= str(self.end or "9999")
        )


class EventQuery(Period):
    service: Key = ""
    region: Label = ""
    plan: Label = ""
    segment: Literal["", "ИП", "ЮЛ", "Все"] = ""


class FeedQuery(Period):
    q: str = Field(
        default="",
        max_length=160,
        description="Фраза в заголовке, описании, пояснении или названии источника Market Watch.",
        exclude_if=lambda value: not value,
    )
    topic: Literal["main", "all", "tariff", "product", "market"] = "main"
    product: Product = ""


class Window(Strict):
    total: int
    offset: int
    next_offset: int | None


class Evidence(Strict):
    source: str
    document: str
    sha256: str
    locator: str
    quote: str
    cell: str | None = None
    observed_at: str | None = None


class Tariff(Strict):
    id: str
    bank: str
    service: str
    plan: str
    variant: str
    segment: str
    region: str
    amount: str | None = Field(
        description="Точная десятичная строка. null означает, что одной суммы недостаточно."
    )
    unit: str
    currency: str
    period: str
    status: Literal["verified"] = "verified"
    valid_from: str | None
    valid_to: str | None
    freshness: Literal["observed", "stale", "unknown"]
    last_attempt: str | None = None
    selection_reason: str | None = None
    conditions: dict
    evidence: Evidence


class Gap(Strict):
    bank: str
    plan: str
    service: str
    reason: str
    status: Literal["unresolved"] = "unresolved"


class Tariffs(Window):
    as_of: str
    items: list[Tariff]
    gaps: list[Gap]
    gap_count: int


class TransferBandChange(Strict):
    """Сравнение процентов на часть месячной суммы в одном диапазоне."""

    above_rub: int = Field(description="Нижняя граница в рублях, не входит в диапазон.")
    through_rub: int | None = Field(
        description="Верхняя граница включительно. null для последней ступени."
    )
    previous_percent: str
    current_percent: str
    delta_pp: str = Field(description="Изменение в процентных пунктах со знаком.")


class Change(Strict):
    id: str
    bank: str
    service: str
    plan: str
    segment: str
    region: str
    kind: str
    valid_from: str | None
    detected_at: str
    previous: str | None
    amount: str | None
    unit: str
    evidence: Evidence
    previous_document: str | None
    transfer_band_changes: list[TransferBandChange] = Field(default_factory=list)
    conditions: dict = Field(default_factory=dict)


class Changes(Window):
    items: list[Change]


class Article(Strict):
    id: str
    title: str
    source: str
    published_at: str | None
    bank: str
    topic: str
    event: str
    directions: list[str]
    reason: str
    status: Literal["signal"] = "signal"


class Market(Window):
    items: list[Article]


def public(url):
    try:
        u = urlsplit(url)
        if (
            u.scheme in {"https", "http"}
            and u.hostname
            and not u.username
            and not u.password
        ):
            return url
    except (TypeError, ValueError):
        pass
    return ""


def exact(x):
    return None if x is None else format(Decimal(str(x)), "f")


def paginate(rows, q):
    n = q.offset + q.limit
    return dict(
        total=len(rows),
        offset=q.offset,
        next_offset=n if n < len(rows) else None,
        items=rows[q.offset : n],
    )


def proof(row):
    return Evidence(
        source=public(row.get("source") or ""),
        document=row.get("doc") or "",
        sha256=row.get("digest") or "",
        locator=row.get("loc") or "",
        quote=row.get("quote") or "",
        cell=row.get("cell") or None,
        observed_at=row.get("observed") or None,
    )


def select(row, q):
    return (
        (not q.bank or row.get("bank") == q.bank)
        and (not q.plan or row.get("plan") == q.plan)
        and (not q.service or row.get("service") == q.service)
        and (not getattr(q, "category", None) or row.get("category") == q.category)
    )


def conditions(row):
    result = {
        k: row[k]
        for k in (
            *terms.RULES,
            "limitUnit",
            "footnotes",
            "supplements",
            "note",
            "packagePrice",
        )
        if row.get(k) is not None
    }
    effective = (row.get("proof") or {}).get("effective") or {}
    if public(effective.get("source") or "") and effective.get("pageDigest"):
        result["effectiveSource"] = {
            k: effective[k]
            for k in ("source", "pageDigest", "quote", "loc", "row", "page")
            if k in effective
        }
    elif row.get("regionSource") == "branch" and "branch" in (
        row.get("proof") or {}
    ).get("checked", []):
        result["effectiveSource"] = {
            k: effective[k] for k in ("quote", "loc", "until") if k in effective
        }
        if public(effective.get("parent") or ""):
            result["effectiveSource"]["parent"] = effective["parent"]
    return result


def tariff(row):
    warning = row.get("warning") or {}
    return Tariff(
        id=row["id"],
        bank=row["bank"],
        service=row["service"],
        plan=row.get("plan") or "",
        segment=row.get("segment") or "",
        region=row.get("region") or "",
        variant=row.get("variant") or "",
        amount=exact(row.get("amount")),
        unit=row.get("unit") or "",
        currency=row.get("currency") or "",
        period=row.get("period") or "",
        valid_from=row.get("start") or None,
        valid_to=row.get("end") or None,
        freshness="stale"
        if warning
        else "observed"
        if row.get("observed")
        else "unknown",
        last_attempt=warning.get("attemptedAt"),
        selection_reason=row.get("selectionReason"),
        conditions=conditions(row),
        evidence=proof(row),
    )


def tariffs(q: TariffQuery) -> Tariffs:
    day = q.as_of.isoformat() if q.as_of else store.now()[:10]
    state = snapshots.read(*snapshots.TARIFFS)
    valid, issues = resolution.view(state, day, q.region, q.segment)
    valid = [
        r
        for r in valid
        if select(r, q)
        and r.get("sourceType") in ("book", "page")
        and public(r.get("source") or "")
    ]
    valid.sort(key=lambda r: (r["bank"], r["service"], r.get("plan") or "", r["id"]))
    pending = [
        Gap(
            bank=x["bank"],
            service=x["service"],
            plan=x.get("plan") or "",
            reason=x.get("reason") or "Уточняется применимость условия",
        )
        for x in issues
        if select(x, q)
    ]
    page = paginate(valid, q)
    page["items"] = [tariff(r) for r in page["items"]]
    return Tariffs(**page, as_of=day, gaps=pending[: q.limit], gap_count=len(pending))


def changes(q: EventQuery) -> Changes:
    data = snapshots.read("history", "docs")
    originals = {d["id"]: d for d in data.get("docs", [])}
    rows = []
    for row in data.get("history", []):
        if (
            not select(row, q)
            or not terms.matches(row, region=q.region, segment=q.segment)
            or not q.contains(row.get("start") or row["date"][:10])
        ):
            continue
        doc = originals.get(row.get("doc"))
        if (
            not doc
            or resolution.source_type(doc) not in {"book", "page"}
            or not public(doc.get("url", ""))
        ):
            continue
        if row.get("status") in ("superseded", "rejected", "pending") or not row.get(
            "previous"
        ):
            continue
        checked = next(
            (r for r in doc.get("rows", []) if r["id"] == row.get("id")), None
        )
        if (
            not checked
            or not checked.get("approved")
            or checked.get("status") == "rejected"
        ):
            continue
        before = originals.get(row["previous"])
        if not before or resolution.source_type(before) not in {"book", "page"}:
            continue
        edits = []
        if row.get("bandChanges"):
            edits = progressive_changes.analysis(originals, row)
            if not edits:
                continue
        item = Change(
            transfer_band_changes=[
                TransferBandChange(
                    above_rub=e["lower"],
                    through_rub=e["upper"],
                    previous_percent=exact(e["before"]),
                    current_percent=exact(e["after"]),
                    delta_pp=e["deltaPp"],
                )
                for e in edits
            ],
            id=row.get("eventKey") or row["id"],
            bank=row["bank"],
            service=row["service"],
            plan=row.get("plan") or "",
            segment=row.get("segment") or "",
            region=row.get("region") or "",
            kind=row.get("kind") or "Изменение",
            valid_from=row.get("start") or None,
            detected_at=row["date"],
            previous=exact(row.get("before")),
            amount=exact(row.get("amount")),
            unit=row.get("unit") or "",
            previous_document=row.get("previous"),
            conditions=conditions(checked),
            evidence=proof(
                dict(row, source=doc["url"], digest=doc["hash"], observed=doc["date"])
            ),
        )
        rows.append(item)
    rows.sort(key=lambda x: (x.detected_at, x.id), reverse=True)
    return Changes(**paginate(rows, q))


def articles(q, state):
    phrase = news_archive.normalize(q.q)
    if q.q.strip() and not phrase:
        return
    for r in news_archive.reviewed(
        state.get("news", []), sources.registry(state), skip_duplicates=bool(phrase)
    ):
        if phrase and not news_archive.search_field(r, phrase):
            continue
        if not news_archive.matches(
            r, q.topic, {q.bank} if q.bank else set(), q.product, q.start, q.end
        ):
            continue
        publication = None if r.get("undated") else r.get("date")
        url = public(r.get("url") or "")
        if not url:
            continue
        yield Article(
            id=r["id"],
            title=r["title"],
            source=url,
            published_at=publication or None,
            bank=r.get("bank") or "",
            topic=r.get("topic") or "",
            event=r.get("event") or "",
            directions=r.get("directions") or [],
            reason=r.get("reason")
            or r.get("rule")
            or "Публикация из наблюдаемого источника",
        )


def stories(q: FeedQuery) -> Market:
    def render(state):
        last = q.offset + q.limit
        rows, count = news_archive.ranked(
            articles(q, state), last, key=lambda x: (x.published_at or "", x.id)
        )
        return Market(
            total=count,
            offset=q.offset,
            next_offset=last if last < count else None,
            items=rows[q.offset :],
        )

    return snapshots.news_projection(render, "news", "sources")


class Published(Strict):
    """A closed query set for read-only agents. No private tools, URLs or raw SQL."""

    rates: TariffQuery | None = None
    changes: EventQuery | None = None
    news: FeedQuery | None = None


def publish(query: Published, tool: str):
    spec = getattr(query, tool, None)
    if spec is None or tool not in ("rates", "changes", "news"):
        raise ValueError("Инструмент не входит в запрос")
    rows = {"rates": tariffs, "changes": changes, "news": stories}[tool](spec)
    from .research_tools import cite

    references = []
    if tool == "rates":
        for r in rows.items:
            amount = (
                (r.amount + " " + r.unit)
                if r.amount is not None
                else "Зависит от условий"
            )
            text = " ".join(
                filter(None, (f"{amount}.", r.conditions.get("note"), r.evidence.quote))
            )
            references.append(
                cite(
                    r.bank,
                    f"{r.plan} · {r.service}",
                    text,
                    r.evidence.source,
                    "rate",
                    r.valid_from,
                    r.evidence.locator,
                )
            )
        label = f"Подтверждённых условий на {rows.as_of} — {rows.total}. Требуют проверки — {rows.gap_count}."
    elif tool == "changes":
        for r in rows.items:
            references.append(
                cite(
                    r.bank,
                    f"{r.plan} · {r.service}",
                    " ".join(
                        filter(
                            None,
                            (
                                f"{r.previous or '…'} → {r.amount or '…'} {r.unit}",
                                r.conditions.get("note"),
                            ),
                        )
                    ),
                    r.evidence.source,
                    "change",
                    r.valid_from or r.detected_at,
                    r.evidence.locator,
                )
            )
        label = f"Подтверждённых изменений — {rows.total}."
    else:
        for r in rows.items:
            references.append(
                cite(r.bank, r.title, r.reason, r.source, "news", r.published_at)
            )
        label = f"Сигналов Market Watch — {rows.total}. Новости сами по себе не подтверждают тариф."
    return dict(
        summary=label,
        items=references[:12],
        count=rows.total,
        published=rows.model_dump(mode="json"),
        gaps=bool(getattr(rows, "gap_count", 0)),
    )
