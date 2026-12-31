"""Reproducible monthly portraits. All pricing depends on exact document editions."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import observations, sber_limits, scenarios, store, vtb_portfolio
from . import portrait_tariffs as ext

DECK = "https://docs.google.com/presentation/d/1TF1A1eKdsnAmqQCNMk-Z259ZG1x-QPhhvDqYTrKjj5A/edit#slide=id."
SLIDES = {"ИП": "h6d0524afbaae79d8_50_548", "ЮЛ": "h6d0524afbaae79d8_50_694"}
# Monthly volume, business payments, own account, other people, ATM, in rubles.
INPUTS = {
    "ИП": [
        (242000, 2, 113000, 0, 13000),
        (1400000, 6, 281000, 0, 47000),
        (1400000, 10, 464000, 62000, 81000),
        (10500000, 27, 1000000, 1200000, 156000),
        (20700000, 69, 1500000, 507000, 141000),
        (203500000, 124, 2800000, 4400000, 110000),
    ],
    "ЮЛ": [
        (310000, 5, 0, 35000, 13500),
        (3200000, 13, 0, 105000, 26500),
        (3100000, 23, 0, 175000, 49000),
        (31000000, 52, 0, 416000, 55000),
        (30000000, 85, 0, 614000, 56000),
        (253000000, 52, 0, 1000000, 28000),
    ],
}


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    segment: Literal["ИП", "ЮЛ"]
    income: int = Field(ge=0, le=10**10)
    payments: int = Field(ge=0, le=10**6)
    own: int = Field(ge=0, le=10**9)
    person: int = Field(ge=0, le=10**9)
    cash: int = Field(ge=0, le=300000)
    own_count: int = Field(1, ge=1, le=1000)
    person_count: int = Field(1, ge=1, le=1000)
    cash_first: bool = False

    @model_validator(mode="after")
    def check(self):
        if self.segment == "ЮЛ" and self.own:
            raise ValueError("Собственный счёт физлица применим только к ИП")
        if not (self.income or self.payments or self.own or self.person or self.cash):
            raise ValueError("Нужен активный месяц")
        if any(
            0 < total < count
            for total, count in [
                (self.own, self.own_count),
                (self.person, self.person_count),
            ]
        ):
            raise ValueError("Минимальный перевод — один рубль")
        return self


def presets(state=None):
    for segment, rows in INPUTS.items():
        for i, (income, payments, own, person, cash) in enumerate(rows):
            yield dict(
                id=("ip" if segment == "ИП" else "org") + str(i),
                band=["0–10", "10–120", "120–500"][i // 2],
                share=20 if i % 2 else 80,
                source=DECK + SLIDES[segment],
                profile=Profile(
                    segment=segment,
                    income=income,
                    payments=payments,
                    own=own,
                    person=person,
                    cash=cash,
                ).model_dump(),
            )

    if state:
        yield from state.get("custom_profiles", [])


# Tiers are marginal percentages up to an inclusive boundary, followed by an open tier.
def scale(limit, rate):
    return [(limit, 0), (None, rate)] if limit else [(None, rate)]


# Page numbers for transfers to self, to individuals, and ATM withdrawals.
# Cash uses the same running volume as other individuals unless marked separate.
ALFA = {
    "SP384": (
        (29, 32, 38),
        scale(100000, 2.5),
        scale(0, 2.5),
        scale(0, 3.3),
        129,
        False,
    ),
    "SP377": (
        (32, 35, 46),
        scale(300000, 1.6),
        scale(100000, 1.8),
        [(100000, 0), (1000000, 2.5), (None, 4)],
        0,
        True,
    ),
    "SP397": (
        (30, 33, 44),
        scale(600000, 1.2),
        scale(400000, 1.4),
        [(400000, 0), (2000000, 2.3), (None, 4)],
        0,
        True,
    ),
    "SP383": (
        (25, 28, 33),
        scale(2000000, 2.5),
        scale(1000000, 2.8),
        [(500000, 0), (1000000, 0.5), (None, 3)],
        0,
        True,
    ),
    "SP313": (
        (28, 31, 36),
        [(150000, 0), (500000, 1.5), (None, 4)],
        [(500000, 1.5), (None, 4)],
        [(200000, 4), (None, 15)],
        159,
        True,
    ),
    "SP385": ((30, 33, 43), scale(300000, 1.8), scale(0, 1.8), scale(0, 3), 229, True),
    "SP308": (
        (30, 33, 43),
        scale(200000, 1.8),
        [(200000, 0.75), (1200000, 1.8), (None, 3.5)],
        [(1000000, 2.2), (None, 5)],
        199,
        True,
    ),
    "SP188": (
        (30, 33, 44),
        scale(400000, 1.7),
        [(400000, 0.75), (2000000, 1.7), (None, 3.5)],
        [(200000, 0), (2000000, 2.2), (None, 5)],
        0,
        False,
    ),
}
ADDONS = {
    "SP384": ("Начало", 790, 400000, 10, [33, 34]),
    "SP377": ("Альфа-платежи", 1690, 750000, None, [37, 38]),
    "SP397": ("Альфа-платежи", 4990, 3000000, None, [35, 36]),
}
# Shared personal transfers and a separate ATM allowance, then blocks.
TOCHKA = {
    "Начало": ((400000, 75000, 2100), (50000, 50000, 1500)),
    "Развитие": ((1000000, 150000, 3300), (300000, 100000, 2500)),
    "Можно всё": ((2000000, 150000, 3300), (300000, 100000, 2500)),
}
TBANK = {
    "Простой": (150000, 400000, 1.5, 1000000, 99),
    "Продвинутый": (300000, 400000, 1, 2000000, 79),
    "Профессиональный": (500000, 800000, 1, 2000000, 59),
}
LABELS = {
    "monthly": "Пакет РКО",
    "credit": "Зачисления",
    "transfers": "Платежи ЮЛ",
    "own": "ИП себе",
    "person": "Другим физлицам",
    "cash": "Снятие в банкомате",
    "subscription": "Подписка",
}


def rub(n):
    return f"{n:,}".replace(",", " ") + " ₽"


def minimum_limit(code):
    # In these tables the minimum is printed only in the first band.
    _, _, _, cash, minimum, _ = ALFA[code]
    return cash[0][0] if minimum else None


def describe(tiers, fixed=0, minimum=0, *, minimum_through=None):
    parts = []
    for upper, rate in tiers:
        pos = "до " + rub(upper) if upper is not None else "далее" if parts else ""
        value = str(rate).replace(".", ",") + "%" if rate else "бесплатно"
        parts.append((pos + " " + value).strip())
    return (
        ", ".join(parts)
        + (f" + {rub(fixed)} за платный перевод" if fixed else "")
        + (f", мин. {rub(minimum)}" if minimum else "")
        + (
            f" только при использовании диапазона до {rub(minimum_through)} включительно"
            if minimum and minimum_through is not None
            else ""
        )
    )


def marginal(tiers, start, value, fixed=0, minimum=0, *, minimum_through=None):
    if not value:
        return Decimal(0)
    end = start + value
    fee = Decimal(0)
    chargeable = False
    floor = 0
    for upper, rate in tiers:
        bound = min(end, upper) if upper is not None else end
        if bound > start:
            chargeable |= bool(rate)
            if rate and (minimum_through is None or start < minimum_through):
                # If a withdrawal crosses bands, apply the floor once to their sum.
                floor = minimum
            fee += scenarios.charge(bound - start, str(rate))
            start = bound
        if start >= end:
            break
    return (
        max(Decimal(floor), fee + fixed if fee else fee) if chargeable else Decimal(0)
    )


def transfers(tiers, value, count, fixed, start=0, covered=0):
    # Equal whole ruble transfers. Distribute the remainder to the first ones.
    each, extra = divmod(value, count)
    fee = Decimal(0)
    for i in range(count):
        v = each + (i < extra)
        exempt = min(covered, v)
        covered -= exempt
        fee += marginal(tiers, start, v - exempt, fixed)
        start += v - exempt
    return fee


def blocks(amount, rule):
    free, size, price = rule
    return ((max(0, amount - free) + size - 1) // size) * price


def book_id(row):
    return next((k for k, v in scenarios.ALFA.items() if v[0] == row["plan"]), None)


def evidence(row, pages):
    ref = row["evidence"][-1] if row["bank"] == "tochka" else row["evidence"][0]
    return [
        dict(ref, loc=f"Стр. {p}", url=f"/api/file/{ref['doc']}#page={p}")
        for p in dict.fromkeys(pages)
    ]


def compatible(key, segment):
    # SP384 p. 34 lists «Начало» only for entrepreneurs and private practitioners.
    return key in ADDONS and (key != "SP384" or segment == "ИП")


def rules(row, segment=None):
    bank = row["bank"]
    plan = row["plan"]
    if bank in ext.BANKS:
        yield from ext.rule_text(row, describe, rub, segment)
        return
    if bank == "alfa":
        key = book_id(row)
        pages, own, person, cash, minimum, shared = ALFA[key]
        fixed = 99 if key == "SP383" else row["price"]
        shared_text = (
            " Снятие и переводы другим физлицам расходуют общий лимит."
            if shared
            else ""
        )
        yield "own", describe(own, fixed), [pages[0] - 1, pages[0]]
        yield "person", describe(person, fixed) + shared_text, [pages[1] - 1, pages[1]]
        yield (
            "cash",
            describe(cash, minimum=minimum, minimum_through=minimum_limit(key))
            + shared_text,
            [pages[2] - 1, pages[2]],
        )
        if compatible(key, segment) or (segment is None and key in ADDONS):
            name, fee, volume, n, refs = ADDONS[key]
            yield (
                "subscription",
                f"«{name}» · {rub(fee)} за расчётный период · "
                + ("ИП себе" if n else "Себе и другим ФЛ вместе")
                + f" до {rub(volume)}, "
                + (f"{n} платежей ЮЛ" if n else "платежи ЮЛ без лимита"),
                refs,
            )
    if bank == "tochka" and plan in TOCHKA:

        def block(rule):
            free, step, fee = rule
            return f"До {rub(free)} бесплатно, далее {rub(fee)} за каждые {rub(step)}"

        person, cash = TOCHKA[plan]
        for service in ("own", "person"):
            yield (
                service,
                block(person) + ". Общий лимит для себя и других ФЛ.",
                [4, 6 if plan == "Можно всё" else 7],
            )
        yield "cash", block(cash), [5]
    if bank == "tbank":
        limit, low, rate, high, fixed = TBANK[plan]
        text = (
            describe([(low, rate), (high, 5), (None, 15)], fixed)
            + ". Общий объём с наличными и платными переводами ФЛ."
        )
        yield (
            "own",
            f"На свою дебетовую карту до {rub(limit)} бесплатно. Далее " + text,
            [3, 4],
        )
        yield (
            "person",
            text + f" Ещё {rub(row['price'])} за внешний перевод по реквизитам.",
            [4],
        )
        yield "cash", text, [4]


def rejected_terms(s):
    return {
        (d["id"], r.get("loc"), r.get("plan", "").split(" · ")[0], r.get("service"))
        for d in s["docs"]
        if d.get("active")
        for r in d.get("rows", [])
        if r.get("status") == "rejected"
    }


def blocked(rejected, row, service, refs):
    code = {"own": "person", "cash": "withdraw"}.get(service, service)
    return any((e["doc"], e["loc"], row["plan"], code) in rejected for e in refs)


class Hypothesis(BaseModel):
    """Only override terms of a specific reviewed Alfa book within one calculation."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    plan: str = Field(min_length=1, max_length=100)
    monthly: int | None = Field(None, ge=0, le=10**6)
    payments: int | None = Field(None, ge=0, le=10**6)
    own: int | None = Field(None, ge=0, le=10**9)
    person: int | None = Field(None, ge=0, le=10**9)
    cash: int | None = Field(None, ge=0, le=10**9)
    rate: float | None = Field(None, ge=0, le=100)
    subscription: int | None = Field(None, ge=0, le=10**6)
    volume: int | None = Field(None, ge=0, le=10**9)
    shared: bool | None = None

    @model_validator(mode="after")
    def applicable(self):
        key = book_id({"plan": self.plan})
        if not key:
            raise ValueError("Неизвестный пакет")
        if self.payments is not None and scenarios.ALFA[key][2] is None:
            raise ValueError("В пакете безлимитные платежи")
        if key not in ADDONS and (
            self.subscription is not None or self.volume is not None
        ):
            raise ValueError("Нет подписки")
        return self


def allowance(tiers):
    return tiers[0][0] if tiers[0][1] == 0 else 0


def shifted(tiers, limit, rate=None):
    """Change free band, preserving absolute upper bounds of paid bands."""
    if limit is None and rate is None:
        return tiers
    free = allowance(tiers) if limit is None else limit
    paid = [(end, pct) for end, pct in tiers if pct and (end is None or end > free)]
    if rate is not None:
        paid[0] = (paid[0][0], rate)
    return ([(free, 0)] if free else []) + paid


def parameters(key):
    plan, fee, n, *_ = scenarios.ALFA[key]
    _, own, person, cash, _, shared = ALFA[key]
    return dict(
        plan=plan,
        monthly=None if key == "SP384" else fee,
        payments=n,
        own=allowance(own),
        person=allowance(person),
        cash=allowance(cash),
        shared=shared,
        rate=next(r for _, r in person if r),
        subscription=ADDONS[key][1] if key in ADDONS else None,
        volume=ADDONS[key][2] if key in ADDONS else None,
    )


def price(row, p, addon=False, *, rejected=(), hypothesis=None):
    bank, plan = row["bank"], row["plan"]
    costs = {k: row.get(k, 0) for k in LABELS}
    free = row["free"]
    access = "all"
    limits = {}
    extra = ""
    note = ""
    if bank == "alfa":
        key = book_id(row)
        pages, own, person, cash, minimum, shared = ALFA[key]
        fixed = 99 if key == "SP383" else row["price"]
        access = (
            "existing"
            if key in {"SP385", "SP308", "SP188"}
            else "new"
            if key in {"SP384", "SP313"}
            else "all"
        )
        h = hypothesis if hypothesis and hypothesis.plan == plan else None
        if h:
            if h.monthly is not None:
                costs["monthly"] = h.monthly
            if h.payments is not None:
                free = h.payments
                costs["transfers"] = max(0, p.payments - free) * row["price"]
            if h.shared is not None:
                shared = h.shared
            own = shifted(own, h.own)
            person = shifted(person, h.person, h.rate)
            cash = shifted(cash, h.cash)
        covered_self = covered_other = 0
        if addon:
            if not compatible(key, p.segment):
                return None
            extra, costs["subscription"], volume, n, _ = ADDONS[key]
            if h and h.subscription is not None:
                costs["subscription"] = h.subscription
            if h and h.volume is not None:
                volume = h.volume
            covered_self = min(p.own, volume)
            covered_other = min(p.person, volume - covered_self) if n is None else 0
            free = None if n is None else free + n
            costs["transfers"] = (
                0 if free is None else max(0, p.payments - free) * row["price"]
            )
            note = "Сначала расходуется лимит подписки, затем стандартные лимиты. Без промо и освобождения от платы."
        costs["own"] = transfers(own, p.own, p.own_count, fixed, covered=covered_self)
        costs["person"] = transfers(
            person,
            p.person,
            p.person_count,
            fixed,
            p.cash if p.cash_first and shared else 0,
            covered_other,
        )
        costs["cash"] = marginal(
            cash,
            p.person - covered_other if shared and not p.cash_first else 0,
            p.cash,
            minimum=minimum,
            minimum_through=minimum_limit(key),
        )
        limits.update(
            own=covered_self + allowance(own),
            person=covered_other
            + max(0, allowance(person) - (p.cash if shared and p.cash_first else 0)),
            cash=max(
                0,
                allowance(cash)
                - (p.person - covered_other if shared and not p.cash_first else 0),
            ),
        )
        if shared:
            note += " Снятие и переводы другим физлицам используют общий объём."
    elif bank == "tochka" and plan in TOCHKA:
        person, cash = TOCHKA[plan]
        limits.update(own=person[0], person=max(0, person[0] - p.own), cash=cash[0])
        costs["own"] = blocks(p.own, person)
        costs["person"] = blocks(p.own + p.person, person) - costs["own"]
        costs["cash"] = blocks(p.cash, cash)
        note = "Общий лимит переводов физлицам. Плата за каждый начатый блок. В пакет включена лицензия."
    elif bank == "tbank":
        limit, low, rate, high, fixed = TBANK[plan]
        tiers = [(low, rate), (high, 5), (None, 15)]
        limits.update(own=limit, person=0, cash=0)
        used = max(0, p.own - limit)
        costs["own"] = transfers(
            tiers, p.own, p.own_count, fixed, covered=min(limit, p.own)
        )
        costs["person"] = transfers(
            tiers,
            p.person,
            p.person_count,
            fixed,
            used + (p.cash if p.cash_first else 0),
        ) + (p.person_count * row["price"] if p.person else 0)
        costs["cash"] = marginal(
            tiers, used + (0 if p.cash_first else p.person), p.cash, fixed
        )
        note = "Себе на дебетовую карту Т-Банка. Сверх лимита общий объём с переводами ФЛ и снятием. Внешний перевод по реквизитам оплачивается дополнительно."
    elif bank in ext.BANKS:
        if bank in ext.SUPPORT and not row.get("support"):
            return None
        note = ext.price(row, p, costs, limits)
        if bank == "raif":
            access = "existing"
    else:
        return None
    terms = [
        (k, rule, pages)
        for k, rule, pages in rules(row, p.segment)
        if (k != "subscription" or addon) and (k != "own" or p.own)
    ]
    if rejected and any(
        blocked(rejected, row, k, evidence(row, pages)) for k, _, pages in terms
    ):
        return None
    refs = row["evidence"] + evidence(
        row,
        [page for k, _, pages in terms for page in pages],
    )
    refs.extend(row.get("support", []))
    crossing = sber_limits.crossing(p) if bank == "sber" else None
    if crossing:
        note += " Одна операция пересекает лимит. Предварительная сумма рассчитана с превышения. Базу комиссии нужно подтвердить."
    cash_notice = bank == "sber" and bool(p.cash)
    if cash_notice:
        terms.append(
            (
                "cash",
                "Предварительно · до 300 000 ₽ в банкомате Сбера — 2%, минимум 400 ₽.",
                [],
            )
        )
        refs.append(
            dict(
                url=ext.SBER_NOTICE,
                loc="Пункт 1.4.5.2",
                date="2025-10-15",
                title="Сбер · уведомление о снятии наличных",
            )
        )
    # Rank by the number of active directions that incur no extra fees.
    # Shared volumes, paid blocks and fixed charges are already in costs.
    active = {
        "credit": p.income,
        "transfers": p.payments,
        "own": p.own,
        "person": p.person,
        "cash": p.cash,
    }
    paid = [k for k, v in active.items() if v and costs[k] > 0]
    return dict(
        limits=dict(limits, transfers=free),
        estimate=bool(cash_notice or crossing or row.get("missingFee")),
        **({"transferBoundary": crossing} if crossing else {}),
        **({"cashNotice": True} if cash_notice else {}),
        **({"missingFee": row["missingFee"]} if row.get("missingFee") else {}),
        access=access,
        paid=paid,
        active=sum(bool(v) for v in active.values()),
        bank=bank,
        plan=plan,
        addon=extra,
        terms={k: rule for k, rule, _ in terms},
        costs=costs,
        total=sum(costs.values()),
        note=(note + " " + row["note"]).strip(),
        evidence=list({r["url"]: r for r in refs}.values()),
    )


def confirmed_prime(profile):
    """Historical cost summaries cannot reveal which transfer crossed a limit."""
    if not isinstance(profile, dict) or profile.get("cash") != 0:
        return False
    try:
        p = Profile.model_validate(profile)
    except ValueError:
        return False
    return sber_limits.crossing(p) is None


def compare(
    s, p, *, hypothesis=None, as_of=None, schedule=None, sources=None, details=True
):
    """Only quotes whose supporting documents passed the latest relevant check."""
    sources = sources or observations.PriceSources(s)
    day = as_of or store.now()[:10]
    rows = observed(s, p, hypothesis=hypothesis, as_of=day, schedule=schedule)
    current = [row for row in rows if sources.current(row)]
    if details:
        sber_limits.annotate(s, current, p.payments, day)
    return current


def observed(s, p, *, hypothesis=None, as_of=None, schedule=None):
    """Archive candidate costs, including stale observations for the historical index."""
    q = scenarios.Scenario(segment=p.segment, income=p.income, payments=p.payments)
    today = as_of or store.now()[:10]
    schedule = schedule or vtb_portfolio.Schedule(s, today)
    bases, offers = scenarios.calculate(
        s, q, all_bases=True, as_of=today, schedule=schedule
    )
    rejected = rejected_terms(s)
    results = []
    for row in bases + offers:
        if row.get("registration") and row["bank"] == "vtb":
            if item := schedule.portrait(row["plan"], p.model_dump()):
                results.append(item)
            continue
        ext.attach_support(s, row, today)
        variants = (
            [False, True]
            if row["bank"] == "alfa" and compatible(book_id(row), p.segment)
            else [False]
        )
        for variant in variants:
            item = price(row, p, variant, rejected=rejected, hypothesis=hypothesis)
            if item:
                results.append(item)
    return sorted(results, key=lambda x: x["total"])
