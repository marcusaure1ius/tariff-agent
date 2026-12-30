"""Only a current receipt for the identical visually audited scan can supply context."""

import hashlib
from copy import deepcopy

import pytest

from app import main, reviewed, sber_scan, sources, store
from app.capture_contract import identity
from qa import sber_cells

DAY = "2026-12-30"
AT = DAY + "T12:06:26+03:00"


@pytest.fixture
def scan(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(store, "now", lambda: AT)
    book = b"test-only visual table"
    digest = hashlib.sha256(book).hexdigest()
    monkeypatch.setattr(sber_scan, "DIGEST", digest)
    link = sber_scan.LINK
    file = tmp_path / "files" / (digest + ".pdf")
    file.parent.mkdir()
    file.write_bytes(book)
    revision = identity("revision.v1", "sber", link, "", "", digest)
    doc = dict(
        id="item",
        date=AT,
        bank="sber",
        hash=digest,
        active=True,
        kind="pdf",
        url=link,
        rows=[],
        ocr={"Стр. 1": {"status": "read"}},
        capture={"revision": revision},
    )
    check = dict(
        captureId="run",
        date=AT,
        files=[dict(id="run", revision=revision, url=link)],
        attempts=[dict(state="ok", url=link, channel="tariffs")],
    )
    return dict(docs=[doc], sources=[], checks={"sber": check}), file


def prices(state, date=DAY, **options):
    return reviewed.offers(state, date, main.Compare(detail=True, **options)).get(
        "sber", {}
    )


def test_refs_include_progressive_waiver_and_pooled_limits_outside_rates(scan):
    state, _ = scan
    original = deepcopy(state)
    rows = prices(state, segment="ИП", region="Казань")
    assert set(rows) == {"monthly", "payment"}
    monthly, payment = rows["monthly"], rows["payment"]
    assert [r["amount"] for r in monthly] == [490, 1190, 1890, 2790, 5290, 9190]
    assert monthly[0]["waiver"] == dict(
        amount=0, atLeast=50000, metric="monthlyIncoming", loc="Стр. 6"
    )
    assert monthly[0]["allowance"]["loc"] == "Стр. 5"
    assert [r["limit"] for r in payment] == [5, 10, 20, 40, 75, 150]
    assert [r["amount"] for r in payment] == [199, 129, 129, 129, 129, 129]
    assert [r["plan"] for r in monthly] == [r["plan"] for r in payment]
    assert all(
        not r["comparable"]
        and not r["start"]
        and not r["region"]
        and r["observed"] == AT
        for r in monthly + payment
    )
    assert len(prices(state, segment="ЮЛ")["payment"]) == 5
    assert all(
        r["plan"] != "Только для ИП" for r in prices(state, segment="ЮЛ")["monthly"]
    )
    assert prices(state, service="payment") == {"payment": payment}
    assert not prices(state, service="person")
    assert not prices(state, category="Кредиты")
    assert not prices(state, "2026-12-29")
    assert state == original


@pytest.mark.parametrize(
    "case",
    [
        "replaced",
        "missing",
        "different",
        "inactive",
        "copy",
        "stale",
        "invalid",
        "receipt",
        "unlisted",
        "start",
        "scope",
        "rejected",
        "old",
        "parent",
        "future",
        "method",
        "attempt",
        "source",
        "segment",
    ],
)
def test_withhold_on_uncertain_provenance_or_change(scan, monkeypatch, case):
    state, file = scan
    doc = state["docs"][0]
    check = state["checks"]["sber"]
    if case == "replaced":
        file.write_bytes(b"tampered")
    elif case == "missing":
        file.unlink()
    elif case == "different":
        doc["hash"] = "1" * 64
    elif case == "inactive":
        doc["active"] = False
    elif case == "copy":
        state["docs"].append(deepcopy(doc))
    elif case == "stale":
        check["date"] = "2026-12-29"
    elif case == "invalid":
        check["attempts"][0]["state"] = "error"
    elif case == "receipt":
        check["files"][0]["id"] = "previous"
    elif case == "unlisted":
        monkeypatch.delitem(sources.DIRECT, "sber")
    elif case == "start":
        doc["start"] = "2026-12-28"
    elif case == "scope":
        doc["profile"] = {"region": "Омск"}
    elif case == "rejected":
        doc["rows"] = [dict(status="rejected")]
    elif case == "old":
        doc["capture"]["revision"] = "wrong"
    elif case == "parent":
        check["files"][0]["parent"] = "nested"
    elif case == "future":
        doc["date"] = "2026-12-31"
    elif case == "method":
        check["attempts"][0]["channel"] = "news"
    elif case == "attempt":
        check["attempts"] = []
    elif case == "source":
        doc["url"] = sber_scan.LINK + "?extra"
    elif case == "segment":
        doc["segment"] = "ИП"
    assert not prices(state)


def test_cell_reader_does_not_run_on_another_pdf():
    with pytest.raises(ValueError, match="другой редакции"):
        sber_cells.verify(b"%PDF-unknown")
