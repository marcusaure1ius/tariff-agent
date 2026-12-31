"""Small artificial workbooks. The test suite has no access to blind answers."""

from collections import Counter
from io import BytesIO
from zipfile import ZipFile

import pytest

from qa import bspb_clauses as c
from qa.labels import bspb_exercises as tasks
from qa.news_pool import digest


def workbook(rows="", overrides=""):
    raw = BytesIO()
    with ZipFile(raw, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{c.NS[1:-1]}" xmlns:r="{c.cells.RID[1:].split("}")[0]}"><sheets><sheet r:id="a"/><sheet state="veryHidden" r:id="b"/><sheet r:id="c"/></sheets></workbook>',
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<Relationships><R Id="a" Target="/xl/worksheets/sheet1.xml" Type="{c.TYPE}"/><R Id="b" Target="worksheets/sheet2.xml" Type="{c.TYPE}"/><R Id="c" TargetMode="External" Type="{c.TYPE}" Target="https://example.org"/></Relationships>',
        )
        z.writestr(
            "xl/sharedStrings.xml",
            f'<sst xmlns="{c.NS[1:-1]}"><si><r><t>Выдача </t></r><r><t>наличных в окне</t></r></si></sst>',
        )
        z.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{c.NS[1:-1]}">{overrides}<sheetData>{rows}</sheetData></worksheet>',
        )
    return raw.getvalue()


def test_skip_formula_external_hidden_and_excluded_text():
    stats = Counter()
    data = workbook(
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>0</v></c><c r="C1" t="str"><f>bad</f><v>77 руб.</v></c><c r="D1" t="inlineStr"><is><t>Цена 754 руб.</t></is></c></row>'
        '<row r="2" hidden="true"><c r="A2" t="s"><v>0</v></c></row>'
        '<row r="3"><c r="A3" t="inlineStr"><is><t>Переводы 12345678901234567890</t></is></c></row>',
        '<cols><col min="2" max="2" hidden="1"/></cols>',
    )
    assert list(c.read_sheets(data, stats)) == [
        (1, "A1", dict(kind="service", text="Выдача наличных в окне")),
        (1, "D1", dict(kind="fee", text="Цена 754 руб.")),
    ]
    assert (
        stats["hiddenSheets"]
        == stats["sheet:relation"]
        == stats["hiddenCells"]
        == stats["hiddenRows"]
        == stats["skipped:formula"]
        == stats["outside"]
        == 1
    )


@pytest.mark.parametrize("suffix", ['<c r="A1"/>', '<c r="B2"/>', '<c r="XFE1"/>'])
def test_one_ambiguous_address_skips_whole_sheet(suffix):
    data = workbook('<row r="1"><c r="A1" t="s"><v>0</v></c>' + suffix + "</row>")
    stats = Counter()
    assert list(c.read_sheets(data, stats)) == []
    assert stats["sheet:cell"] + stats["sheet:column"] == 1


def test_freeze_verify_rejects_modified_questions_or_policy(monkeypatch, tmp_path):
    data = workbook(
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>0</v></c></row>'
    )
    key = digest(data)
    frame = dict(
        entries=[
            dict(
                container=key,
                format="xlsx",
                group="A",
                members=[dict(kind="xlsx", digest=key, overlap=False)],
            )
        ]
        * 2
    )
    monkeypatch.setattr(c.pool, "verify", lambda *_: frame)
    monkeypatch.setattr(c.editions, "original", lambda *_: data)
    folder = tmp_path.resolve()
    pin = c.freeze(folder, "0" * 64)["plan"]
    with pytest.raises(FileExistsError):
        c.freeze(folder, "0" * 64)
    result = c.prepare(folder, pin)
    assert result["books"] == result["groups"] == result["questions"] == 1
    assert result["kinds"]["service"]["cells"] == 2
    assert c.prepare(folder, pin, verify=True) == result
    with pytest.raises(ValueError):
        c.report(folder, pin)
    with monkeypatch.context() as m:
        m.setattr(c, "LIMIT", 19)
        with pytest.raises(ValueError):
            c.prepare(folder, pin, True)
    (folder / c.NAME / "questions.json").write_bytes(b"{}")
    with pytest.raises(ValueError):
        c.prepare(folder, pin, True)


def test_sets_do_not_overlap_and_stay_out_of_intake(tmp_path, monkeypatch):
    keys = [
        set(tasks.sample(src)[0]["questions"]) for src in (tasks.CASES, tasks.CONTROL)
    ]
    assert not keys[0] & keys[1]
    assert [len(k) for k in keys] == [30, 30]
    for i, control in enumerate([False, True]):
        folder = tmp_path.resolve() / str(i)
        result = tasks.run(folder, False, control)
        assert not result["eligible"] and result["count"] == 30
        with pytest.raises(FileExistsError):
            tasks.run(folder, False, control)
    cases = [
        (1, "A1", dict(kind=k, text=t))
        for sample in (tasks.CASES, tasks.CONTROL, c.label.EXAMPLES)
        for k, items in sample.items()
        for t, _ in items
    ]
    monkeypatch.setattr(c, "workbooks", lambda *_: [("a" * 64, "group", b"raw")])
    monkeypatch.setattr(c, "read_sheets", lambda *_: cases)
    with pytest.raises(ValueError):
        c.collect(tmp_path, {}, "b" * 64)


def test_sorting_and_limit_are_independent_of_visit_order(monkeypatch, tmp_path):
    monkeypatch.setattr(c, "workbooks", lambda *_: [("a" * 64, "group", b"raw")])
    records = [
        (1, f"A{i}", dict(kind="fee", text=f"За запрос {i} руб."))
        for i in range(1, 160)
    ]
    monkeypatch.setattr(c, "read_sheets", lambda *_: records)
    one = c.collect(tmp_path, {}, "b" * 64)
    records.reverse()
    assert c.collect(tmp_path, {}, "b" * 64) == one
    assert one[2]["kinds"]["fee"]["chosen"] == 120
    assert len(one[1]) == 120 and not one[2]["eligible"]


def test_zero_dimensions_are_skipped():
    stats = Counter()
    rows = '<row r="1" ht="0.00"><c r="A1" t="s"><v>0</v></c></row><row r="2"><c r="A2" t="s"><v>0</v></c></row>'
    book = workbook(rows, '<cols><col min="1" max="1" width="0.0000"/></cols>')
    assert not list(c.read_sheets(book, stats))
    assert stats["hiddenRows"] == stats["hiddenCells"] == 1


def test_retains_all_links_for_the_same_sample_as_a_full_sort(monkeypatch, tmp_path):
    sample = [
        (1, f"A{i}", dict(kind="fee", text=f"Разово {i} руб.")) for i in range(1, 101)
    ]
    monkeypatch.setattr(
        c, "workbooks", lambda *_: [("a" * 64, "1", b"1"), ("b" * 64, "2", b"2")]
    )
    monkeypatch.setattr(c, "read_sheets", lambda *_: sample)
    monkeypatch.setattr(c, "LIMIT", 4)
    monkeypatch.setattr(c, "MAX_ADDRESSES", 8)
    sha = "b" * 64
    keys = [c.label.packet.identity(x[2]) for x in sample]
    expected = sorted(keys, key=lambda k: (digest(c.encoded([sha, k])), k))[:4]
    q, links, status = c.collect(tmp_path, {}, sha)
    assert list(q["questions"]) == expected
    assert status["kinds"]["fee"] == dict(
        unique=100, chosen=4, cells=8, books=2, groups=2
    )
    assert all(len(v) == 2 for v in links.values())
    assert status["intake"]["occurrences"] == 200


def test_deterministic_expert_sample_per_topic_and_mandatory_disagreements():
    from qa import bspb_review as review

    rows, _ = tasks.sample()
    rows = rows["questions"]
    votes = {name: dict.fromkeys(rows, 0) for name in c.label.base.MODELS}
    x, y, *_ = rows
    first = next(iter(votes.values()))
    first[x] = None
    first[y] = 2
    chosen, agreement, sample = review.choose(rows, votes, "seed")
    assert set(chosen) == sample | {x, y}
    assert len(sample) == 6 and len(agreement) == 28
    assert {k: sum(rows[z]["kind"] == k for z in sample) for k in c.RULES} == dict(
        service=3, fee=3
    )
    assert review.choose(dict(reversed(rows.items())), votes, "seed")[0] == chosen
    assert len(review.choose(rows, votes, "seed", all_rows=True)[0]) == 30
    del first[y]
    with pytest.raises(ValueError):
        review.choose(rows, votes, "seed")


def test_local_archive_review_bound_to_verified_form(tmp_path, monkeypatch):
    from qa import bspb_review as review
    from qa import expert_index
    from qa.labels import bspb_label as label
    from qa.review_capacity import Capacity

    root = tmp_path.resolve()
    p = root / "qa-terms" / "bspb-20261230T0920"
    folder = p / c.NAME
    folder.mkdir(parents=True)
    example = dict(kind="fee", text="Плата 901 руб. </script><img>")
    k = label.packet.identity(example)
    doc = "d" * 64
    src = dict(
        edition="2022-07-01", url=c.bspb_archive.OBJECT + "a_abcdef0123.zip", part=4
    )
    cards = review.make_cards({k: example}, {k: [[doc, 1, "A4"]]}, {doc: src}, [k])
    packet = dict(
        key="a" * 64,
        subject=review.SUBJECT,
        labels=label.TITLES,
        prompts=label.HEADINGS,
        version=1,
        passages=cards,
    )
    monkeypatch.setattr(
        review, "assemble", lambda *args, **kwargs: (packet, {k: 2}, {k})
    )
    assert review.review(p, "expected")["audit"] == 1
    cap = Capacity()
    menu = expert_index.inventory(root, capacity=cap)
    assert expert_index.summary(menu)["byType"] == dict(bspb=1)
    assert cap.report()["inputs"]["rko"] == 0
    assert cap.report()["inputs"]["single_cells"] == 1
    page = (folder / "review.html").read_text()
    assert example["text"] not in page and "choices.jsonl" not in page
    answers = folder / "decisions.json"
    for choice in ("?", "5", False):
        answers.write_bytes(
            c.encoded(dict(key=packet["key"], version=1, answers={k: choice}))
        )
        with pytest.raises(ValueError):
            review.review(p, "expected", answers=answers)
    answers.write_bytes(c.encoded(dict(key=packet["key"], version=1, answers={k: "3"})))
    result = review.review(p, "expected", answers=answers)
    assert result["disagreements"] == 1 and result["eligible"] is False
    with pytest.raises(ValueError):
        review.make_cards(
            {k: example},
            {k: [[doc, 1, "A4"]]},
            {doc: {**src, "url": "https://example.org"}},
            [k],
        )
