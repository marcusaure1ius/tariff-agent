from decimal import Decimal

import pytest
from pydantic import ValidationError

from app import (
    extraction,
    jobs,
    knowledge,
    market,
    polza,
    portrait_advice,
    profiles,
    scenarios,
    store,
    supplement,
)
from app.sources import SUPPORT


@pytest.fixture
def historical_books(monkeypatch):
    """All four VTB plans below use the auxiliary December 14–20 workbook."""
    monkeypatch.setattr(store, "now", lambda: "2026-12-18T12:00:00+03:00")


def state():
    return dict(
        docs=[
            dict(
                id=k,
                title=k,
                bank="alfa"
                if k in scenarios.ALFA
                else "tochka"
                if k in ("license", "all_license", "all_bank")
                else k,
                hash=h,
                date="2026-01-01",
                rows=[],
                active=True,
                url="https://tochka.com/active/",
            )
            for k, h in scenarios.EDITIONS.items()
        ]
        + [
            dict(
                id=k + "-support",
                bank=k,
                title=title,
                hash=h,
                date="2026-12-14",
                active=True,
                url=url,
                rows=[],
            )
            for k, (url, title, h) in SUPPORT.items()
        ]
    )


def scenario(**kwargs):
    return scenarios.calculate(state(), scenarios.Scenario(**kwargs))


def find(result, bank, plan):
    return next(x for x in result["offers"] if x["bank"] == bank and x["plan"] == plan)


@pytest.mark.usefixtures("historical_books")
def test_profile():
    result = scenario()
    assert len(result["plans"]) == 8
    assert len(result["offers"]) == 22
    assert result["base"]["total"] == 1043
    assert find(result, "tbank", "Простой")["delta"] == -63
    assert find(result, "vtb", "Всё по делу")["total"] == 846
    assert find(result, "raif", "Суперноль")["credit"] == 4950
    assert find(result, "sber", "Бизнес Прайм")["total"] == 645
    assert find(result, "wb", "Бизнес Лайт")["total"] == 375
    assert {e["doc"] for e in find(result, "tochka", "Начало")["evidence"]} == {
        "tochka",
        "license",
    }
    for x in result["offers"]:
        assert x["evidence"] and all(
            e["url"].endswith("#page=" + e["loc"].split()[1]) for e in x["evidence"]
        )
        assert x["total"] == x["monthly"] + x["transfers"] + x["credit"]
        assert x["delta"] == x["total"] - result["base"]["total"]


@pytest.mark.parametrize(
    "plan,amount,n,total",
    [
        ("Ноль за обслуживание", 1000000, 3, 0),
        ("Ноль за обслуживание", 1000001, 4, 1139),
        ("Простой", 750000, 15, 7500),
        ("Простой", 750001, 15, Decimal("7500.02")),
        ("Простой", 2000100, 15, Decimal("35628.50")),
        ("Быстрое развитие", 0, 26, 2049),
        ("Специальный выбор", 1, 11, 3019),
        ("Все, что надо", 1, 501, 12009),
        ("Уверенное начало", 1, 11, 1069),
        ("Удачный выбор", 1, 41, 4029),
    ],
)
def test_thresholds(plan, amount, n, total):
    assert scenario(plan=plan, income=amount, payments=n)["base"]["total"] == total


def test_conditional():
    assert find(scenario(card=150000), "tbank", "Простой")["total"] == 490
    assert find(scenario(card=149999), "tbank", "Простой")["total"] == 980
    assert find(scenario(income=49999), "sber", "Бизнес Прайм")["monthly"] == 490
    assert find(scenario(income=50000), "sber", "Бизнес Прайм")["monthly"] == 0
    assert not any(x["bank"] == "raif" for x in scenario(region="")["offers"])
    assert not any(x["plan"] == "Ноль" for x in scenario(young_ip=True)["offers"])
    ip = scenario(segment="ИП", young_ip=True)
    assert find(ip, "tochka", "Ноль")["total"] == 750
    assert find(ip, "ozon", "PRO")["total"] == 19990
    assert find(ip, "wb", "Бизнес Топ")["total"] == 18990
    assert scenario(income=0, payments=0)["error"]
    with pytest.raises(ValidationError):
        scenario(payments=-1)
    with pytest.raises(ValidationError):
        scenario(income=float("nan"))


def test_editions():
    s = state()
    by_id = {x["id"]: x for x in s["docs"]}
    by_id["license"]["active"] = False
    by_id["all_license"]["active"] = False
    by_id["tbank"]["hash"] = "new"
    by_id["wb"]["start"] = "2099-12-01"
    by_id["ozon"]["rows"] = [
        dict(plan="Начальный", status="rejected", service="monthly", loc="Стр. 11")
    ]
    result = scenarios.calculate(s, scenarios.Scenario())
    assert not any(
        x["bank"] in ("tochka", "tbank", "wb") or x["plan"] == "Начальный"
        for x in result["offers"]
    )
    by_id["SP384"]["active"] = False
    assert not scenarios.calculate(s, scenarios.Scenario(plan=scenarios.DEFAULT))[
        "offers"
    ]
    assert not scenarios.calculate(dict(docs=[]), scenarios.Scenario())["offers"]


def test_short_pages():
    u = next(iter(supplement.HELP))
    s = state()
    page = supplement.extract(
        "modul", u, "Комиссия за обслуживание Дата публикации 2024. Пояснение."
    )
    assert page and not supplement.extract("modul", u, "HTTP 403")
    assert not supplement.extract("psb", supplement.PSB, "РКО")
    supplement.merge(s, [page], "2026-01-01")
    supplement.merge(s, [page], "2026-01-02")
    supplement.merge(s, [dict(page, hash="new")], "2026-01-03")
    assert [r["active"] for r in s["references"]] == [False, True]
    assert len(s["docs"]) == len(scenarios.EDITIONS) + len(SUPPORT)


def test_drain(monkeypatch):
    monkeypatch.setenv("POLZA_API_KEY", "test")
    monkeypatch.setenv("EXTRACT_WORKERS", "2")
    store.initialize()
    with store.LOCK:
        s = store.load()
        s["docs"] = [dict(id="x", active=True, bank="alfa", rows=[], queued=True)]
        s["queue"] = [dict(doc="x", index=i, loc="page", image=False) for i in range(2)]
        store.commit(s)
    monkeypatch.setattr(
        extraction,
        "chunks",
        lambda d: [({"page": "a" * 650}, False), ({"page": "b"}, False)],
    )

    def run(d, content, image):
        if content["page"] == "b":
            raise ValueError()
        return [], 0, len(content["page"]) >= 460

    monkeypatch.setattr(extraction, "run", run)
    assert jobs.enqueue("drain") == jobs.enqueue("drain")
    assert extraction.process(None) == 6
    remaining = store.load()["queue"]
    assert len(remaining) == 1 and remaining[0]["attempts"] == 3


def test_drain_budget(monkeypatch):
    monkeypatch.setenv("POLZA_API_KEY", "test")
    store.initialize()
    with store.LOCK:
        s = store.load()
        s["docs"] = [dict(id="x", active=True, bank="alfa", rows=[], queued=True)]
        s["queue"] = [dict(doc="x", index=0, loc="page", image=False)]
        store.commit(s)
    monkeypatch.setattr(extraction, "chunks", lambda d: [({"page": "text"}, False)])
    monkeypatch.setattr(extraction, "run", lambda *a: polza.reserve("test", 1, "test"))
    polza.reserve("test", 500, "test")
    progress = []
    assert extraction.process(None, progress=lambda n, msg: progress.append(msg)) == 0
    assert "Лимит" in progress[-1] and len(store.load()["queue"]) == 1
    assert (
        extraction.process(
            None, day="2025-01-01", progress=lambda n, msg: progress.append(msg)
        )
        == 0
    )
    assert "сутки" in progress[-1] and polza.report()["reserved"] == 500


def test_flash_limits(monkeypatch):
    import httpx

    from app import config

    monkeypatch.setenv("RADAR_MODEL", config.FLASH)

    def empty(path, payload, purpose):
        assert payload["reasoning"] == {"effort": "none"}
        assert payload["response_format"]["type"] == "json_object"
        return httpx.Response(
            200,
            json={
                "usage": {"completion_tokens_details": {"reasoning_tokens": 3000}},
                "choices": [{"finish_reason": "length", "message": {"content": ""}}],
            },
        )

    monkeypatch.setattr(polza, "call", empty)
    with pytest.raises(polza.BudgetError):
        polza.structured([], extraction.Response, tokens=3000)


def test_recent_extraction_cost(monkeypatch):
    from app import main

    store.initialize()
    for purpose, amount in [("news", 1), ("extract", 0.15), ("extract", 0.25)]:
        rid = polza.reserve(polza.model(), 1, purpose)
        polza.settle(rid, amount, "ok")
    s = store.load()
    s["queue"] = [dict(doc="a", index=3, image=False, offset=i) for i in [0, 500]]
    b = main.overview(s)["budget"]
    assert b["fragments"] == 1 and b["remainingPages"] == 2
    assert b["estimate"] == 0.4


def test_agent_month_cites_both_banks():
    import json

    from app import assistant

    references = []
    tool = next(
        t
        for t in assistant.tools_for(state(), references)
        if t.tool_name == "compare_month"
    )
    result = json.loads(tool(income=500000, payments=10, bank="tbank"))
    assert [r["bank"] for r in result["rows"]] == ["alfa", "tbank", "tbank", "tbank"]
    assert int(result["rows"][1]["delta"]) == -63
    for row in result["rows"]:
        assert all(references[i - 1]["bank"] == row["bank"] for i in row["refs"])


def portraits(index=0, s=None, **changes):
    p = list(profiles.presets())[index]["profile"] | changes
    return {
        (r["bank"], r["plan"], r["addon"]): r
        for r in profiles.compare(s or state(), profiles.Profile(**p))
    }


@pytest.mark.parametrize(
    "code,pivot,minimum,upper,access",
    [("SP313", 200000, 159, 150, "new"), ("SP308", 1000000, 199, 50, "existing")],
)
def test_atm_floor_is_only_in_first_shared_band(code, pivot, minimum, upper, access):
    plan = scenarios.ALFA[code][0]

    def withdrawal(prior, first=False, cash=1000):
        row = portraits(person=prior, person_count=1, cash=cash, cash_first=first)[
            "alfa", plan, ""
        ]
        assert row["access"] == access
        assert "только при использовании диапазона" in row["terms"]["cash"]
        return row["costs"]["cash"]

    assert withdrawal(pivot - 100) == minimum
    assert withdrawal(pivot) == withdrawal(pivot + 1) == upper
    assert withdrawal(pivot, first=True) == minimum
    assert withdrawal(pivot, cash=0) == 0
    assert withdrawal(pivot - 100, cash=10100) == (
        Decimal("1504") if code == "SP313" else Decimal("502.2")
    )


def test_flat_atm_with_shared_turnover_still_keeps_its_floor():
    assert profiles.parameters("SP385")["shared"]
    assert not profiles.parameters("SP188")["shared"]
    assert profiles.minimum_limit("SP385") is None
    assert (
        portraits(person=1000000, cash=1000)["alfa", scenarios.ALFA["SP385"][0], ""][
            "costs"
        ]["cash"]
        == 229
    )


def test_mandatory_fee_retains_evidence_but_cannot_win_or_set_a_price_difference():
    from datetime import date

    from app import tariff_bundles

    plan = scenarios.ALFA["SP313"][0]
    month = scenario(plan=plan)
    assert month["base"]["missingFee"] == scenarios.RISK_NOTE
    assert month["offers"] and all(x["delta"] is None for x in month["offers"])
    assert {"Стр. 4", "Стр. 15"}.issubset({x["loc"] for x in month["base"]["evidence"]})
    row = portraits()["alfa", plan, ""]
    assert row["estimate"] and row["missingFee"] == scenarios.RISK_NOTE
    for mode in ("price", "fit", plan):
        assert portrait_advice.select([row], mode) is None
    assert portrait_advice.explain({}, None, row, [{}], [])["missing"] == "alfa"
    # Legacy data contain no missingFee or estimate field.
    legacy = dict(bank="alfa", plan=plan)
    for candidate in (row, legacy):
        assert tariff_bundles.composition(candidate, None, date(2026, 12, 30)) == (
            None,
            scenarios.RISK_NOTE,
        )
    k = f"ip0|alfa|{plan}|"
    s = {
        "profile_days": {
            "2026-12-30": {k: ["2990", 0, "all"], "other": ["10", 1, "new"]}
        }
    }
    assert list(knowledge.comparable_days(s)["2026-12-30"]) == ["other"]
    assert k in s["profile_days"]["2026-12-30"]


@pytest.mark.parametrize("different_source", [False, True])
def test_repricing_previous_atm_floor_does_not_announce_a_bank_change(different_source):
    preset = next(profiles.presets())["profile"] | dict(
        person=1000000, person_count=1, cash=1000
    )
    s = dict(state(), custom_profiles=[dict(id="custom", name="Тест", profile=preset)])
    current = next(
        r
        for r in knowledge.costs(s)
        if r["profile"] == "custom" and r["plan"] == scenarios.ALFA["SP308"][0]
    )
    assert Decimal(current["costs"]["cash"]) == 50
    prior = dict(
        current,
        costs=dict(current["costs"], cash="199"),
        total=str(Decimal(current["total"]) + 149),
    )
    del prior["pricingRevision"]
    if different_source:
        prior["docs"] = ["previous-edition"]
    key = knowledge.identity(prior)
    s["profile_prices"] = {key: prior}
    knowledge.checkpoint(s, store.now(), update_index=False)
    knowledge.checkpoint(s, store.now(), update_index=False)
    assert s["profile_prices"][key]["costs"] == current["costs"]
    assert len(s["profile_history"]) == int(different_source)


@pytest.mark.usefixtures("historical_books")
def test_deck_profiles_and_evidence():
    presets = list(profiles.presets())
    assert len(set(r["id"] for r in presets)) == 12
    assert [
        (r["profile"]["payments"], r["profile"]["own"])
        for r in presets
        if r["profile"]["income"] == 1400000
    ] == [(6, 281000), (10, 464000)]
    for i in range(12):
        result = portraits(i)
        assert len(result) == (33 if i < 6 else 32)
        assert (("alfa", scenarios.DEFAULT, "Начало") in result) is (i < 6)
        for r in result.values():
            assert sum(r["costs"].values()) == r["total"]
            assert all(
                (
                    e["url"].endswith("#page=" + e["loc"].split()[1])
                    if e["loc"].startswith("Стр.")
                    else (
                        e["url"] == "/api/file/vtb-support"
                        and e["loc"].startswith("Лист 1_1")
                    )
                    or (r["estimate"] and "www.sberbank.ru/" in e["url"])
                )
                for e in r["evidence"]
            )
    ip = portraits()
    zero = ip["alfa", scenarios.DEFAULT, ""]
    assert zero["total"] == 903
    assert zero["costs"]["own"] == 474 and zero["costs"]["cash"] == 429
    assert ip["tochka", "Начало", ""]["total"] == 950
    assert ip["tbank", "Простой", ""]["total"] == 882
    assert portraits(6)["alfa", scenarios.DEFAULT, ""]["total"] == Decimal("1767.50")
    with pytest.raises(ValidationError):
        portraits(6, own=1)


def test_tiers_fixed_components_and_order():
    key = ("alfa", scenarios.DEFAULT, "")
    assert portraits(own=100000, cash=1)[key]["total"] == 129
    assert portraits(own=100001, cash=0)[key]["total"] == Decimal("149.03")
    assert portraits(own=240000, own_count=2, cash=0)[key]["total"] == 3500 + 298
    key = ("alfa", "Быстрое развитие", "")
    assert portraits(2)[key]["costs"]["cash"] == 1075
    assert portraits(2, cash_first=True)[key]["costs"]["person"] == 833
    assert portraits(2)["alfa", "Быстрое развитие", "Альфа-платежи"]["total"] == 3680
    assert portraits(2)["tochka", "Начало", ""]["total"] == 950 + 2100 * 2 + 1500
    assert (
        portraits(person=410000)["alfa", "Высокие обороты", ""]["costs"]["person"]
        == 169
    )


@pytest.mark.usefixtures("historical_books")
def test_knowledge_refs_and_rejected_edition():
    s = state()
    rows = knowledge.catalogue(s)["rules"]
    assert len(rows) == 156 and all(r["evidence"] for r in rows)
    assert {r["service"] for r in rows if r["group"] == "Переводы физлицам"} == {
        "own",
        "person",
    }
    assert all(r["service"] == "withdraw" for r in rows if r["group"] == "Наличные")
    d = {x["id"]: x for x in s["docs"]}
    d["all_license"]["active"] = False
    d["SP384"]["rows"] = [
        dict(
            plan=scenarios.DEFAULT, loc="Стр. 38", service="withdraw", status="rejected"
        )
    ]
    results = portraits(s=s)
    assert not any(k[1] in (scenarios.DEFAULT, "Можно всё") for k in results)
    assert not any(
        r["plan"] == scenarios.DEFAULT and r["service"] == "withdraw"
        for r in knowledge.rulebook(s)
    )


@pytest.mark.usefixtures("historical_books")
def test_history_and_missing_checkpoint(monkeypatch):
    s = dict(state(), history=[])
    stamp = store.now()
    knowledge.checkpoint(s, stamp)
    assert len(s["profile_prices"]) == 390 and not knowledge.alerts(s)
    name, fee, *other = scenarios.ALFA["SP377"]
    monkeypatch.setitem(scenarios.ALFA, "SP377", (name, fee + 150, *other))
    knowledge.checkpoint(s, stamp)
    knowledge.checkpoint(s, stamp)
    assert len(s["profile_history"]) == 24
    assert len(knowledge.alerts(s)) == 24
    assert {r["title"] for r in knowledge.alerts(s) if r["profile"] == "ip0"} == {
        "ИП · 242 000 ₽ · 2 плат."
    }
    for watch in (
        dict(enabled=False),
        dict(bank="tochka"),
        dict(group="Наличные"),
        dict(threshold=151),
    ):
        s["watch"] = watch
        assert not knowledge.alerts(s)
    s["watch"] = dict(threshold=150)
    assert knowledge.alerts(s)
    next(d for d in s["docs"] if d["id"] == "SP377")["hash"] = "new"
    knowledge.checkpoint(s, stamp)
    assert len(s["profile_history"]) == 24
    assert len([r for r in knowledge.alerts(s) if r["type"] == "missing"]) == 1


def test_overnight_alerts(monkeypatch):
    monkeypatch.setattr(store, "now", lambda: "2026-12-14T09:00:00+03:00")
    event = dict(date="2026-12-13T21:00:00+03:00", bank="alfa", service="person")
    old = dict(event, date="2026-12-13T08:59:59+03:00")
    s = dict(history=[event, old, dict(old, start="2026-12-14")])
    assert len(knowledge.alerts(s)) == 2
    s["watch"] = dict(days=7, group="Переводы физлицам")
    assert len(knowledge.alerts(s)) == 3


@pytest.mark.usefixtures("historical_books")
def test_profile_api_and_notification_preferences():
    from fastapi.testclient import TestClient

    from app import main

    with TestClient(main.app, headers={"X-Tariff": "local"}) as c:
        with store.LOCK:
            s = store.load()
            s.update(state())
            store.commit(s)
        result = c.get("/api/profiles").json()
        assert len(result["prices"]) == 390
        payload = result["presets"][0]["profile"]
        assert len(c.post("/api/profiles/calculate", json=payload).json()) == 33
        assert (
            c.post(
                "/api/profiles/calculate", json=payload | {"segment": "ЮЛ"}
            ).status_code
            == 422
        )
        watch = {
            "bank": "alfa",
            "group": "Переводы физлицам",
            "threshold": 100,
            "days": 7,
        }
        assert c.post("/api/watch", json=watch).status_code == 200
        assert c.get("/api/knowledge").json()["watch"]["threshold"] == 100
        assert c.post("/api/watch", json={"group": "unknown"}).status_code == 422
        assert c.get("/api/knowledge").json()["watch"]["group"] == watch["group"]


def test_coverage_counts_unique_services_and_loses_only_unavailable_pairs():
    s = state()
    banks = ["alfa", "raif", "tbank", "psb"]
    result = knowledge.comparison_coverage(s, banks)
    assert len(result["alfa"]["covered"]) == len(knowledge.SCOPE) == 7
    assert result["alfa"]["comparable"] == []
    assert set(result["raif"]["comparable"]) == {
        "monthly",
        "payment",
        "credit",
        "own",
        "person",
        "withdraw",
    }
    assert len(result["tbank"]["comparable"]) == 5
    assert result["psb"]["covered"] == []
    for doc in s["docs"]:
        if doc["bank"] == "alfa":
            doc["start"] = "2099-01-01"
    later = knowledge.comparison_coverage(s, banks)
    assert not later["alfa"]["covered"]
    assert later["raif"]["covered"] == result["raif"]["covered"]
    assert not later["raif"]["comparable"]


def test_coverage_separates_rates_by_profile():
    s = state()
    for doc in s["docs"]:
        if doc["id"] in {"SP384", "sber", "raif"}:
            doc["key"] = doc["id"]
            doc["rows"] = [
                dict(
                    id=doc["id"],
                    approved=True,
                    service="card",
                    plan="Тест",
                    segment="ИП" if doc["bank"] == "raif" else "ЮЛ",
                    currency="RUB",
                    region="Москва",
                    unit="₽",
                    period="месяц",
                    variant="обычный",
                    start="2026-01-01",
                    amount=0,
                )
            ]
    result = knowledge.comparison_coverage(s, ["alfa", "sber", "raif"])
    assert result["raif"]["rates"] == ["card"]
    assert not result["raif"]["pairedRates"]
    assert result["sber"]["pairedRates"] == result["alfa"]["pairedRates"] == ["card"]
    assert "card" not in result["sber"]["covered"]


def test_live_coverage_separates_check_results_from_saved_rules():
    now = store.now()
    s = dict(
        state(),
        products=[],
        checks={
            "alfa": dict(date=now, count=1),
            "tbank": dict(date=now, count=1, skipped=2),
            "sber": dict(date=now, count=0, failed=["url"], lastSuccess="2025-01-01"),
            "vtb": dict(date="2025-01-01T10:00:00+03:00", count=2),
        },
        jobs=[dict(status="running", keys=["tbank", "raif"], done=["tbank"])],
    )
    rows = {r["bank"]: r for r in market.live_coverage(s)}
    assert rows["alfa"]["update"] == "checked"
    assert rows["tbank"]["update"] == "partial"
    assert rows["sber"]["update"] == "failed" and rows["sber"]["comparable"]
    assert rows["sber"]["lastSuccess"] == "2025-01-01"
    assert rows["vtb"]["stale"] and not rows["alfa"]["stale"]
    assert rows["raif"]["update"] == "running"
    assert rows["psb"]["update"] == "never"


def test_replaced_rulebook_requires_new_review_only_for_its_series():
    s = state()
    old = next(d for d in s["docs"] if d["bank"] == "ozon")
    old.update(active=False, key="account")
    s["docs"].extend(
        [
            dict(old, id="other", active=True, hash="other", key="cards"),
            dict(old, id="new", active=True, hash="unverified"),
        ]
    )
    row = knowledge.comparison_coverage(s, ["alfa", "ozon"])["ozon"]
    assert row["revisionsToCheck"] == ["new"]
    assert not row["covered"] and not row["comparable"]


def test_portfolio_simulation_is_local_and_reprices_addons_and_shared_tiers():
    from copy import deepcopy

    s = state()
    original = deepcopy(s)
    before = list(knowledge.costs(s))
    h = profiles.Hypothesis(
        plan="Быстрое развитие",
        monthly=1490,
        own=500000,
        person=200000,
        rate=1,
        subscription=0,
        volume=1000000,
    )
    after = list(knowledge.costs(s, hypothesis=h))

    def row(rows, profile, addon=""):
        return next(
            r
            for r in rows
            if r["profile"] == profile and r["plan"] == h.plan and r["addon"] == addon
        )

    assert Decimal(row(after, "ip1")["total"]) == 1490
    assert row(after, "ip2")["paid"] == ["cash"]
    assert Decimal(row(after, "ip2", "Альфа-платежи")["total"]) == 1490
    assert sorted(
        (knowledge.identity(r), r["total"]) for r in before if r["plan"] != h.plan
    ) == sorted(
        (knowledge.identity(r), r["total"]) for r in after if r["plan"] != h.plan
    )
    assert before == list(knowledge.costs(s)) and s == original
    assert profiles.shifted([(100, 0), (500, 1), (None, 2)], 600) == [
        (600, 0),
        (None, 2),
    ]
    with pytest.raises(ValidationError):
        profiles.Hypothesis(plan=h.plan, rate=-1)
    with pytest.raises(ValidationError):
        profiles.Hypothesis(plan="Простой", payments=5)


@pytest.mark.usefixtures("historical_books")
def test_portfolio_day_and_saved_profile_api():
    from fastapi.testclient import TestClient

    from app import main

    with TestClient(main.app, headers={"X-Tariff": "local"}) as c:
        with store.LOCK:
            s = store.load()
            s.update(state())
            knowledge.checkpoint(s, "2026-12-18T09:00:00+03:00")
            knowledge.checkpoint(s, "2026-12-18T12:00:00+03:00")
            store.commit(s)
        a = c.get("/api/profiles").json()
        assert len(a["insights"]) == 12
        assert a["insights"] == s["profile_insights"]["rows"]
        custom = c.post(
            "/api/profiles/insights",
            json={"profile": a["presets"][0]["profile"], "bank": "sber"},
        ).json()["custom"]
        assert custom["estimates"][0]["estimate"] and not custom["rivals"]
        assert custom["status"] == "preliminary"
        assert "rank" not in custom and "proposal" not in custom
        assert len(a["days"]) == 1
        # 12 missing mandatory fees and 12 ATM estimates have no ranked price.
        assert len(a["days"]["2026-12-18"]) == 366
        assert (
            len(a["prices"]) == 390
            and sum(bool(r.get("missingFee")) for r in a["prices"]) == 12
        )
        assert (
            c.post(
                "/api/profiles/simulate",
                json={"plan": scenarios.ALFA["SP313"][0], "monthly": 0},
            ).status_code
            == 422
        )
        payload = {
            "name": "Мой клиент",
            "profile": a["presets"][0]["profile"],
            "band": "0–10",
        }
        assert (
            c.post(
                "/api/profiles/simulate",
                json={"plan": "Быстрое развитие", "monthly": 0},
            ).status_code
            == 200
        )
        assert c.get("/api/profiles").json() == a
        archive = {k: s[k] for k in ("rko_days", "rko_offers")}
        new = c.post("/api/profiles/save", json=payload).json()
        current = store.load()
        assert all(current[k] == v for k, v in archive.items())
        assert new["id"].startswith("user-")
        assert c.post("/api/profiles/save", json=payload).status_code == 422
        b = c.get("/api/profiles").json()
        assert b["insights"][new["id"]] == b["insights"]["ip0"]
        assert len(b["presets"]) == 13 and b["presets"][-1]["share"] is None
        assert len([r for r in b["prices"] if r["profile"] == new["id"]]) == 33
        assert b["history"] == []


def test_agent_portrait_uses_full_pricing_and_exact_documents():
    import json

    from app import assistant

    references = []
    tool = next(
        t
        for t in assistant.tools_for(state(), references)
        if t.tool_name == "compare_portrait"
    )
    p = list(profiles.presets())[0]["profile"]
    result = json.loads(tool(**p, bank="tbank"))
    assert result["rows"][0]["plan"] == "Быстрое развитие"
    assert Decimal(result["delta"]) == -1108
    assert Decimal(result["advice"]["rivals"][0]["gap"]) == 1108
    assert Decimal(result["advice"]["proposal"]["after"]) < 882
    assert result["advice"]["alternative"]["refs"]
    existing = json.loads(tool(**p, bank="tbank", access="existing"))["advice"][
        "alternative"
    ]
    assert existing["access"] == "existing" and Decimal(existing["total"]) == 1380
    for row in result["rows"]:
        assert row["refs"] and all(
            references[i - 1]["bank"] == row["bank"] for i in row["refs"]
        )
    result = json.loads(tool(**p, bank="tbank", by_limits=False))
    assert Decimal(result["delta"]) == -21
    assert result["rows"][0]["limits"]["own"] == 100000
    preliminary = json.loads(tool(**p, bank="sber"))
    assert preliminary["rows"][1]["estimate"]
    assert preliminary["delta"] is None
    assert preliminary["advice"]["status"] == "preliminary"
    assert "proposal" not in preliminary["advice"]
    cashless = json.loads(tool(**dict(p, cash=0), bank="sber"))
    assert cashless["delta"] is not None and "rank" in cashless["advice"]
    assert "error" in json.loads(tool(**p, bank="psb"))


def test_increment_for_one_day_only(monkeypatch):
    monkeypatch.setenv("POLZA_BONUS_DAY", "2026-12-14")
    monkeypatch.setattr(polza, "day", lambda: "2026-12-14")
    assert polza.limit() == 1000
    polza.reserve("test", 499, "old")
    polza.reserve("test", 500, "new")
    with pytest.raises(polza.BudgetError):
        polza.reserve("test", 1.01, "more")
    monkeypatch.setattr(polza, "day", lambda: "2026-12-15")
    assert polza.limit() == 500


@pytest.mark.usefixtures("historical_books")
def test_all_presets_and_optional_supplements():
    for i in range(12):
        rows = portraits(i)
        assert {k[0] for k in rows} == {
            "alfa",
            "sber",
            "tbank",
            "tochka",
            "wb",
            "raif",
            "ozon",
            "vtb",
        }
        assert sorted(x["bank"] for x in rows.values() if x["estimate"]) == [
            "alfa",
            "sber",
        ]
        assert [x["plan"] for x in rows.values() if x.get("missingFee")] == [
            scenarios.ALFA["SP313"][0]
        ]
        assert all(r["terms"]["cash"] and r["terms"]["person"] for r in rows.values())
    s = state()
    for doc in s["docs"]:
        if doc["id"].endswith("-support"):
            doc["hash"] = "new"
    assert not any(k[0] in SUPPORT for k in portraits(s=s))


def test_ozon_joint_volume_rate_and_order():
    key = ("ozon", "Начальный", "")
    assert portraits(0)[key]["total"] == 0
    q = dict(own=140000, person=20000, cash=10000, payments=5)
    prices = portraits(**q)[key]["costs"]
    assert prices["person"] == 195 + 49 and prices["cash"] == 195
    first = portraits(**q, cash_first=True)[key]["costs"]
    assert first["cash"] == 0 and first["person"] == 390 + 49
    assert portraits(6)[key]["total"] == Decimal("267.25")
    assert portraits(own=150001, cash=0)[key]["costs"]["own"] == 1


def test_wb_limits_are_independent():
    key = ("wb", "Бизнес Лайт", "")
    prices = portraits(own=360000, person=350000, cash=113000)[key]["costs"]
    assert prices["own"] == 140 and prices["person"] == 400 and prices["cash"] == 195
    assert portraits(own=0, person=600000, cash=0)[key]["costs"]["person"] == 4900
    assert (
        portraits(own=0, person=600000, person_count=2, cash=0)[key]["costs"]["person"]
        == 4400
    )


@pytest.mark.usefixtures("historical_books")
def test_vtb_entire_order_and_external_payment():
    r = portraits(own=1000000, person=160000, cash=13000, payments=8)[
        "vtb", "Всё по делу", ""
    ]
    assert (
        r["costs"]["person"] == 3200 + 83
        and r["costs"]["cash"] == 500
        and r["costs"]["own"] == 0
    )
    key = ("vtb", "Большие обороты", "")
    assert portraits(cash=150000)[key]["costs"]["cash"] == 0
    assert portraits(cash=156000)[key]["costs"]["cash"] == 3120


def test_raif_book_example_and_sber_limits():
    # Tariff book, p. 8. Prior 100,000 then 6,000,000.
    r = portraits(own=100000, person=6000000, cash=156000)["raif", "Оптимум", ""]
    assert r["costs"]["person"] == 237500 and r["costs"]["cash"] == 2340
    assert portraits(0)["raif", "Суперноль", ""]["costs"]["cash"] == 0
    key = ("sber", "Бизнес Прайм", "")
    assert portraits()[key]["total"] == 400
    assert portraits(own=510000, cash=0)[key]["costs"]["own"] == 250
    assert portraits(6, person=400000, cash=0)[key]["costs"]["person"] == 3500
    assert not portraits(cash=0)[key]["estimate"]


def test_clf_cache_is_scoped_and_unverified(monkeypatch):
    from app import semantic_review as review

    s = state()
    d = s["docs"][0]
    row = dict(
        id="new",
        method="LLM",
        service="other",
        name="Плата за уведомления",
        approved=False,
        quote="Плата за уведомления 100 ₽",
        loc="Стр. 1",
    )
    d["rows"].append(row)
    items = list(review.pending(s).items())
    assert len(items) == 1
    monkeypatch.setattr(
        polza, "structured", lambda *a, **kw: review.Decisions(codes=["notifications"])
    )
    s["service_review"] = review.classify(items, polza.day())
    assert not review.pending(s)
    r = knowledge.catalogue(s)["records"][-1]
    assert r["kind"] == "review" and r["suggested"] and r["service"] == "notifications"
    assert row["service"] == "other" and not row["approved"]
    row["segment"] = "ИП"
    assert len(review.pending(s)) == 1
    monkeypatch.setattr(
        polza, "structured", lambda *a, **kw: review.Decisions(codes=["wrong"])
    )
    assert review.classify(items, polza.day()) == {}


def test_portrait_queue_filter_excludes_unrelated_sections():
    d = dict(bank="raif", hash=scenarios.EDITIONS["raif"])
    assert extraction.portrait_task(d, dict(loc="Стр. 6"))
    assert not extraction.portrait_task(d, dict(loc="Стр. 152"))
    assert not extraction.portrait_task(dict(d, hash="other"), dict(loc="Стр. 6"))


@pytest.mark.parametrize(
    "mode,access", [("fit", ""), ("price", ""), ("fit", "existing"), ("price", "new")]
)
def test_every_proposed_change_matches_repricing(mode, access):
    from copy import deepcopy

    s = state()
    original = deepcopy(s)
    summary = portrait_advice.analyze(
        s, portrait_advice.Query(mode=mode, access=access)
    )
    for item in profiles.presets(s):
        p = profiles.Profile(**item["profile"])
        row = summary[item["id"]]
        for rival in row["rivals"]:
            assert not access or rival["access"] in ("all", access)
            assert (
                sum(Decimal(f) for f in rival["fees"].values())
                == Decimal(rival["gap"])
                == Decimal(row["alfa"]["total"]) - Decimal(rival["total"])
            )
        if row["status"] == "lead":
            assert not row["proposal"]
            continue
        proposal = row["proposal"]
        if not proposal:
            continue
        h = profiles.Hypothesis(**proposal["hypothesis"])
        simulated = next(
            r
            for r in profiles.compare(s, p, hypothesis=h)
            if r["bank"] == "alfa" and portrait_advice.label(r) == row["alfa"]["label"]
        )
        assert (
            simulated["total"]
            == Decimal(proposal["after"])
            < Decimal(row["alfa"]["total"])
        )
        target = Decimal(row["rivals"][0]["total"])
        assert simulated["total"] - target == Decimal(proposal["gap"])
        assert proposal["reached"] == (
            simulated["total"] < target or simulated["total"] == target == 0
        )
    assert s == original


def test_portrait_advice_parity_multiple_fees_and_missing_offers():
    s = state()
    result = portrait_advice.analyze(s, portrait_advice.Query())
    assert result["ip0"]["proposal"]["after"] == "0"
    assert result["ip0"]["proposal"]["gap"] == "0"
    assert len(result["org1"]["proposal"]["changes"]) == 2
    assert result["org1"]["proposal"]["after"] == "940"
    assert result["ip5"]["proposal"]["hypothesis"]["person"] == 4066000
    assert result["org5"]["alternative"]["evidence"]
    assert Decimal(result["org5"]["alternative"]["gap"]) == 2939
    q = portrait_advice.Query(bank="psb", profile=next(profiles.presets())["profile"])
    assert portrait_advice.analyze(s, q)["custom"] == dict(
        status="missing", missing="rival"
    )
    q.bank = "wb"
    q.fixed = {"alfa": "Простой"}
    r = portrait_advice.analyze(s, q)["custom"]
    assert r["status"] == "loss" and not r["proposal"]
    q.fixed = {"alfa": "Ноль за обслуживание"}
    q.access = "existing"
    assert portrait_advice.analyze(s, q)["custom"]["missing"] == "alfa"


def test_minimum_excludes_free_cash_and_no_false_lead():
    s = state()
    p = profiles.Profile(
        segment="ИП", income=100000, payments=1, own=0, person=0, cash=0
    )
    q = portrait_advice.Query(profile=p, mode="price", bank="wb")
    r = portrait_advice.analyze(s, q)["custom"]
    assert r["status"] == "tie" and r["proposal"] is None
    h = profiles.Hypothesis(plan="Ноль за обслуживание", cash=5000)

    def fee(n):
        return next(
            r
            for r in profiles.compare(s, p.model_copy(update={"cash": n}), hypothesis=h)
            if r["plan"] == h.plan
        )["costs"]["cash"]

    assert fee(5000) == 0
    assert fee(5001) == 129


def test_profile_projection_does_not_replace_postgres_index_collections():
    from app import snapshots

    s = state()
    partial = {k: s[k] for k in snapshots.PROFILES if k in s}
    knowledge.checkpoint(partial, "2026-12-30T10:40:00+03:00", update_index=False)
    assert not {"rko_days", "rko_offers"} & partial.keys()
    assert len(partial["profile_days"]["2026-12-30"]) > 0


def interrupted():
    s = dict(state(), history=[], checks={}, check_history=[])
    for doc in s["docs"]:
        if doc["id"] in ("tbank", "sber-support", "SP377"):
            bank = doc["bank"]
            url = "https://example.org/" + doc["id"] + ".pdf"
            doc.update(
                url=url + "#page=4", profile={"region": "Москва", "segment": "ИП"}
            )
            attempt = dict(
                url=url,
                region="Москва",
                segment="ИП",
                channel="tariffs",
                state="error",
                reason="internal message",
            )
            s["check_history"].append(
                dict(key=bank, date="2026-12-16", attempts=[attempt])
            )
            s["checks"][bank] = dict(
                key=bank,
                date="2026-12-17",
                attempts=[
                    dict(attempt, channel="news", state="ok"),
                    dict(attempt, url=url + "-other", state="ok"),
                    dict(attempt, state="ok", region="Казань"),
                    dict(attempt, state="ok", segment="ЮЛ"),
                    dict(attempt, state="deferred"),
                ],
            )
    return s


@pytest.mark.usefixtures("historical_books")
def test_fresh_prices_require_each_file_and_keep_the_index_auditable():
    from app import rko_history as hist

    s = interrupted()
    sample = scenarios.Scenario()
    short = scenarios.calculate(s, sample)
    assert {r["doc"] for r in short["excludedSources"]} == {"SP377", "tbank"}
    assert any(x["bank"] == "sber" for x in short["offers"])
    assert not any(x["bank"] == "tbank" for x in short["offers"])
    assert scenarios.ALFA["SP377"][0] not in short["plans"]
    assert not scenarios.calculate(
        s, sample.model_copy(update={"plan": scenarios.ALFA["SP377"][0]})
    )["base"]
    assert not any(row["bank"] == "tbank" for row in knowledge.rulebook(s))
    missing = {"sber-support", "SP377", "tbank"}
    assert not any(missing.intersection(r["docs"]) for r in knowledge.costs(s))
    knowledge.checkpoint(s, store.now())
    day = store.now()[:10]
    assert len(s["profile_days"][day]) == len(knowledge.comparable_days(s)[day])
    assert len(s["profile_prices"]) == 390 - 72
    assert set(s[hist.CALENDAR][day]["warnings"]) == missing
    assert any(r["bank"] == "tbank" for r in s[hist.OFFERS].values())
    assert not s["profile_history"]
    for check in s["checks"].values():
        check["attempts"].append(dict(check["attempts"][-1], state="ok"))
    knowledge.checkpoint(s, store.now())
    assert not s[hist.CALENDAR][day]["warnings"]
    assert not scenarios.calculate(s, sample)["excludedSources"]
    assert len(s["profile_prices"]) == 390
    assert not s["profile_history"]


@pytest.mark.usefixtures("historical_books")
def test_no_stale_price_leaks_to_advice_simulation_or_agent_tools():
    import json

    from fastapi.testclient import TestClient

    from app import assistant, main

    s = interrupted()
    p = next(profiles.presets())["profile"]
    tools = {tool.tool_name: tool for tool in assistant.tools_for(s, [])}
    response = json.loads(tools["compare_portrait"](**p, bank="tbank"))
    assert "error" in response and "rows" not in response
    assert {r["bank"] for r in response["excludedSources"]} == {"alfa", "tbank"}
    short = json.loads(tools["compare_month"](income=500000, payments=9, bank="tbank"))
    assert not any(row["bank"] == "tbank" for row in short["rows"])
    assert {r["bank"] for r in short["excludedSources"]} == {"alfa", "tbank"}
    assert "internal message" not in str([response, short])
    with TestClient(main.app, headers={"X-Tariff": "local"}) as client:
        with store.LOCK:
            db = store.load()
            db.update(s)
            store.commit(db)
        panel = client.get("/api/profiles").json()
        assert len(panel["prices"]) == 390 - 72
        gaps = panel["excludedSources"]
        assert len(gaps) == 3
        assert all(r["attemptedAt"] == "2026-12-16" for r in gaps)
        assert "internal message" not in str(gaps) and "https://" not in str(gaps)
        assert {p for r in gaps if r["bank"] == "tbank" for p in r["plans"]} == {
            "Простой",
            "Продвинутый",
            "Профессиональный",
        }
        result = client.post("/api/profiles/calculate", json=p).json()
        assert all(r["bank"] not in {"sber", "tbank"} for r in result)
        advice = client.post(
            "/api/profiles/insights", json={"bank": "tbank", "profile": p}
        ).json()
        assert advice["custom"] == {"status": "missing", "missing": "rival"}
        request = {"plan": scenarios.ALFA["SP377"][0], "monthly": 800}
        assert client.post("/api/profiles/simulate", json=request).status_code == 422
        request["plan"] = scenarios.ALFA["SP397"][0]
        simulation = client.post("/api/profiles/simulate", json=request).json()
        for direction in ("before", "after"):
            assert simulation[direction] and all(
                r["bank"] not in {"tbank", "sber"}
                and r["plan"] != scenarios.ALFA["SP377"][0]
                for r in simulation[direction]
            )


def test_sber_estimate_needs_local_books_even_with_a_notice():
    from app import observations, portrait_tariffs

    sources = observations.PriceSources(state())
    row = dict(
        bank="sber",
        plan="Бизнес Прайм",
        estimate=True,
        evidence=[dict(url=portrait_tariffs.SBER_NOTICE)],
    )
    assert not sources.current(row)
    row["evidence"].append(dict(doc="sber-support"))
    row["evidence"].append(dict(doc="sber"))
    assert sources.current(row)
    row["evidence"][0]["url"] = "https://example.org/news"
    assert not sources.current(row)


def test_preliminary_offer_remains_visible_outside_the_rank_and_optimizer():
    s = state()
    profile = profiles.Profile(**next(profiles.presets())["profile"])
    rows = profiles.compare(s, profile)
    alfa = next(
        x for x in rows if x["bank"] == "alfa" and x["plan"] == "Быстрое развитие"
    )
    preliminary = next(x for x in rows if x["bank"] == "sber")
    verified = next(x for x in rows if x["bank"] == "tbank")
    assert preliminary["total"] < verified["total"] < alfa["total"]
    for mode in ("fit", "price"):
        assert portrait_advice.select([preliminary, verified], mode) is verified
    baseline = portrait_advice.explain(s, profile, alfa, [verified], [alfa])
    mixed = portrait_advice.explain(s, profile, alfa, [preliminary, verified], [alfa])
    assert mixed.pop("estimates") == [portrait_advice.summary(preliminary)]
    assert mixed == baseline and mixed["rank"] == 2
    partial = portrait_advice.explain(s, profile, alfa, [preliminary], [alfa])
    assert partial["status"] == "preliminary" and not partial["rivals"]
    assert {"rank", "proposal", "alternative"}.isdisjoint(partial)


def test_projection_filters_legacy_notice_prices_and_leaves_originals_intact():
    from copy import deepcopy

    from app import fingerprints

    s = state()
    p = next(profiles.presets())["profile"]
    items = [
        dict(id="cashless", profile=dict(p, cash=0)),
        dict(id="some-cash", profile=p),
    ]
    s["custom_profiles"] = items
    historical = {
        f"{key}|sber|Бизнес Прайм|": ["400", 1, "all"]
        for key in ("ip0", "org2", "some-cash", "cashless", "unknown")
    }
    stored = deepcopy(historical)
    s["profile_days"] = {"2026-12-15": historical}
    assert set(knowledge.comparable_days(s)["2026-12-15"]) == {
        "cashless|sber|Бизнес Прайм|"
    }
    assert historical == stored
    prices = list(knowledge.costs(s))
    old = fingerprints.digest([1, list(profiles.presets(s)), prices])
    s["profile_insights"] = dict(signature=old, rows={"stale": True})
    assert "stale" not in knowledge.insights(s, prices)["rows"]
    knowledge.checkpoint(s, store.now())
    latest = s["profile_days"][store.now()[:10]]
    assert [key for key in latest if "|sber|" in key] == ["cashless|sber|Бизнес Прайм|"]
    assert any(r["estimate"] for r in s["profile_prices"].values())
    assert historical == stored
