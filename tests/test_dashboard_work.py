"""One bank snapshot, one selection. The user-visible business rules stay unchanged."""

from copy import deepcopy
from datetime import date
from decimal import Decimal

from app import briefing, catalog, knowledge, market, resolution, store, terms


def test_filter_catalog_once_without_excluding_archive_from_its_own_uses(monkeypatch):
    products = [
        dict(
            bank="tbank",
            url=f"https://www.tbank.ru/business/{i}",
            title=name,
            id=str(i),
            first="2026-12-04",
            seen="2026-12-14",
            category="deposit",
            archived=i == 1,
        )
        for i, name in enumerate(
            ["Депозит", "Счёт", "Потребительский кредит", "Депозит"]
        )
    ]
    state = store.defaults(dict(products=products))
    original = deepcopy(state)
    baseline = briefing.build(state, date(2026, 12, 14))
    visibility = market.coverage(state)
    catalog_rows = list(catalog.products(state, baseline["rows"]))
    calls = []
    fn = catalog.listing

    def listed(row):
        calls.append(row["id"])
        return fn(row)

    monkeypatch.setattr(catalog, "listing", listed)
    chosen = catalog.listings(state)
    assert [p["id"] for p in chosen] == ["0", "1", "3"]
    assert briefing.build(state, date(2026, 12, 14), listed=chosen) == baseline
    assert market.coverage(state, listed=chosen) == visibility
    assert (
        list(catalog.products(state, baseline["rows"], listed=chosen)) == catalog_rows
    )
    assert calls == ["0", "1", "2", "3"] and state == original
    assert (
        next(r for r in visibility if r["bank"] == "tbank")["categories"]["deposit"]
        == 2
    )
    # A real empty list must not trigger the slow path.
    assert not any(
        sum(r["categories"].values()) for r in market.coverage(state, listed=())
    )
    assert len(calls) == 4
    state["products"][0]["title"] = "Реклама"
    assert len(catalog.listings(state)) == 2


def test_coverage_uses_the_supplied_empty_decision_instead_of_reading_today(
    monkeypatch,
):
    state = store.defaults({})
    monkeypatch.setattr(knowledge, "rulebook", lambda _: [])

    def unexpected(*args):
        raise AssertionError("Repeated tariff projection")

    monkeypatch.setattr(store, "active_rows", unexpected)
    assert all(not r["rates"] for r in market.live_coverage(state, rates=[]))


def test_comparison_matches_exhaustive_search_and_avoids_cross_service_probes(
    monkeypatch,
):
    fixture = dict(
        approved=True,
        service="payment",
        currency="RUB",
        period="операция",
        unit="₽/платёж",
        start="2026-11-01",
        region="Москва",
        variant="Полный",
        segment="ИП",
        bank="alfa",
        plan="А",
        amount=19,
    )
    # Both national/any and local bases qualify for the first competitor.
    inputs = [
        {},
        dict(region="Россия", segment="Все"),
        dict(bank="sber", amount=25),
        dict(bank="sber", amount=27, region="Казань"),
        dict(bank="vtb", packagePrice={"kind": "registration"}),
        dict(bank="bspb", variant=""),
        dict(bank="alfa", plan="Б", amount=30),
        dict(bank="vtb", amount=26, exception="Акция"),
        dict(bank="sber", tiers=[{}]),
        dict(bank="alfa", plan="Б", service="other"),
    ]
    rows = [{**fixture, **row, "id": str(i)} for i, row in enumerate(inputs)]
    original = deepcopy(rows)
    fn = terms.comparable

    def count(a, b):
        assert a["service"] == b["service"]
        return fn(a, b)

    monkeypatch.setattr(terms, "comparable", count)
    for plan in ("", "А", "Б", "Неизвестный"):
        expected = []
        for row in rows:
            available = [
                r
                for r in rows
                if r["bank"] == "alfa"
                and (not plan or r["plan"] == plan)
                and fn(r, row)
            ]
            single = available[0] if len(available) == 1 else None
            expected.append(
                dict(
                    row,
                    delta=float(Decimal(row["amount"]) - Decimal(single["amount"]))
                    if single
                    else None,
                    base=single["id"] if single else None,
                    chargeRUB=terms.charge_for(row, 2),
                )
            )
        assert terms.compare(rows, plan, 2) == expected
        assert rows == original


def test_unique_uncontested_price_needs_no_footnote_comparison(monkeypatch):
    def unexpected(_):
        raise AssertionError("Only one candidate")

    monkeypatch.setattr(resolution.fp, "rule", unexpected)
    row = dict(
        sourceType="book",
        source="https://example.org/1.pdf",
        start="2026-12-10",
        id="x",
        amount=100,
    )
    assert resolution.decide([row], "2026-12-30") == (row, None)


def test_summary_matches_costs_without_keeping_identifiers_or_text():
    from app.queue_metrics import summarize

    items = [
        {"doc": "скрытая ссылка", "index": 1, "image": False, "attempts": 3},
        {
            "doc": "скрытая ссылка",
            "parts": [[1, "фрагмент"], [2, "текст"]],
            "image": True,
        },
        {"doc": "другой", "index": 2, "attempts": 2, "image": False},
    ]
    metrics = summarize(items)
    assert summarize(metrics) is metrics
    assert not summarize([])
    assert len(metrics) == 3 and metrics.flags == bytes([0, 1, 0])
    for value in (None, 0.0, 0.123456, 0.0025):
        assert metrics.budget(value) == dict(
            remainingPages=3,
            stalled=1,
            fragments=3,
            groups=1,
            groupRows=2,
            estimate=round(
                sum(0.45 if item["image"] else (value or 0.18) for item in items), 2
            ),
        )
    assert "скрытая" not in repr(metrics) and "фрагмент" not in repr(metrics)
    items.clear()
    assert len(metrics) == 3


def test_raw_queue_cannot_replace_pinned_counters_and_counters_expire(monkeypatch):
    import pytest

    from app import read_cache
    from app.queue_metrics import summarize

    now = [10]
    monkeypatch.setattr(read_cache.time, "monotonic", lambda: now[0])
    cache = read_cache.SharedReads(2)
    raw = [dict(image=True, doc="private", index=i) for i in range(3)]
    cache.remember_metrics("large", summarize(raw))
    assert cache.known_metrics() is None
    with pytest.raises(TypeError):
        cache.remember_metrics("raw", raw)
    cache.remember_metrics("a", summarize(raw[:1]))
    pinned = cache.known_metrics()
    cache.remember_metrics("b", summarize(raw[:2]))
    assert pinned[0] == "a" and len(pinned[1]) == 1
    assert cache.known_metrics()[0] == "b"
    assert not cache.known(["queue"], False) and not cache.entries
    now[0] += read_cache.TTL
    assert cache.known_metrics() is None


def test_dashboard_summary_is_opt_in_and_never_writes_the_queue():
    from app import snapshots
    from app.queue_metrics import QueueMetrics

    raw = [dict(image=False, doc="abc", index=10)]
    with store.LOCK:
        store.commit(store.defaults(dict(queue=raw)))
    assert snapshots.dashboard()["queue"] == raw
    assert isinstance(snapshots.dashboard(queue_counts=True)["queue"], QueueMetrics)
    assert store.load()["queue"] == raw


def test_read_each_index_once_and_keep_each_product_in_its_original_order(monkeypatch):
    from app import product_catalog

    state = store.defaults({"checks": {bank: {} for bank in product_catalog.INDEX}})
    today = date(2026, 12, 30)
    expected = list(product_catalog.entries(state, today))
    seen = []
    original = product_catalog.indexed_pages

    def scan(bank):
        seen.append(bank)
        yield from original(bank)

    monkeypatch.setattr(product_catalog, "indexed_pages", scan)
    assert list(product_catalog.entries(state, today)) == expected
    assert seen == list(product_catalog.INDEX)
    assert len(expected) > 10
    seen.clear()
    assert not list(product_catalog.entries(state, date(2026, 12, 1)))
    assert not seen


def test_source_selection_occurs_once_per_document_with_a_matching_approved_row(
    monkeypatch,
):
    visits = []
    source_type = resolution.source_type

    def read(doc):
        visits.append(doc["id"])
        return source_type(doc)

    monkeypatch.setattr(resolution, "source_type", read)

    def document(number, flags, **extra):
        return dict(
            id=str(number),
            bank="sber",
            date="2026-12-01",
            url="https://sberbank.ru/test.pdf",
            kind="pdf",
            rows=[
                dict(
                    approved=flag,
                    id=f"{number}-{i}",
                    service="payment",
                    plan="Basic",
                    status=status,
                )
                for i, (flag, status) in enumerate(flags)
            ],
            **extra,
        )

    active = True, "approved"
    pending = False, "review"
    s = {
        "docs": [
            document(1, [pending]),
            document(2, [active, active], channel="press"),
            document(3, [pending, active, active]),
            document(4, [(True, "rejected"), (True, "superseded")]),
        ]
    }
    (group,) = resolution.groups(s).values()
    assert [fact["id"] for fact in group] == ["3-1", "3-2"]
    assert visits == ["3", "2"]
