import json
from copy import deepcopy

import pytest

from app import desk, read_cache


def test_only_shared_bytes_and_projected_documents_are_separate(monkeypatch):
    now = [1000]
    monkeypatch.setattr(read_cache.time, "monotonic", lambda: now[0])
    cache = read_cache.SharedReads()
    large = b'{"value":"' + b"x" * 2048 + b'"}'
    small = b'{"ok":true}'
    for k in [
        "docs",
        "preferences",
        "jobs",
        "history",
        "custom_profiles",
        "schedule",
        "personal_access",
        "queue",
        "audit",
        "research",
        "accounts",
    ]:
        assert cache.resolve({}, False, k, "v1", large) == large
    assert set(k[0] for k in cache.entries) == {"docs", "history"}
    assert cache.known(["docs"], True) == {}
    cached = cache.known(["docs"], False)
    assert cache.resolve(cached, False, "docs", "v1", None) == large
    assert cache.resolve(cached, False, "docs", "v2", small) == small
    with pytest.raises(RuntimeError):
        cache.resolve(cached, False, "docs", "v2", None)
    before = cache.size
    cache.save("docs", False, "v3", large)
    assert before == cache.size
    now[0] += read_cache.TTL
    assert not cache.known(["docs"], False) and not cache.entries
    assert not cache.size


def test_eviction_does_not_break_an_already_pinned_query():
    cache = read_cache.SharedReads(60)
    payload = b"x" * 1300
    cache.save("docs", False, "v1", payload)
    known = cache.known(["docs"], False)
    assert known
    for key in read_cache.PUBLIC:
        cache.save(key, False, "v2", payload)
    cache.save("docs", True, "v2", payload)
    assert cache.size <= 60 and len(cache.entries) < len(read_cache.PUBLIC)
    assert cache.resolve(known, False, "docs", "v1", None) == payload


def test_book_stream_preserves_order_across_chunks_and_eviction(monkeypatch):
    now = [1000]
    monkeypatch.setattr(read_cache.time, "monotonic", lambda: now[0])
    cache = read_cache.SharedReads()
    revision = "started 19:05:12/123/(0,2)"
    original = [
        dict(id=i, rows=[{"name": "Российский рубль " * 5000}]) for i in range(9)
    ]
    stream = read_cache.Books(cache, {}, json.loads)
    for i, doc in enumerate(original, 1):
        stream.add(f"{i}:{revision}", json.dumps(doc, ensure_ascii=False).encode())
    cold = stream.finish()
    assert cold == original
    cold[0]["rows"].clear()
    pinned = cache.known(["docs"], False)
    assert len(pinned["docs"][1]) > 1
    assert not cache.known(["docs"], True)
    assert cache.size <= cache.budget
    # Expiration while the database is checking the version cannot
    # invalidate a read that already pinned its immutable chunks.
    now[0] += read_cache.TTL
    assert not cache.known(["docs"], False) and not cache.size
    hit = read_cache.Books(cache, pinned, json.loads)
    hit.add(f"0:{revision}", None)
    assert hit.finish() == original
    raw = cache.resolve(pinned, False, "docs", revision, None)
    assert json.loads(raw) == original
    empty = read_cache.Books(cache, pinned, json.loads)
    empty.add("0:new", None)
    assert empty.finish() == []
    assert read_cache.Books(cache, pinned, json.loads).finish() == []


@pytest.mark.parametrize("budget", [1, 1024, None])
def test_book_stream_cold_reads_never_drop_or_reorder_records(budget):
    cache = read_cache.SharedReads(budget) if budget is not None else None
    for order in ((2, 3, 1), (1, 2, 3)):
        stream = read_cache.Books(cache, {}, json.loads)
        for pos in order:
            stream.add(f"{pos}:new", json.dumps({"n": pos}).encode())
        assert stream.finish() == [{"n": i} for i in (1, 2, 3)]
        if cache:
            assert cache.size <= budget
            assert bool(cache.entries) == (budget == 1024 and order[0] == 1)


def test_book_stream_must_not_cache_mixed_revisions_or_partial_results():
    cache = read_cache.SharedReads()
    partial = read_cache.Books(cache, {}, json.loads)
    partial.add("1:earlier", b'{"id":"first"}')
    with pytest.raises(RuntimeError):
        partial.add("2:later", b'{"id":"second"}')
    assert not cache.entries and not cache.size


def test_shared_evidence_roundtrips_without_collapsing_decisions_or_columns():
    rows = [
        dict(
            id=str(i),
            region=f"Город {i}",
            readerRule="city-package-v1",
            approved=True,
            amount=700 + i,
            verified=f"stamp {i}",
            delta=i,
            quote="ещё текст " * 210,
            footnotes=[{"quote": "Правило"}],
            context=[{"loc": "Стр. 5"}],
            packagePrice={"section": 1},
        )
        for i in range(30)
    ]
    rows[0]["context"] = [{"loc": "Стр. 7"}]
    rows[-1]["approved"] = False
    rows[-2].pop("readerRule")
    response = dict(rows=rows, docs=[dict(id="doc", rows=deepcopy(rows))])
    saved = deepcopy(response)
    packed = desk.pack_evidence(response)
    assert response == saved
    assert len(packed["clauses"]) == 2
    assert len(json.dumps(packed)) * 4 < len(json.dumps(response))
    assert packed["rows"][-2:] == rows[-2:]
    assert packed["rows"][1]["clauseRef"] == packed["docs"][0]["rows"][3]["clauseRef"]
    for group in (packed["rows"], packed["docs"][0]["rows"]):
        for item in group:
            if "clauseRef" in item:
                item.update(packed["clauses"][item.pop("clauseRef")])
    packed.pop("clauses")
    assert packed == saved
    response["rows"][0]["clauseRef"] = 0
    assert desk.pack_evidence(response) is response


def test_browser_snapshot_never_references_another_edition_or_different_decision():
    base = dict(
        id="a",
        approved=True,
        amount=100,
        region="Казань",
        start="2027-01-01",
        readerRule="rule",
        quote="Дословная оговорка " * 90,
    )
    published = dict(
        base,
        doc="doc-1",
        source="http",
        bank="test",
        observed="date",
        sourceType="book",
        digest="digest",
    )
    full = dict(
        rows=[published],
        docs=[
            dict(
                id="doc-1",
                rows=[
                    base,
                    dict(base, amount=101),
                    dict(base, region="Москва"),
                    dict(base, approved=False),
                    dict(base, amount=100.0),
                    dict(base, start="2027-01-02"),
                    dict(base, quote="Другая оговорка " * 80),
                ],
            ),
            dict(id="doc-2", rows=[base]),
        ],
        alerts=["текущие"],
        digest={"alerts": ["архив"], "history": [{"id": "a"}]},
    )
    saved = deepcopy(full)
    packed = desk.pack_dashboard(full)
    assert full == saved and packed["rowLayout"] == "desk-v2"
    assert packed["docs"][0]["rows"][0] == 0
    assert all(isinstance(x, dict) for x in packed["docs"][0]["rows"][1:])
    assert isinstance(packed["docs"][1]["rows"][0], dict)
    assert packed["alerts"] == full["alerts"] and packed["digest"] == dict(
        history=[dict(id="a")]
    )
    assert packed["clauses"][packed["rows"][0]["clauseRef"]]["quote"] == base["quote"]
    assert "alerts" in desk.pack_evidence(full)["digest"]
    full["rows"].append(dict(published))
    assert isinstance(desk.pack_dashboard(full)["docs"][0]["rows"][0], dict)


def test_small_dashboard_without_clause_dictionary():
    base = dict(id="b", approved=True, amount=100, region="Казань")
    full = dict(rows=[dict(base, doc="x")], docs=[dict(id="x", rows=[base])])
    packed = desk.pack_dashboard(full)
    assert "clauses" not in packed
    assert packed["docs"][0]["rows"] == [0]
