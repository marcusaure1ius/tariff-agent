"""Package commissions must stay separate from both yields and RKO prices."""

import hashlib
from datetime import datetime, timedelta

import pytest

from app import (
    alfa_savings,
    placement_data,
    placements,
    savings,
    scenarios,
    sources,
    store,
)
from app.capture_contract import identity

NOW = datetime(2026, 12, 30, 12, tzinfo=store.TZ)


@pytest.fixture
def sample(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    folder = tmp_path / "files"
    folder.mkdir()
    docs, pages = [], {}
    check = dict(date=NOW.isoformat(), captureId="today", files=[], attempts=[])
    for url, code in alfa_savings.book_urls().items():
        blob = b"%PDF-example-" + code.encode()
        digest = hashlib.sha256(blob).hexdigest()
        monkeypatch.setitem(scenarios.EDITIONS, code, digest)
        (folder / (digest + ".pdf")).write_bytes(blob)
        revision = identity("revision.v1", "alfa", url, "", "", digest)
        docs.append(
            dict(
                id=code,
                bank="alfa",
                url=url,
                kind="pdf",
                active=True,
                hash=digest,
                date=NOW.isoformat(),
                capture={"revision": revision},
            )
        )
        check["attempts"].append(dict(url=url, state="ok", channel="tariffs"))
        check["files"].append(dict(url=url, id="today", revision=revision))
        pages[digest] = {}
        for product, (number, old) in alfa_savings.PAGES[code].items():
            raw = "\n".join(f"{code} {product} {n}" for n in range(55))
            pages[digest][f"Стр. {number}"] = raw
            expected = hashlib.sha256(raw.encode()).hexdigest()
            assert expected != old
            monkeypatch.setitem(alfa_savings.PAGES[code], product, (number, expected))
    for product in ("tax", "savings"):
        check["attempts"].append(
            dict(
                url=sources.PLACEMENTS["alfa"][product],
                state="error",
                channel="tariffs",
            )
        )
    monkeypatch.setattr(store, "pages", lambda doc: pages[doc["hash"]])
    return dict(checks={"alfa": check}, docs=docs)


def coverage(state, product="tax", now=NOW):
    evidence = placement_data.prepare(state, banks=["alfa"], product=product)
    return placement_data.coverage(state, at=now, evidence=evidence)["items"][0]


def test_shared_book_is_fetched_once_and_preserves_rko():
    urls = alfa_savings.book_urls()
    assert set(urls.values()) == set(scenarios.ALFA) and len(urls) == 8
    for url in urls:
        assert not sources.placement_only(dict(bank="alfa", url=url))
        assert set(sources.placement_topics("alfa", url)) == {"tax", "savings"}
        assert not sources.placement_topics("alfa", url + "?edition=2027")
    for product in ("tax", "savings", "rko", "deposit", "overnight"):
        rows = placement_data.source_list({}, "alfa", product, {})
        assert len([r for r in rows if r["url"] in urls]) == (
            8 if product in {"rko", "savings", "tax"} else 0
        )
    assert sources.placement_only(
        dict(bank="alfa", url=sources.PLACEMENTS["alfa"]["tax"])
    )


@pytest.mark.parametrize(
    "product,closed_page,proof_count", [("tax", 47, 33), ("savings", 48, 17)]
)
def test_distinguish_closed_package_from_free_service(
    sample, product, closed_page, proof_count
):
    row = coverage(sample, product)
    assert not row["complete"] and not row["comparable"] and not row["terms"]
    assert row["status"] == "partial"
    notice = row["notice"]
    closed, *others = notice["packages"]
    assert len(others) == 7 and notice["packageCount"] == 8
    assert (closed["name"], closed["closedSince"]) == (
        "Специальный выбор",
        "2024-05-24",
    )
    assert closed["opening"] is None and closed["page"] == closed_page
    assert all(p["opening"] == 0 and p["closedSince"] is None for p in others)
    assert all(p["monthlyOnline"] == p["closing"] == 0 for p in notice["packages"])
    assert len(notice["proof"]) == proof_count
    for pr in notice["proof"]:
        assert pr["quote"] in store.pages(pr)[pr["loc"]]
        assert f"{pr['id']} {product}" in pr["quote"]
        if pr["id"] == "SP313":
            assert (
                product + " " + ("31" if product == "tax" else "29") not in pr["quote"]
            )
    q = savings.Scenario(
        product=product,
        start=NOW.date(),
        amount=0 if product == "tax" else 1000000,
        share=6 if product == "tax" else None,
        days=31,
    )

    def compare(scenario):
        return placements.comparison(
            sample, placements.Comparison(banks=["alfa"], scenario=scenario), NOW
        )

    result = compare(q)
    assert not result["rows"] and not result["compared"] and len(result["notices"]) == 1
    assert not compare(q.model_copy(update={"start": q.start - timedelta(days=1)}))[
        "notices"
    ]
    assert not compare(q.model_copy(update={"currency": "USD"}))["notices"]


@pytest.mark.parametrize(
    "why",
    [
        "unavailable",
        "wrong-receipt",
        "offline",
        "stale",
        "future",
        "revised",
        "damaged",
        "scope",
        "parse",
        "duplicate",
        "rejected",
        "moved",
        "path",
        "inactive",
        "manual",
        "ocr",
        "start",
        "absent",
        "stray",
        "broken",
    ],
)
def test_quarantine_affected_package_only(sample, why):
    doc = next(d for d in sample["docs"] if d["id"] == "SP313")
    check = sample["checks"]["alfa"]
    visit = next(a for a in check["attempts"] if a["url"] == doc["url"])
    file = next(f for f in check["files"] if f["url"] == doc["url"])
    path = store.ROOT / "files" / (doc["hash"] + ".pdf")
    if why == "unavailable":
        visit["state"] = "error"
    if why == "wrong-receipt":
        file["id"] = "yesterday"
    if why == "offline":
        path.unlink()
    if why == "stale":
        visit["at"] = (NOW - timedelta(days=1)).isoformat()
    if why == "future":
        visit["at"] = (NOW + timedelta(minutes=5)).isoformat()
    if why == "revised":
        doc["hash"] = "1" * 64
    if why == "damaged":
        path.write_bytes(b"other")
    if why == "scope":
        doc["profile"] = {"region": "Москва"}
    if why == "parse":
        file["parseFailure"] = True
    if why == "duplicate":
        sample["docs"].append(doc.copy())
    if why == "rejected":
        doc["rows"] = [{"status": "rejected"}]
    if why == "moved":
        doc.update(source=doc["url"], url=doc["url"] + "?v=2")
    if why == "path":
        doc["textKey"] = "../elsewhere"
    if why == "inactive":
        doc["active"] = False
    if why == "manual":
        doc.pop("capture")
    if why == "ocr":
        doc["ocr"] = {"3": "manual"}
    if why == "start":
        doc["start"] = "2027-01-01"
    if why == "absent":
        store.pages(doc).pop("Стр. 47")
    if why == "stray":
        file["parent"] = "https://example.org/"
    if why == "broken":
        store.pages(doc)["Стр. 47"] += "разрешено"
    n = coverage(sample)["notice"]
    assert len(n["packages"]) == 7 and not any(p["closedSince"] for p in n["packages"])
    assert "Специальный выбор" not in n["summary"]
    assert not any(p["id"] == "SP313" for p in n["proof"])


def test_no_receipts_no_notice_or_bank_level_absence(sample, monkeypatch):
    monkeypatch.setattr(placement_data, "status_sentence", lambda *args: "absent")
    sample["checks"]["alfa"]["files"].clear()
    row = coverage(sample)
    assert row["notice"] is None and not row["proof"]
