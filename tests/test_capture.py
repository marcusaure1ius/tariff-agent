import hashlib
from datetime import UTC, datetime
from io import BytesIO

import openpyxl
import pytest
from pydantic import ValidationError

from app import collector, jobs, process_capture, store
from app.capture_contract import Check, Material, Request

URL = "https://alfabank.ru/sme/check/test.xlsx"


def workbook(amount):
    book = openpyxl.Workbook()
    book.active.append([f"Ведение счёта {amount} руб."])
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def check_for(blob, job="1"):
    moment = datetime.now(UTC)
    req = process_capture.request_for(job, "alfa", store.load())
    item = Material(
        url=URL,
        title="Сборник",
        digest=hashlib.sha256(blob).hexdigest(),
        size=len(blob),
        observed_at=moment,
    )
    return Check(
        schema_version=1,
        request_id=req.id,
        source=req.source,
        started_at=moment,
        finished_at=moment,
        materials=[item, item],
        report=dict(count=1, failed=[], logs=[]),
    )


def test_wire_compatible_and_checked():
    req = process_capture.request_for("1", "alfa", store.load())
    one = check_for(workbook(110))
    assert (
        Check.model_validate(dict(one.model_dump(), future="abc")).matches(req) == one
    )
    assert list(one.unique()) == one.materials[:1]
    with pytest.raises(ValidationError):
        Check.model_validate(dict(one.model_dump(), schema_version=2))
    with pytest.raises(ValidationError):
        Request.model_validate(dict(req.model_dump(), requested_at="2026-12-18"))
    with pytest.raises(ValueError):
        one.matches(process_capture.request_for("2", "alfa", store.load()))
    with pytest.raises(ValueError, match="отличается"):
        process_capture.project(one, lambda sha: b"wrong")
    assert not store.load()["docs"]


def test_retry_and_two_revisions():
    first, second = workbook(110), workbook(120)
    original = check_for(first)
    for msg, blob in [
        (original, first),
        (original, first),
        (check_for(first, "2"), first),
        (check_for(second, "3"), second),
        (check_for(second, "4"), second),
    ]:
        assert process_capture.project(msg, lambda digest: blob) == 0
    state = store.load()
    assert len(state["check_history"]) == 4
    assert len(state["docs"]) == 2
    assert len(state["document_events"]) == len(state["notifications"]) == 1
    assert state["docs"][0]["previous"] == state["docs"][1]["id"]
    assert state["docs"][0]["capture"]["observed"] == state["docs"][0]["date"]
    assert not state["history"]
    assert state["docs"][0]["rows"][0]["amount"] == 120


def test_same_document_through_legacy_and_split_paths(monkeypatch, tmp_path):
    data = workbook(970)

    def local_collect(key, s, save):
        save(key, URL, data, "Сборник")
        return dict(count=1, failed=[], logs=[])

    monkeypatch.setattr(collector.crawl, "collect", local_collect)
    monkeypatch.setattr(collector.catalog_scan, "MAPS", {})
    assert jobs.run_one("alfa") == 0
    old = store.load()["docs"][0]
    monkeypatch.setattr(store, "ROOT", tmp_path / "new")
    files = {}
    req = process_capture.request_for("job", "alfa", store.load())
    check = collector.acquire(req, lambda m, b: files.update({m.digest: b}))
    assert not store.load()["docs"] and len(files) == 1
    assert (
        process_capture.project(
            Check.model_validate_json(check.model_dump_json()), files.__getitem__
        )
        == 0
    )
    new = store.load()["docs"][0]
    for field in (
        "hash",
        "url",
        "bank",
        "changeType",
        "start",
        "plan",
        "kind",
        "title",
    ):
        assert new[field] == old[field]
    for field in ("amount", "unit", "service", "quote"):
        assert new["rows"][0][field] == old["rows"][0][field]


def test_invalid_workbook_logged_without_changing_successful_edition():
    blob = workbook(870)
    process_capture.project(check_for(blob), lambda sha: blob)
    broken = check_for(b"invalid", "broken")
    assert process_capture.project(broken, lambda sha: b"invalid") == 1
    assert process_capture.project(broken, lambda sha: b"invalid") == 1
    state = store.load()
    assert state["checks"]["alfa"]["processingErrors"]
    assert len(state["docs"]) == 1 and state["docs"][0]["active"]
