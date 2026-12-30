"""An observation limits a projection without establishing an effective date."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from test_business_balances import agreement_pair
from test_business_deposits import accept_test_format, contract_doc, synthetic_overnight
from test_placements import NOW, dataset, help_page, offer, request
from test_sber_reserve import pair

from app import placement_terms as terms
from app import placements

TODAY = NOW.date()
YESTERDAY = TODAY - timedelta(days=1)


def compare(
    files,
    monkeypatch,
    start=TODAY,
    product="deposit",
    bank="modul",
    currency="RUB",
    **kw,
):
    query = request(product=product, start=start, currency=currency, **kw)
    monkeypatch.setattr(
        placements, "identify", lambda _, now: terms.extract(files, now=now)
    )
    scoped = placements.Comparison(scenario=query.scenario, banks=[bank])
    return placements.comparison(dataset(bank), scoped, NOW)


@pytest.mark.parametrize("currency", ["RUB", "CNY"])
def test_help_grid_first_day_is_moscow_day_not_a_validity_or_a_price_point(
    monkeypatch, currency
):
    m = help_page()
    m.item.update(first="2026-12-28T21:00:00Z", last=NOW.isoformat())

    def lookup(day):
        return compare([m], monkeypatch, day, currency=currency, days=14)

    earlier = lookup(YESTERDAY - timedelta(days=1))
    assert not earlier["rows"] and not earlier["compared"]
    assert (
        "29.12.2026" in earlier["gaps"][0]["reason"]
        and "реестром" not in earlier["gaps"][0]["reason"]
    )
    for dt in [YESTERDAY, TODAY, TODAY + timedelta(days=1)]:
        (row,) = lookup(dt)["rows"]
        meta = row["offer"]
        assert meta["estimateFrom"] == YESTERDAY and not meta["validFrom"]
        assert not meta["verified"] and not meta["comparable"] and not row["history"]
        assert row["result"]["income"] > 0 and row["rank"] is None
        assert row["observations"][0]["first"] == m.first


def test_undated_service_needs_its_own_first_receipt_even_if_the_rate_is_dated():
    pdf, page = pair()
    pdf.item["date"] = NOW.isoformat()
    page.item["first"] = "2026-12-29T14:36:00+03:00"
    page.item["last"] = NOW.isoformat()
    [account, reserve], issues = terms.extract([pdf, page], now=NOW)
    assert not issues and account.applies(date(2026, 4, 10))
    assert reserve.rate_from == date(2026, 4, 10) and reserve.estimate_from == YESTERDAY
    assert reserve.applies(YESTERDAY) and not reserve.applies(date(2026, 12, 28))
    assert not reserve.start and not list(terms.points([reserve]))


@pytest.mark.parametrize("late", [0, 1, 2])
def test_both_contracts_and_the_page_must_be_known_by_the_selected_day(
    late, monkeypatch
):
    sources = agreement_pair()
    for i, m in enumerate(sources):
        m.item["first"] = (NOW if i == late else NOW - timedelta(days=2)).isoformat()
        m.item["last"] = NOW.isoformat()
        m.attempt["url"] = m.url
    first = compare(
        sources, monkeypatch, YESTERDAY, "savings", "ubrr", days=1, amount=1000000
    )
    assert not first["rows"] and "30.12.2026" in first["gaps"][0]["reason"]
    current = compare(
        sources, monkeypatch, TODAY, "savings", "ubrr", days=1, amount=1000000
    )
    (row,) = current["rows"]
    assert row["offer"]["estimateFrom"] == TODAY
    # The first band includes the exact upper boundary of one million.
    assert row["result"]["rate"] == Decimal("3.65")
    assert row["result"]["income"] == Decimal("100.00") and not row["rank"]


def test_business_day_qualification_does_not_travel_into_an_earlier_overnight(
    monkeypatch,
):
    tariff = synthetic_overnight()
    accept_test_format(monkeypatch, tariff)
    contract = contract_doc(monkeypatch)
    tariff.item.update(date=(NOW - timedelta(days=1)).isoformat(), last=NOW.isoformat())
    plans, issues = terms.extract([tariff, contract], now=NOW)
    assert not issues and len(plans) == 3
    for extended in plans:
        assert extended.estimate_from == TODAY and extended.rules.shift
        assert not terms.choose([extended], date(2026, 12, 28))[0]
        eligible, conflict = terms.choose([extended], YESTERDAY)
        assert not conflict and eligible.estimate_from == YESTERDAY
        assert eligible.sources == (tariff,) and not eligible.rules.shift
        assert eligible.rules.require_next_business_day
        assert terms.choose([extended], TODAY)[0] is extended
    historical = compare(
        [contract, tariff],
        monkeypatch,
        YESTERDAY,
        "overnight",
        "tbank",
        time="16:59",
        days=1,
        amount=1000000,
    )
    assert len(historical["rows"]) == 3
    for row in historical["rows"]:
        assert row["result"]["days"] == 1
        assert {e["url"] for e in row["offer"]["proof"]} == {tariff.url}
        assert not row["history"] and not row["rank"]


@pytest.mark.parametrize("bad", ["", None, "01/01/2020", "2026-12-30T11:00:01Z"])
def test_missing_or_future_first_time_cannot_establish_a_window(bad):
    m = help_page()
    m.item["date"] = bad
    assert terms.extract([m], now=NOW) == ([], [m])


@pytest.mark.parametrize("fault", ["error", "deferred", "stale", "archive"])
def test_stale_price_stops_at_the_last_observation_and_provides_no_alternative(
    monkeypatch, fault
):
    page = help_page()
    page.item["first"] = (NOW - timedelta(days=4)).isoformat()
    page.item["last"] = (NOW - timedelta(days=2)).isoformat()
    if fault == "error":
        page.attempt["state"] = "error"
    if fault == "deferred":
        page.attempt["deferredAt"] = NOW.isoformat()
    if fault == "archive":
        page.item["active"] = False
    for dt in (YESTERDAY, TODAY, TODAY + timedelta(days=4)):
        out = compare([page], monkeypatch, dt, days=14)
        (row,) = out["rows"]
        result = row["result"]
        assert not result["availableForPlacement"] and result["income"] is None
        assert result["sourceIssue"] and not row["alternative"] and not row["rank"]
        assert row["offer"]["proof"] and "повторно" in row["insight"]["summary"]
        assert all(k not in result for k in ("rate", "returned", "periods"))
    past = compare([page], monkeypatch, TODAY - timedelta(days=2), days=14)
    (snapshot,) = past["rows"]
    assert snapshot["result"]["income"] == Decimal("1015.00") and not snapshot["rank"]
    assert not snapshot["offer"]["comparable"]


def test_ruble_deposit_does_not_mask_a_later_yuan_offer(monkeypatch):
    from dataclasses import replace

    r, c = terms.modul(help_page())
    r = replace(r, estimate_from=YESTERDAY)
    c = replace(c, estimate_from=TODAY)
    for versions in ([r, c], [c, r]):
        monkeypatch.setattr(
            placements, "identify", lambda *args, items=versions: (items, [])
        )
        early = request(product="deposit", currency="CNY", start=YESTERDAY, days=14)
        response = placements.comparison(
            dataset("modul"),
            placements.Comparison(scenario=early.scenario, banks=["modul"]),
            NOW,
        )
        assert not response["rows"] and not response["compared"]
        assert "30.12.2026" in response["gaps"][0]["reason"]


def test_unknown_competing_book_cancels_the_value_and_its_verified_flag(monkeypatch):
    rated = offer("sber", 7)
    unknown = offer("sber", 8).sources[0]
    monkeypatch.setattr(placements, "identify", lambda *_: ([rated], [unknown]))
    response = placements.comparison(dataset("sber"), request(), NOW)
    (row,) = response["rows"]
    assert row["offer"]["status"] == "conflict" and not row["offer"]["verified"]
    assert (
        not row["result"]["availableForPlacement"] and row["result"]["income"] is None
    )
    assert not row["alternative"] and not row["rank"] and not response["compared"]
