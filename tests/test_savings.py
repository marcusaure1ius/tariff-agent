"""Independent control calculations use whole cents and rational day fractions."""

from datetime import date
from decimal import Decimal as D
from fractions import Fraction

import pytest
from pydantic import ValidationError

from app.operating_days import DEFAULT, Calendar, CalendarMissing
from app.savings import Rules, Scale, Scenario, Tier, calculate, flat


def day(s):
    return date.fromisoformat(s)


def scenario(product="savings", **values):
    return Scenario(
        **(
            dict(
                start="2026-12-29",
                days=1 if product == "overnight" else 30,
                product=product,
                amount=1000000,
                share=6 if product == "tax" else None,
            )
            | values
        )
    )


def wb(**values):
    return Rules(
        **(
            dict(
                product="overnight",
                minimum=50000,
                maximum=5000000000,
                exclusive=True,
                payment="end",
                windows=[
                    dict(start="09:00", end="16:59", rate="13.27"),
                    dict(start="17:00", end="19:00", rate="11.84"),
                ],
                shift=True,
            )
            | values
        )
    )


def flow(d, value, kind="sales"):
    return dict(day="2026-12-" + str(d), kind=kind, amount=value)


def exact(cents, rate_bp, *fractions):
    interest = Fraction(cents * rate_bp, 10000) * sum(
        Fraction(n, basis) for n, basis in fractions
    )
    return D(int(interest + Fraction(1, 2))) / 100


def test_calendar_includes_regulated_saturdays_and_year_change():
    assert DEFAULT.next(day("2026-12-30")) == day("2027-01-11")
    assert DEFAULT.next(day("2027-02-19")) == day("2027-02-20")
    assert DEFAULT.next(day("2027-02-20")) == day("2027-02-24")
    assert DEFAULT.next(day("2025-10-31")) == day("2025-11-01")
    assert DEFAULT.next(day("2026-05-08")) == day("2026-05-12")
    assert DEFAULT.next(day("2027-11-03")) == day("2027-11-08")
    with pytest.raises(CalendarMissing):
        DEFAULT.next(day("2027-12-30"))
    with pytest.raises(ValueError):
        Calendar(frozenset([day("2026-12-10")]), frozenset([day("2026-12-10")]))


def test_aggregate_income_and_daily_opening_tiers_match_independent_published_example():
    tiers = tuple(
        Tier(until=u, rate=v)
        for u, v in [(50000, 0), (100000, ".5"), (500000, "1.5"), (None, "2.5")]
    )
    scale = Scale(progressive=True, tiers=tiers)
    assert scale.annual(D(50000)) == 0
    assert scale.annual(D(100000)) == 250
    assert scale.annual(D(500000)) == 6250
    r = calculate(scenario(days=1), Rules(product="savings", base=scale))
    assert r["income"] == D("51.37")
    assert r["rate"] == D("1.875")
    assert Scale(tiers=tiers).annual(D(1000000)) == 25000
    assert Scale(tiers=tiers).annual(D(100000)) == 500
    with pytest.raises(ValidationError):
        Scale(tiers=tiers[:2])


@pytest.mark.parametrize(
    "method,result",
    [
        ("opening", "470.00"),
        ("minimum", "300.00"),
        ("average", "470.00"),
        ("daily_min", "420.00"),
    ],
)
def test_identical_history_changes_income_by_basis(method, result):
    # Opening 100, 200, 170 thousand. Daily troughs 100, 170, 150 thousand.
    s = scenario(
        start="2026-12-10",
        days=3,
        amount=100000,
        flows=[
            flow(11, 100000),
            flow(12, 30000, "expense"),
            flow(13, 20000, "expense"),
        ],
    )
    r = calculate(s, Rules(product="savings", base=flat("36.5"), method=method))
    assert r["income"] == D(result) and r["closing"] == 150000


def test_promotional_days_end_at_boundary_and_can_be_declined():
    r = Rules(
        product="savings",
        base=flat("3.65"),
        intro=flat("7.3"),
        intro_days=3,
        intro_end="2026-12-31",
        compound=True,
    )
    args = dict(amount=100000, days=3)
    promo = calculate(scenario(**args, promo=True), r)
    assert promo["introEnd"] == day("2026-12-31")
    assert [(p["days"], p["promo"], p["base"]) for p in promo["periods"]] == [
        (2, True, 100000),
        (1, False, 100040),
    ]
    assert promo["income"] == D("50")
    assert calculate(scenario(**args), r)["income"] == D("30")
    assert (
        calculate(
            scenario(**args, promo=True),
            Rules(
                product="savings", base=flat("3.65"), intro=flat("7.3"), intro_days=1
            ),
        )["income"]
        == 40
    )


def test_round_at_payment_not_each_day_or_per_calendar_year():
    s = scenario(days=4, amount=19)
    assert (
        calculate(s, Rules(product="savings", base=flat("3.65"), payment="daily"))[
            "income"
        ]
        == 0
    )
    assert (
        calculate(s, Rules(product="savings", base=flat("3.65"), payment="monthly"))[
            "income"
        ]
        == 0
    )
    assert calculate(s, Rules(product="savings", base=flat("3.65"), payment="end"))[
        "income"
    ] == D("0.01")
    s = scenario(start="2023-12-30", days=3, amount="10000.33")
    for product in ["deposit", "savings"]:
        setting = (
            {"terms": [dict(days=3, rate="13.41")]}
            if product == "deposit"
            else {"base": flat("13.41")}
        )
        result = calculate(
            Scenario(**(s.model_dump() | dict(product=product))),
            Rules(product=product, payment="end", **setting),
        )
        assert result["income"] == exact(1000033, 1341, (1, 365), (2, 366))
        assert [p["yearDays"] for p in result["periods"]] == [365, 366]


def test_deposit_term_and_early_exit_separate_and_paid_once():
    params = dict(
        product="deposit",
        payment="end",
        terms=[
            dict(days=7, rate="13.41"),
            dict(days=30, rate="13.55"),
            dict(days=60, rate="13.84"),
        ],
    )
    contract = Rules(**params, early_rate="0.01", consent=True)
    s = scenario("deposit")
    base = calculate(s, contract)
    assert base["rate"] == D("13.55")
    assert base["income"] == exact(100000000, 1355, (30, 365))
    assert base["proceeds"] == s.amount + base["income"]
    assert base["conditional"] is False and not base["interpolated"]
    early = scenario("deposit", early="2027-01-12")
    assert not calculate(early, Rules(**params))["availableForPlacement"]
    exit = calculate(early, contract)
    assert exit["conditional"] is True and exit["early"] is True
    assert exit["days"] == 14 and exit["income"] == exact(100000000, 1, (14, 365))
    assert calculate(s, contract) == base
    for values in (dict(currency="CNY"), dict(days=61), dict(days=45)):
        assert not calculate(scenario("deposit", **values), contract)[
            "availableForPlacement"
        ]
    between = calculate(scenario("deposit", days=45), Rules(**params, interpolate=True))
    assert between["rate"] == D("13.695") and between["interpolated"]
    assert not calculate(
        scenario("deposit", days=6), Rules(**params, interpolate=True)
    )["availableForPlacement"]


@pytest.mark.parametrize(
    "time,rate",
    [
        ("08:59", None),
        ("09:00", 1327),
        ("16:59", 1327),
        ("17:00", 1184),
        ("19:00", 1184),
        ("19:01", None),
    ],
)
def test_overnight_cutoff_in_moscow_time(time, rate):
    actual = calculate(scenario("overnight", time=time, start="2026-12-25"), wb())
    if rate:
        assert actual["income"] == exact(100000000, rate, (3, 365))
        assert (
            actual["days"] == 3
            and actual["shifted"]
            and actual["returned"] == day("2026-12-28")
        )
    else:
        assert not actual["availableForPlacement"] and actual["income"] is None
        assert actual["nextDay"] == day(
            "2026-12-25" if time == "08:59" else "2026-12-28"
        )


def test_overnight_holiday_boundary_uses_actual_days_and_calendar():
    base = scenario("overnight", start="2026-12-30")
    res = calculate(base, wb(windows=[dict(start="09:00", end="19:00", rate="12.50")]))
    assert res["days"] == 12 and res["returned"] == day("2027-01-11")
    assert res["income"] == exact(100000000, 1250, (12, 365))
    custom = Calendar(opened=frozenset([day("2026-12-31")]))
    assert calculate(base, wb(), custom)["days"] == 1
    for values in (
        dict(start="2026-12-31"),
        dict(start="2027-12-30"),
        dict(amount=50000),
        dict(amount="5000000000.01"),
    ):
        assert not calculate(scenario("overnight", **values), wb())[
            "availableForPlacement"
        ]
    for value in ("50000.01", 5000000000):
        assert calculate(scenario("overnight", amount=value), wb())[
            "availableForPlacement"
        ]


def tax(**k):
    return Rules(
        product="tax",
        transfer="next_workday",
        transfer_at="09:00",
        exclude=("interest", "own", "refund", "credit", "cash"),
        **k,
    )


def test_tax_reserves_eligible_receipts_next_workday_only_and_releases_separately():
    transactions = [flow(25, 10000), flow(25, 5000)]
    transactions.extend(flow(25, 1000, kind) for kind in tax().exclude)
    transactions.extend([flow(28, 300, "release"), flow(29, 3000)])
    s = scenario("tax", amount=0, start="2026-12-25", days=4, flows=transactions)
    result = calculate(s, tax())
    assert (
        result["transferred"] == 900
        and result["released"] == 300
        and result["closing"] == 600
    )
    assert result["available"] == 22400 and result["taxShare"] == 6
    assert result["rate"] is None and result["income"] is None
    assert result["ledger"][0]["excluded"] == 5000
    assert result["ledger"][1]["transfer"] == 900 and result["ledger"][1]["day"] == day(
        "2026-12-28"
    )
    assert result["pending"] == [dict(day=day("2026-12-30"), amount=180)]
    assert not calculate(s, tax(locked=True))["availableForPlacement"]


def test_insufficient_opening_and_nonbusiness_dates_are_explicit():
    s = scenario(
        "tax",
        days=1,
        amount=0,
        flows=[flow(29, 2000), flow(29, 1950, "expense"), flow(30, 6000)],
    )
    r = calculate(s, tax())
    assert r["unfunded"] == 120 and r["transferred"] == 0 and r["available"] == 6050
    assert r["pending"] == [dict(day=day("2027-01-11"), amount=360)]
    for moves in [
        [flow(29, 700, "expense")],
        [flow(31, 200)],
        [flow(29, 100, "release")],
    ]:
        assert not calculate(scenario("tax", amount=0, flows=moves), tax())[
            "availableForPlacement"
        ]


def test_per_receipt_rounding_and_yield_are_independent():
    s = scenario(
        "tax",
        amount=0,
        days=2,
        flows=[flow(29, 10000), flow(29, ".09"), flow(29, ".09")],
    )
    r = calculate(s, Rules(product="tax", transfer="each", base=flat("3.65")))
    assert r["income"] == D("0.12") and r["rate"] == D("3.65")
    assert r["transferred"] == D("600.02") and r["taxShare"] == 6
    assert calculate(s, tax())["transferred"] == D("600.01")
    assert not calculate(s, tax(share_min=7))["availableForPlacement"]


@pytest.mark.parametrize(
    "product,values",
    [
        ("deposit", dict(days=0)),
        ("overnight", dict(days=9)),
        ("savings", dict(share=1)),
        ("tax", dict(share=None)),
        ("savings", dict(amount="NaN")),
        ("savings", dict(amount="1000.777")),
        ("deposit", dict(time="25:34")),
        ("deposit", dict(early="2026-12-28")),
        ("deposit", dict(flows=[flow(30, 100)])),
        ("savings", dict(flows=[flow(28, 250)])),
        ("savings", dict(days=9999)),
        ("savings", dict(verified=True)),
    ],
)
def test_bad_inputs_are_rejected(product, values):
    with pytest.raises(ValidationError):
        scenario(product, **values)


def test_invalid_quote_definitions_rejected():
    for args in [
        dict(product="deposit"),
        dict(product="overnight"),
        dict(product="tax"),
        dict(product="savings", intro=flat(5), base=flat(1)),
        dict(product="savings", base=flat(5), method="minimum", payment="daily"),
        dict(
            product="overnight",
            windows=[
                dict(start="09:00", end="17:00", rate=8),
                dict(start="17:00", end="19:00", rate=5),
            ],
        ),
    ]:
        with pytest.raises(ValidationError):
            Rules(**args)


def test_tax_opening_minimum_late_credit_and_unpaid_fraction_of_month():
    rule = tax(
        base=flat("3.65"),
        method="minimum",
        include_opening=True,
        compound=True,
        forfeit_partial=True,
        delay_business_days=3,
        uncertain_bounds=(100000, 500000, 2000000),
    )
    s = scenario("tax", start="2026-12-01", days=45, reserve=200000, amount=0)
    res = calculate(s, rule)
    assert res["periods"][0]["days"] == 31 and res["periods"][0]["creditBy"] == day(
        "2027-01-13"
    )
    assert res["income"] == 620 and res["closing"] == 200620
    assert res["forfeited"] == [dict(start=day("2027-01-01"), end=day("2027-01-15"))]
    for threshold in (100000, 500000, 2000000):
        ambiguous = calculate(
            scenario("tax", start="2026-12-01", days=30, reserve=threshold), rule
        )
        assert ambiguous["income"] is None and "границ" in ambiguous["incomeIssue"]
    assert calculate(
        scenario("tax", start="2026-12-01", days=30, reserve=200000), rule
    )["credits"] == [dict(day=day("2027-01-13"), amount=620)]
    with pytest.raises(ValidationError):
        scenario("tax", start="2026-12-10", days=20, reserve=1)
