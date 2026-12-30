"""Closure semantics and sparse ranges on a synthetic, non-customer balance."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app import delo_balance, placement_data, placement_terms, placements, savings
from app.source_map import DELO_REFERENCE

NOW = datetime(2027, 1, 31, 9, tzinfo=UTC)


@pytest.fixture
def doc(monkeypatch):
    item = dict(
        id="book",
        title="Учебная редакция",
        hash="e" * 64,
        kind="pdf",
        date="2027-01-31T11:00:00+03:00",
        url=DELO_REFERENCE,
        active=True,
    )
    m = placement_data.Material(
        "delo", ("savings",), "book", item, dict(state="ok", at=item["date"])
    )
    texts = {
        1: "Справочник по состоянию на 12 декабря 2026 г.",
        174: "17. Тарифный справочник филиала «Дело» для договоров до «09» марта 2026 года (включительно)\nС 04.09.2023 для клиентов, пришедших через партнёра, согласно Приложению № 9",
        187: "17.1.2. Тарифные планы «ДелоЛайт», «ДелоПро», «ДелоУльтра»",
        188: "Начисление процентов по Накопительному счету тарифицируется согласно Приложения №12 справочника",
        271: (
            "Накопительный счет – дополнительный счет на платформе «LAB_Front»\nДелоЛайт ДелоПро ДелоУльтра\n"
            "⎯ до 999 999,99 рублей 0,0% 0,0% 0,0%\n"
            "⎯ от 1 000 000,00 до 9 999 999,99 рублей 3,0% 4,0% 5,0%\n"
            "⎯ от 10 000 000,00 до 49 999 999,99 рублей 6,0% 7,0% 8,0%\n"
            "⎯ свыше 50 000 000,00 рублей 9,0 % 9,5% 10,0%\n"
            "1 Проценты начисляются на фактический остаток утром. В месяц закрытия не выплачиваются.\n"
            "Процентная ставка, начисляемая на остаток денежных средств на счете, определяется тарифом на месяц, следующий за месяцем открытия Накопительного счета."
        ),
    }
    m.__dict__["blocks"] = {f"Стр. {k}": v for k, v in texts.items()}
    monkeypatch.setattr(
        delo_balance,
        "LAYOUT",
        {n: delo_balance.digest(texts[n]) for n in (174, 187, 188, 271)},
    )
    return m


def compare(o, amount, **extra):
    scenario = dict(product="savings", amount=amount, start="2027-01-30", days=29)
    q = placements.Comparison(scenario={**scenario, **extra})
    return placements.evaluate(o, [o], False, [], q, NOW, "review")


def test_cover_date_never_becomes_effective_date(doc):
    offers, issues = placement_terms.extract([doc])
    assert not issues and len(offers) == 3
    o = offers[0]
    assert o.start is None and o.edition_as_of == date(2026, 12, 12)
    assert not o.applies(date(2026, 12, 11))
    assert not list(placement_terms.points(offers))
    assert len(o.proof) == 10
    assert o.proof[0]["loc"] == "Стр. 271"
    for evidence in o.proof:
        assert evidence["quote"] in doc.blocks[evidence["loc"]]
    assert o.quality(NOW)[0] == "estimate"
    assert not o.as_dict(NOW)["verified"]
    doc.attempt["state"] = "error"
    assert o.quality(NOW)[0] == "failed"


@pytest.mark.parametrize(
    ("balance", "expected"),
    [
        ("999999.99", ["0", "0", "0"]),
        ("1000000", ["3", "4", "5"]),
        ("9999999.99", ["3", "4", "5"]),
        ("10000000", ["6", "7", "8"]),
        ("49999999.99", ["6", "7", "8"]),
        ("50000000.01", ["9", "9.5", "10"]),
    ],
)
def test_opening_balance_and_closure_on_last_day(doc, balance, expected):
    for o, rate in zip(delo_balance.read(doc), expected, strict=True):
        quote = compare(o, balance)
        r = quote["result"]
        assert r["rate"] == Decimal(rate)
        assert r["income"] == savings.money(Decimal(balance) * Decimal(rate) / 36500)
        assert r["forfeited"] == [
            dict(start=date(2027, 2, 1), end=date(2027, 2, 28), closingMonth=True)
        ]
        assert len(r["periods"]) == 1 and r["periods"][0]["days"] == 1
        assert "месяц закрытия" in quote["insight"]["summary"]
        assert not quote["offer"]["comparable"]


def test_amount_between_documented_bands_never_gets_next_rate(doc):
    o = next(delo_balance.read(doc))
    for amount, flows in [
        (50000000, []),
        (49000000, [dict(day="2027-01-29", kind="sales", amount=1000000)]),
    ]:
        info = compare(o, amount, start="2027-01-28", days=5, flows=flows)
        assert info["result"]["income"] is info["result"]["rate"] is None
        assert "границ" in info["insight"]["summary"]
        assert not info["offer"]["comparable"]
    # No interest can accrue in the final month, even on an ambiguous balance.
    q = compare(o, 50000000, start="2027-01-01", days=30)
    assert q["result"]["income"] == 0 and not q["result"]["periods"]


def test_two_changes_in_rates_keep_columns_but_a_changed_note_is_quarantined(doc):
    loc = "Стр. 271"
    doc.blocks[loc] = doc.blocks[loc].replace("3,0% 4,0%", "3,1% 4,7%")
    assert next(delo_balance.read(doc)).rules.base.tiers[1].rate == Decimal("3.1")
    doc.blocks[loc] += "\nКроме отдельных пакетов"
    offers, issues = placement_terms.extract([doc])
    assert not offers and issues == [doc]


def test_disallow_contradictory_loss_rules():
    for changes in [
        dict(payment="daily"),
        dict(forfeit_partial=True),
        dict(product="tax", transfer="each"),
    ]:
        with pytest.raises(ValidationError):
            savings.Rules(
                **(
                    dict(
                        product="savings",
                        base=savings.flat(5),
                        forfeit_closing_month=True,
                    )
                    | changes
                )
            )


def test_registered_identical_utf8_origin_attaches_without_creating_a_second_book(
    doc, monkeypatch
):
    from urllib.parse import unquote

    from app import store

    original = unquote(DELO_REFERENCE)
    item = dict(
        doc.item,
        bank="delo",
        url=original,
        origins=[dict(url=DELO_REFERENCE, key=DELO_REFERENCE)],
    )
    attempt = dict(
        state="ok", kind="file", channel="tariffs", at=item["date"], url=DELO_REFERENCE
    )
    state = dict(docs=[item], checks={"delo": dict(attempts=[attempt])})
    monkeypatch.setattr(store, "pages", lambda x: doc.blocks)
    summary = placement_data.prepare(state)
    [source] = summary.files
    assert source.attempt == attempt and source.url == DELO_REFERENCE
    assert "source" not in item
    assert source.link()["finalUrl"] == original and source.item["id"] == item["id"]
    offers, issues = placement_terms.extract(summary.files, now=NOW)
    assert not issues and len(offers) == 3
    assert all(
        o.quality(NOW)[0] == "estimate" and o.proof[0]["loc"] == "Стр. 271"
        for o in offers
    )
    attempt["state"] = "error"
    [failed] = placement_data.prepare(state).files
    assert failed.attempt["state"] == "error" and all(
        o.quality(NOW)[0] == "failed" for o in delo_balance.read(failed)
    )
    item["origins"][0]["detached"] = True
    assert not placement_data.prepare(state).files


@pytest.mark.parametrize(
    "change",
    [
        "query",
        "fragment",
        "slash",
        "unrelated",
        "other_bank",
        "host",
        "nested",
        "legacy_without_receipt",
        "press",
    ],
)
def test_similar_download_paths_must_not_borrow_rates(doc, change):
    from urllib.parse import unquote

    original = unquote(DELO_REFERENCE)
    item = dict(
        doc.item,
        bank="delo",
        url=original,
        origins=[dict(url=DELO_REFERENCE, key=DELO_REFERENCE)],
    )
    if change == "query":
        item["url"] += "?tariff=other"
    if change == "fragment":
        item["url"] += "#term"
    if change == "slash":
        item["url"] = original.replace("/documents/", "/documents%2F")
    if change == "unrelated":
        item["url"] = "https://delo.ru/another/тарифы.pdf"
    if change == "other_bank":
        item["bank"] = "vtb"
    if change == "host":
        item["url"] = original.replace("delo.ru", "example.org")
    if change == "nested":
        item["url"] = original.replace("Т", "%25D0%25A2")
    if change == "legacy_without_receipt":
        item.pop("origins")
    if change == "press":
        item["channel"] = "news"
    assert not placement_data.prepare(dict(docs=[item])).files
