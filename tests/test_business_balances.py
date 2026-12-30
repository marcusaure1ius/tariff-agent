"""Boundary calculations for source-backed scenarios without an effective date."""

from datetime import date
from decimal import Decimal as D

import pytest
from pydantic import ValidationError
from test_placements import NOW, book

from app import business_balances as balances
from app import placement_terms
from app.savings import Rules, Scale, Scenario, calculate


def grid(page):
    return page.blocks["На сайте банка"]


def page(bank, product, url, body):
    doc = book(bank, product, body)
    doc.kind = "page"
    doc.item["url"] = url
    doc.__dict__["blocks"] = {"На сайте банка": body}
    return doc


def agreement_pair():
    docs = []
    for url, digest in balances.UBRR.items():
        m = book("ubrr", "savings")
        m.item.update(url=url, hash=digest)
        m.__dict__["blocks"] = {
            "Стр. 1": """свыше 500 000 до 1 000 000 включительно 3,65
свыше 1 000 000 до 2 000 000 включительно 4,00
свыше 2 000 000 до 3 000 000 включительно 4,20
свыше 3 000 000 до 5 000 000 включительно 4,40
свыше 5 000 000 5,00
исходя из остатка денежных средств на начало каждого дня действия Договора.
Уплата процентов производится на расчетный счет Клиента № ежемесячно в течение пяти банковских дней по
истечении расчетного периода"""
        }
        docs.append(m)
    home = page(
        "ubrr",
        "savings",
        balances.UBRR_SOURCE,
        """500 тыс.-1 млн ₽ 3,65%
1-2 млн ₽ 4,00%
2-3 млн ₽ 4,20%
3-5 млн ₽ 4,40%
свыше 5 млн ₽ 5,00%
Данные условия применяются для клиентов, подключивших пакет услуг «Бизнес-Класс» / «Премиум-Класс».
Для предоставления услуги необходимо заключение Дополнительного соглашения к договору банковского счёта/договору комплексного банковского обслуживания""",
    )
    return [home, *docs]


def test_both_agreements_and_exact_scope_are_required():
    group = agreement_pair()
    offers, issues = placement_terms.extract(group)
    assert not issues
    (item,) = offers
    assert len(item.sources) == 3 and item.quality(NOW)[0] == "undated"
    assert item.variant["packages"] == ["Бизнес-Класс", "Премиум-Класс"]

    def forecast(amount, flows=()):
        return calculate(
            Scenario(
                product="savings",
                start="2027-02-01",
                amount=amount,
                days=2,
                flows=flows,
            ),
            item.rules,
        )

    assert forecast(500000)["income"] is None
    assert forecast(1000000)["income"] == 200
    assert forecast(1000001)["rateHigh"] == 4
    assert forecast(5000001)["rateLow"] == 5
    assert (
        forecast(550000, [dict(kind="expense", amount=50000, day="2027-02-02")])[
            "income"
        ]
        is None
    )
    with pytest.raises(ValidationError):
        Scale(above=2000, progressive=True, tiers=[dict(rate=4)])
    for missing in (0, 1, 2):
        assert placement_terms.extract(group[:missing] + group[missing + 1 :])[0] == []
    group[0].blocks["На сайте банка"] = grid(group[0]).replace("5,00%", "7,00%")
    assert not placement_terms.extract(group)[0]
    with pytest.raises(ValueError, match="разные"):
        balances.ubrr(group[:1], group[1:])


def test_reserve_has_no_implicit_zero_yield_and_never_invents_rules_for_credit():
    doc = page(
        "tbank",
        "tax",
        balances.PAGES["tbank"],
        """Бизнес-копилка
Автоматические накопления на любые цели: налоги, аренду, зарплату и другие
С каждого поступления
Деньги с любого дохода.
Вы определяете процент, который комфортно откладывать
Процент откладывается с поступлений от клиентов, интернет-эквайринга , процентов с депозита — любого дохода
Забрать деньги — когда угодно""",
    )
    [item], issues = placement_terms.extract([doc])
    assert not issues and not item.as_dict(NOW)["verified"]

    def reserve(kind):
        day = date(2027, 1, 20)
        return calculate(
            Scenario(
                product="tax",
                start=day,
                amount=0,
                days=2,
                share=6,
                flows=[dict(day=day, kind=kind, amount="100000.01")],
            ),
            item.rules,
        )

    for kind in ("sales", "interest"):
        out = reserve(kind)
        assert (
            out["income"] is None
            and out["transferred"] == 6000
            and out["available"] == D("94000.01")
        )
    for kind in ("credit", "cash", "own", "refund"):
        assert reserve(kind)["availableForPlacement"] is False
    with pytest.raises(ValidationError):
        Rules(product="tax", transfer="each", exclude=["own"], unclear_receipts=["own"])
    doc.blocks["На сайте банка"] = grid(doc).replace("С каждого", "С отдельного")
    assert not placement_terms.extract([doc])[0]
