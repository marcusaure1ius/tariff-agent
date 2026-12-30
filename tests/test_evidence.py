import ctypes
from io import BytesIO
from pathlib import Path

import openpyxl
import pypdfium2 as pdf
import pytest
from PIL import Image, ImageDraw, ImageFont

from app import crawl, documents, main, market, ocr, reading, store, terms

LINES = [
    "Тарифный пакет «Старт»",
    "Тарифы действуют с 20.01.2027",
    "Регион: Москва",
    "Сегмент: ИП",
    "Переводы физическим лицам 0,2 %",
    "Лимит 100 000 рублей",
    "* Только для новых клиентов",
]


def font_path():
    for name in [
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]:
        if Path(name).is_file():
            return name
    raise RuntimeError("Нужен шрифт с кириллицей для локальной контрольной страницы")


def pdf_bytes(scan):
    stream = BytesIO()
    if scan:
        image = Image.new("RGB", (2100, 990), "white")
        ImageDraw.Draw(image).multiline_text(
            (76, 90),
            "\n".join(LINES),
            font=ImageFont.truetype(font_path(), 62),
            fill="black",
            spacing=26,
        )
        image.save(stream, "PDF", resolution=200)
    else:
        data = Path(font_path()).read_bytes()
        raw = pdf.raw
        with pdf.PdfDocument.new() as doc:
            page = doc.new_page(800, 600)
            font = raw.FPDFText_LoadFont(
                doc,
                (ctypes.c_ubyte * len(data)).from_buffer_copy(data),
                len(data),
                raw.FPDF_FONT_TRUETYPE,
                1,
            )
            assert font
            for i, line in enumerate(LINES):
                obj = raw.FPDFPageObj_CreateTextObj(doc, font, 18)
                buf = ctypes.create_string_buffer(line.encode("utf-16-le") + b"\0\0")
                assert raw.FPDFText_SetText(
                    obj, ctypes.cast(buf, ctypes.POINTER(ctypes.c_ushort))
                )
                raw.FPDFPageObj_Transform(obj, 1, 0, 0, 1, 48, 540 - 42 * i)
                raw.FPDFPage_InsertObject(page, obj)
            page.gen_content()
            doc.save(stream)
            page.close()
            raw.FPDFFont_Close(font)
    return stream.getvalue()


def workbook():
    wb = openpyxl.Workbook()
    sheet = wb.active
    sheet.title = "Тарифы"
    for line in LINES:
        sheet.append([line])
    body = BytesIO()
    wb.save(body)
    return body.getvalue()


@pytest.mark.parametrize("format", ["scan", "pdf", "xls", "html"])
def test_source_format_has_original_date_unit_limit_and_footnote(format):
    if format == "html":
        url = "https://example.org/fees#table-0"
        market.save_check(
            "demo",
            dict(
                count=0,
                logs=[],
                tables=[["https://example.org/fees", 0, "\n".join(LINES)]],
            ),
        )
    else:
        body = workbook() if format == "xls" else pdf_bytes(format == "scan")
        url = "https://example.org/" + format
        if format == "scan" and not ocr.ready():
            pytest.fail(
                "Установите русскую модель командой python -m app.ocr --install"
            )
        store.ingest("demo", url, body, "Тарифы")
    [doc] = store.load()["docs"]
    [r] = [x for x in doc["rows"] if x["service"] == "person"]
    assert r["amount"] == 0.2 and r["unit"] == "%" and r["limit"] == 100000
    assert r["start"] == "2027-01-20" and r["region"] == "Москва"
    assert r["segment"] == "ИП" and r["plan"] == "Старт"
    assert "новых клиентов" in r["exception"]
    ref = main.row_evidence(doc["id"], r["id"])
    assert ref["digest"] == doc["hash"]
    assert ref["source"] == url + ("#page=1" if format in ("scan", "pdf") else "")
    assert ref["quote"] in store.pages(doc)[r["loc"]]
    assert ref["footnotes"][0]["loc"] in store.pages(doc)
    assert r["loc"] == (
        "Тарифы · строка 5"
        if format == "xls"
        else "Таблица 1"
        if format == "html"
        else "Стр. 1"
    )
    if format == "scan":
        assert ref["ocr"]["status"] == "read" and not r["approved"]


def test_html_caption_and_note_are_captured_with_table(monkeypatch):
    html = """<h3>Тарифный пакет «Старт»</h3>
    <table><caption>Тарифы действуют с 20.01.2027</caption>
    <tr><td>Комиссия за переводы физическим лицам 0,2 %</td></tr>
    <tr><td>Лимит 100 000 рублей</td></tr>
    <tr><td>Расчётно-кассовое обслуживание для бизнеса</td></tr>
    </table><p>* Только для новых клиентов</p>"""
    monkeypatch.setattr(crawl, "fetch", lambda u, d: (html.encode(), u))
    monkeypatch.setattr(crawl.Browser, "visit", lambda self, u, *args: (html, u, {}))
    url = "https://example.org/tariffs"
    result = crawl.collect(
        "demo",
        dict(sources=[dict(url=url, kind="page", bank="demo", name="Demo")]),
        lambda *args: None,
    )
    [(link, idx, content)] = result["tables"]
    assert link == url and idx == 0
    assert "Старт" in content and "новых клиентов" in content
    market.save_check("demo", result)
    row = store.load()["docs"][0]["rows"][0]
    assert row["amount"] == 0.2 and row["start"] == "2027-01-20"


def test_package_matrix_binds_only_its_column_and_footnotes():
    pages = {
        "Пакеты услуг · строка 6": " |  | Деловой.А(4) | Деловой.Б",
        "Пакеты услуг · строка 7": "1.1.1.01.08 | Стоимость Пакета услуг за 1 календарный месяц | 500 рублей (14) | 720 рублей",
        "Пакеты услуг · строка 9": " | (4) Только ИП",
        "Пакеты услуг · строка 10": " | (14) Кроме участников акции",
    }
    first, second = reading.enrich("bspb", pages, [])
    assert (first["amount"], first["cell"], first["plan"]) == (500, "C7", "Деловой.А")
    assert len(first["footnotes"]) == 2
    assert (second["amount"], second["cell"], second["plan"]) == (
        720,
        "D7",
        "Деловой.Б",
    )
    assert not second.get("exception")
    assert first["context"][0]["loc"].endswith(" 6")


def test_ambiguous_dates_fail_closed_and_no_date_inferred_from_publication():
    assert (
        terms.effective("С 01 января 2027 года вступают в силу изменения")
        == "2027-01-01"
    )
    assert terms.effective("Действует с 1.12.2026") == "2026-12-01"
    assert not terms.effective("Опубликовано 01.12.2026")
    assert not terms.effective("Действует с 01.12.2026. Применяется с 01.02.2027")
    assert not terms.effective("Действует с 31.02.2027")


def test_unavailable_ocr_is_not_confirmation(monkeypatch):
    monkeypatch.setattr(ocr, "ready", lambda: False)
    assert ocr.recognize(b"", {"Стр. 1": ""}) == {"Стр. 1": {"status": "unavailable"}}
    assert not documents.extract("demo", {"Стр. 1": ""})


def test_unreadable_scan_keeps_last_verified_version_until_a_success(monkeypatch):
    url = "https://example.org/fees.pdf"
    store.ingest("demo", url, pdf_bytes(False), "Тарифы")
    [doc] = store.load()["docs"]
    row = next(x for x in doc["rows"] if x["service"] == "person")
    store.approve(doc["id"], row["id"], {})
    monkeypatch.setattr(ocr, "ready", lambda: False)
    with pytest.raises(ValueError, match="ни одной страницы"):
        store.ingest("demo", url, pdf_bytes(True), "Новый скан")
    market.save_check(
        "demo",
        dict(
            date="2027-02-01T12:00:00+03:00",
            count=1,
            logs=[],
            files=[dict(url=url)],
            processingErrors=[[url, "ValueError"]],
        ),
    )
    market.save_check(
        "demo",
        dict(
            date="2027-02-01T18:00:00+03:00",
            count=0,
            logs=[],
            attempts=[dict(url=url + "/news", kind="press", state="ok")],
        ),
    )
    state = store.load()
    assert len(state["docs"]) == 1 and state["docs"][0]["active"]
    [last] = store.active_rows(state, "2027-02-02")
    assert last["amount"] == 0.2 and last["doc"] == doc["id"]
    assert last["warning"]["observed"] == doc["date"]
    assert last["warning"]["status"] == "parse_error"
    market.save_check(
        "demo",
        dict(date="2027-02-02T06:00:00+03:00", count=1, logs=[], files=[dict(url=url)]),
    )
    [current] = store.active_rows(store.load(), "2027-02-02")
    assert "warning" not in current and current["doc"] == doc["id"]


def test_reader_upgrade_retains_original_scan_and_requires_a_human(monkeypatch):
    from app import recheck

    monkeypatch.setenv("RADAR_ENV", "test")
    raw = pdf_bytes(True)
    store.ingest(
        "tbank",
        "https://www.tbank.ru/test.pdf",
        raw,
        "Скан",
        capture=dict(id="scan", observed=store.now(), revision="one"),
    )
    with store.LOCK:
        s = store.load()
        d = s["docs"][0]
        d.pop("reader")
        d.update(rows=[], ocr={})
        original = store.ROOT / "files" / (d["hash"] + ".json")
        original.write_text('{"Стр. 1": ""}')
        store.commit(s)
    preview = recheck.run()
    assert preview["ocr"] == 1
    result = recheck.run(True)
    assert result["ocr"] == 1 and result["auto"] == 0
    assert store.pages(d) == {"Стр. 1": ""}
    saved = store.load()["docs"][0]
    assert "Перевод" in store.pages(saved)["Стр. 1"]
    assert saved["rows"] and all(
        r["method"] == "ocr" and not r["approved"] for r in saved["rows"]
    )
    assert saved["hash"] == d["hash"] and saved["textKey"] != d["textKey"]


def test_form_objects_without_extracted_characters_go_to_ocr():
    # Converted outlines, as on account-opening forms, need no image object.
    stream = BytesIO()
    with pdf.PdfDocument(pdf_bytes(False)) as source, pdf.PdfDocument.new() as dest:
        page = dest.new_page(800, 600)
        form = source.page_as_xobject(0, dest)
        page.insert_obj(form.as_pageobject())
        page.gen_content()
        dest.save(stream)
    pages = {"Стр. 1": ""}
    report = ocr.recognize(stream.getvalue(), pages)
    assert report["Стр. 1"]["status"] == "read"
    assert "Переводы" in pages["Стр. 1"]


def test_reference_zip_indexes_each_pdf_separately_without_combining_validity():
    from zipfile import ZipFile

    from app import extraction

    stream = BytesIO()
    blob = pdf_bytes(False)
    with ZipFile(stream, "w") as z:
        for name in ("Условия от января.pdf", "Специальная ставка.PDF"):
            z.writestr(name, blob)
    url = "https://www.sberbank.ru/prime.zip"
    store.ingest("sber", url, stream.getvalue(), "Архив")
    s = store.load()
    (doc,) = s["docs"]
    assert (
        doc["kind"] == "zip"
        and doc["referenceOnly"]
        and not doc["rows"]
        and not doc["start"]
    )
    assert list(store.pages(doc)) == [
        "Условия от января.pdf · Стр. 1",
        "Специальная ставка.PDF · Стр. 1",
    ]
    extraction.enqueue(s)
    assert not s["queue"]
    with pytest.raises(ValueError, match="отдельное издание"):
        store.approve(doc["id"], None, {})


@pytest.mark.parametrize(
    "names",
    [
        ["папка/условия.pdf"],
        ["a.pdf", "A.PDF"],
        ["a.pdf", "b.zip"],
        ["statement.doc"],
        [str(i) + ".pdf" for i in range(13)],
    ],
)
def test_archives_reject_ambiguous_unsupported_and_nested_members(names):
    from zipfile import ZipFile

    from app.word import DocumentBundle

    data = BytesIO()
    with ZipFile(data, "w") as z:
        for name in names:
            z.writestr(name, pdf_bytes(False))
    with pytest.raises(DocumentBundle):
        documents.read_file(data.getvalue())


def test_raw_replay_reads_original_scan_but_cannot_auto_approve(tmp_path, monkeypatch):
    import hashlib

    from qa import candidate, editions, quality

    raw = pdf_bytes(True)
    key = hashlib.sha256(raw).hexdigest()
    (tmp_path / key).write_bytes(raw)
    source = quality.Source(
        url="https://cdn.tbank.ru/static/documents/business-tariffs-all.pdf",
        digest=key,
        format="document",
        observed="2026-12-30",
        locator="*",
        region="",
        segment="",
    )
    obs = quality.Observation(
        id="scan", bank="tbank", product="rko", kind="terms", materials=[source]
    )
    result = candidate.infer(obs, tmp_path)
    assert any(
        str(f.number) == "0.2" and f.unit == "%" and f.anchor == "Стр. 1"
        for f in result.facts
    )
    assert not any(f.auto for f in result.facts)
    monkeypatch.setattr(ocr, "ready", lambda: False)
    with pytest.raises(editions.MissingInput, match="OCR"):
        candidate.infer(obs, tmp_path)
