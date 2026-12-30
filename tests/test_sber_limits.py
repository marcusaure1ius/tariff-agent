"""A supported pricing alternative must not alter a confirmed monthly quote."""

import hashlib
import json

import pytest
from test_scenarios import state

from app import assistant, knowledge, profiles, scenarios, store
from app import sber_limits as prime
from app.sources import SUPPORT
from qa import sber_limits as check


@pytest.fixture
def books(monkeypatch):
    monkeypatch.setattr(store, "now", lambda: "2026-12-30T10:00:00+03:00")
    s = state()
    bank = {d["id"]: d for d in s["docs"] if d["bank"] == "sber"}
    folder = store.ROOT / "files"
    folder.mkdir(exist_ok=True)
    for key, link in [("sber", prime.BOOK), ("sber-support", SUPPORT["sber"][0])]:
        raw = ("Проверочный файл " + key).encode()
        digest = hashlib.sha256(raw).hexdigest()
        (folder / (digest + ".pdf")).write_bytes(raw)
        bank[key].update(
            hash=digest, url=link, date="2026-12-16", referenceOnly=key != "sber"
        )
        if key == "sber":
            monkeypatch.setattr(prime, "PRIME", digest)
            monkeypatch.setitem(scenarios.EDITIONS, "sber", digest)
        else:
            monkeypatch.setattr(prime, "APPENDIX", digest)
            monkeypatch.setitem(SUPPORT, "sber", (link, "Приложение", digest))
    return s, bank


def offer(s, n=13, income=500000, **options):
    result = scenarios.calculate(
        s, scenarios.Scenario(payments=n, income=income), **options
    )
    return next(r for r in result["offers"] if r["bank"] == "sber")


def portrait(s, cash=0):
    p = profiles.Profile(
        segment="ЮЛ", income=500000, payments=13, person=0, own=0, cash=cash
    )
    return next(r for r in profiles.compare(s, p) if r["bank"] == "sber")


def test_edition_and_entire_ladder():
    assert prime.PRIME == scenarios.EDITIONS["sber"]
    assert prime.APPENDIX == SUPPORT["sber"][2]
    assert prime.LAST == 200 and prime.FEES[0] == 0
    assert list(prime.FEES) == sorted(prime.FEES)
    assert not any(prime.component(n) for n in range(6))
    assert prime.component(6)["difference"] == 29
    assert prime.component(10)["cost"] == 360
    assert prime.component(43)["cost"] == 1950
    assert prime.component(84)["cost"] == 2960
    assert prime.component(200)["cost"] == 4090
    for payments in (*range(6, 205), 10**6):
        option = prime.component(payments)
        assert option["limit"] == min(payments, 200)
        assert option["extra"] == max(0, payments - 200)
        assert option["cost"] == option["fee"] + option["extra"] * 129
        assert option["baseline"] == 129 * (payments - 5)
        assert option["difference"] == option["baseline"] - option["cost"] > 0
        assert all(
            option["cost"] <= fee + max(0, payments - n) * 129
            for n, fee in enumerate(prime.FEES, 5)
        )


def test_month_and_portrait_honor_minimum_subscription(books):
    s, _ = books
    assert "paymentOption" not in offer(s, 5)
    assert offer(s, 201)["paymentOption"]["cost"] == 4219
    row = offer(s)
    paid = offer(s, income=49999)
    assert paid["monthly"] == 490 and paid["total"] == 1522
    assert row["monthly"] == 0 and row["total"] == 1032
    assert (
        row["delta"]
        == 1032
        - scenarios.calculate(s, scenarios.Scenario(payments=13))["base"]["total"]
    )
    profile = portrait(s)
    assert not profile["estimate"] and profile["total"] == 1032
    assert portrait(s, 1000)["estimate"]
    assert paid["paymentOption"] == profile["paymentOption"] == row["paymentOption"]
    assert profile["paymentOption"]["difference"] == 492
    for r in (row, profile):
        assert sorted(
            e["doc"] for e in r["evidence"] if e["url"].endswith("#page=3")
        ) == ["sber", "sber-support"]
    assert all("paymentOption" not in row for row in knowledge.costs(s))
    assert all(
        "paymentOption" not in r
        for r in scenarios.calculate(s, scenarios.Scenario(), all_bases=True)[1]
    )


@pytest.mark.parametrize(
    "change",
    [
        {"active": False},
        {"date": "2027-02-28"},
        {"start": "2027-01-01"},
        {"end": "2026-12-29"},
        {"url": "https://example.org/new.pdf"},
        {"hash": "f" * 64},
        {"bank": "vtb"},
        {"clipped": True},
        {"duplicateOf": "old"},
        {"rows": [dict(service="payment", status="rejected", loc="Стр. 3")]},
    ],
)
def test_replaced_or_ineligible_appendix_preserves_baseline(books, change):
    s, bank = books
    bank["sber-support"].update(change)
    row = offer(s)
    assert "paymentOption" not in row and row["total"] == 1032
    assert all(e["doc"] == "sber" for e in row["evidence"])


@pytest.mark.parametrize("key", ["sber", "sber-support"])
def test_conflicting_or_corrupt_original_and_links(books, key):
    s, bank = books
    doc = bank[key]
    s["docs"].append(dict(doc, id="new-file", hash="d" * 64))
    assert "paymentOption" not in offer(s)
    s["docs"].pop()
    path = store.ROOT / "files" / (doc["hash"] + ".pdf")
    path.write_bytes(b"changed")
    assert "paymentOption" not in offer(s)
    target = path.rename(path.with_suffix(".copy"))
    assert "paymentOption" not in offer(s)
    path.symlink_to(target)
    assert "paymentOption" not in portrait(s)


def test_failed_appendix_does_not_look_like_a_missing_basic_month(books):
    s, bank = books
    assert "paymentOption" not in offer(s, as_of="2026-12-15")
    url = bank["sber-support"]["url"]
    seen = [dict(state="error", url=url), dict(state="deferred", url=url)]
    s["checks"] = {"sber": dict(date="2026-12-30", attempts=seen)}
    assert "paymentOption" not in offer(s)
    assert not scenarios.calculate(s, scenarios.Scenario())["excludedSources"]
    seen.append(dict(state="ok", url=url))
    assert offer(s)["paymentOption"]["difference"] == 492


def test_tool_has_separate_scope_and_primary_sources(books):
    s, _ = books
    citations = []
    tools = {tool.tool_name: tool for tool in assistant.tools_for(s, citations)}
    for name, args in [
        ("compare_month", {}),
        ("compare_portrait", dict(segment="ЮЛ", person=0, own=0, cash=0)),
    ]:
        answer = json.loads(
            tools[name](bank="sber", payments=13, income=500000, **args)
        )
        r = next(x for x in answer["rows"] if x["bank"] == "sber")
        assert "подписку" in r["paymentOption"]["scope"]
        assert int(r["total"]) == 1032
        assert {
            x["url"] for x in citations if x["bank"] == "sber" and x["loc"] == "Стр. 3"
        } == {"/api/file/sber#page=3", "/api/file/sber-support#page=3"}


def test_ocr_uses_complete_pairs_and_requires_agreement_with_visual_check():
    with pytest.raises(ValueError, match="редакция"):
        check.verify(b"not the reviewed PDF")
    a = list(enumerate(prime.FEES, 5))
    b, c = a.copy(), a.copy()
    b[38] = (3, 1950)
    assert check.reconcile([a, b, c])["differences"][0]["limit"] == 43
    c[38] = (43, 195)
    with pytest.raises(ValueError, match="43"):
        check.reconcile([a, b, c])
    with pytest.raises(ValueError, match="43"):
        check.reconcile([a, b, b])
    with pytest.raises(ValueError, match="полных"):
        check.reconcile([a, b, c[:-1]])
