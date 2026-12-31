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


def test_legacy_workbook_followed_by_collector_does_not_report_price_change():
    blob = workbook(470)
    store.ingest("alfa", URL, blob, "Сборник")
    legacy = store.load()["docs"][0]
    for n in ("first", "second"):
        message = check_for(blob, n)
        assert process_capture.project(message, lambda digest: blob) == 0
        state = store.load()
        latest, old = state["docs"]
        assert old == dict(legacy, active=False)
        assert latest["active"] and latest["previous"] == legacy["id"]
        assert latest["hash"] == legacy["hash"]
        assert latest["capture"]["id"] == state["check_history"][0]["captureId"]
        assert state["checks"]["alfa"]["files"][0]["id"] == message.request_id
        assert not state.get("document_events") and not state.get("notifications")


def test_same_document_through_legacy_and_split_paths(monkeypatch, tmp_path):
    data = workbook(970)

    def local_collect(key, s, save, **kwargs):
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


RAIF_PACK = "https://www.raiffeisen.ru/static/common/corporate/deposit/docs/Pril_Condition_042026.zip"
RSHB_PACK = (
    "https://www.rshb.ru/api/v1/storage/12121212-1234-1234-1234-123456789012/attachment"
)


def reference_check(content, job="1", bank="raif", url=RAIF_PACK):
    check = check_for(content, job)
    req = process_capture.request_for(job, bank, store.load())
    one = check.materials[0].model_copy(
        update={"url": url, "title": "Сборник с приложениями"}
    )
    return Check.model_validate(
        {**check.model_dump(), "source": bank, "request_id": req.id, "materials": [one]}
    )


def test_reference_archive_retries_preserve_the_gap_and_the_anchors(monkeypatch):
    from app import archive_reference, extraction, placement_data, resolution

    content = packed(
        {
            "файлы/": "",
            "файлы/подробности.docx": doc_file(),
            "файлы/договор.doc": b"legacy",
            "файлы/вложенный.zip": packed({"inner.docx": doc_file()}),
            "файлы/~$office.docx": doc_file(),
            "файлы/tab.xlsx": workbook(922),
        }
    )
    assert process_capture.project(reference_check(content), lambda _: content) == 1

    def fail(*args, **kwargs):
        pytest.fail("Repeated captures must reuse the immutable attachment report")

    monkeypatch.setattr(archive_reference, "reference", fail)
    assert (
        process_capture.project(reference_check(content, job="2"), lambda _: content)
        == 1
    )
    state = store.load()
    (doc,) = state["docs"]
    assert doc["kind"] == "zip" and doc["referenceOnly"] and not doc["rows"]
    assert doc["attachments"] == dict(
        total=5,
        read=2,
        formats={"DOCX": 1, "XLSX": 1},
        skipped={"DOC": 1, "ZIP": 1, "временный файл": 1},
    )
    pages = store.pages(doc)
    assert len(pages) == 4
    assert pages["Вложение 5 · XLSX · Лист 1 · строка 1"] == "Ведение счёта 922 руб."
    assert pages["Вложение 1 · DOCX · Сноска 7"] == "Только первый месяц"
    assert all("файлы" not in x for x in pages)
    assert len(state["check_history"]) == 2
    for check in state["check_history"]:
        (attempt,) = check["attempts"]
        assert attempt["state"] == "parse_error" and "2 из 5" in attempt["reason"]
        assert "подробности.docx" not in str(check) and "файлы/" not in str(check)
        assert check["freshness"]["tariffs"]["lastReceived"]
        assert not check["freshness"]["tariffs"]["lastSuccess"]
        assert check["files"][0]["id"] == check["captureId"]
    assert (
        state["check_history"][0]["captureId"] != state["check_history"][1]["captureId"]
    )
    assert not resolution.source_type(doc)
    assert not list(placement_data.materials(state, {}))
    extraction.enqueue(state)
    assert not state["queue"]
    with pytest.raises(ValueError, match="отдельное издание"):
        store.approve(doc["id"], None, {})


def test_complete_docx_bundle_is_searchable_reference_only():
    content = packed({"A.docx": doc_file(), "B.docx": doc_file()})
    check = reference_check(content, bank="rshb", url=RSHB_PACK)
    assert process_capture.project(check, lambda _: content) == 0
    state = store.load()
    (doc,) = state["docs"]
    assert doc["referenceOnly"] and doc["attachments"]["read"] == 2
    assert len(store.pages(doc)) == 6
    result = state["checks"]["rshb"]
    assert result["attempts"][0]["state"] == "ok"
    assert "для справки" in result["attempts"][0]["reason"]


@pytest.mark.parametrize(
    "bad",
    [
        "a/../../x.docx",
        "/absolute.docx",
        r"etc\a.docx",
        "a/../b.docx",
        "x:\u202e.docx",
        "K.DOCX",
        "deep/" * 10 + "item.docx",
    ],
)
def test_unsafe_member_blocks_reading_all_files_before_open(monkeypatch, bad):
    from zipfile import ZipFile

    from app import archive_reference

    content = packed({"k.docx": doc_file(), bad: doc_file()})

    def fail(*args, **kwargs):
        pytest.fail("The source directory must be checked before reading files")

    monkeypatch.setattr(ZipFile, "open", fail)
    assert archive_reference.reference("raif", RAIF_PACK, content) is None


def test_archive_scope_rejects_nonapproved_paths_macro_files_and_partial_text(
    monkeypatch,
):
    from app import archive_reference

    macro = packed({"word/document.xml": "not read", "word/vbaProject.bin": "not read"})
    invalid = packed({"word/document.xml": "<invalid>"})
    raw = packed(
        {
            "one.docx": doc_file(),
            "macro.docx": macro,
            "bad.docx": invalid,
            "renamed.docx": workbook(922),
        }
    )
    for bank, url in [
        ("alfa", RAIF_PACK),
        ("raif", RAIF_PACK + "?x"),
        ("rshb", RAIF_PACK),
        ("raif", "https://test.invalid/sample.zip"),
    ]:
        assert archive_reference.reference(bank, url, raw) is None
    report = archive_reference.reference("raif", RAIF_PACK, raw)
    assert report.partial and report.summary["skipped"] == {"текст недоступен": 3}
    assert report.summary["read"] == 1
    monkeypatch.setattr(archive_reference, "MAX_LOCATIONS", 2)
    assert archive_reference.reference("raif", RAIF_PACK, raw) is None
    monkeypatch.setattr(archive_reference, "MAX_TOTAL", 1)
    assert archive_reference.reference("raif", RAIF_PACK, raw) is None


def test_mixed_archive_cannot_retire_an_approved_standalone_source():
    xls = workbook(111)
    assert process_capture.project(reference_check(xls), lambda _: xls) == 0
    raw = packed({"one.docx": doc_file(), "two.doc": b"legacy"})
    assert process_capture.project(reference_check(raw, job="2"), lambda _: raw) == 1
    (doc,) = store.load()["docs"]
    assert doc["active"] and doc["kind"] == "xlsx"


@pytest.mark.parametrize(
    "variant",
    [
        "formula",
        "external",
        "hidden_sheet",
        "hidden_line",
        "far_cell",
        "macro",
        "wrong",
    ],
)
def test_embedded_workbook_only_shows_simple_visible_forms(variant):
    from zipfile import ZipFile

    from app import archive_reference

    book = openpyxl.Workbook()
    ws = book.active
    ws.append(["Ведение счёта 800 рублей"])
    if variant == "formula":
        ws["B1"] = "=2+2"
    if variant == "external":
        ws["A1"].hyperlink = "https://example.org/"
    if variant == "hidden_sheet":
        book.create_sheet().sheet_state = "hidden"
    if variant == "hidden_line":
        ws.row_dimensions[1].hidden = True
    if variant == "far_cell":
        ws["DZ2222"] = "end"
    buf = BytesIO()
    book.save(buf)
    content = buf.getvalue()
    if variant == "macro":
        with ZipFile(buf) as z:
            content = packed(
                {k: z.read(k) for k in z.namelist()} | {"xl/vbaProject.bin": b"skip"}
            )
    if variant == "wrong":
        content = doc_file()
    packet = packed({"kept.docx": doc_file(), "hidden.xlsx": content})
    report = archive_reference.reference("raif", RAIF_PACK, packet)
    assert report.partial and report.summary["read"] == 1
    assert all("800" not in text for text in report.text.values())


def blank_pdf():
    import pypdfium2 as pdf

    stream = BytesIO()
    with pdf.PdfDocument.new() as doc:
        doc.new_page(595, 842)
        doc.save(stream)
    return stream.getvalue()


@pytest.mark.parametrize(
    "states,code,title",
    [
        ([], "PdfTextMissing", "нет читаемого текста"),
        (["empty"], "PdfTextMissing", "нет читаемого текста"),
        (["unavailable"], "PdfOcrUnavailable", "недоступно"),
        (["deferred", "empty"], "PdfOcrLimit", "Не все страницы"),
        (["deferred", "error"], "PdfOcrError", "Ошибка распознавания"),
    ],
)
def test_failed_pdf_has_helpful_safe_reason_and_does_not_advance_freshness(
    monkeypatch, states, code, title
):
    from app import observations, ocr

    book = workbook(181)
    process_capture.project(check_for(book), lambda digest: book)
    prior = store.load()["checks"]["alfa"]["lastSuccess"]
    assert prior
    monkeypatch.setattr(
        ocr,
        "recognize",
        lambda *args: {str(i): dict(status=state) for i, state in enumerate(states)},
    )
    pdf = blank_pdf()
    check = check_for(pdf, "pdf-empty")
    assert process_capture.project(check, lambda digest: pdf) == 1
    assert process_capture.project(check, lambda digest: pdf) == 1
    state = store.load()
    assert len(state["check_history"]) == 2
    record = state["checks"]["alfa"]
    assert record["processingErrors"] == [[URL, code]]
    assert record["lastSuccess"] == prior
    assert record["freshness"]["tariffs"]["parseErrors"] == 1
    assert len(state["docs"]) == 1 and state["docs"][0]["active"]
    (attempt,) = record["attempts"]
    assert attempt["state"] == "parse_error"
    assert title in attempt["reason"] == record["logs"][-1][1]
    assert observations.causes(record, "tariffs") == [
        dict(
            code=code,
            label=ocr.PDF_ISSUES[code][0],
            hint=ocr.PDF_ISSUES[code][1],
            count=1,
        )
    ]
    assert attempt["parseCode"] == code
    assert title in observations.explain(record)[0]["reason"]


def test_blank_pdf_real_reader_never_commits_a_version():
    from app import observations

    pdf = blank_pdf()
    assert process_capture.project(check_for(pdf), lambda digest: pdf) == 1
    state = store.load()
    assert not state["docs"]
    record = state["checks"]["alfa"]
    assert record["lastSuccess"] is None
    assert record["freshness"]["tariffs"]["lastReceived"]
    assert observations.causes(record, "tariffs")[0]["code"] == "PdfTextMissing"


def test_unrecognised_errors_are_not_surfaced_in_reader_messages(monkeypatch):
    from app import observations

    blob = workbook(459)

    def fail(*args, **kwargs):
        raise ValueError("private/path/not-for-analyst")

    monkeypatch.setattr(store, "read_file", fail)
    assert process_capture.project(check_for(blob), lambda digest: blob) == 1
    record = store.load()["checks"]["alfa"]
    assert "private/path" not in str(record)
    assert record["processingErrors"] == [[URL, "ValueError"]]
    assert "ValueError" not in record["logs"][-1][1]
    assert "ValueError" not in record["attempts"][0]["reason"]
    assert observations.causes(record, "tariffs")[0]["code"] == "parse"
