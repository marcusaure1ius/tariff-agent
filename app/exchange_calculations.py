"""Strict projections of the same calculations that power the dashboard."""

from datetime import date, datetime

from pydantic import Field, model_validator

from . import exchange as ex
from . import (
    indices,
    indices_api,
    observations,
    placements,
    savings,
    snapshots,
    sources,
)
from .model_gateway import Strict


class Relative(Strict):
    index: str | None
    delta: str | None
    percent: str | None


class Value(Relative):
    value: str | None


class Price(Relative):
    total: str
    label: str


class MarketIndex(Relative):
    components: list[str]
    start: str | None
    end: str | None


class Point(Strict):
    day: date
    observed: str | None
    values: dict[str, Price]
    market: MarketIndex
    ranks: dict[str, int]
    count: int
    leaders: list[str]
    benchmarks: dict[str, Value]
    joined: list[str]
    left: list[str]
    gaps: dict[str, str]


class Reference(Strict):
    source: str | None
    document: str
    sha256: str
    locations: list[str]
    valid_from: str | None
    valid_to: str | None
    observed_at: str


class Quote(Strict):
    plan: str
    addon: str
    pro: bool
    services: dict[str, Value]
    evidence: list[Reference]


class Chart(Strict):
    profile: str
    members: list[str]
    mode: str
    preview: str | None
    series: list[Point]
    selected: date
    quotes: dict[str, Quote]
    notes: list[str]


def chart(query: indices.Query) -> Chart:
    result = indices_api.evaluate(query)
    quotes = {}
    for bank, row in result["detail"]["quotes"].items():
        evidence = [
            Reference(
                source=ex.public(ref.get("source", "")) or None,
                document=ref["id"],
                sha256=ref["hash"],
                locations=ref["locs"],
                valid_from=ref["start"] or None,
                valid_to=ref["end"] or None,
                observed_at=ref["received"],
            )
            for ref in row["evidence"]
        ]
        quotes[bank] = Quote(
            **indices.key(row), services=row["services"], evidence=evidence
        )
    return Chart(
        profile=query.profile,
        mode=query.mode,
        members=result["members"],
        preview=result["preview"] or None,
        series=result["series"],
        selected=query.on or query.end,
        quotes=quotes,
        notes=result["notes"],
    )


class PlacementQuery(Strict):
    scenario: savings.Scenario
    banks: list[ex.Key] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def known(self):
        if set(self.banks) - sources.BANKS.keys() or len(set(self.banks)) != len(
            self.banks
        ):
            raise ValueError("Выберите банки из справочника без повторов")
        return self


class Variant(Strict):
    packages: list[str]
    group: str | None = None
    label: str | None = None
    topUp: bool | None = None
    withdrawal: bool | None = None
    payment: str | None = None
    deadline: str | None = None
    automatic: bool | None = None


class Placement(Strict):
    bank: str
    code: str
    title: str
    edition_as_of: date | None = None
    estimate_from: date | None = Field(
        default=None,
        description="Первая дата, на которую достаточно данных для предварительной оценки. Дата начала действия условия указывается отдельно в valid_from.",
    )
    valid_from: date | None
    valid_to: date | None
    variant: Variant | None
    income: str | None
    transferred: str | None
    comparable: bool
    status: str
    reason: str
    rank: int | None
    evidence: list[ex.Evidence]


class Missing(Strict):
    bank: str
    status: str
    reason: str


class Income(Strict):
    as_of: date
    observed_at: datetime | None = Field(
        description="Последняя дата получения среди приведённых источников. Давность каждого документа проверяйте в evidence."
    )
    scenario: savings.Scenario
    banks: int
    compared: int
    items: list[Placement]
    gaps: list[Missing]


def income(query: PlacementQuery) -> Income:
    state = snapshots.read(
        *snapshots.TARIFFS, "official_pages", "products", "catalog_scans"
    )
    result = placements.comparison(
        state,
        placements.Comparison(
            scenario=query.scenario, banks=tuple(query.banks or sources.BANKS)
        ),
    )
    items = []
    gaps = [
        Missing(bank=g["bank"], status=g["status"], reason=g["reason"] or "Нет данных")
        for g in result["gaps"]
    ]
    for row in result["rows"]:
        o = row["offer"]
        if o.get("example") or o["status"] == "example":
            gaps.append(
                Missing(
                    bank=o["bank"],
                    status="missing",
                    reason="Доступен только учебный пример",
                )
            )
            continue
        refs = [
            ex.Evidence(
                source=ex.public(r["url"]),
                document=r["id"],
                sha256=r["hash"],
                locator=r["loc"],
                quote=r["quote"],
                observed_at=r.get("last") or None,
            )
            for r in o["proof"]
            if ex.public(r.get("url"))
        ]
        ready = bool(o["comparable"] and refs)
        items.append(
            Placement(
                bank=o["bank"],
                code=o["code"],
                title=o["title"],
                edition_as_of=o.get("editionAsOf"),
                estimate_from=o.get("estimateFrom"),
                valid_from=o["validFrom"],
                valid_to=o["validTo"],
                variant=o.get("variant"),
                income=ex.exact(row["result"].get("income")) if ready else None,
                transferred=ex.exact(row["result"].get("transferred"))
                if ready
                else None,
                comparable=ready,
                status=o["status"],
                reason=o["reason"]
                or ("" if ready else "Для сравнения недостаточно данных"),
                rank=row["rank"] if ready else None,
                evidence=refs,
            )
        )
    return Income(
        as_of=result["asOf"].date(),
        observed_at=observations.latest(
            *(ref.observed_at for line in items for ref in line.evidence)
        ),
        scenario=query.scenario,
        banks=result["banks"],
        compared=len({i.bank for i in items if i.comparable}),
        items=items,
        gaps=gaps,
    )
