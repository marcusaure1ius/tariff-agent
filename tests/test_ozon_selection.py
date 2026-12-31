from datetime import date, timedelta

import pytest

from app import ozon_selection, placements
from app.savings import Scenario

TODAY = date(2026, 12, 31)
LADDER = (3, 31, 61, 91, 121, 151, 181, 211, 241, 271, 301, 331, 365)
BOOK = dict(
    program="ozon-deposit",
    minimumRub=1000,
    appliesFrom="2026-08-05",
    onClosure="0,03",
    termBands=[
        dict(first=a, last=b - 1, standard="4,9", withOption="3,8")
        for a, b in zip(LADDER[:-1], LADDER[1:], strict=True)
    ],
)


def scenario(**params):
    args = dict(product="deposit", start=TODAY, amount=1000, days=31)
    args.update(params)
    return Scenario(**args)


def result(**params):
    output = placements.public_terms("ozon", "Озон Банк", BOOK, scenario(**params))
    assert "rank" not in output and "income" not in output
    return output["bandSelection"]


@pytest.mark.parametrize("n", range(12))
def test_boundaries_match_the_only_published_row(n):
    first, last = LADDER[n], LADDER[n + 1] - 1
    for day in [first, last]:
        assert result(days=day) == dict(index=n, days=day)


@pytest.mark.parametrize(
    "choice,reason",
    [
        (dict(amount="999.99"), "1 000"),
        (dict(days=2), "364"),
        (dict(days=365), "364"),
        (dict(promo=True), "акции"),
        (dict(early=TODAY + timedelta(days=3)), "0,03%"),
        (dict(currency="CNY"), "подходящего"),
        (dict(start=date(2026, 8, 4)), "подходящего"),
        (dict(product="savings"), "подходящего"),
    ],
)
def test_nonmatching_choices_do_not_highlight_either_price(choice, reason):
    selected = result(**choice)
    assert set(selected) == {"note"} and reason in selected["note"]


def test_do_not_use_other_tables():
    assert ozon_selection.band(BOOK, 30) == dict(index=0, days=30)
    assert "bandSelection" not in placements.public_terms(
        "ozon", "Озон Банк", dict(BOOK, program="ozon-savings"), scenario()
    )
    assert "bandSelection" not in placements.public_terms(
        "alfa", "Альфа-Банк", BOOK, scenario()
    )
    assert "bandSelection" not in BOOK
