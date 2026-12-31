"""Cash-flow calculations. Quotes enter through the evidence layer, never through client claims."""

import calendar
from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext
from fractions import Fraction
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .operating_days import DAY, DEFAULT, CalendarMissing

D = Decimal
ZERO = D(0)
HUNDRED = D(100)
CENT = D("0.01")
Amount = Annotated[
    Decimal, Field(ge=0, max_digits=16, decimal_places=2, allow_inf_nan=False)
]
Rate = Annotated[
    Decimal, Field(ge=0, le=100, max_digits=9, decimal_places=6, allow_inf_nan=False)
]
Product = Literal["savings", "deposit", "overnight", "tax"]
Currency = Literal["RUB", "USD", "EUR", "CNY"]
Clock = Annotated[str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]
Reason = Literal[
    "sales", "own", "refund", "interest", "credit", "cash", "expense", "release"
]
DayCount = Annotated[int, Field(gt=0, le=730, strict=True)]
Date = Annotated[date, Field(ge=date(2000, 1, 1), le=date(2095, 12, 31))]


def money(x):
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def _decimal(x):
    return D(x.numerator) / x.denominator if isinstance(x, Fraction) else x


def _round_interest(value: Fraction, places=2):
    """Round non-negative interest half up without approximating the tie."""
    units, remainder = divmod(value.numerator * 10**places, value.denominator)
    return D(units + (2 * remainder >= value.denominator)).scaleb(-places)


def _accrue(period, annual: D | Fraction, *, samples=1):
    """Keep the unrounded amount across periods until a payout is due."""
    numerator, denominator = annual.as_integer_ratio()
    interest = Fraction(
        numerator * period["days"], denominator * samples * period["yearDays"]
    )
    period["accrued"] = _round_interest(interest, 6)
    return interest


def denominator(d, basis):
    return basis or (366 if calendar.isleap(d.year) else 365)


class Model(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, str_max_length=256, allow_inf_nan=False
    )


class Flow(Model):
    day: Date
    kind: Reason
    amount: Amount = Field(gt=0)


class Scenario(Model):
    product: Product
    start: Date
    amount: Amount
    days: DayCount
    currency: Currency = "RUB"
    time: Clock = "12:00"
    early: Date | None = None
    share: Rate | None = None
    reserve: Amount = ZERO
    flows: tuple[Flow, ...] = Field(default=(), max_length=366)
    promo: bool = False
    eligible: Literal["ip", "company"] = "ip"

    @property
    def end(self):
        return self.start + self.days * DAY

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.product == "overnight" and self.days != 1:
            raise ValueError("Базовый срок овернайта составляет один день")
        if self.product in ("deposit", "overnight") and self.flows:
            raise ValueError("Для фиксированного срока укажите только начальную сумму")
        if self.early and (
            self.product != "deposit" or not self.start < self.early < self.end
        ):
            raise ValueError("Досрочный возврат возможен только внутри срока депозита")
        if self.reserve and (self.product != "tax" or self.start.day != 1):
            raise ValueError(
                "Начальный резерв можно задать для налоговой копилки с первого числа месяца"
            )
        if self.product == "tax":
            if self.share is None or not self.share:
                raise ValueError("Укажите ненулевой процент отчислений")
        elif (
            self.share is not None
            or not self.amount
            or any(f.kind == "release" for f in self.flows)
        ):
            raise ValueError("Проверьте сумму размещения и операции резерва")
        if any(not self.start <= f.day <= self.end for f in self.flows):
            raise ValueError("Все операции должны относиться к расчётному периоду")
        return self


class Tier(Model):
    # A finite upper bound is inclusive. Each subsequent tier starts strictly above it.
    until: Amount | None = None
    rate: Rate


class Scale(Model):
    tiers: tuple[Tier, ...] = Field(min_length=1, max_length=25)
    progressive: bool = False
    above: Amount | None = None

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.above is not None and self.progressive:
            raise ValueError("Для начисления по частям нужна полная шкала")
        high = self.above or ZERO
        for t in self.tiers[:-1]:
            if t.until is None or t.until <= high:
                raise ValueError("Границы ступеней должны возрастать")
            high = t.until
        if self.tiers[-1].until is not None:
            raise ValueError("Нужна явная ставка для остатка сверх последней границы")
        return self

    def annual(self, balance, *, samples=1):
        """Scale tier boundaries by the sample count for an exact monthly mean.

        For an average, use the sum of balances throughout and divide the
        resulting interest by the sample count only when accruing the period.
        """
        if balance < 0:
            raise ValueError("Отрицательный остаток")
        if self.above is not None and balance <= self.above * samples:
            raise Unavailable(
                f"В документе указана ставка только для остатка свыше {self.above}"
            )
        low = total = ZERO
        for t in self.tiers:
            high = t.until * samples if t.until is not None else balance
            if self.progressive:
                total += (min(balance, high) - low) * t.rate
            if balance <= high:
                return (total if self.progressive else balance * t.rate) / HUNDRED
            low = high
        raise ValueError("Не определена ступень")


def flat(rate) -> Scale:
    return Scale(tiers=(Tier(rate=rate),))


class Window(Model):
    start: Clock
    end: Clock
    rate: Rate


class FixedRate(Model):
    days: DayCount
    rate: Rate
    # A published band includes both endpoints. Missing lower bound = one exact term.
    from_days: DayCount | None = None


class Rules(Model):
    product: Product
    currency: Currency = "RUB"
    basis: Literal[360, 365, 366] | None = None
    minimum: Amount = ZERO
    exclusive: bool = False
    maximum: Amount | None = None
    customers: tuple[Literal["ip", "company"], ...] = ("ip", "company")
    # Fixed term. No assumed rate for missing maturities or an early exit.
    terms: tuple[FixedRate, ...] = Field(default=(), max_length=64)
    interpolate: bool = False
    windows: tuple[Window, ...] = Field(default=(), max_length=12)
    placement_workday: bool = False
    require_next_business_day: bool = False
    payout_anniversary: bool = False
    shift: bool = False
    opening: Clock | None = None
    closing: Clock | None = None
    early_rate: Rate | None = None
    consent: bool = False
    # Floating balances. Explicit monthly rounding or one final payment.
    base: Scale | None = None
    intro: Scale | None = None
    intro_days: DayCount | None = None
    intro_end: Date | None = None
    method: Literal["opening", "minimum", "average", "daily_min"] = "opening"
    payment: Literal["daily", "monthly", "end"] = Field(
        default_factory=lambda data: (
            "end" if data.get("product") in {"deposit", "overnight"} else "monthly"
        )
    )
    compound: bool = False
    # Automated saving. A percentage of receipts is unrelated to yield.
    transfer: Literal["each", "next_workday"] | None = None
    exclude: tuple[Reason, ...] = ()
    unclear_receipts: tuple[Reason, ...] = ()
    share_min: Rate = ZERO
    share_max: Rate = HUNDRED
    transfer_at: Clock | None = None
    locked: bool = False
    include_opening: bool = False
    forfeit_partial: bool = False
    forfeit_closing_month: bool = False
    uncertain_bounds: tuple[Amount, ...] = Field(default=(), max_length=25)
    delay_business_days: int = Field(default=0, ge=0, le=10)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (
            self.maximum is not None
            and self.maximum <= self.minimum
            or self.share_max < self.share_min
        ):
            raise ValueError("Некорректный диапазон суммы или доли")
        if (
            bool(self.intro) != bool(self.intro_days or self.intro_end)
            or self.intro
            and not self.base
        ):
            raise ValueError("Для акции нужны обе шкалы и дата или срок окончания")
        if self.method in ("minimum", "average") and self.payment == "daily":
            raise ValueError(
                "Средний и минимальный остатки за месяц требуют расчёта за месяц"
            )
        if self.product == "overnight" and not self.windows:
            raise ValueError("Для овернайта нужны интервалы приёма заявок")
        if self.product == "deposit" and not self.terms:
            raise ValueError("Для депозита нужна шкала сроков")
        if self.product == "savings" and not self.base:
            raise ValueError("Нужна основная ставка")
        if self.forfeit_closing_month and (
            self.product != "savings"
            or self.forfeit_partial
            or self.payment != "monthly"
        ):
            raise ValueError(
                "Отмена начисления за месяц закрытия требует ежемесячных выплат по счёту"
            )
        if self.delay_business_days and (
            not self.compound or self.payment != "monthly" or self.product != "tax"
        ):
            raise ValueError(
                "Отложенная выплата требует ежемесячной капитализации на счёт резерва"
            )
        if self.product == "tax" and not self.transfer:
            raise ValueError("Не задан порядок отчислений")
        if (
            (self.opening is None) != (self.closing is None)
            or self.opening
            and self.opening > self.closing
        ):
            raise ValueError("Не определено время приёма заявок")
        last = ""
        for w in self.windows:
            if w.start > w.end or w.start <= last:
                raise ValueError("Пересекающиеся или неполные интервалы")
            last = w.end
        keys = [t.days for t in self.terms]
        if sorted(set(keys)) != keys:
            raise ValueError("Сроки должны быть уникальны и упорядочены")
        previous = 0
        for term in self.terms:
            if term.from_days is not None:
                if self.interpolate or not previous < term.from_days <= term.days:
                    raise ValueError(
                        "Проверьте границы сроков. Диапазоны и интерполяцию нельзя совмещать"
                    )
            previous = term.days
        if self.payout_anniversary and (
            self.payment != "monthly" or self.product != "deposit"
        ):
            raise ValueError(
                "Выплата в день месяца открытия доступна у ежемесячных выплат по депозиту"
            )
        if self.require_next_business_day and (
            self.product != "overnight" or self.shift
        ):
            raise ValueError(
                "Неопределённый срок возврата применяется только к овернайту без переноса"
            )
        if self.unclear_receipts and (
            self.product != "tax"
            or set(self.unclear_receipts).intersection(
                (*self.exclude, "expense", "release")
            )
        ):
            raise ValueError(
                "Спорные поступления должны учитываться отдельно от исключений"
            )
        return self


class Unavailable(ValueError):
    def __init__(self, reason, **details):
        super().__init__(reason)
        self.details = details


def term_rate(rules, days):
    rate, interpolated = _exact_term_rate(rules, days)
    return _decimal(rate), interpolated


def _exact_term_rate(rules, days):
    prior = None
    for term in rules.terms:
        if (term.from_days or term.days) <= days <= term.days:
            return term.rate, False
        if days < term.days:
            if prior and rules.interpolate:
                weight = Fraction(days - prior.days, term.days - prior.days)
                rate = Fraction(prior.rate) + Fraction(term.rate - prior.rate) * weight
                return rate, True
            break
        prior = term
    raise Unavailable("Для такого срока ставка не опубликована")


def fixed(s, r, cal):
    if (r.placement_workday or r.product == "overnight") and not cal.working(s.start):
        raise Unavailable(
            "В этот день размещение недоступно. Время и ставку следующего приёма нужно уточнить",
            nextDay=cal.next(s.start),
        )
    if r.opening and not r.opening <= s.time <= r.closing:
        raise Unavailable(f"Заявки принимают с {r.opening} до {r.closing} МСК")
    window = None
    interpolated = False
    if r.product == "overnight":
        if r.require_next_business_day and not cal.working(s.end):
            raise Unavailable(
                "Следующий день нерабочий. Нет подтверждения срока возврата овернайта"
            )
        window = next((w for w in r.windows if w.start <= s.time <= w.end), None)
        if not window:
            slots = ", ".join(f"{w.start}–{w.end}" for w in r.windows)
            retry = s.start if s.time < r.windows[-1].end else cal.next(s.start)
            raise Unavailable(
                f"Вне интервала приёма. Доступно {slots} МСК", nextDay=retry
            )
        rate = window.rate
    else:
        rate, interpolated = _exact_term_rate(r, s.days)
    maturity = cal.following(s.end) if r.shift else s.end
    close = maturity
    conditional = False
    if s.early:
        if r.early_rate is None:
            raise Unavailable(
                "Ставка для досрочного возврата по инициативе клиента не подтверждена"
            )
        if r.placement_workday and not cal.working(s.early):
            raise Unavailable("Для досрочного возврата укажите рабочий день")
        close = s.early
        rate = r.early_rate
        interpolated = False
        conditional = r.consent
    capital = s.amount
    current = s.start + DAY
    total = ZERO
    accrual = Fraction()
    periods = []
    while current <= close:
        basis = denominator(current, r.basis)
        if (
            not periods
            or periods[-1]["yearDays"] != basis
            or periods[-1]["paid"] is not None
        ):
            periods.append(
                dict(
                    start=current,
                    base=capital,
                    rate=_decimal(rate),
                    yearDays=basis,
                    days=0,
                    paid=None,
                )
            )
        p = periods[-1]
        p["days"] += 1
        p["end"] = current
        due = (
            current.day
            == min(s.start.day, calendar.monthrange(current.year, current.month)[1])
            if r.payout_anniversary
            else (current + DAY).month != current.month
        )
        payout = (
            current == close or r.payment == "daily" or r.payment == "monthly" and due
        )
        current += DAY
        if payout or denominator(current, r.basis) != basis:
            annual = (
                Fraction(capital) * rate / 100
                if interpolated
                else capital * rate / HUNDRED
            )
            accrual += _accrue(p, annual)
        if payout:
            credit = _round_interest(accrual)
            p["paid"] = credit
            total += credit
            if r.compound:
                capital += credit
            accrual = Fraction()
    return dict(
        rate=_decimal(rate),
        days=(close - s.start).days,
        placed=s.start,
        nominalEnd=s.end,
        maturity=maturity,
        returned=close,
        shifted=close != s.end and s.early is None,
        early=bool(s.early),
        conditional=conditional,
        interpolated=interpolated,
        window=window.model_dump() if window else None,
        amount=s.amount,
        income=total,
        proceeds=s.amount + total,
        periods=periods,
    )


def intro_end(s, r):
    if not (s.promo and r.intro):
        return None
    bounds = [r.intro_end] if r.intro_end else []
    if r.intro_days:
        bounds.append(s.start + DAY * r.intro_days)
    return min(bounds)


def settle(periods, buffer, r, promo_end):
    if r.base is None:
        return None
    bases = [line["balance"] for line in buffer]
    uniform = None
    samples = 1
    if r.method == "minimum":
        uniform = min(bases)
    if r.method == "average":
        uniform = sum(bases)
        samples = len(bases)
    offset = len(periods)
    for row in buffer:
        d = row["day"]
        balance = row["balance"] if uniform is None else uniform
        promo = bool(promo_end and d <= promo_end)
        year = denominator(d, r.basis)
        if len(periods) == offset or any(
            periods[-1][k] != v
            for k, v in (("base", balance), ("promo", promo), ("yearDays", year))
        ):
            periods.append(
                dict(
                    start=d,
                    days=0,
                    yearDays=year,
                    base=balance,
                    promo=promo,
                    paid=None,
                )
            )
        p = periods[-1]
        p["days"] += 1
        p["end"] = d
    total = Fraction()
    for p in periods[offset:]:
        balance = p["base"]
        scale = r.intro if p["promo"] else r.base
        annual = scale.annual(balance, samples=samples)
        p["base"] = balance / samples if samples > 1 else balance
        p["rate"] = annual * HUNDRED / balance if balance else None
        total += _accrue(p, annual, samples=samples)
    return total


def variable(s, r, cal):
    tax = r.product == "tax"
    if tax and any(f.kind in r.unclear_receipts for f in s.flows):
        raise Unavailable(
            "В правилах банка не указано, откладывается ли доля с этого вида поступления"
        )
    if tax and not r.share_min <= s.share <= r.share_max:
        raise Unavailable(
            f"Доля отчислений должна быть от {r.share_min} до {r.share_max}%"
        )
    by_day = defaultdict(list)
    for flow in s.flows:
        by_day[flow.day].append(flow)
    promo_end = intro_end(s, r)
    pending = defaultdict(lambda: ZERO)
    ledger = []
    periods = []
    bucket = []
    available = s.amount if tax else ZERO
    balance = s.reserve if tax else s.amount
    credits = defaultdict(lambda: ZERO)
    income_issue = None
    forfeited = []
    income = ZERO if r.base is not None else None
    moves = released = unfunded = ZERO
    accrual = Fraction()
    current = s.start
    while current <= s.end:
        opening = low = balance
        credited = credits.pop(current, ZERO)
        balance += credited
        transfer = excluded = receipts = spending = skipped = withdrawn = ZERO
        scheduled = pending.pop(current, ZERO)
        if scheduled:
            requested = money(scheduled * s.share / HUNDRED)
            if available >= requested:
                transfer = requested
                balance += requested
                available -= requested
            else:
                skipped = requested
                unfunded += requested
        for f in by_day.get(current, ()):
            if f.kind == "release":
                if r.locked:
                    raise Unavailable(
                        "Средства резерва нельзя вернуть на расчётный счёт"
                    )
                balance -= f.amount
                available += f.amount
                released += f.amount
                withdrawn += f.amount
            elif f.kind == "expense":
                spending += f.amount
                if tax:
                    available -= f.amount
                else:
                    balance -= f.amount
            elif not tax:
                balance += f.amount
                receipts += f.amount
            else:
                receipts += f.amount
                available += f.amount
                if f.kind in r.exclude:
                    excluded += f.amount
                elif r.transfer == "each":
                    part = money(f.amount * s.share / HUNDRED)
                    transfer += part
                    balance += part
                    available -= part
                else:
                    if not cal.working(current):
                        raise Unavailable(
                            "Для поступления в нерабочий день укажите фактический операционный день банка"
                        )
                    pending[cal.next(current)] += f.amount
            if balance < 0 or available < 0:
                raise Unavailable(
                    f"Операция {current:%d.%m.%Y} превышает доступный остаток"
                )
            low = min(low, balance)
        if not tax and r.maximum is not None and balance > r.maximum:
            raise Unavailable("Остаток выше максимума по условиям размещения")
        moves += transfer
        paid = None
        if (
            (current > s.start or r.include_opening)
            and r.base is not None
            and not income_issue
        ):
            bucket.append(
                dict(day=current, balance=low if r.method == "daily_min" else opening)
            )
            closing = current == s.end or current.month != (current + DAY).month
            if r.payment == "daily" or closing:
                if r.forfeit_closing_month and current == s.end:
                    forfeited.append(
                        dict(start=bucket[0]["day"], end=current, closingMonth=True)
                    )
                elif (
                    r.forfeit_partial
                    and current == s.end
                    and current.month == (current + DAY).month
                ):
                    forfeited.append(dict(start=bucket[0]["day"], end=current))
                elif (
                    r.method == "opening"
                    and r.uncertain_bounds
                    and any(x["balance"] in r.uncertain_bounds for x in bucket)
                ):
                    income_issue = "На начало дня остаток попал на границу, для которой в документе нет однозначной ставки. Требуется уточнение."
                    income = None
                elif (
                    r.method != "opening"
                    and r.uncertain_bounds
                    and min(x["balance"] for x in bucket) in r.uncertain_bounds
                ):
                    income_issue = "Минимум совпал с границей диапазонов. Уточните у банка, к какой ступени относится эта сумма."
                    income = None
                else:
                    accrual += settle(periods, bucket, r, promo_end)
                    if r.payment != "end" or current == s.end:
                        paid = _round_interest(accrual)
                        periods[-1]["paid"] = paid
                        income += paid
                        if r.compound and paid:
                            if r.delay_business_days:
                                when = current
                                for _ in range(r.delay_business_days):
                                    when = cal.next(when)
                                credits[when] += paid
                                periods[-1]["creditBy"] = when
                            else:
                                balance += paid
                        accrual = Fraction()
                bucket = []
        if (
            current in by_day
            or scheduled
            or credited
            or paid is not None
            or current in (s.start, s.end)
        ):
            ledger.append(
                dict(
                    day=current,
                    opening=opening,
                    receipts=receipts,
                    spent=spending,
                    credited=credited,
                    excluded=excluded,
                    transfer=transfer,
                    skipped=skipped,
                    released=withdrawn,
                    closing=balance,
                    available=available if tax else None,
                    paid=paid,
                )
            )
        current += DAY
    pending_moves = [
        dict(day=d, amount=money(v * s.share / HUNDRED)) for d, v in pending.items()
    ]
    rates = (
        [] if income_issue else [p["rate"] for p in periods if p["rate"] is not None]
    )
    return dict(
        amount=s.amount,
        days=s.days,
        placed=s.start,
        returned=s.end,
        income=income,
        periods=periods,
        ledger=ledger,
        closing=balance,
        available=available if tax else None,
        canRelease=not r.locked if tax else None,
        taxShare=s.share,
        incomeIssue=income_issue,
        forfeited=forfeited,
        credits=[dict(day=day, amount=v) for day, v in credits.items()],
        transferred=moves if tax else None,
        unfunded=unfunded,
        released=released,
        pending=pending_moves,
        rate=min(rates) if rates and min(rates) == max(rates) else None,
        rateLow=min(rates, default=None),
        rateHigh=max(rates, default=None),
        introEnd=promo_end,
    )


def calculate(s: Scenario, r: Rules, cal=DEFAULT):
    """Compute one instrument. A blocked case has no numeric yield, including no implicit zero."""
    if s.product != r.product:
        raise ValueError("Направления сценария и условий различаются")
    try:
        if s.currency != r.currency:
            raise Unavailable(f"Валюта предложения · {r.currency}")
        if s.eligible not in r.customers:
            raise Unavailable("Предложение недоступно для выбранного типа клиента")
        if s.amount < r.minimum or (s.amount == r.minimum and r.exclusive):
            raise Unavailable(
                ("Сумма должна быть больше " if r.exclusive else "Минимальная сумма · ")
                + str(r.minimum)
            )
        if r.maximum is not None and s.amount > r.maximum:
            raise Unavailable(f"Максимальная сумма · {r.maximum}")
        with localcontext() as ctx:
            ctx.prec = 40
            handler = fixed if r.product in ("overnight", "deposit") else variable
            return dict(availableForPlacement=True, **handler(s, r, cal))
    except (CalendarMissing, Unavailable) as error:
        return dict(
            availableForPlacement=False,
            reason=str(error),
            income=None,
            **getattr(error, "details", {}),
        )
