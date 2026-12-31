"""Synthetic sheets only. A row label and an amount have separate provenance."""

from copy import deepcopy
from io import BytesIO

import openpyxl
import pytest

from qa import sheet_cells as cells
from qa import sheet_plan as plan
from qa.news_pool import digest


def workbook(*, price="500 руб. в месяц", heading="Пакет «Пробный»", adjust=None):
    wb = openpyxl.Workbook()
    sheet = wb.active
    sheet.title = "1_17"
    sheet["D6"] = heading
    sheet["C7"] = "17.3."
    sheet["D7"] = "Стоимость пакета услуг"
    sheet["E7"] = price
    sheet["D8"] = "Цена в следующей строке"
    sheet["E8"] = "900 руб. в месяц"
    sheet["D9"] = "Стоимость пакета услуг"
    sheet["F10"] = "Неприменимо"
    sheet["D12"] = "Плата за обслуживание пакета услуг"
    sheet["E12"] = "Без взимания вознаграждения"
    sheet["G12"] = "Исключения"
    if adjust:
        adjust(sheet)
    f = BytesIO()
    wb.save(f)
    wb.close()
    return f.getvalue()


def test_literal_grid_quotes_provenance_and_empty_cells():
    (first, one), (missing, two), (free, last) = cells.clips(workbook())
    assert [one["row"], two["row"], last["row"]] == [7, 9, 12]
    assert one["sheet"] == "1_17" and one["address"] == "D7:G7"
    assert first == dict(
        context="Пакет «Пробный»",
        label="Стоимость пакета услуг",
        values=["500 руб. в месяц", "", ""],
    )
    assert missing["values"] == ["", "", ""]
    assert free["context"] == "" and free["values"] == [
        "Без взимания вознаграждения",
        "",
        "Исключения",
    ]
    assert not cells.LABEL.search("Смена пакета услуг")
    assert not cells.LABEL.search("Стоимостьпакета услуг")
    assert len({p["text"] for p in (one, two, last)}) == 3


@pytest.mark.parametrize(
    "update,reason",
    [
        (lambda s: setattr(s, "title", "Другой лист"), "layout"),
        (lambda s: setattr(s.row_dimensions[7], "hidden", True), "hiddenRow"),
        (lambda s: setattr(s.column_dimensions["E"], "hidden", True), "hiddenColumn"),
        (lambda s: setattr(s["E7"], "value", "=1+2"), "formula"),
        (
            lambda s: setattr(s["D12"], "value", "Стоимость пакета услуг " + "а" * 901),
            "longText",
        ),
    ],
)
def test_unreadable_editions_are_explicit(update, reason):
    with pytest.raises(cells.Unsupported, match=reason):
        cells.clips(workbook(adjust=update))


def test_content_addresses_deduplicate_text_not_books(tmp_path, monkeypatch):
    frame = dict(
        series="vtb.smb.xlsx",
        eligible=False,
        split="intake",
        entries=[],
        stats={"terms": 4},
    )
    directory = tmp_path / "originals"
    directory.mkdir()
    for raw in [
        workbook(),
        workbook(adjust=lambda s: setattr(s["C7"], "value", "17.5.")),
        workbook(price="=1+1"),
        workbook(
            adjust=lambda s: [
                setattr(s["D" + str(i)], "value", "Прочее") for i in (7, 9, 12)
            ]
        ),
    ]:
        key = digest(raw)
        (directory / key).write_bytes(raw)
        frame["entries"].append(dict(review="pending", digest=key))
    frame["entries"].append(dict(review="tuning", digest="a" * 64))
    marker = "b" * 64
    monkeypatch.setattr(
        plan.vtb_frame,
        "verify",
        lambda path, sha: deepcopy(frame) if sha == marker else None,
    )
    code = plan.freeze(tmp_path, marker)
    with pytest.raises(FileExistsError):
        plan.freeze(tmp_path, marker)
    info = plan.package(tmp_path, code)
    assert info == plan.package(tmp_path, code, verify=True)
    assert (
        info["status"] == {"rows": 2, "formula": 1, "noMatch": 1}
        and info["expertVerified"] == 0
    )
    assert info["workbooks"] == 4 and info["occurrences"] == 6 and info["groups"] == 3
    assert info["blankCells"] == 2 and info["blankGroups"] == 1
    questions, sources = plan.build(tmp_path, code)
    assert not sources["eligible"] and len(sources["documents"]) == 4
    for key, question in questions["questions"].items():
        assert set(question) == {"context", "label", "values"}
        assert len(sources["refs"][key]) == 2
    with pytest.raises(ValueError, match="снимок|Снимок"):
        plan.package(tmp_path, "a" * 64)
    (tmp_path / plan.VERSION / "questions.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="Пакет"):
        plan.package(tmp_path, code, verify=True)
    with pytest.raises(ValueError, match="Изменился"):
        plan.package(tmp_path, code)
    frame["entries"].append(frame["entries"][0])
    with pytest.raises(ValueError, match="Дублирование"):
        plan.build(tmp_path, code)


def styled(*, style=True, children=None, extra=None):
    from xml.etree import ElementTree as xml
    from zipfile import ZipFile

    src = workbook()
    buf = BytesIO()
    with ZipFile(BytesIO(src)) as origin, ZipFile(buf, "w") as out:
        name = cells.sheet_path(origin)
        for path in origin.namelist():
            data = origin.read(path)
            if path == name:
                doc = xml.fromstring(data)
                row = doc.find(f"{cells.NS}sheetData/{cells.NS}row[@r='9']")
                opts = dict(r="E9", t="s")
                if style:
                    opts["s"] = "0"
                blank = xml.SubElement(row, cells.NS + "c", {**opts, **(extra or {})})
                for tag, value in children or []:
                    xml.SubElement(blank, cells.NS + tag).text = value
                data = xml.tostring(doc)
            out.writestr(path, data)
    return buf.getvalue()


def test_style_is_not_a_price(monkeypatch):
    from qa import sheet_styled as supplement

    raw = styled()
    with pytest.raises(cells.Unsupported, match="sharedString"):
        cells.clips(raw)
    clips, count = supplement.confirmed(raw)
    assert count == 1 and clips == cells.clips(workbook())
    monkeypatch.setattr(supplement, "unpopulated", lambda *_: False)
    with pytest.raises(cells.Unsupported, match="sharedString"):
        supplement.confirmed(raw)


@pytest.mark.parametrize(
    "kw",
    [
        dict(style=False),
        dict(extra={"s": "-3"}),
        dict(extra={"custom": "1"}),
        dict(children=[("v", "")]),
        dict(children=[("v", "8888")]),
        dict(children=[("f", "1+1")]),
        dict(children=[("is", "abc")]),
    ],
)
def test_invalid_or_partial_cells_stay_unreadable(kw):
    from qa import sheet_styled as supplement

    with pytest.raises(cells.Unsupported):
        supplement.confirmed(styled(**kw))


def test_supplement_preserves_prior_answers_and_provenance(tmp_path, monkeypatch):
    from qa import sheet_styled as supplement

    frame = dict(
        series="vtb.smb.xlsx",
        eligible=False,
        split="intake",
        entries=[],
        stats={"terms": 4},
    )
    directory = tmp_path / "originals"
    directory.mkdir()
    for raw in (workbook(), styled(), styled(style=False), workbook(price="=1+1")):
        sha = digest(raw)
        (directory / sha).write_bytes(raw)
        frame["entries"].append(dict(review="pending", digest=sha))
    monkeypatch.setattr(plan.vtb_frame, "verify", lambda *_: deepcopy(frame))
    base = plan.freeze(tmp_path, "c" * 64)
    initial = plan.package(tmp_path, base)
    assert initial["status"] == {"rows": 1, "sharedString": 2, "formula": 1}
    ref = supplement.freeze(tmp_path, base)
    report = supplement.package(tmp_path, ref)
    assert report == supplement.package(tmp_path, ref, verify=True)
    assert report["status"] == {"rows": 2, "sharedString": 1, "formula": 1}
    assert report["occurrences"] == 6 and report["groups"] == 3
    assert report["confirmations"] == report["supplemented"] == 1
    assert report["expertVerified"] == 0
    assert report["questions"] == initial["questions"]
    assert report["evidence"] != initial["evidence"]
    assert plan.package(tmp_path, base, verify=True) == initial
    with pytest.raises(FileExistsError):
        supplement.freeze(tmp_path, base)
    (tmp_path / plan.VERSION / "evidence.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="Пакет"):
        supplement.package(tmp_path, ref, verify=True)
