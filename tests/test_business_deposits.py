"""Package boundaries and financial arithmetic use synthetic rates throughout."""

from datetime import date
from decimal import Decimal as D

import pytest
from pydantic import ValidationError
from test_placements import NOW, book

from app import business_deposits as terms
from app import placement_terms
from app.savings import Rules, Scenario, Unavailable, calculate, term_rate

HEADER = "Простой Продвинутый Профессиональный Профессиональный с подключенным пакетом «Премиум»"
FLOOR = "Минимальная гарантированная ставка составляет: 5,00% годовых"
CUTOFF = "1. Ставка по Вкладу овернайт, годовых: – 7,70% 7,90% 8,45%"


def synthetic_overnight():
    doc = book("tbank", "overnight", "Учебное предложение")
    doc.item["url"] = terms.OVERNIGHT
    doc.__dict__["blocks"] = {
        "Стр. 1": "\n".join(
            [
                HEADER,
                FLOOR,
                CUTOFF,
                "2. Крайний срок для внесения, время размещения средств",
                "3. Минимальная сумма Вклада овернайт – учебные минимумы",
                "4. Максимальная сумма Вклада овернайт – учебные максимумы",
            ]
        )
    }
    return doc


def demo_terms(days):
    return f"от {days[0]} до {days[1]} дней 7,10% 7,10% 7,10% 8,00%"


def synthetic_classic():
    doc = book("tbank", "deposit", "Учебный депозит")
    doc.item["url"] = terms.CLASSIC
    p = {}
    for first in [1, 3]:
        text = [HEADER, "1. Минимальная сумма Вклада 100 000 руб.", FLOOR]
        for n in range(1, 5):
            text.append(f"2.{n}. Тип Вклада учебный {n} для проверки")
            text.extend([demo_terms(days) for days in terms.BANDS])
            if n == 3:
                p[f"Стр. {first}"] = "\n".join(text)
                text = [HEADER]
        text += [
            "4. Сумма всех Вкладов по договору.",
            "Проценты выплачиваются в день контрольной выплаты.",
            "При досрочном и/или частичном изъятии применяется ставка 0,02% на сумму изъятия.",
            "Минимальная сумма частичного изъятия 15 000 руб.",
        ]
        p[f"Стр. {first + 1}"] = "\n".join(text)
    doc.__dict__["blocks"] = p
    return doc


def scenario(product="overnight", **values):
    return Scenario(
        **(dict(product=product, start="2026-12-29", days=1, amount=500000) | values)
    )


def test_overnight_never_chooses_a_higher_package_on_behalf_of_customer():
    source = synthetic_overnight()
    first, pro, premium = terms.overnight(source)
    assert all("Простой" not in v.variant["packages"] for v in (first, pro, premium))
    assert [v.variant["automatic"] for v in (first, pro, premium)] == [
        False,
        False,
        True,
    ]
    assert [v.quality(NOW)[0] for v in (first, pro, premium)] == ["undated"] * 3
    for offer, rate, amount, last, next_time in [
        (first, "7.70", 100000, "16:59", "17:00"),
        (pro, "7.90", 500000, "20:59", "21:00"),
        (premium, "8.45", 500000, "20:59", "21:00"),
    ]:

        def check(n, clock, v=offer):
            return calculate(scenario(amount=n, time=clock), v.rules)

        assert check(amount, last)["rate"] == D(rate)
        assert check(amount - 1, last)["income"] is None
        assert check(amount, next_time)["income"] is None
        assert check(500000000, last)["availableForPlacement"]
        assert check(500000001, last)["income"] is None
        result = calculate(scenario(start="2026-12-30"), offer.rules)
        assert not result["availableForPlacement"] and "нерабочий" in result["reason"]
        assert all(p["quote"] in source.blocks[p["loc"]] for p in offer.proof)


def test_classic_plan_column_and_term_band_are_independent():
    source = synthetic_classic()
    offers = terms.classic(source)
    assert len(offers) == len({item.code for item in offers}) == 16
    assert len({item.variant["label"] for item in offers}) == 8
    for item in offers:
        v = item.variant
        assert len(v["packages"]) in {1, 3}
        assert item.rules.payout_anniversary is (v["payment"] == "monthly")
        assert item.rules.early_rate == (D("0.02") if v["withdrawal"] else None)
        assert item.start is None and not item.as_dict(NOW)["verified"]
        for length in (2, 6, 7, 30, 31, 90, 91, 180, 181, 365, 366, 730):
            assert term_rate(item.rules, length) == (
                D("7.1" if len(v["packages"]) == 3 else "8"),
                False,
            )
        with pytest.raises(Unavailable):
            term_rate(item.rules, 1)
        assert all(p["quote"] in source.blocks[p["loc"]] for p in item.proof)


@pytest.mark.parametrize("change", ["4,00%", "7,15%", "9,00% 7,10%", "от 3 до 6 дней"])
def test_classic_cannot_publish_a_broken_grid_or_merge_different_rates(change):
    source = synthetic_classic()
    key = "Стр. 1"
    old = "от 2 до 6 дней" if change.startswith("от") else "7,10%"
    source.blocks[key] = source.blocks[key].replace(old, change, 1)
    with pytest.raises(ValueError):
        terms.classic(source)


def test_new_clause_or_column_order_invalidates_reviewed_text(monkeypatch):
    import hashlib

    doc = synthetic_overnight()
    original = doc.blocks["Стр. 1"]
    fingerprint = hashlib.sha256(
        terms.RATE.sub("%", " ".join(original.split())).encode()
    ).hexdigest()
    monkeypatch.setitem(terms.SHAPES, terms.OVERNIGHT, (fingerprint,))
    doc.blocks["Стр. 1"] = original.replace("8,45%", "8,50%")
    offers, issues = placement_terms.extract([doc])
    assert len(offers) == 3 and not issues
    assert offers[2].rules.windows[0].rate == D("8.50")
    for bad in [
        original.replace("Продвинутый", "Новый"),
        original + " кроме выходных",
        original.replace("8,45%", "1,45%"),
    ]:
        doc.blocks["Стр. 1"] = bad
        assert placement_terms.extract([doc]) == ([], [doc])


def test_anniversary_does_not_capitalize_on_intervening_month_end():
    rates = [dict(from_days=2, days=365, rate="36.50")]
    rule = Rules(
        product="deposit",
        terms=rates,
        compound=True,
        payment="monthly",
        payout_anniversary=True,
    )
    result = calculate(
        scenario("deposit", start="2027-01-30", amount=100000, days=60), rule
    )
    assert [p["end"] for p in result["periods"]] == [
        date(2027, 2, 28),
        date(2027, 3, 30),
        date(2027, 3, 31),
    ]
    assert [p["paid"] for p in result["periods"]] == [D("2900"), D("3087"), D("105.99")]
    assert result["income"] == D("6092.99")
    shorter = calculate(
        scenario("deposit", start="2027-01-30", amount=100000, days=15), rule
    )
    assert len(shorter["periods"]) == 1 and shorter["income"] == D("1500")


def test_term_boundaries_missing_days_and_interpolation_are_mutually_exclusive():
    rules = dict(
        product="deposit",
        terms=[dict(from_days=2, days=6, rate=7), dict(from_days=9, days=30, rate=8)],
    )
    rule = Rules(**rules)
    with pytest.raises(Unavailable):
        term_rate(rule, 8)
    with pytest.raises(ValidationError):
        Rules(**rules, interpolate=True)
    rules["terms"][1]["from_days"] = 6
    with pytest.raises(ValidationError):
        Rules(**rules)
