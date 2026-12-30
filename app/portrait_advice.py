"""Explain the selected offers and test bounded changes with the actual pricing engine."""

from decimal import Decimal
from itertools import combinations
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import observations, profiles, scenarios, store, vtb_portfolio
from .sources import registry


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile: profiles.Profile | None = None
    access: Literal["", "existing", "new"] = ""
    mode: Literal["fit", "price"] = "fit"
    bank: str = ""
    fixed: dict[str, str] = Field(default_factory=dict)


def label(r):
    return " + ".join(filter(None, (r["plan"], r["addon"])))


def select(rows, choice):
    rows = [r for r in rows if not r.get("missingFee")]
    if choice not in ("fit", "price"):
        return next((r for r in rows if label(r) == choice), None)
    return min(
        rows,
        key=lambda r: (
            bool(r.get("estimate")),
            len(r["paid"]) if choice == "fit" else 0,
            r["total"],
            label(r).casefold(),
        ),
        default=None,
    )


def changes(p, a):
    """Search to the active volume, in units of 1 payment, 1,000 RUB or 10 RUB."""
    key = profiles.book_id(a)
    params = profiles.parameters(key)
    costs = a["costs"]
    if costs["transfers"]:
        yield "payments", params["payments"], p.payments, 1
    if a["addon"] and any(costs[k] for k in ("own", "person", "cash")):
        yield (
            "volume",
            params["volume"],
            min(10**9, p.own + (p.person if key != "SP384" else 0)),
            1000,
        )
    if params["shared"] and p.cash and p.person:
        yield "shared", True, False, 1
    for k, extra in (
        ("own", 0),
        ("person", p.cash if p.cash_first else 0),
        ("cash", 0 if p.cash_first else p.person),
    ):
        if costs[k]:
            end = getattr(p, k) + (extra if params["shared"] else 0)
            yield k, params[k], min(end, 10**9), 1000
    if costs["person"]:
        yield "rate", round(params["rate"] * 100), 1, 1
    for k in ("monthly", "subscription"):
        if costs[k]:
            # On the conditional package do not introduce a fee for small clients.
            yield k, int(costs[k]), 0, int(costs[k]) if params[k] is None else 10


def propose(s, p, a, benchmark):
    """Prefer one change. For combinations move towards endpoints proportionally.

    The search is illustrative, not a global optimum. Never infer the saving
    from the size of one fee: reprice shared tiers, minimums and subscriptions.
    """
    query = scenarios.Scenario(segment=p.segment, income=p.income, payments=p.payments)
    bases, _ = scenarios.calculate(s, query, bases_only=True)
    raw = next(r for r in bases if r["plan"] == a["plan"])

    def reaches(value):
        return value < benchmark or value == benchmark == 0

    def trial(group, part):
        patch = {}
        for k, old, end, unit in group:
            if k == "shared":
                patch[k] = False
                continue
            steps = (abs(end - old) * part + unit * 10000 - 1) // (unit * 10000)
            v = max(end, old - steps * unit) if end < old else old + steps * unit
            patch[k] = v / 100 if k == "rate" else min(v, 10**9)
        h = profiles.Hypothesis(plan=a["plan"], **patch)
        price = profiles.price(raw, p, bool(a["addon"]), hypothesis=h)
        return price["total"], patch

    candidates = []
    best = (a["total"], {})
    for option in changes(p, a):
        k, old, end, _ = option
        if k not in {"monthly", "subscription", "rate", "shared"} and old >= end:
            continue
        if trial([option], 10000)[0] < a["total"]:
            candidates.append(option)
    for count in range(1, min(3, len(candidates)) + 1):
        solutions = []
        for group in combinations(candidates, count):
            total, patch = trial(group, 10000)
            if total < best[0]:
                best = total, patch
            if not reaches(total):
                continue
            left, right = 1, 10000
            while left < right:
                mid = (left + right) // 2
                if reaches(trial(group, mid)[0]):
                    right = mid
                else:
                    left = mid + 1
            total, patch = trial(group, right)
            if reaches(total):
                solutions.append((total, patch))
        if solutions:
            best = max(solutions, key=lambda solution: solution[0])
            break
    after, patch = best
    if not patch:
        return None
    original = profiles.parameters(profiles.book_id(a))
    return dict(
        hypothesis=dict(plan=a["plan"], **patch),
        changes=[dict(key=k, before=original[k], after=v) for k, v in patch.items()],
        after=str(after),
        saving=str(a["total"] - after),
        gap=str(after - benchmark),
        reached=reaches(after),
    )


def summary(row):
    return dict(
        bank=row["bank"],
        label=label(row),
        total=str(row["total"]),
        estimate=row["estimate"],
        access=row["access"],
    )


def explain(s, p, a, rivals, alternatives):
    if not a or a.get("missingFee") or a.get("estimate"):
        return dict(status="missing", missing="alfa")
    # Keep a requested estimate visible, but never optimise a price around it.
    estimates = [
        summary(r) for r in rivals if r.get("estimate") and not r.get("missingFee")
    ]
    rivals = [r for r in rivals if not r.get("missingFee") and not r.get("estimate")]
    if not rivals:
        if estimates:
            return dict(
                status="preliminary",
                alfa=summary(a),
                estimates=estimates,
                rivals=[],
                reason="Предварительные оценки исключены из рейтинга. Для расчёта разницы требуется подтверждённая комиссия.",
            )
        return dict(status="missing", missing="rival")
    rivals = sorted(rivals, key=lambda r: r["total"])
    best = rivals[0]
    gap = a["total"] - best["total"]
    alt = select([r for r in alternatives if not r.get("estimate")], "price")

    def breakdown(r):
        diff = {
            k: Decimal(a["costs"][k]) - Decimal(r["costs"][k]) for k in profiles.LABELS
        }
        return dict(
            **summary(r),
            gap=str(a["total"] - r["total"]),
            fees={
                k: str(v)
                for k, v in sorted(diff.items(), key=lambda x: -abs(x[1]))
                if v
            },
        )

    return dict(
        status="loss" if gap > 0 else "tie" if gap == 0 else "lead",
        alfa=summary(a),
        rivals=[breakdown(r) for r in rivals],
        **({"estimates": estimates} if estimates else {}),
        rank=1 + sum(r["total"] < a["total"] for r in rivals),
        alternative=dict(
            **summary(alt),
            gap=str(alt["total"] - best["total"]),
            evidence=alt["evidence"],
        )
        if gap >= 0 and alt and alt["total"] < a["total"]
        else None,
        proposal=propose(s, p, a, best["total"]) if gap >= 0 and a["total"] else None,
    )


def analyze(s, q):
    order = registry(s)
    items = (
        [dict(id="custom", profile=q.profile.model_dump())]
        if q.profile
        else profiles.presets(s)
    )
    result = {}
    day = store.now()[:10]
    schedule = vtb_portfolio.Schedule(s, day)
    sources = observations.PriceSources(s)
    for item in items:
        p = profiles.Profile(**item["profile"])
        prices = profiles.compare(
            s, p, as_of=day, schedule=schedule, sources=sources, details=False
        )
        offers = {}
        for k in order:
            if q.bank and k not in ("alfa", q.bank):
                continue
            rows = [
                r
                for r in prices
                if r["bank"] == k and (not q.access or r["access"] in ("all", q.access))
            ]
            if k == "alfa":
                alternatives = rows
            chosen = select(rows, q.fixed.get(k, q.mode))
            if chosen:
                offers[k] = chosen
        a = offers.pop("alfa", None)
        result[item["id"]] = explain(s, p, a, list(offers.values()), alternatives)
    return result
