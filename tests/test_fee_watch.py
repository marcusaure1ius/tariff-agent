"""Price changes must cross the specified limit within the exact same RKO scope."""

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app import fee_watch, research_plan, research_tools, task_signals
from app.task_spec import Condition, Task, interpret

DAY = date(2026, 12, 30)
BANKS = {"vtb": ("ВТБ", []), "alfa": ("Альфа-Банк", [])}
BASE = "Сообщи, если комиссия за перевод физическому лицу в ВТБ превысит "


def rule(kind="fee_above", service="person", threshold="0.2", plan=""):
    return Condition(
        kind=kind, fee=dict(service=service, plan=plan), threshold=threshold
    )


def price(amount, **extra):
    return (
        dict(
            approved=True,
            sourceType="book",
            plan="Старт",
            bank="vtb",
            unit="%",
            period="операция",
            segment="ИП",
            service="person",
            currency="RUB",
            region="Москва",
            variant="Стандарт",
            start="2026-12-01",
            source="https://example.org/edition.pdf",
            quote="Переводы физлицам",
            loc="Пункт 4.2",
            amount=amount,
        )
        | extra
    )


def observation(c, rows, baseline=None, banks=("vtb",)):
    step = fee_watch.read(c.fee, banks, rows, BANKS, DAY, research_tools.cite)
    return task_signals.evaluate(c, baseline, [dict(step, tool="rates")])


@pytest.mark.parametrize(
    "text,service,kind,amount",
    [
        (BASE + "0,2%", "person", "fee_above", "0.2"),
        (BASE + "2 процента", "person", "fee_above", "2"),
        (
            "Если комиссия за снятие наличных выше 1,4%, сообщи мне, если это условие сработало",
            "withdraw",
            "fee_above",
            "1.4",
        ),
        (
            "Каждое утро в 08:40 уведомляй, если комиссия за внесение наличных ниже 0,05%",
            "cash",
            "fee_below",
            "0.05",
        ),
        (
            "Уведоми, если платёж в другой банк сверх лимита дороже 49 руб.",
            "payment",
            "fee_above",
            "49",
        ),
        (
            "Сообщи, если ведение счёта станет дешевле 1 200 ₽",
            "monthly",
            "fee_below",
            "1200",
        ),
        (
            "Отслеживай стоимость открытия счёта, если выше 0 рублей",
            "opening",
            "fee_above",
            "0",
        ),
        ("Сообщи, если комиссия за перевод себе превысит 3%", "own", "fee_above", "3"),
        ("Следи за СБП, если комиссия выше 0,4%", "sbp", "fee_above", "0.4"),
        (
            "Уведоми, если комиссия за интернет-эквайринг выше 2%",
            "online",
            "fee_above",
            "2",
        ),
        (
            "Уведоми, если торговый эквайринг станет дешевле 1,5%",
            "acquiring",
            "fee_below",
            "1.5",
        ),
        (
            "Сообщи, если СМС-оповещения по счёту дороже 100 рублей",
            "notifications",
            "fee_above",
            "100",
        ),
    ],
)
def test_draft_and_execution_have_same_service(text, service, kind, amount):
    task = interpret(text, 1800000000)
    assert task.condition.fee.service == service and task.condition.kind == kind
    assert task.condition.threshold == Decimal(amount) and task.products == ["rko"]
    req = next(task.requests(1800000000))
    state = research_plan.prepare(req, None)
    assert state["plan"] == state["forced"] == ["rates"]
    assert research_plan.read_request(req, state, "rates").fee == task.condition.fee
    assert research_plan.read_request(req, state, "news").fee is None
    assert req.market == (not task.banks)


def test_plan_quote_and_exact_match_and_two_banks():
    task = interpret(
        "Сообщи, если ведение счёта у ВТБ и Альфа-Банка по тарифу «Для бизнеса» превысит 799 рублей.",
        1800000000,
    )
    assert set(task.banks) == set(BANKS)
    assert task.condition.fee.plan == "Для бизнеса"
    quoted = price(
        999, plan="для БИЗНЕСА", service="monthly", unit="₽/мес.", period="месяц"
    )
    other = quoted | {"plan": "Для бизнеса плюс"}
    stamp, alert, _, gap = observation(task.condition, [quoted, other])
    assert len(stamp["fees"]) == 1 and not alert and not gap


@pytest.mark.parametrize(
    "text",
    [
        BASE + "10 ₽",
        BASE + "1% или станет ниже 0,5%",
        BASE + "105%",
        "Уведоми, если за перевод себе и за снятие наличных комиссия выше 3%",
        "Уведоми, если комиссия за перевод себе не выше 3%",
        "Сообщи, если комиссия за перевод физлицу через СБП выше 1%",
        "Сообщи, если перевод себе стоит 1%, а оборот выше 400 рублей",
        "Уведоми, если ведение счёта дороже 120,001 рубля",
        "Следи за открытием счёта по тарифу от 2 000 ₽",
        "Следи за снятием наличных при сумме выше 90000 рублей",
    ],
)
def test_ambiguous_input_never_becomes_a_fee_alarm(text):
    assert not fee_watch.parse(text.lower().replace("ё", "е"))


@pytest.mark.parametrize(
    "change",
    [
        dict(sourceType="upload"),
        dict(approved=False),
        dict(warning={"status": "failed"}),
        dict(unit="₽"),
        dict(start="2027-01-01"),
        dict(end="2026-12-29"),
        dict(quote=""),
        dict(loc=""),
        dict(variant=""),
        dict(plan=""),
        dict(period=""),
        dict(source="javascript:bad"),
        dict(source=""),
        dict(currency="USD"),
        dict(product="savings"),
        dict(product="deposit"),
        dict(amount="NaN"),
        dict(amount=True),
        dict(amount=None),
        dict(amount=101),
        dict(amount=-3),
        dict(individual=True),
        dict(tiers=[{"to": 100}]),
        dict(packagePrice={"kind": "unknown"}),
        dict(fixed=1),
        dict(exception="для особых клиентов"),
        dict(bank="alfa"),
        dict(service="withdraw"),
    ],
)
def test_missing_evidence_and_other_scopes_never_mean_zero(change):
    c = rule()
    old = observation(c, [price("0.1")])[0]
    assert observation(c, [price("0.5") | change], old)[:2] == (old, False)
    assert observation(c, [price("0.5") | change], old)[3]
    assert observation(c, [price("0.5"), price("0.6")], old)[3]


def test_one_alert_only_on_crossing_one_real_bank_across_the_full_report():
    c = rule()
    head = [price(1, plan=f"Бизнес {i}") for i in range(15)]
    old = None
    for amt, alarm in [
        ("0.2", False),
        ("0.21", True),
        ("0.21", False),
        ("0.1", False),
        ("0.4", True),
    ]:
        old, alert, message, gap = observation(
            c,
            [*head, price(amt, source="https://example.org/" + amt)],
            old,
            tuple(BANKS),
        )
        assert alert == alarm and gap and len(old["fees"]) == 16
        if alarm:
            assert "ВТБ" in message and "Старт" in message and "0,2 %" in message
    assert observation(
        c, [price(2, plan=f"Счёт {i}") for i in range(fee_watch.LIMIT + 1)], old
    )[:2] == (old, False)


@pytest.mark.parametrize(
    "other",
    [
        dict(variant="Внешний перевод"),
        dict(region="Казань"),
        dict(segment="ЮЛ"),
        dict(plan="Новый"),
    ],
)
def test_each_tariff_variant_needs_a_first_reading(other):
    c = rule()
    old = observation(c, [price("0.1")])[0]
    stamp, alert, _, _ = observation(c, [price(4, **other)], old)
    assert not alert and len(stamp["fees"]) == 2


def test_reset_on_eligibility_change_and_first_price_after_reversion():
    c = rule("fee_below", "monthly", "500")

    def package(amount, limit):
        return price(
            amount,
            service="monthly",
            unit="₽/мес.",
            period="месяц",
            exception="Используются льготы",
            packagePrice=dict(
                kind="base", caption="Базовая плата", priorMonth=dict(turnover=limit)
            ),
        )

    old = None
    for n, (a, cut, expected) in enumerate(
        [
            (550, 10, False),
            (490, 20, False),
            (490, 10, False),
            (500, 10, False),
            (490, 10, True),
        ]
    ):
        old, alert, message, gap = observation(c, [package(a, cut)], old)
        assert not gap and alert == expected and len(old["fees"]) == 1
        if n in (1, 2):
            assert "точек отсчёта" in message
        if expected:
            assert "500 → 490 ₽/мес." in message


def test_fee_supported_only_for_rko_and_authoritative_rates():
    terms = dict(
        title="Порог",
        goal="Проверка комиссии",
        when={"kind": "event"},
        condition=rule(),
    )
    with pytest.raises(ValidationError):
        Task(**terms, products=["deposit"])
    with pytest.raises(ValidationError):
        Task(**terms, products=["rko"], steps=1, sources=["news"])
    with pytest.raises(ValidationError):
        rule(kind="rate_above")
    with pytest.raises(ValidationError):
        rule(kind="changed")
    with pytest.raises(ValidationError):
        rule(threshold=102)
    with pytest.raises(ValidationError):
        rule(service="monthly", threshold="12.345")
    with pytest.raises(ValidationError):
        research_plan.Request(
            question="Проверить", product="rko", fee=rule().fee, readers=["news"]
        )
    c = rule()
    task = Task(**terms, products=["rko"], sources=["news", "rates"])
    req = next(task.requests(1800000000))
    assert research_plan.prepare(req, None)["plan"] == ["rates", "news"]
    for tool in ("mcp", "news", "page", "changes", "skill", "placement"):
        proof = fee_watch.read(
            c.fee, ["vtb"], [price(10)], BANKS, DAY, research_tools.cite
        )
        assert task_signals.evaluate(c, None, [dict(proof, tool=tool)])[:2] == (
            None,
            False,
        )
