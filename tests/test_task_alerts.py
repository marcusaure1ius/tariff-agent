"""Turn plain-language limits into a single explicit, reproducible signal."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app import task_signals
from app.task_spec import Condition, interpret

NOW = 1798632400


@pytest.mark.parametrize(
    "text,kind,bank,limit",
    [
        (
            "Сравни депозиты Альфы и ВТБ. Сообщи, если ставка ВТБ опустится ниже 10,5%.",
            "rate_below",
            "vtb",
            "10.5",
        ),
        (
            "Сравни депозиты ВТБ и Альфы, уведомляй, когда ставка превысит 8% у ВТБ",
            "rate_above",
            "vtb",
            "8",
        ),
        (
            "Сравни овернайт Альфы, Сбера, ВТБ и ПСБ, сообщи, если ВТБ выйдет из тройки.",
            "rank",
            "vtb",
            "3",
        ),
        ("Уведоми, если Альфа войдёт в тройку по овернайту", "rank_enter", "alfa", "3"),
        (
            "Сообщай, когда ВТБ попадет в топ-4 по доходу от депозитов у основных конкурентов",
            "rank_enter",
            "vtb",
            "4",
        ),
        (
            "Следи за ставкой Сбера по депозиту не ниже 10%",
            "rate_at_least",
            "sber",
            "10",
        ),
        (
            "Уведомляй, если ставка ВТБ по депозиту не больше 10,25 процента",
            "rate_at_most",
            "vtb",
            "10.25",
        ),
        (
            "Уведомляй, если ставка ВТБ по депозиту не меньше 8,005 процентов",
            "rate_at_least",
            "vtb",
            "8.005",
        ),
        (
            "Уведомляй, если ставка ВТБ по депозиту не превысит 10 процентов",
            "rate_at_most",
            "vtb",
            "10",
        ),
        (
            "Сравни депозиты Альфы и Т-Банка, скажи, если ставка Т-Банка станет выше 7.45%",
            "rate_above",
            "tbank",
            "7.45",
        ),
        (
            "Следи за овернайтом, если ПСБ перестанет входить в пятёрку",
            "rank",
            "psb",
            "5",
        ),
    ],
)
def test_target_is_in_the_condition_not_first_in_registry(text, kind, bank, limit):
    spec = interpret(text, NOW)
    assert spec.condition == Condition(kind=kind, bank=bank, threshold=Decimal(limit))
    request = next(spec.requests(NOW))
    assert request.readers == ["placement"]
    assert bank in request.banks or request.market
    if "основных конкурентов" in text:
        assert spec.banks == ["alfa", "sber", "tbank", "tochka", "vtb", "psb"]
    if "Альфы и ВТБ" in text:
        assert request.banks == ["alfa", "vtb"]


@pytest.mark.parametrize(
    "question",
    [
        "Сравни депозиты ВТБ и Сбера. Сообщи, если ставка ниже 10%.",
        "Следи за ставкой ВТБ и Сбера по депозиту ниже 10%.",
        "Сравни овернайт ВТБ, Сбера и Альфы, сообщи, если ВТБ выпадет из тройки.",
        "Сообщи, если по депозиту ВТБ ставка станет больше 8% или меньше 4%.",
        "Уведоми, если ВТБ не войдёт в тройку по депозитам.",
        "Сообщи, если по депозиту ВТБ ставка не станет выше 8%.",
        "Уведоми, если по овернайту банк выпадет из тройки.",
        "Следи за топ-3 банков по ставкам овернайт.",
        "Уведоми, если по депозиту Сбера ставка больше 9% включительно.",
        "Уведоми, если ВТБ по депозитам войдёт в топ-20.",
        "Уведоми, если ставка ВТБ по депозиту выше 10% или 12%.",
        "Уведоми, если ставка ВТБ по депозиту не выше 10 процентных пунктов.",
        "Уведоми, если по депозиту ВТБ ставка упала на 5%.",
        "Уведоми, если по депозиту ВТБ ставка выше 0,12345%.",
    ],
)
def test_unclear_condition_never_guesses_a_bank_or_direction(question):
    task = interpret(question, NOW)
    assert task.condition.kind == "changed"
    assert task.condition.bank is None


def test_portfolio_uses_expense_rank_in_both_directions():
    spec = interpret(
        "Каждое утро сравни индекс РКО, сообщи, если ВТБ вернётся в топ-5", NOW
    )
    req = next(spec.requests(NOW))
    assert req.market and req.portfolio and "placement" not in req.readers
    assert spec.condition.kind == "rank_enter" and spec.condition.bank == "vtb"
    for change in [
        dict(bank="alfa", threshold="2.5"),
        dict(bank="alfa", threshold=20),
        dict(threshold=3),
    ]:
        with pytest.raises(ValidationError):
            Condition(kind="rank_enter", **change)


def reading(
    bank,
    key,
    value,
    *,
    group="cohort",
    source="https://example.org/data",
    tool="placement",
):
    return [
        {
            "tool": tool,
            "measurements": {
                bank: {key: value, key + "Source": source, "cohort": group}
            },
        }
    ]


@pytest.mark.parametrize(
    "kind,values,expected",
    [
        (
            "rate_above",
            ["9.9", "10", "10.01", "10.02", "9.9", "10.1"],
            [0, 0, 1, 0, 0, 1],
        ),
        (
            "rate_at_least",
            ["9.9", "10", "10.01", "10", "9.99", "10"],
            [0, 1, 0, 0, 0, 1],
        ),
        ("rate_at_most", ["10.1", "10", "9.9", "10", "10.1", "10"], [0, 1, 0, 0, 0, 1]),
        ("rate_below", ["10.1", "10", "9.9", "9.8", "10", "9.9"], [0, 0, 1, 0, 0, 1]),
        ("rank_enter", [11, 10, 8, 10, 11, 9], [0, 1, 0, 0, 0, 1]),
        ("rank", [8, 10, 11, 12, 10, 11], [0, 0, 1, 0, 0, 1]),
    ],
)
def test_crossings_use_exact_decimals_and_only_alert_once(kind, values, expected):
    cond = Condition(bank="vtb", threshold=10, kind=kind)
    old = None
    key = "rank" if kind.startswith("rank") else "rate"
    for value, alert in zip(values, expected, strict=True):
        old, hit, message, gap = task_signals.evaluate(
            cond, old, reading("vtb", key, value)
        )
        assert not gap and hit == alert
        if hit:
            assert "ВТБ" in message
            if kind == "rank_enter":
                assert "вошёл в топ-10" in message
        assert task_signals.evaluate(cond, old, reading("alfa", key, value))[3]


def test_rank_entry_requires_source_cohort_and_consistent_basis():
    cond = Condition(bank="vtb", threshold=3, kind="rank_enter")
    old = {"value": "4", "cohort": "old"}
    for missing in [dict(source=""), dict(group="")]:
        stamp, hit, _, gap = task_signals.evaluate(
            cond, old, reading("vtb", "rank", 2, **missing)
        )
        assert stamp == old and not hit and gap
    _, hit, _, gap = task_signals.evaluate(cond, old, reading("vtb", "rank", 2))
    assert not hit and not gap
    _, hit, message, gap = task_signals.evaluate(
        cond, old, reading("vtb", "rank", 3, group="old", tool="indices")
    )
    assert hit and not gap and "РКО" in message
