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


def cny_doc():
    doc = book("tbank", "deposit", "Учебные ставки в CNY")
    doc.item["url"] = terms.CNY
    for n, (payment, rate) in enumerate(
        [("дату открытия", "2,3"), ("день окончания", "2,5")], 1
    ):
        doc.blocks[f"Стр. {n}"] = "\n".join(
            [
                HEADER,
                "гарантированная ставка составляет: 0,5% годовых",
                "1. Минимальная сумма Вклада 10 000 юаней",
                "2.1. Тип Вклада Неизымаемый и непополняемый",
                *[
                    f"от {x} до {y} дней" + (" " + value + "%") * 4
                    for (x, y), value in zip(
                        terms.CNY_BANDS, ("0,7", "1,25", rate), strict=True
                    )
                ],
                f"Проценты выплачиваются в {payment}.",
                "4. Сумма всех Вкладов в Банке не может превышать — 100 000 000 юаней",
            ]
        )
    return doc


def accept_test_format(monkeypatch, source):
    from hashlib import sha256

    def digest(text):
        if source.url == terms.CNY:
            text = terms.CNY_LINE.sub(r"\1 % % % %", text)
        else:
            text = terms.RATE.sub("%", text)
        return sha256(" ".join(text.split()).encode()).hexdigest()

    monkeypatch.setitem(
        terms.SHAPES, source.url, tuple(digest(p) for p in source.blocks.values())
    )


def test_yuan_two_payouts_do_not_inherit_ruble_dates_or_premium():
    source = cny_doc()
    monthly, end = terms.yuan(source)
    for o, page, rate in [(monthly, 1, "2.3"), (end, 2, "2.5")]:
        assert {x["loc"] for x in o.proof} == {f"Стр. {page}"}
        assert o.quality(NOW)[0] == "undated"
        assert len(o.variant["packages"]) == 4
        assert o.rules.compound == (o is monthly)
        assert calculate(scenario("deposit", days=181), o.rules)["income"] is None

        def place(days, amount=10000):
            s = scenario("deposit", days=days, amount=amount, currency="CNY")
            return calculate(s, o.rules)

        for days in (30, 366):
            assert not place(days)["availableForPlacement"]
        for days in (31, 90, 91, 180, 181, 365):
            assert place(days)["rate"] == D(
                "0.7" if days <= 90 else "1.25" if days <= 180 else rate
            )
        assert place(90, 9999)["income"] is None
        assert place(90, 100000001)["income"] is None


def test_yuan_repricing_must_keep_columns_terms_and_conditions(monkeypatch):
    source = cny_doc()
    accept_test_format(monkeypatch, source)
    page = source.blocks["Стр. 1"]
    source.blocks["Стр. 1"] = page.replace("2,3%", "2,41%")
    assert terms.extract(source)[0].rules.terms[-1].rate == D("2.41")
    for changed in [
        page.replace("2,3%", "2,9%", 1),
        page.replace("0,5%", "0,6%"),
        page.replace("0,7%", "0,3%"),
        page.replace("90 дней", "92 дней"),
        page.replace("10 000", "20 000"),
        page + " новый пункт",
    ]:
        source.blocks["Стр. 1"] = changed
        assert placement_terms.extract([source]) == ([], [source])


def contract_doc(monkeypatch):
    m = book("tbank", "overnight", "Учебные условия")
    m.item["url"] = terms.BUSINESS
    monkeypatch.setattr(terms, "BUSINESS_HASH", m.item["hash"])
    m.blocks.update(
        {
            "Стр. 67": "3.1. Начисление процентов по счёту до дня окончания срока Вклада (включительно).\nИной крайний срок для пополнения счёта может быть установлен Тарифным планом.",
            "Стр. 68": "6.6. Вклад овернайт открывается в Банке на срок 1 (один) рабочий день.\n6.7. Выплата процентов в последний день вместе с суммой Вклада.",
        }
    )
    return m


def test_contract_gives_weekend_maturity_without_promoting_a_rate(monkeypatch):
    tariff = synthetic_overnight()
    accept_test_format(monkeypatch, tariff)
    agreement = contract_doc(monkeypatch)
    for docs in ([tariff, agreement], [agreement, tariff]):
        offers, issues = placement_terms.extract(docs, now=NOW)
        assert not issues and len(offers) == 3
        o = offers[0]
        assert o.sources == (tariff, agreement)
        assert len(o.proof) == 9 and o.as_dict(NOW)["status"] == "undated"
        r = calculate(scenario(start="2027-01-15", time="16:59"), o.rules)
        assert r["days"] == 3 and r["returned"] == date(2027, 1, 18)
        assert r["income"] == D("316.44")
        assert (
            calculate(scenario(start="2027-01-15", time="17:00"), o.rules)["income"]
            is None
        )
        year = calculate(scenario(start="2026-12-30", time="16:30"), o.rules)
        assert year["days"] == 12 and year["returned"] == date(2027, 1, 11)


@pytest.mark.parametrize(
    "failure",
    [
        "missing",
        "expiry",
        "error",
        "changed",
        "scope",
        "duplicate",
        "deferred",
        "incomplete",
    ],
)
def test_weekend_needs_one_current_applicable_business_agreement(monkeypatch, failure):
    tariff = synthetic_overnight()
    accept_test_format(monkeypatch, tariff)
    m = contract_doc(monkeypatch)
    sources = [tariff, m]
    if failure == "missing":
        sources.pop()
    if failure == "expiry":
        m.attempt["at"] = "2026-12-28T10:00:00+03:00"
    if failure == "error":
        m.attempt["state"] = "error"
    if failure == "changed":
        m.item["hash"] = "0" * 64
    if failure == "scope":
        m.topics = ("deposit",)
    if failure == "duplicate":
        sources.append(m)
    if failure == "deferred":
        tariff.attempt["deferredAt"] = NOW.isoformat()
    if failure == "incomplete":
        m.blocks.pop("Стр. 68")
    offers, _ = placement_terms.extract(sources, now=NOW)
    assert len(offers) == 3
    for o in offers:
        assert o.sources == (tariff,)
        r = calculate(scenario(start="2027-01-15", time="16:59"), o.rules)
        assert r["income"] is None and "нерабочий" in r["reason"]
