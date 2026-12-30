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


def packed(parts):
    from zipfile import ZipFile

    with BytesIO() as out:
        with ZipFile(out, "w") as z:
            for key, part in parts.items():
                z.writestr(key, part)
        return out.getvalue()


def doc_file():
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    return packed(
        {
            "word/document.xml": f"""<w:document {ns}><w:body>
        <w:p><w:r><w:t>Условия</w:t><w:t> для бизнеса</w:t></w:r></w:p>
        <w:p><w:del><w:r><w:t>Неактуально</w:t></w:r></w:del></w:p>
        <w:tbl><w:tr><w:tc><w:p><w:r><w:t>Ведение счёта</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>899 руб.</w:t><w:footnoteReference w:id="7"/></w:r>
        <w:r><w:rPr><w:vanish/></w:rPr><w:t>900 руб.</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
        </w:body></w:document>""",
            "word/footnotes.xml": f"""<w:footnotes {ns}><w:footnote w:id="7">
        <w:p><w:r><w:t>Только первый месяц</w:t></w:r></w:p></w:footnote></w:footnotes>""",
        }
    )


def test_docx_evidence_has_native_rows_and_notes_not_an_excel_error():
    from app import documents, verification

    blob = doc_file()
    kind, pages = documents.read_file(blob)
    assert kind == "docx"
    assert pages == {
        "Абзац 1": "Условия для бизнеса",
        "Таблица 1 · строка 1": "Ведение счёта | 899 руб. [сноска 7]",
        "Сноска 7": "Только первый месяц",
    }
    assert process_capture.project(check_for(blob), lambda _: blob) == 0
    [d] = store.load()["docs"]
    assert d["kind"] == "docx" and store.pages(d) == pages
    assert not any(row.get("approved") for row in d["rows"])
    assert "Word" in verification.reason({}, d, pages)


def test_bundle_is_independent_of_the_next_document_and_does_not_pollute_freshness():
    docs = [packed({"a.doc": "x", "b.doc": "y"}), doc_file(), workbook(498)]
    combined = check_for(docs[0])
    materials = [
        check_for(data)
        .materials[0]
        .model_copy(
            update={
                "url": f"https://alfabank.ru/files/{i}",
                "observed_at": combined.started_at,
            }
        )
        for i, data in enumerate(docs)
    ]
    combined = Check.model_validate(
        {
            **combined.model_dump(),
            "materials": materials,
            "report": dict(count=3, failed=[], logs=[]),
        }
    )
    blobs = {x.digest: data for x, data in zip(combined.materials, docs, strict=True)}
    assert process_capture.project(combined, blobs.__getitem__) == 1
    s = store.load()
    assert sorted(d["kind"] for d in s["docs"]) == ["docx", "xlsx"]
    record = s["checks"]["alfa"]
    assert record["processingErrors"][0][1] == "DocumentBundle"
    assert record["freshness"]["tariffs"]["status"] == "partial"
    assert any(
        "ZIP" in x["reason"] and x["state"] == "parse_error" for x in record["attempts"]
    )


def test_in_memory_workbook_errors_do_not_swallow_filesystem_errors(monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("test")

    blob = workbook(351)
    monkeypatch.setattr(openpyxl, "load_workbook", fail)
    assert process_capture.project(check_for(blob), lambda sha: blob) == 1
    monkeypatch.setattr(store, "ingest", fail)
    with pytest.raises(OSError):
        process_capture.project(check_for(blob, "disk"), lambda sha: blob)


def test_no_active_or_ambiguous_content_in_word_files():
    from defusedxml.common import DTDForbidden

    from app import documents

    with pytest.raises(DTDForbidden):
        documents.read_file(packed({"word/document.xml": "<!DOCTYPE sample><x/>"}))
    for name in ["word/vbaProject.bin", "xl/workbook.xml"]:
        with pytest.raises(ValueError):
            documents.read_file(packed({"word/document.xml": "<x/>", name: "unread"}))


def test_recovery_preserves_job_times_and_stops_if_there_is_newer_data():
    from datetime import timedelta

    from app import recover_capture

    check = check_for(workbook(499))
    req = process_capture.request_for("1", "alfa", store.load())
    item = dict(error="OSError", captureId=None)
    finished = check.finished_at.isoformat()
    job = dict(
        id="1",
        status="partial",
        results={"alfa": item},
        errors={"alfa": "OSError"},
        keys=["alfa"],
        finished=finished,
    )
    state = store.defaults(dict(jobs=[job]))
    assert recover_capture.validate(state, req, check) is job
    job["status"] = "running"
    with pytest.raises(ValueError):
        recover_capture.validate(state, req, check)
    job["status"] = "partial"
    state["checks"]["alfa"] = dict(
        date=(check.finished_at + timedelta(minutes=1)).isoformat()
    )
    with pytest.raises(ValueError):
        recover_capture.validate(state, req, check)
    state["checks"]["alfa"] = dict(date=finished, captureId=req.id, count=8)
    later = (check.finished_at + timedelta(minutes=5)).isoformat()
    recover_capture.record(state, req, check, 1, later)
    recover_capture.record(state, req, check, 1, later)
    assert len(state["audit"]) == 1
    assert (
        item["files"] == 8
        and item["originalError"] == "OSError"
        and item["captureId"] == req.id
    )
    assert (
        item["recovered"] == later
        and job["finished"] == finished
        and job["status"] == "partial"
    )
    assert job["errors"]["alfa"].endswith("1")
    with pytest.raises(RuntimeError):
        recover_capture.replay(None, "1", "alfa", True)


def test_archive_diagnostic_from_names_only_is_bounded_and_not_a_partial_rate(
    monkeypatch,
):
    from zipfile import ZipFile

    bundle = packed(
        {
            "private.pdf": "",
            "архив/B.DOC": "",
            "A.DOC": "",
            "архив/NESTED.ZIP": "",
            "~$private.docx": "",
            "место/": "",
            "договор.docx": "",
            "A.xLsX": "",
        }
    )

    def unexpected(*a, **kw):
        pytest.fail("A blocked archive may be inventoried without reading attachments")

    monkeypatch.setattr(ZipFile, "open", unexpected)
    assert process_capture.project(check_for(bundle), lambda _: bundle) == 1
    s = store.load()
    assert not s["docs"]
    record = s["checks"]["alfa"]
    (attempt,) = record["attempts"]
    assert attempt["state"] == "parse_error"
    msg = attempt["reason"]
    for item in ("PDF × 1", "DOCX × 1", "DOC × 2", "ZIP × 1", "прочие × 1", "XLSX × 1"):
        assert item in msg
    assert "private" not in str(record) and "архив/" not in str(record)
    assert not record["freshness"]["tariffs"]["lastSuccess"]


def test_bundle_failure_keeps_other_scope_at_same_url_readable():
    broken, readable = packed({"a.doc": "x"}), workbook(299)
    bank = check_for(broken)
    m = [
        check_for(data)
        .materials[0]
        .model_copy(update={"region": city, "observed_at": bank.started_at})
        for data, city in [(broken, "Казань"), (readable, "Пермь")]
    ]
    report = dict(count=2, failed=[], logs=[])
    check = Check.model_validate(
        {**bank.model_dump(), "materials": m, "report": report}
    )
    blobs = {i.digest: d for i, d in zip(m, [broken, readable], strict=True)}
    assert process_capture.project(check, blobs.__getitem__) == 1
    assert process_capture.project(check, blobs.__getitem__) == 1
    s = store.load()
    assert len(s["check_history"]) == len(s["docs"]) == 1
    attempts = {x["region"]: x for x in s["checks"]["alfa"]["attempts"]}
    assert attempts["Казань"]["state"] == "parse_error"
    assert "DOC × 1" in attempts["Казань"]["reason"]
    assert attempts["Пермь"]["state"] == "ok"
    assert attempts["Пермь"]["reason"] == "Документ получен"


def test_receipts_from_the_previous_processor_keep_the_original_diagnosis():
    from app import observations

    record = dict(
        files=[dict(url=URL)],
        date="2026-12-30T06:03:17+03:00",
        processingErrors=[[URL, "DocumentBundle"]],
    )
    (attempt,) = observations.sources(record, False)
    assert attempt["state"] == "parse_error"
    assert attempt["reason"].startswith("Получен ZIP с вложениями")


@pytest.mark.parametrize("reverse", [False, True])
def test_same_url_two_different_editions_cannot_conceal_read_failure(reverse):
    from app import observations

    files = [
        dict(url=URL, revision="A", parseFailure="DocumentBundle"),
        dict(url=URL, revision="B"),
    ]
    if reverse:
        files.reverse()
    (attempt,) = observations.sources(
        dict(
            date="2026-12-30", files=files, processingErrors=[[URL, "DocumentBundle"]]
        ),
        False,
    )
    assert attempt["state"] == "parse_error"
