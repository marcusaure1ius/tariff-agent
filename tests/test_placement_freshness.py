"""Availability of the source and applicability of an amount are separate questions."""

from datetime import timedelta

import pytest
from test_bspb_rules import materials
from test_placements import NOW, dataset, help_page, offer, request

from app import bspb_rules, placement_terms, placements


def published(material, offset):
    material.attempt["at"] = (NOW + offset).isoformat()


@pytest.mark.parametrize(
    ("fault", "state"),
    [
        ("failed", "failed"),
        ("deferred", "waiting"),
        ("last", "stale"),
        ("visit", "stale"),
        ("future", "waiting"),
        ("future_visit", "waiting"),
        ("archive", "archive"),
        ("missing", "waiting"),
        ("contradiction", "waiting"),
        ("invalid", "waiting"),
    ],
)
def test_request_cannot_make_an_undated_description_current(monkeypatch, fault, state):
    page = help_page()
    page.item.update(first=(NOW - timedelta(days=3)).isoformat(), last=NOW.isoformat())
    future = (NOW + timedelta(seconds=1)).isoformat()
    if fault == "failed":
        page.attempt["state"] = "parse_error"
    elif fault == "deferred":
        page.attempt["deferredAt"] = NOW.isoformat()
    elif fault == "last":
        page.item["last"] = (NOW - timedelta(days=1)).isoformat()
    elif fault == "visit":
        published(page, -timedelta(days=1))
    elif fault == "future":
        page.item["last"] = future
    elif fault == "future_visit":
        page.attempt["at"] = future
    elif fault == "archive":
        page.item["active"] = False
    elif fault == "missing":
        page.attempt.pop("at")
    elif fault == "invalid":
        page.item["last"] = "unknown"
    elif fault == "contradiction":
        page.item["first"] = future
    assert page.reading_status(NOW) == state
    page.attempt["url"] = page.url
    assert not page.current_at(page.url, NOW)
    if fault in ("contradiction", "invalid", "future"):
        return
    offers, _ = placement_terms.extract([page], now=NOW)
    assert len(offers) == 2 and all(o.quality(NOW)[0] == state for o in offers)
    monkeypatch.setattr(placements, "identify", lambda *_: (offers, []))
    response = placements.comparison(
        dataset("modul"), request(product="deposit", days=14), NOW
    )
    (listed,) = response["rows"]
    assert listed["offer"]["status"] == state
    assert (
        not listed["rank"]
        and not listed["offer"]["verified"]
        and not response["compared"]
    )


@pytest.mark.parametrize("role", ["grid", "appendix"])
@pytest.mark.parametrize(
    "fault",
    ["age", "scope", "waiting", "future", "error", "redirect", "foreign_channel"],
)
def test_losing_just_the_grid_leaves_the_transfer_calculation_intact(role, fault):
    a, full, reg, g = materials()
    source = g if role == "grid" else a
    if fault == "age":
        published(source, -timedelta(days=1))
    elif fault == "scope":
        source.item["profile"] = {"region": "Москва"}
    elif fault == "waiting":
        source.attempt["deferredAt"] = NOW.isoformat()
    elif fault == "future":
        published(source, timedelta(seconds=1))
    elif fault == "redirect":
        source.item["source"] = source.item["url"]
        source.item["url"] = bspb_rules.REGISTER
    elif fault == "foreign_channel":
        source.attempt["channel"] = "news"
    else:
        source.attempt["state"] = "error"
    offers, issues = placement_terms.extract([a, full, reg, g], now=NOW)
    assert not issues
    (result,) = offers
    assert not result.rate_seen and result.rules.base is None
    if role == "grid":
        assert result.transfer_from == bspb_rules.EFFECTIVE
    assert not result.as_dict(NOW)["comparable"]


def test_recent_grid_needs_both_a_request_and_a_saved_text():
    group = materials()
    g = group[-1]
    for delay, expected in [(86399, True), (86400, False), (86401, False), (0, True)]:
        g.item["last"] = (NOW - timedelta(seconds=delay)).isoformat()
        assert g.attempt["at"] == NOW.isoformat()
        offers, _ = placement_terms.extract(group, now=NOW)
        chosen, conflict = placement_terms.choose(offers, NOW.date())
        assert not conflict
        assert bool(chosen.rate_seen) == expected
        assert chosen.transfer_from == bspb_rules.EFFECTIVE
        assert (bspb_rules.SERVICE in [p["url"] for p in chosen.proof]) == expected


def test_future_attempt_never_confirms_a_dated_price():
    item = offer("sber", 8)
    published(item.sources[0], timedelta(seconds=1))
    assert not list(placement_terms.current_facts([item], [], NOW))
    assert item.quality(NOW)[0] == "waiting"
    assert item.quality(NOW + timedelta(seconds=1))[0] == "verified"
