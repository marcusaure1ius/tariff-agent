from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256

import pytest
from pydantic import ValidationError
from pydantic_core import to_json

from app import placement_data, sources, store
from app import placement_terms as reader
from app import placements as service
from app.savings import Rules, Scenario, flat

NOW = datetime(2026, 12, 30, 14, tzinfo=store.TZ)


def book(bank="sber", product="savings", text="Контрольный документ", ok=True):
    url = sources.PLACEMENTS[bank][product]
    key = sha256(text.encode()).hexdigest()
    d = dict(
        id=store.uid(),
        active=True,
        hash=key,
        url=url,
        bank=bank,
        date=NOW.isoformat(),
        title="Контроль",
    )
    m = placement_data.Material(
        bank,
        (product,),
        "book",
        d,
        dict(at=NOW.isoformat(), state="ok" if ok else "error"),
    )
    m.__dict__["blocks"] = {"Стр. 1": text}
    return m


def offer(
    bank, rate, *, since=date(2026, 1, 1), through=None, fresh=True, example=False
):
    m = book(bank, text="Контрольная ставка " + str(rate), ok=fresh)
    proof = m.evidence("Стр. 1", m.blocks["Стр. 1"])
    return reader.Offer(
        bank + "-saving",
        bank,
        "Контроль",
        Rules(product="savings", base=flat(rate), payment="end"),
        since,
        through,
        (proof,),
        "Контроль",
        (m,),
        example=example,
    )


def dataset(*banks):
    s = store.defaults({})
    for bank in banks:
        s["checks"][bank] = dict(
            date=NOW.isoformat(),
            attempts=[
                dict(x, state="ok", at=NOW.isoformat())
                for x in sources.inventory(s, bank)
            ],
        )
    return s


def request(**kwargs):
    return service.Comparison(
        scenario=Scenario(
            **(
                dict(product="savings", start=NOW.date(), days=10, amount=365000)
                | kwargs
            )
        )
    )


def test_dated_override_inclusive_and_limits_apply_to_offer_selection():
    first = offer("sber", 7)
    holiday = offer("sber", 9, since=NOW.date(), through=date(2027, 1, 10))
    versions = [first, holiday]
    assert reader.choose(versions, date(2026, 12, 29)) == (first, False)
    assert reader.choose(versions, NOW.date()) == (holiday, False)
    assert reader.choose(versions, date(2027, 1, 10)) == (holiday, False)
    assert reader.choose(versions, date(2027, 1, 11)) == (first, False)
    assert [x.key for _, x, _ in reader.points(versions)] == [
        first.key,
        holiday.key,
        first.key,
    ]
    assert reader.choose([first, first], NOW.date()) == (first, False)
    assert reader.choose([first, offer("sber", 8)], NOW.date())[1]


def test_unsupported_content_and_missing_proof_never_become_rates():
    m = book(text="Рекламное предложение до 35%")
    assert reader.extract([m]) == ([], [])
    with pytest.raises(ValueError):
        m.evidence("Стр. 1", "Ставка 35%")
    with pytest.raises(ValueError):
        m.evidence("Стр. 2", m.blocks["Стр. 1"])
    d = book("wb", "deposit", "Прибыль до 88%")
    d.item["url"] = (
        "https://wb-bank.ru/documents/product-percent-rates-for-business-deposits.pdf"
    )
    assert reader.extract([d]) == ([], [d])


def test_proof_and_inputs_survive_comparison_without_writing_user_changes(monkeypatch):
    s = dataset("sber", "alfa", "delo", "vtb", "ubrr")
    before = to_json(s)
    offers = [
        offer("sber", 7),
        offer("sber", 11, since=NOW.date(), through=date(2027, 1, 1)),
        offer("alfa", 9),
        offer("delo", 17, fresh=False),
        offer("vtb", 90, example=True),
        offer("ubrr", 18, since=None),
    ]
    monkeypatch.setattr(service, "identify", lambda st, now=None: (offers, []))
    initial = service.overview(s, NOW)
    assert initial["totals"]["comparable"] == 2
    assert len(initial["profiles"]) == 12
    payload = request().model_dump(exclude={"hypothesis"})
    custom = Rules(product="savings", base=flat(21))
    result = service.comparison(
        s, service.Comparison(**payload, hypothesis=custom), NOW
    )
    assert result["hypothesis"]["income"] == 2100
    assert result["banks"] == 20 and len(result["gaps"]) == 15
    assert result["compared"] == 2 and result["groups"][0]["median"] == 1000
    assert [r["rank"] for r in result["rows"]] == [1, 2, None, None, None]
    top = result["rows"][0]
    assert top["offer"]["proof"][0]["hash"] == offers[1].sources[0].item["hash"]
    assert top["alternative"]["incomeDelta"] == 110
    assert len(top["observations"]) == 2
    assert top["delta"] == 100 and top["insight"]["changes"][0]["difference"] == 400
    assert [x["income"] for x in top["history"]] == [700, 1100, 700]
    assert top["history"][-1]["future"]
    assert to_json(s) == before
    assert service.overview(s, NOW)["profiles"] == initial["profiles"]
    assert to_json(result)


def test_stale_unavailable_individual_and_conflict_cannot_win(monkeypatch):
    s = dataset("sber", "alfa", "delo", "vtb", "ubrr")
    old = offer("sber", 21)
    old.sources[0].attempt["at"] = (NOW - timedelta(hours=25)).isoformat()
    for o in [old, offer("sber", 9, fresh=False), offer("sber", 22, since=None)]:
        monkeypatch.setattr(service, "identify", lambda st, now=None: ([o], []))
        r = service.comparison(s, request(), NOW)
        assert len(r["rows"]) == 1 and r["compared"] == 0
        assert r["rows"][0]["rank"] is None
    monkeypatch.setattr(
        service,
        "identify",
        lambda st, now=None: ([offer("sber", 7), offer("sber", 8)], []),
    )
    r = service.comparison(s, request(), NOW)
    assert not r["rows"][0]["result"]["availableForPlacement"]
    assert r["rows"][0]["result"]["income"] is None
    assert r["rows"][0]["offer"]["status"] == "conflict"
    assert len(r["rows"][0]["offer"]["proof"]) == 2
    monkeypatch.setattr(
        service, "identify", lambda st, now=None: ([offer("sber", 8)], [])
    )
    r = service.comparison(s, request(currency="EUR"), NOW)
    assert not r["rows"][0]["result"]["availableForPlacement"] and r["compared"] == 0
    assert service.comparison(s, request(), NOW)["rows"][0]["rank"] is None


def test_hypothesis_never_claims_provenance_and_filter_does_not_silently_change():
    s = dataset("sber")
    with pytest.raises(ValidationError):
        service.Comparison(
            scenario=request().scenario,
            hypothesis=dict(product="tax", transfer="each", verified=True),
        )
    with pytest.raises(ValueError):
        service.comparison(
            s,
            service.Comparison(scenario=request().scenario, banks=["unregistered"]),
            NOW,
        )
    with pytest.raises(ValueError):
        service.comparison(
            s,
            service.Comparison(
                scenario=request().scenario,
                hypothesis=Rules(product="tax", transfer="each"),
            ),
            NOW,
        )
    subset = service.comparison(
        s, service.Comparison(scenario=request().scenario, banks=["sber"]), NOW
    )
    assert subset["banks"] == 1 and len(subset["gaps"]) == 1


def test_tax_report_prioritizes_receipts_and_exclusions_over_yield(monkeypatch):
    s = dataset("bspb")
    m = book("bspb", "tax", "Долю резервируют")
    rule = Rules(product="tax", transfer="next_workday", exclude=["own"])
    o = replace(
        offer("sber", 2),
        code="bspb-test",
        bank="bspb",
        rules=rule,
        start=None,
        proof=(m.evidence("Стр. 1", "Долю резервируют"),),
        sources=(m,),
    )
    monkeypatch.setattr(service, "identify", lambda st, now=None: ([o], []))
    answer = service.comparison(
        s,
        request(
            product="tax",
            amount=0,
            share=6,
            days=20,
            flows=[dict(day=NOW.date(), kind="sales", amount=500)],
        ),
        NOW,
    )
    assert answer["compared"] == 0
    row = answer["rows"][0]
    assert row["result"]["income"] is None
    assert row["result"]["transferred"] == Decimal(30)
    assert "30,00" in row["insight"]["summary"] and "ставок" in row["insight"]["action"]


def test_explore_only_changes_one_parameter_and_never_saves_the_case():
    today = date(2026, 12, 29)
    original = offer("sber", 7)
    for product, params, scenario, change in [
        (
            "deposit",
            dict(terms=[dict(days=7, rate=8), dict(days=30, rate=9)]),
            dict(days=7),
            30,
        ),
        (
            "overnight",
            dict(
                windows=[
                    dict(start="09:00", end="16:59", rate=9),
                    dict(start="17:00", end="19:00", rate=7),
                ]
            ),
            dict(days=1),
            1,
        ),
        (
            "tax",
            dict(transfer="each"),
            dict(
                days=1,
                amount=0,
                share=6,
                flows=[dict(day=today, amount=10000, kind="sales")],
            ),
            1,
        ),
    ]:
        s = request(product=product, start=today, **scenario).scenario
        rule = Rules(product=product, **params)
        captured = s.model_dump()
        base = service.calculate(s, rule)
        other = service.sensitivity(replace(original, rules=rule), s, base)
        assert s.model_dump() == captured and other["days"] == change
        if product == "tax":
            assert other["availableDelta"] == -100 and other["reserveDelta"] == 100
        if product == "overnight":
            assert other["incomeDelta"] == -20 and other["rate"] == 7
    assert [service.day_label(i) for i in [1, 2, 11, 31, 42, 113]] == [
        "день",
        "дня",
        "дней",
        "день",
        "дня",
        "дней",
    ]


def help_page():
    # Synthetic values differ on purpose, including the unusual extra premium row.
    text = (
        "В рублях: 3 дня (OverWeekend) — 12% (Доступно клиентам с премиальным пакетом Modulblack.)\n"
        "7 дней — 9 %\n14 дней — 7,25%\n30 дней — 6%\n90 дней — 2%\n"
        "В юанях :\n14 дней — 0,55%\n30 дней — 0,35 %.\nКакую сумму можно внести?\n"
        "На срок от 7 до 90 дней:\nМинимальная сумма — 50 000 рублей.\nМаксимальная сумма — без ограничений.\n"
        "Для депозитов в юанях:\nМинимальная сумма — без ограничений.\nМаксимальная сумма — без ограничений.\n"
        "Открывайте депозит в любой день. В день закрытия депозита. Праздники и выходные на закрытие депозита не влияют.\n"
        "Можно досрочно закрыть депозит? Можно. Но тогда потеряете проценты. Ставка по депозиту станет 0,1%"
    )
    m = replace(book("modul", "deposit", text), kind="page")
    m.item["url"] = "https://sup.modulbank.ru/deposit"
    m.__dict__["blocks"] = {"На сайте банка": text}
    return m


def test_modul_select_currency_without_premium_terms_or_unverified_rank(monkeypatch):
    m = help_page()
    s = dataset("modul")
    assert sources.placement_topics("modul", m.url) == ("deposit",)
    assert m.url in {v["url"] for v in sources.inventory(s, "modul")}
    offers, issues = reader.extract([m])
    assert len(offers) == 2 and not issues
    assert [k.days for k in offers[0].rules.terms] == [7, 14, 30, 90]
    monkeypatch.setattr(service, "identify", lambda s, now=None: (offers, issues))

    def row(currency, **args):
        query = request(product="deposit", days=14, currency=currency, **args)
        result = service.comparison(s, query, NOW)
        assert result["compared"] == 0
        return result["rows"]

    (rub,) = row("RUB")
    assert rub["result"]["income"] == Decimal("1015.00")
    assert not rub["rank"] and rub["offer"]["status"] == "undated"
    assert {q["url"] for q in rub["offer"]["proof"]} == {m.url}
    assert not row("RUB", amount=49000)[0]["result"]["availableForPlacement"]
    assert row("RUB", early=NOW.date() + timedelta(days=5))[0]["result"][
        "income"
    ] == Decimal("5.00")
    assert row("CNY", amount=36500)[0]["result"]["income"] == Decimal("7.70")
    usd = row("USD")
    assert len(usd) == 2 and all(not r["result"]["availableForPlacement"] for r in usd)


@pytest.mark.parametrize(
    "missing", ["14 дней — 7,25%", "0,55%", "50 000", "0,1%", "В день закрытия"]
)
def test_incomplete_or_ambiguous_help_table_is_not_used(missing):
    m = help_page()
    m.blocks["На сайте банка"] = m.blocks["На сайте банка"].replace(missing, "")
    assert reader.extract([m]) == ([], [m])
    m = help_page()
    m.blocks["На сайте банка"] *= 2
    assert reader.extract([m]) == ([], [m])


@pytest.mark.parametrize(
    ("currency", "rate", "expected", "per_month"),
    [
        ("RUB", "3.5", "1342.47", "1342.46"),
        ("CNY", "0.15", "57.53", "57.54"),
    ],
)
def test_deposit_paid_at_closing_never_rounds_intermediate_months(
    currency, rate, expected, per_month
):
    from app.savings import calculate

    scenario = Scenario(
        product="deposit",
        days=14,
        currency=currency,
        amount=1000000,
        start="2026-12-29",
    )
    rule = Rules(product="deposit", currency=currency, terms=[dict(days=14, rate=rate)])
    close = calculate(scenario, rule)
    assert close["income"] == Decimal(expected)
    assert [p["paid"] for p in close["periods"]] == [Decimal(expected)]
    monthly = calculate(scenario, rule.model_copy(update={"payment": "monthly"}))
    assert monthly["income"] == Decimal(per_month)
    assert len(monthly["periods"]) == 2
    m = help_page()
    m.blocks["На сайте банка"] = (
        m.blocks["На сайте банка"].replace("7,25%", "3,5%").replace("0,55%", "0,15%")
    )
    (product,) = [o for o in reader.modul(m) if o.rules.currency == currency]
    assert calculate(scenario, product.rules) == close


@pytest.mark.parametrize(
    "product,other",
    [
        (a, b)
        for a in ("tax", "savings", "deposit", "overnight")
        for b in ("tax", "savings", "deposit", "overnight")
        if a != b
    ],
)
def test_reject_cross_product_calculations(product, other):
    from app.savings import calculate

    templates = {
        "savings": Rules(product="savings", base=flat(7)),
        "tax": Rules(product="tax", transfer="each", base=flat(7)),
        "deposit": Rules(product="deposit", terms=[dict(days=1, rate=7)]),
        "overnight": Rules(
            product="overnight", windows=[dict(start="00:00", end="23:59", rate=7)]
        ),
    }
    query = request(product=product, days=1, share=6 if product == "tax" else None)
    with pytest.raises(ValueError, match="Направления"):
        calculate(query.scenario, templates[other])
    with pytest.raises(ValueError, match="категорию"):
        service.comparison(
            dataset("sber"),
            service.Comparison(scenario=query.scenario, hypothesis=templates[other]),
            NOW,
        )
