"""A deposit balance is not a receipt for a tax account."""

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError
from test_assignments import at
from test_balance_answers import LOCAL_CLOCK, state
from test_balance_answers import local as local

from app import research_plan, research_tools
from app.savings import Rules, calculate
from app.task_spec import Task

WHEN = at("2026-12-31 21:30")
FLOW = dict(offset=0, kind="sales", amount="120000.25")
TERMS = dict(
    days=10,
    amount=0,
    share="6",
    tax_flows=[FLOW, dict(offset=3, kind="expense", amount=90000)],
)


def task(**kwargs):
    return Task(
        **(
            dict(
                title="Выручка",
                goal="Резерв на налоги",
                banks=["tbank"],
                products=["tax"],
                terms=TERMS,
                when=dict(kind="weekly", days=[0]),
            )
            | kwargs
        )
    )


def test_recurring_flows_move_with_scenario_start_in_local_zone():
    t = task(when=dict(kind="weekly", zone="Asia/Novosibirsk"))
    day = next(t.requests(WHEN)).scenario
    assert day.start == date(2027, 1, 1)
    assert [(x.day, x.kind) for x in day.flows] == [
        (date(2027, 1, 1), "sales"),
        (date(2027, 1, 4), "expense"),
    ]
    assert day.flows[0].amount == Decimal("120000.25")
    result = calculate(day, Rules(product="tax", transfer="each"))
    assert result["transferred"] == Decimal("7200.02")
    assert result["income"] is None and result["available"] == Decimal("22800.23")
    t = Task.model_validate_json(t.model_dump_json())
    later = next(t.requests(WHEN + 7 * 86400)).scenario
    assert [x.day for x in later.flows] == [date(2027, 1, 8), date(2027, 1, 11)]


def test_flow_array_preserves_user_order_and_rounds_individual_transfers():
    t = task(
        terms=TERMS
        | dict(
            amount=2300,
            start="2026-12-01",
            tax_flows=[
                dict(kind="sales", amount="0.09"),
                dict(kind="sales", amount="0.09"),
                dict(kind="release", amount="0.01"),
                dict(kind="expense", amount=500, offset=10),
            ],
        )
    )
    s = next(t.requests(WHEN)).scenario
    assert s.start == date(2026, 12, 1)
    assert s.flows[-1].day == s.end
    r = calculate(s, Rules(product="tax", transfer="each"))
    assert r["transferred"] == Decimal("0.02") and r["released"] == Decimal("0.01")
    assert r["closing"] == Decimal("0.01")
    assert r["available"] == Decimal("1800.17")


@pytest.mark.parametrize("kind", ["refund", "own", "credit", "interest", "cash"])
def test_excluded_and_uncertain_income_sources_remain_distinct(kind):
    s = next(
        task(terms=TERMS | dict(tax_flows=[FLOW, dict(FLOW, kind=kind)])).requests(WHEN)
    ).scenario
    r = calculate(s, Rules(product="tax", transfer="each", exclude=(kind,)))
    assert r["transferred"] == Decimal("7200.02")
    uncertain = calculate(
        s, Rules(product="tax", transfer="each", unclear_receipts=(kind,))
    )
    assert (
        not uncertain["availableForPlacement"] and "не указано" in uncertain["reason"]
    )
    assert "transferred" not in uncertain and uncertain["income"] is None


def test_legacy_task_does_not_turn_existing_balance_into_revenue():
    spec = task(terms=dict(amount=100000, share=6))
    s = next(spec.requests(WHEN)).scenario
    assert not s.flows
    assert calculate(s, Rules(product="tax", transfer="each"))["transferred"] == 0


def test_no_tax_movements_in_other_products():
    t = task(
        products=["tax", "overnight", "savings", "deposit"],
        terms=TERMS | dict(amount=1000),
    )
    scenarios = [r.scenario for r in t.requests(WHEN)]
    assert [len(s.flows) for s in scenarios] == [2, 0, 0, 0]
    assert [s.share for s in scenarios] == [6, None, None, None]


@pytest.mark.parametrize(
    "opts",
    [
        dict(products=[]),
        dict(products=["deposit"]),
        dict(products=["tax", "deposit"]),
        dict(sources=["news"]),
        dict(sources=["sites"]),
        dict(sources=["coverage"]),
        dict(terms={"amount": 0}),
        dict(terms=TERMS | dict(tax_flows=[FLOW] * 367)),
        *[
            dict(terms=TERMS | dict(tax_flows=[FLOW | bad]))
            for bad in [
                dict(offset=True),
                dict(offset="2"),
                dict(offset=-1),
                dict(offset=11),
                dict(amount=0),
                dict(amount="1.005"),
                dict(amount=-20),
                dict(amount="NaN"),
                dict(day="2026-12-31"),
                dict(kind="deposit"),
                dict(kind="bank_fee"),
            ]
        ],
    ],
)
def test_invalid_movements_are_not_silently_lost(opts):
    with pytest.raises(ValidationError):
        task(**opts)


@pytest.mark.parametrize("with_flows", [True, False])
def test_local_research_uses_the_real_scenario_and_marks_estimates(local, with_flows):
    local(state(when=LOCAL_CLOCK))
    t = task(terms=TERMS if with_flows else dict(amount=100000))
    req = next(t.requests(int(LOCAL_CLOCK.timestamp())))
    if with_flows:
        assert req.readers == ["placement"]
    resp = research_tools.execute(
        research_plan.read_request(req, {"product": "tax"}, "placement")
    )
    assert not resp["example"]
    assert len(resp["scenario"]["flows"]) == (2 if with_flows else 0)
    assert len(resp["items"]) == 1
    item = resp["items"][0]
    assert item["kind"] == "estimate" and not item["comparable"]
    assert item["rate"] is item["income"] is item["rank"] is None
    if with_flows:
        assert (
            "При доле 6% в резерв поступит 7 200,02 ₽" in item["text"]
            and "22 800,23 ₽" in item["text"]
        )
    else:
        assert "Начальный остаток не создаёт отчислений" in item["text"]
        assert "в резерв поступит" not in item["text"]
