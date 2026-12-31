"""Mixed PDFs must remain visibly incomplete until a later capture finishes reading."""

import hashlib
from datetime import UTC, datetime, timedelta
from io import BytesIO

import pypdfium2 as pdf
import pytest
from PIL import Image

from app import extraction, fingerprints, observations, ocr, process_capture, store
from app.capture_contract import Check, Material

URL = "https://alfabank.ru/sme/check/partial.pdf"
TITLE = "Тарифный сборник"
CLAUSE = "Тарифный пакет «Старт»\nРегион: Москва\nСегмент: ИП\nПереводы физическим лицам 0,2 %"


def pdf_bytes(count=3):
    buf = BytesIO()
    page = Image.new("RGB", (170, 140), "white")
    page.save(buf, "PDF", save_all=True, append_images=[page] * (count - 1))
    return buf.getvalue()


def capture(blob, seq, *, url=URL, region=""):
    req = process_capture.request_for("partial-" + str(seq), "alfa", store.load())
    moment = datetime(2026, 12, 31, 0, 0, tzinfo=UTC) + timedelta(minutes=seq)
    item = Material(
        url=url,
        title=TITLE,
        digest=hashlib.sha256(blob).hexdigest(),
        size=len(blob),
        observed_at=moment,
        region=region,
    )
    check = Check(
        schema_version=1,
        request_id=req.id,
        source=req.source,
        started_at=moment,
        finished_at=moment,
        materials=[item, item],
        report=dict(count=1, failed=[], logs=[]),
    )
    return process_capture.project(check, lambda sha: blob)


def enqueue():
    with store.LOCK:
        s = store.load()
        extraction.enqueue(s)
        store.commit(s)
    return s


@pytest.fixture
def scanned(monkeypatch):
    calls = []

    def scan(page, engine):
        calls.append(True)
        return CLAUSE, 96

    monkeypatch.setenv("RADAR_OCR_PAGES", "1")
    monkeypatch.setattr(ocr, "scan", scan)
    return calls


def test_resume_on_new_capture_preserves_editions_and_tasks(scanned):
    raw = pdf_bytes()
    original = None
    saved = []
    for seq in range(1, 5):
        remaining = max(0, 3 - seq)
        assert capture(raw, seq) == bool(remaining)
        state = enqueue()
        (doc,) = state["docs"]
        source = state["checks"]["alfa"]
        (entry,) = source["files"]
        origin = doc["capture"]
        if original is None:
            original = doc
        assert origin == original["capture"]
        assert doc["id"] == original["id"] and doc["date"] == original["date"]
        assert entry["id"] == source["captureId"]
        assert (
            not state["history"]
            and not state.get("notifications")
            and not state.get("document_events")
        )
        assert len(state["check_history"]) == seq
        assert len(scanned) == min(seq, 3)
        assert len(doc["rows"]) == min(seq, 3)
        assert all(not r["approved"] and r["method"] == "ocr" for r in doc["rows"])
        assert doc["rows"][: len(saved)] == saved
        saved = doc["rows"]
        assert fingerprints.matches_manifest(store.ROOT, doc, store.pages(doc))
        assert store.pages(original) == {"Стр. 1": CLAUSE, "Стр. 2": "", "Стр. 3": ""}
        assert len(state["queue"]) == 3
        tasks = {t["index"]: t for t in state["queue"]}
        assert len(tasks) == 3
        for idx, (part, image) in enumerate(extraction.chunks(doc)):
            assert tasks[idx]["image"] == image and tasks[idx]["loc"] in part
        assert len(ocr.outstanding(doc["ocr"])) == remaining
        (attempt,) = source["attempts"]
        stamps = source["freshness"]["tariffs"]
        if remaining:
            assert stamps["status"] == "partial" and stamps["parseErrors"] == 1
            assert stamps["lastReceived"] and stamps["lastSuccess"] is None
            assert entry["pendingOcr"] == {"deferred": remaining}
            assert (
                attempt["state"] == "parse_error"
                and attempt["parseCode"] == "PdfOcrPartial"
            )
            assert f"Осталось распознать страниц — {remaining}." in attempt["reason"]
            assert observations.causes(source, "tariffs")[0]["code"] == "PdfOcrPartial"
            assert observations.document_warning(state, doc)
        else:
            assert attempt["state"] == "ok" and stamps["status"] == "checked"
            assert (
                stamps["lastSuccess"] == source["date"] and stamps["parseErrors"] == 0
            )
            assert "pendingOcr" not in entry and "parseFailure" not in entry
            assert not observations.document_warning(state, doc)
        assert capture(raw, seq) == bool(remaining)
        assert store.load() == state
    logs = [r for r in state["audit"] if r["action"] == "ocr_resume"]
    assert [r["pending"] for r in logs] == [1, 0]
    for entry in logs:
        backup = store.ROOT / "reader-archive" / (entry["archive"] + ".json")
        assert hashlib.sha256(backup.read_bytes()).hexdigest() == entry["archive"]


def test_native_blank_does_not_consume_budget_or_block_a_later_page(scanned):
    source = pdf_bytes(1)
    stream = BytesIO()
    with pdf.PdfDocument(source) as input_pdf, pdf.PdfDocument.new() as book:
        book.new_page(612, 792)
        book.import_pages(input_pdf)
        book.new_page(612, 792)
        book.save(stream)
    assert capture(stream.getvalue(), 1) == 0
    (doc,) = store.load()["docs"]
    assert set(doc["ocr"]) == {"Стр. 2"} and len(scanned) == 1


@pytest.mark.parametrize("link", ["loc", "context", "footnotes", "supplements"])
@pytest.mark.parametrize("decision", ["approved", "rejected", "manual"])
def test_preserve_decisions_while_finishing_other_pages(scanned, link, decision):
    raw = pdf_bytes()
    assert capture(raw, 1) == 1
    with store.LOCK:
        state = store.load()
        (doc,) = state["docs"]
        (row,) = doc["rows"]
        if decision == "manual":
            row["method"] = "LLM"
        else:
            row.update(status=decision, approved=decision == "approved")
        if link == "loc":
            row["loc"] = "Стр. 2"
        else:
            row[link] = [{"loc": "Стр. 2", "quote": "подтверждающая страница"}]
        store.commit(state)
    for seq in (2, 3):
        assert capture(raw, seq) == 1
        result = store.load()
        (d,) = result["docs"]
        assert d["rows"][0] == row
        assert store.pages(d)["Стр. 2"] == "" and store.pages(d)["Стр. 3"] == CLAUSE
        assert len(scanned) == 2 and result["checks"]["alfa"]["files"][0][
            "pendingOcr"
        ] == {"protected": 1}
        assert (
            "принятыми решениями" in result["checks"]["alfa"]["attempts"][0]["reason"]
        )


def test_skips_temporary_scan_failure_until_after_never_read_pages(monkeypatch):
    raw = pdf_bytes()
    monkeypatch.setenv("RADAR_OCR_PAGES", "2")
    calls = []

    def intermittent(page, engine):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("sensitive info should never surface")
        return CLAUSE, 95

    monkeypatch.setattr(ocr, "scan", intermittent)
    for seq, expected in enumerate([{"error": 1, "deferred": 1}, {"error": 1}, {}], 1):
        assert capture(raw, seq) == bool(expected)
        state = store.load()
        check = state["checks"]["alfa"]
        assert check["files"][0].get("pendingOcr", {}) == expected
        assert "sensitive" not in str(check)
        assert len(calls) == seq + 1
    assert len(state["docs"][0]["rows"]) == 3


def test_disabled_then_enabled_recognition_keeps_native_page(monkeypatch, scanned):
    raw = pdf_bytes(2)
    reader = store.read_file

    def mixed(blob):
        kind, pages = reader(blob)
        pages["Стр. 1"] = (
            "Банк публикует действующие условия обслуживания предпринимателей"
        )
        return kind, pages

    monkeypatch.setattr(store, "read_file", mixed)
    with monkeypatch.context() as patch:
        patch.setattr(ocr, "ready", lambda: False)
        assert capture(raw, 1) == 1
        assert (
            "языковой модели" in store.load()["checks"]["alfa"]["attempts"][0]["reason"]
        )
    assert not scanned and capture(raw, 2) == 0 and len(scanned) == 1
    assert store.pages(store.load()["docs"][0]) == {
        "Стр. 1": mixed(raw)[1]["Стр. 1"],
        "Стр. 2": CLAUSE,
    }


def test_do_not_commit_on_concurrent_change(scanned, monkeypatch):
    raw = pdf_bytes(2)
    assert capture(raw, 1) == 1
    before = enqueue()
    original = ocr.scan

    def concurrent(*args):
        with store.LOCK:
            state = store.load()
            state["docs"][0]["rows"][0].update(status="rejected")
            store.commit(state)
        return original(*args)

    monkeypatch.setattr(ocr, "scan", concurrent)
    assert capture(raw, 2) == 1
    after = store.load()
    (d,) = after["docs"]
    assert d["rows"][0]["status"] == "rejected"
    assert (
        d["textKey"] == before["docs"][0]["textKey"]
        and after["queue"] == before["queue"]
    )
    assert not after["audit"] and not after["checks"]["alfa"]["lastSuccess"]


@pytest.mark.parametrize("suffix", [".pdf", ".json"])
def test_reject_modified_original_or_indexed_text(suffix, scanned):
    raw = pdf_bytes(2)
    assert capture(raw, 1) == 1
    initial = enqueue()
    (d,) = initial["docs"]
    f = store.ROOT / "files" / (d["hash"] + suffix)
    if suffix == ".pdf":
        f.write_bytes(raw + b"other")
    else:
        f.write_text(f.read_text().replace('"Стр. 2": ""', '"Стр. 2": "other"'))
    assert capture(raw, 2) == 1 and len(scanned) == 1
    after = store.load()
    assert after["docs"] == initial["docs"] and after["queue"] == initial["queue"]
    assert not after["checks"]["alfa"]["lastSuccess"]


def test_mirror_and_other_region_do_not_advance_this_edition(scanned):
    raw = pdf_bytes(2)
    assert capture(raw, 1, region="Пермь") == 1
    state = store.load()
    assert capture(raw, 2, url=URL.replace("partial", "mirror"), region="Пермь") == 1
    assert len(scanned) == 1
    assert capture(raw, 3, region="Москва") == 1
    assert len(scanned) == 2
    docs = store.load()["docs"]
    assert len(docs) == 2 and all("Стр. 2" in ocr.outstanding(d["ocr"]) for d in docs)
    assert capture(raw, 4, region="Пермь") == 0 and len(scanned) == 3
    docs = {d["profile"]["region"]: d for d in store.load()["docs"]}
    assert docs["Пермь"]["id"] == state["docs"][0]["id"]
    assert not ocr.outstanding(docs["Пермь"]["ocr"]) and ocr.outstanding(
        docs["Москва"]["ocr"]
    )


def test_early_failure_is_visible_even_after_a_successful_old_edition(scanned):
    assert capture(pdf_bytes(1), 1) == 0
    last = store.load()["checks"]["alfa"]["lastSuccess"]
    assert last and capture(pdf_bytes(2), 2) == 1
    result = store.load()["checks"]["alfa"]
    assert (
        result["lastSuccess"] == last
        and result["freshness"]["tariffs"]["lastReceived"] > last
    )


def test_corrupt_job_offsets_cannot_reindex_partial_result(scanned):
    raw = pdf_bytes(2)
    assert capture(raw, 1) == 1
    state = enqueue()
    with store.LOCK:
        first = state["queue"][0]
        assert first["loc"] == "Стр. 1"
        first["index"] = 50000
        store.commit(state)
    assert capture(raw, 2) == 1
    saved = store.load()
    assert saved["queue"] == state["queue"] and saved["docs"] == state["docs"]
