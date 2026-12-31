"""Keep a transfer crossing one shared allowance out of ranks until confirmed."""

import json
from copy import deepcopy
from datetime import date
from decimal import Decimal

import pytest
from test_indices import DAY1, add, data, query
from test_scenarios import state

from app import assistant, indices, knowledge, profiles, sber_limits, store
from app import rko_history as history


def sample(**changes):
    return profiles.Profile(
        **(
            dict(
                segment="ИП",
                income=500000,
                payments=10,
                own=464000,
                person=62000,
                cash=0,
            )
            | changes
        )
    )


def quote(p):
    return next(x for x in profiles.compare(state(), p) if x["bank"] == "sber")


def test_only_an_order_through_the_limit_is_uncertain():
    r = quote(sample())
    assert r["estimate"] and "cashNotice" not in r and "cash" not in r["terms"]
    assert r["costs"]["person"] == 910 and r["total"] == 1555
    assert r["transferBoundary"] == dict(
        number=1,
        count=1,
        limit=500000,
        service="person",
        rate="3.5",
        amount=62000,
        used=464000,
        remaining=36000,
        excess=26000,
        excessFee=910,
        entireFee=2170,
    )
    assert all(e.get("doc") for e in r["evidence"])
    both = quote(sample(cash=5000))
    assert both["transferBoundary"] == r["transferBoundary"] and both["cashNotice"]
    assert "cash" in both["terms"]
    assert sum(1 for item in both["evidence"] if not item.get("doc")) == 1
    clear = quote(sample(person=72000, person_count=2))
    assert not clear["estimate"] and clear["costs"]["person"] == 1260
    assert "transferBoundary" not in clear


@pytest.mark.parametrize(
    "profile,low,high,order",
    [
        (sample(own=510000, person=0), 250, 12750, 1),
        (sample(segment="ЮЛ", own=0, person=400000), 3500, 14000, 1),
        (
            sample(own=490000, person=30001, person_count=3),
            Decimal("0.04"),
            Decimal("350.04"),
            1,
        ),
        (sample(own=464000, person=62000, person_count=2), 910, 1085, 2),
        (sample(own=1000000000, own_count=1000, person=1), 12500, 25000, 1),
    ],
)
def test_single_operation_is_explained_separately(profile, low, high, order):
    r = quote(profile)
    event = r["transferBoundary"]
    assert r["estimate"] and event["number"] == order
    assert event["excessFee"] == low and event["entireFee"] == high
    assert event["amount"] == event["remaining"] + event["excess"]
    assert r["costs"][event["service"]] >= low


@pytest.mark.parametrize(
    "profile",
    [
        sample(person=36000),
        sample(own=0, person=0),
        sample(own=500000, person=1),
        sample(segment="ЮЛ", own=0, person=600000, person_count=2),
        sample(own=1000000, own_count=2),
        sample(own=500000, person=0),
        sample(own=499999, person=1000, person_count=1000),
    ],
)
def test_exact_boundaries_are_comparable(profile):
    assert sber_limits.crossing(profile) is None
    assert profiles.confirmed_prime(profile.model_dump())
    assert not quote(profile)["estimate"]


def test_all_cashless_presets_and_adviser_distinguish_uncertainty():
    blocked = []
    for item in profiles.presets():
        p = profiles.Profile(**dict(item["profile"], cash=0))
        if quote(p)["estimate"]:
            blocked.append(item["id"])
    assert blocked == ["ip2", "ip3", "ip4", "ip5", "org3", "org4", "org5"]
    tool = next(
        t for t in assistant.tools_for(state(), []) if t.tool_name == "compare_portrait"
    )
    result = json.loads(tool(**sample().model_dump(), bank="sber"))
    assert result["delta"] is None
    assert result["advice"]["status"] == "preliminary"
    assert not {"proposal", "rank"}.intersection(result["advice"])
    assert Decimal(result["rows"][1]["transferBoundary"]["entireFee"]) == 2170


def test_old_events_do_not_trigger_a_price_change_or_false_gap():
    s = state()
    profiles_by_id = dict(edge=sample(), aligned=sample(own=500000))
    s.update(
        history=[],
        profile_history=[],
        profile_prices={},
        custom_profiles=[
            dict(id=k, profile=v.model_dump()) for k, v in profiles_by_id.items()
        ],
    )
    daily = {}
    for k in profiles_by_id:
        r = dict(
            profile=k,
            bank="sber",
            plan="Бизнес Прайм",
            addon="",
            fields=["person"],
            total="1555",
            before="1200",
            date=store.now(),
            costs={"person": "910"},
            docs=["old"],
        )
        s["profile_history"].append(r)
        if k == "edge":
            s["profile_prices"][knowledge.identity(r)] = dict(r, missing=store.now())
        daily[knowledge.identity(r)] = ["1555", 1, "all"]
    s["profile_days"] = {DAY1: daily}
    before = deepcopy(s)
    assert list(knowledge.comparable_days(s)[DAY1]) == ["aligned|sber|Бизнес Прайм|"]
    assert [r["profile"] for r in knowledge.comparable_history(s)] == ["aligned"]
    assert [r["type"] for r in knowledge.alerts(s)] == ["profile"]
    assert s == before
    knowledge.checkpoint(s, store.now())
    prices = s["profile_prices"]
    assert prices["edge|sber|Бизнес Прайм|"]["transferReview"] == "person"
    assert len(s["profile_history"]) == 2
    assert "edge|sber|Бизнес Прайм|" not in s["profile_days"][store.now()[:10]]


def test_index_double_checks_the_archived_input_for_legacy_quotes():
    s = data()
    add(s, DAY1, "sber", 1555, "Бизнес Прайм")
    record = s[history.CALENDAR][DAY1]
    for item in (sample(), sample(own=0, person=0, cash=1), None):
        record["inputs"]["ip0"] = item.model_dump() if item else None
        rows, missing = indices.offers(s, query(), date.fromisoformat(DAY1), record)
        assert not rows["sber"] and "комиссия" in missing["sber"][0]["reason"]
    record["inputs"]["ip0"] = sample(own=500000).model_dump()
    rows, missing = indices.offers(s, query(), date.fromisoformat(DAY1), record)
    assert len(rows["sber"]) == 1 and not missing["sber"]
