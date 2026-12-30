from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError
from test_scenarios import state

from app import knowledge, profiles, scenarios
from app import rko_history as history
from app import tariff_bundles as bundles

JAN = date(2027, 1, 31)
Terms = bundles.Terms


def examples():
    s = state()
    for doc in s["docs"]:
        doc.update(start="2026-12-15", region="Россия")
    knowledge.checkpoint(s, "2027-01-31T09:00:00+03:00")
    return s


def offer(s, profile, plan, addon, day="2027-01-31"):
    keys = s[history.CALENDAR][day]["refs"][profile]
    return next(
        row
        for k in keys
        if (row := s[history.OFFERS][k])["plan"] == plan and row["addon"] == addon
    )


def test_frozen_bundles_across_all_portraits_only_when_supported():
    s = examples()
    for preset in profiles.presets():
        profile = preset["id"]
        segment = preset["profile"]["segment"]
        for code, (addon, price, *_) in profiles.ADDONS.items():
            plan = scenarios.ALFA[code][0]
            if code == "SP384" and segment == "ЮЛ":
                with pytest.raises(StopIteration):
                    offer(s, profile, plan, addon)
                continue
            row = offer(s, profile, plan, addon)
            combined, reason = bundles.composition(row, Terms(zeroEligible=True), JAN)
            assert not reason and combined["transfer"]["fee"] == str(price)
            assert Decimal(combined["total"]) == sum(
                map(Decimal, combined["costs"].values())
            )
            assert combined["evidence"][0]["hash"] == scenarios.EDITIONS[code]
            assert all(
                f"Стр. {page}" in combined["evidence"][0]["locs"]
                for page in profiles.ADDONS[code][4]
            )
    assert len(s[history.CALENDAR]["2027-01-31"]["refs"]) == 12
    recorded = [
        s[history.OFFERS][k]
        for values in s[history.CALENDAR]["2027-01-31"]["refs"].values()
        for k in values
    ]
    # The only supporting VTB workbook in this fixture ended on December 20.
    assert not any(r["bank"] == "vtb" for r in recorded)
    assert len(recorded) == 390 - 4 * 12


def test_pro_full_month_and_partial_month_are_distinct_from_transfer_allowance():
    s = examples()
    base = offer(s, "ip2", "Быстрое развитие", "Альфа-платежи")
    activation = dict(opened=JAN, transferStart=JAN, pro="automatic")
    expected = [
        (JAN, 1990, 0, 0),
        (date(2027, 2, 1), 1990, 0, 0),
        (date(2027, 3, 1), 3090, 0, 1100),
        (date(2027, 4, 1), 4780, 1690, 1100),
    ]
    for day, total, transfer, pro in expected:
        row, reason = bundles.composition(base, Terms(**activation), day)
        assert not reason and Decimal(row["total"]) == total
        assert (
            Decimal(row["costs"]["pro"]) == pro
            and Decimal(row["costs"]["subscription"]) == transfer
        )
        assert row["limits"]["transfers"] is None
        assert row["pro"]["automatic"] and row["pro"]["net"] == "901.64"
    # The discount on a previous first subscription is not renewed by reconnection.
    again, reason = bundles.composition(base, Terms(pro="on", proStart=JAN), JAN)
    assert not reason and Decimal(again["total"]) == 1990 + 1690 + 1100
    assert base["total"] == "3680.00" or Decimal(base["total"]) == 3680


def test_eligibility_waiver_requires_both_inputs_and_calendar_limit_is_inclusive():
    s = examples()
    for plan, thresholds in [
        ("Быстрое развитие", (750000, 50000)),
        ("Высокие обороты", (1500000, 150000)),
    ]:
        row = offer(s, "org0", plan, "Альфа-платежи")
        for d1, d2, ok in [(0, 0, True), (-1, 0, False), (0, -1, False)]:
            result, _ = bundles.composition(
                row, Terms(balance=thresholds[0] + d1, pos=thresholds[1] + d2), JAN
            )
            assert (Decimal(result["transfer"]["fee"]) == 0) == ok
    start = offer(s, "ip1", scenarios.DEFAULT, "Начало")
    assert bundles.composition(start, Terms(), JAN)[0] is None
    assert (
        bundles.composition(start, Terms(customer="existing", zeroEligible=True), JAN)[
            0
        ]
        is None
    )
    for activation, amount in [(5, 0), (6, 790)]:
        result, _ = bundles.composition(
            start,
            Terms(
                opened=date(2027, 1, 1),
                transferStart=date(2027, 1, activation),
                zeroEligible=True,
            ),
            JAN,
        )
        assert Decimal(result["transfer"]["fee"]) == amount
    for area, automatic in [("Москва", True), ("Казань", False)]:
        r, _ = bundles.composition(
            start,
            Terms(region=area, zeroEligible=True, pro="automatic", opened=JAN),
            JAN,
        )
        assert bool(r["pro"]) == automatic
    with pytest.raises(ValidationError):
        Terms(opened=JAN, transferStart=date(2027, 1, 2))
    with pytest.raises(ValidationError):
        Terms(pro="on", firstPro=True)


def test_daily_capture_is_idempotent_and_keeps_gaps_and_rejected_documents():
    s = examples()
    s["custom_profiles"] = [dict(next(profiles.presets()), id="user-123")]
    original = set(s[history.OFFERS])
    knowledge.checkpoint(s, "2027-01-31T10:00:00+03:00")
    first = s[history.CALENDAR]["2027-01-31"]
    assert set(s[history.OFFERS]) == original and "user-123" not in first["refs"]
    # A new edition of the book has not yet been verified. Retain only the old point.
    next(d for d in s["docs"] if d["id"] == "SP377")["hash"] = "other"
    knowledge.checkpoint(s, "2027-02-01T12:00:00+03:00")
    assert offer(s, "ip2", "Быстрое развитие", "Альфа-платежи")
    with pytest.raises(StopIteration):
        offer(s, "ip2", "Быстрое развитие", "Альфа-платежи", "2027-02-01")
    assert first["observed"].endswith("10:00:00+03:00")
    assert set(s[history.OFFERS]) == original
