import hashlib
from datetime import datetime, timedelta

import pytest

from app import official_pages, sources, store
from app import placement_data as coverage
from app.source_map import PLACEMENTS

NOW = datetime(2026, 12, 29, 15, tzinfo=store.TZ)


def source(bank="alfa", product="deposit", state="ok", timestamp=NOW):
    return dict(
        url=PLACEMENTS[bank][product],
        kind="page",
        channel="tariffs",
        state=state,
        at=timestamp.isoformat(),
    )


def page(s, text, *, bank="alfa", product="deposit", active=True):
    key = hashlib.sha256(text.encode()).hexdigest()
    official_pages.store_text(key, text)
    url = PLACEMENTS[bank][product]
    entry = dict(
        source=url,
        url=url,
        id=store.uid(),
        bank=bank,
        title="Для бизнеса",
        first=NOW.isoformat(),
        last=NOW.isoformat(),
        hash=key,
        active=active,
    )
    s.setdefault("official_pages", []).append(entry)
    return entry


def find(s, *, product="deposit", bank="alfa", at=NOW, offers=()):
    return next(
        row
        for row in coverage.coverage(s, at=at, offers=offers)["items"]
        if row["bank"] == bank and row["product"] == product
    )


def test_full_plan_tracks_each_direction_even_when_the_source_does_not_exist():
    s = store.defaults(
        {
            "sources": [
                {
                    "name": "Дополнительный",
                    "bank": "extra",
                    "url": "https://example.org/",
                    "kind": "page",
                }
            ]
        }
    )
    data = coverage.coverage(s, at=NOW)
    assert (
        len(data["items"])
        == len(set((r["bank"], r["product"]) for r in data["items"]))
        == 105
    )
    assert all(
        r["reason"] and r["asOf"] == "2026-12-29" and r["checkedAt"] is None
        for r in data["items"]
    )
    assert data["totals"]["pairs"] == 100 and data["totals"]["complete"] == 0
    assert find(s, bank="tbank", product="savings")["status"] == "unknown"
    assert find(s)["status"] == "waiting"


@pytest.mark.parametrize(
    "line,status",
    [
        ("Ставка по депозиту определяется индивидуально.", "individual"),
        ("Условия по депозитам доступны только в личном кабинете.", "private"),
        ("Банк не предлагает депозиты для бизнеса.", "absent"),
        ("Условия по депозитам для физических лиц не публикуются.", "review"),
        ("Ставка по овернайту согласовывается индивидуально.", "review"),
        ("Ставка до 25% в год. Отправьте заявку.", "review"),
        ("Ранее банк не предлагал депозиты для бизнеса.", "review"),
    ],
)
def test_material_not_inferred_from_missing_links_or_promotional_copy(line, status):
    s = store.defaults({"checks": {"alfa": {"attempts": [source()]}}})
    page(s, line)
    result = find(s)
    assert result["status"] == status
    assert result["complete"] == (status in coverage.FINAL)
    assert result["comparable"] is False and result["terms"] == 0
    if result["complete"]:
        assert result["proof"][0]["quote"] == line
    assert find(s, at=NOW + timedelta(days=2))["status"] == "stale"


def test_failed_parser_and_deferred_link_never_make_prior_declarations_current():
    s = store.defaults(
        {"checks": {"alfa": {"attempts": [source(), source(state="parse_error")]}}}
    )
    page(s, "Ставка по депозиту устанавливается индивидуально.")
    assert find(s)["status"] == "failed"
    s["checks"]["alfa"]["attempts"] = [source(state="deferred")]
    waiting = find(s)
    assert waiting["status"] == "waiting" and waiting["checkedAt"] is None
    s["checks"]["alfa"]["attempts"] = [source()]
    page(s, "Банк не предлагает депозиты для бизнеса.")
    assert find(s)["status"] == "review"


def test_catalog_is_a_clue_not_automatic_rate_or_confirmed_absence():
    sample = dict(
        bank="tbank",
        url="https://www.tbank.ru/business/save/",
        title="Накопительный счёт для бизнеса",
        seen=NOW.isoformat(),
    )
    s = store.defaults(
        {
            "products": [
                sample,
                dict(sample, url="https://other.tld/savings"),
                dict(
                    sample,
                    title="Накопительный счёт для физических лиц",
                    url="https://www.tbank.ru/savings/",
                ),
            ]
        }
    )
    r = find(s, bank="tbank", product="savings")
    assert len(r["candidates"]) == 1 and r["status"] == "candidate"
    assert r["checkedAt"] is None and not r["complete"] and not r["comparable"]
    s["products"] = []
    s["checks"]["tbank"] = dict(
        attempts=[
            dict(
                kind="catalog",
                url=sources.CATALOGS["tbank"],
                state="error",
                at=NOW.isoformat(),
            )
        ]
    )
    r = find(s, bank="tbank", product="savings")
    assert r["catalog"]["at"] and r["status"] == "failed" and r["checkedAt"] is None


def test_terms_and_comparability_are_separate_from_freshness():
    s = store.defaults({"checks": {"alfa": {"attempts": [source()]}}})
    fact = dict(verified=True, bank="alfa", product="deposit", comparable=False)
    r = find(s, offers=[fact])
    assert r["complete"] and not r["comparable"]
    assert find(s, offers=[dict(fact, comparable=True)])["comparable"]
    s["checks"]["alfa"]["attempts"] = [source(state="error")]
    assert not find(s, offers=[dict(fact, comparable=True)])["comparable"]


def test_catalog_can_also_be_a_business_page_without_impersonating_a_product_check():
    s = store.defaults(
        {
            "checks": {
                "tbank": dict(
                    date=NOW.isoformat(),
                    attempts=[
                        dict(
                            kind="page",
                            url=sources.CATALOGS["tbank"],
                            state="ok",
                            at=NOW.isoformat(),
                        )
                    ],
                )
            }
        }
    )
    row = find(s, bank="tbank", product="savings")
    assert row["catalog"] == {
        "at": NOW.isoformat(),
        "url": sources.CATALOGS["tbank"],
        "status": "ok",
    }
    assert row["checkedAt"] is None and row["bankCheckedAt"] == NOW.isoformat()
    assert row["status"] == "unknown"


def test_postponing_a_document_does_not_replace_last_attempt_or_resolve_error():
    before = NOW - timedelta(hours=4)
    s = store.defaults(
        dict(
            checks={"alfa": {"attempts": [source(state="deferred")]}},
            check_history=[
                dict(key="alfa", attempts=[source(state="error", timestamp=before)])
            ],
        )
    )
    row = find(s)
    assert row["checkedAt"] == before.isoformat() and row["status"] == "failed"
    assert row["sources"][0]["deferredAt"] == NOW.isoformat()
    s["check_history"][0]["attempts"] = [source(timestamp=before)]
    row = find(s)
    assert row["checkedAt"] == before.isoformat() and row["status"] == "waiting"
    s["checks"]["alfa"]["attempts"].append(source())
    row = find(s)
    assert not row["sources"][0]["deferredAt"] and row["checkedAt"] == NOW.isoformat()


def test_business_product_hints_exclude_custody_machines_and_duplicate_campaigns():
    b = "https://www.tbank.ru/business/"
    state = store.defaults(
        dict(
            products=[
                dict(bank="tbank", url=b + path, title=name)
                for name, path in (
                    ("Депозитарные услуги", "custody"),
                    ("Депозитарий", "depository"),
                    ("Автоматизированная депозитная машина", "atm"),
                    ("Депозит с пополнением", "classic"),
                    ("Депозиты для бизнеса", "classic?internal_source=menu"),
                    ("Депозиты для бизнеса", "classic?region=16"),
                    ("Депозит для физических лиц", "personal"),
                    ("Автоматически откладывать средства на налоги", "savetax"),
                )
            ]
        )
    )
    assert {x["url"] for x in find(state, bank="tbank")["candidates"]} == {
        b + "classic",
        b + "classic?region=16",
    }
    assert [
        x["url"] for x in find(state, bank="tbank", product="tax")["candidates"]
    ] == [b + "savetax"]


def test_same_results_for_single_pair_and_request_snapshot(monkeypatch):
    from app import placements

    s = store.defaults({})
    s["checks"]["alfa"] = dict(attempts=[source()])
    s["products"] = [
        dict(
            bank="alfa",
            url="https://alfabank.ru/business/deposit/test/",
            title="Депозит для малого бизнеса",
        ),
        dict(
            bank="sber",
            url="https://www.sberbank.ru/business/deposit/other/",
            title="Депозит для юридических лиц",
        ),
    ]
    page(s, "Ставки по депозиту для бизнеса не публикуются")
    page(s, "Для бизнеса действует вклад", bank="sber")
    before = find(s)
    originals = coverage.attempts, coverage.official_pages.read_text
    visits = []
    reads = []

    def visit(*args, **kwargs):
        visits.append(True)
        return originals[0](*args, **kwargs)

    def read(item):
        reads.append(item["bank"])
        return originals[1](item)

    monkeypatch.setattr(coverage, "attempts", visit)
    monkeypatch.setattr(coverage.official_pages, "read_text", read)
    ev = coverage.prepare(s, banks={"alfa"}, product="deposit")
    data = coverage.coverage(s, at=NOW, evidence=ev)
    assert data["items"] == [before] and data["totals"]["pairs"] == 1
    assert reads == ["alfa"]
    monkeypatch.setattr(
        store,
        "active_rows",
        lambda *args: pytest.fail("No need to resolve an RKO matrix"),
    )
    query = placements.Comparison(
        scenario=dict(start="2026-12-29", days=90, amount=100000, product="deposit"),
        banks=("alfa",),
    )
    placements.comparison(s, query, now=NOW)
    assert len(visits) == 2 and reads == ["alfa", "alfa"]


def test_placement_attempt_scope_includes_region_segment_and_bank():
    s = store.defaults({})
    row = source()
    s["checks"]["alfa"] = dict(
        attempts=[
            dict(row, region="Казань", segment="ИП"),
            dict(row, region="Казань", segment="ЮЛ", state="parse_error"),
            dict(row, region="Омск", segment="ИП", state="error"),
        ]
    )
    s["checks"]["sber"] = dict(attempts=[dict(row, region="Омск", segment="ИП")])
    index = coverage.attempts(s)
    assert len(index) == 4
    assert sorted(x["state"] for x in index.values()) == [
        "error",
        "ok",
        "ok",
        "parse_error",
    ]
    assert len(coverage.attempts(s, {"alfa"})) == 3
