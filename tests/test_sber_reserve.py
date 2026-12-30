"""The savings account and the tax goal use the same PDF, with distinct dates."""

from datetime import date
from decimal import Decimal as D

import pytest
from test_business_balances import page
from test_placements import NOW, book

from app import business_balances as balances
from app import placement_terms as terms
from app import placements
from app.savings import Scenario, calculate

DOCUMENT = """Действуют с 10.04.2026
Процентная ставка 7 (семь) % годовых
ежедневный входящий остаток на счете по вкладу
выплачиваются ежемесячно путем зачисления на Счет (капитализируются)
фактическое количество календарных дней в году (365 или 366 дней)"""
SERVICE = """Счёт-копилка для предпринимателей
Учитывается минимальная сумма остатка в течение дня.
автопополнение от 1% с каждого поступления
Минимум 1% от входящих операций.
Выводите средства без комиссии в любое время
Напрямую оплатить налоги или перевести деньги контрагенту со счёта-копилки не получится.
В редких случаях может потребоваться до одного рабочего дня.
Проценты начисляются на ежедневный остаток в первый рабочий день месяца за предыдущий месяц.
Счёт в рублях может открыть физлицо, занимающееся частной практикой, ИП и юрлицо — резидент РФ."""


def pair(body=SERVICE):
    pdf = book(text=DOCUMENT)
    pdf.item["hash"] = terms.SBER
    home = page("sber", "tax", balances.MONEYBOX, body)
    pdf.topics = home.topics = ("savings", "tax")
    for m in (pdf, home):
        m.attempt["url"] = m.url
    return pdf, home


def both():
    matched, errors = terms.extract(pair(), now=NOW)
    assert not errors
    assert [o.code for o in matched] == ["sber-demand", "sber-reserve"]
    return matched


def scenario(product="tax", share=6, kind="sales", release=0):
    tax = product == "tax"
    flows = [dict(day="2026-12-30", kind=kind, amount=100000)] if tax else []
    if release:
        flows.append(
            dict(day="2026-12-31", kind="release" if tax else "expense", amount=release)
        )
    return Scenario(
        product=product,
        amount=0 if tax else 6000,
        share=share if tax else None,
        start=NOW.date(),
        days=1,
        flows=flows,
    )


def test_book_has_priority_and_does_not_supply_an_effective_date_for_a_service():
    demand, reserve = both()
    assert reserve.rate_from == demand.start == date(2026, 4, 10)
    assert not reserve.start and not reserve.applies(date(2026, 4, 9))
    assert list(terms.points([reserve])) == []
    assert reserve.quality(NOW)[0] == "undated"
    assert demand.quality(NOW)[0] == "verified"
    assert [r["product"] for r in terms.current_facts([reserve, demand], [], NOW)] == [
        "savings"
    ]
    assert reserve.balance_difference == demand.balance_difference
    assert [p["kind"] for p in demand.balance_difference] == ["book", "page"]
    assert [p["quote"] for p in demand.balance_difference] == [
        DOCUMENT.splitlines()[2],
        SERVICE.splitlines()[1],
    ]
    assert "налоги" in " ".join(p["quote"] for p in reserve.proof)
    assert reserve.rules.share_min == 1
    assert reserve.rules.method == demand.rules.method == "opening"


@pytest.mark.parametrize("product", ["tax", "savings"])
@pytest.mark.parametrize(
    "release,alternative", [(4000, "0.38"), (0, "1.15"), (6000, "0")]
)
def test_withdrawal_changes_the_illustration_only(product, release, alternative):
    demand, reserve = both()
    o = reserve if product == "tax" else demand
    query = placements.Comparison(scenario=scenario(product, release=release))
    row = placements.evaluate(o, [o], False, [], query, NOW, "verified")
    assert row["offer"]["comparable"] == (product == "savings")
    assert row["result"]["income"] == D("1.15")
    assert row["balanceEffect"] == dict(
        opening=D("1.15"),
        dailyMinimum=D(alternative),
        difference=D("1.15") - D(alternative),
    )
    if product == "tax":
        assert row["result"]["available"] == 94000 + release
        assert row["result"]["transferred"] == 6000
        assert "1,15" in row["insight"]["summary"]
        assert "рабочего дня" in row["insight"]["action"]


@pytest.mark.parametrize("source", ["credit", "own", "refund", "cash", "interest"])
def test_unconfirmed_receipt_types_do_not_get_automatic_transfers(source):
    _, reserve = both()
    query = placements.Comparison(scenario=scenario(kind=source))
    row = placements.evaluate(reserve, [reserve], False, [], query, NOW, "verified")
    assert not row["result"]["availableForPlacement"]
    assert row["balanceEffect"] is None


def test_exact_minimum_and_overdraft():
    _, o = both()
    assert calculate(scenario(share=1), o.rules)["transferred"] == 1000
    assert not calculate(scenario(share="0.99"), o.rules)["availableForPlacement"]
    assert not calculate(scenario(release="6000.01"), o.rules)["availableForPlacement"]


@pytest.mark.parametrize(
    "fault",
    [
        "inactive",
        "duplicate",
        "unread",
        "stale",
        "error",
        "deferred",
        "wrong-topic",
        "other-page",
        "missing",
        "other-book",
    ],
)
def test_never_join_unrelated_or_unavailable_service_to_an_active_contract(fault):
    pdf, home = pair()
    files = [home, pdf]
    if fault == "inactive":
        home.item["active"] = False
    elif fault == "duplicate":
        files.append(pair()[1])
    elif fault == "unread":
        home.item["clipped"] = True
    elif fault == "stale":
        home.attempt["at"] = "2026-12-02T14:00:00+03:00"
    elif fault == "error":
        home.attempt["state"] = "error"
    elif fault == "deferred":
        home.attempt["deferredAt"] = NOW.isoformat()
    elif fault == "wrong-topic":
        pdf.topics = ("savings",)
    elif fault == "other-page":
        home.item["url"] += "?different"
    elif fault == "missing":
        files = [pdf]
    else:
        pdf.item["hash"] = "a" * 64
    matches, errors = terms.extract(files, now=NOW)
    assert not errors
    if fault == "other-book":
        assert not matches
    else:
        assert [o.code for o in matches] == ["sber-demand"]
        assert matches[0].quality(NOW)[0] == "verified"
        if fault != "wrong-topic":
            assert not matches[0].balance_difference


@pytest.mark.parametrize(
    "changed", ["Минимум 1%", "минимальная сумма", "Напрямую оплатить"]
)
def test_changed_wording_leaves_the_deposit_alone(changed):
    pdf, home = pair(SERVICE.replace(changed, "Изменено"))
    matches, errors = terms.extract([pdf, home], now=NOW)
    assert [o.code for o in matches] == ["sber-demand"] and errors == [home]
    assert not terms.conflicts(matches[0], errors)
    assert bool(matches[0].balance_difference) == (changed != "минимальная сумма")


@pytest.mark.parametrize(
    "issue", ["redirect", "future", "other-region", "old-page", "ocr"]
)
def test_reject_incorrect_scope_and_timestamp_for_cross_source_calculations(issue):
    pdf, home = pair()
    if issue == "redirect":
        home.item.update(source=balances.MONEYBOX, url="https://www.sberbank.ru/other")
    elif issue == "future":
        home.attempt["at"] = "2026-12-31T09:00:00+03:00"
    elif issue == "other-region":
        home.item["profile"] = dict(region="Москва")
    elif issue == "old-page":
        home.item["last"] = "2026-12-28T09:00:00+03:00"
    else:
        pdf.item["ocr"] = True
    [o], errors = terms.extract([pdf, home], now=NOW)
    assert not errors and not o.balance_difference and o.code == "sber-demand"
