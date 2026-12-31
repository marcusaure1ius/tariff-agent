"""No bank materials, OCR weights or model downloads in CI."""

import json
from types import SimpleNamespace

import pytest
import wb_fixture as sample

from qa import wb_cells as cells
from qa import wb_rates as rates
from qa.labels import wb_exercises as practice
from qa.labels import wb_label as label
from qa.news_pool import digest, encoded

MODELS = tuple(label.base.MODELS)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "3",
        "1.1",
        "01.01%",
        "-1.4%",
        "2,117% *",
        "1.00% 2%",
        "1 2%",
        "12,3.%",
        "10,5",
        "1%*",
    ],
)
def test_strict_printed_rate(value):
    assert cells.number(value) is None
    assert cells.status(value, value, 99) == "unreadable"


@pytest.mark.parametrize(
    "b, score, decision",
    [
        ("7.56%", 80, "match"),
        ("7,56 %", 79, "low"),
        ("7,65%", 98, "disagree"),
        ("7,560%", 98, "disagree"),
        ("756", 100, "unreadable"),
    ],
)
def test_confidence_does_not_fix_an_inconsistent_number(b, score, decision):
    assert cells.status("7,56%", b, score) == decision


def test_pdf_ruler_pairs_the_same_cell_even_if_ocr_differs():
    engine = sample.FakeEngine()
    result = cells.read(sample.pdf(), engine)
    assert engine.calls == len(engine.tiles) == 2
    assert all(t.getextrema() == (0, 255) for t in engine.tiles)
    assert engine.tiles[0].tobytes() != engine.tiles[1].tobytes()
    assert result["context"] == ["RUB", "1000-4000", "Last day"]
    assert result["period"] == "Rates from 11.01.2025"
    assert result["method"] == "Other terms by agreement"
    a, b = result["columns"]
    assert a["labelBox"][2] == b["labelBox"][0]
    assert a["labelBox"][3] == a["rateBox"][1]
    assert (a["header"], a["native"], a["printed"], a["status"]) == (
        "19 days",
        "2,11%",
        "2.11%",
        "match",
    )
    assert (b["header"], b["native"], b["printed"], b["status"]) == (
        "39 days",
        "2,17%",
        "2,71%",
        "disagree",
    )


def test_no_ruling_lines_no_reconstructed_grid():
    engine = sample.FakeEngine()
    for doc in (b"", b"not PDF", sample.pdf(True)):
        assert cells.read(doc, engine) == dict(layout="manual", columns=[])
    assert engine.calls == 0


@pytest.mark.parametrize(
    "size",
    [(0, 450), (30, 490), (float("inf"), 600), (100, float("nan")), (1500, 1500)],
)
def test_unusable_visual_size(size):
    with pytest.raises(cells.UnknownLayout):
        cells.validate_size(*size, cells.SCALE)


def test_safe_handling_of_ocr_failures(tmp_path):
    with pytest.raises(ValueError):
        cells.engine(tmp_path)
    (tmp_path / "rus.traineddata").write_bytes(b"wrong")
    with pytest.raises(ValueError):
        cells.engine(tmp_path)
    engine = sample.FakeEngine()
    engine.Recognize = lambda **_: False
    result = cells.read(sample.pdf(), engine)
    assert [c["status"] for c in result["columns"]] == ["unreadable"] * 2
    assert engine.calls == 2


def test_offset_or_nonmatching_spans_rejected():
    header = [(0, 0, 10, 20), (10, 0, 20, 20), (20, 0, 40, 10), None, (40, 0, 50, 20)]
    sub = [None, None, (20, 10, 30, 20), (30, 10, 40, 20), None]
    values = [(x, 20, x + 10, 30) for x in range(0, 50, 10)]
    table = SimpleNamespace(
        rows=[SimpleNamespace(cells=r) for r in (header, sub, values)]
    )
    assert cells.alignment(table, (60, 40)) == (sub, values)
    sub[2] = (21, 10, 31, 20)
    with pytest.raises(cells.UnknownLayout):
        cells.alignment(table, (60, 40))
    sub[2] = (20, 10, 30, 20)
    header[2] = (20, 0, 30, 10)
    with pytest.raises(cells.UnknownLayout):
        cells.alignment(table, (60, 40))


@pytest.fixture
def package(tmp_path, monkeypatch):
    return sample.package(tmp_path, monkeypatch)


def test_pinned_scope_and_private_questions(package):
    t = package
    assert t.info == rates.run("verify", t.folder, t.plan)
    assert t.info["review"] == 2 and t.info["eligible"] is False
    assert t.info["layouts"] == {"grid": 1, "manual": 1}
    assert t.info["cells"] == {"match": 1, "disagree": 1}
    assert t.info["unique"] == {"period": 1, "column": 2, "method": 1}
    for k, r in label.load_questions(t.target, t.record["questions"]).items():
        assert k == label.identity(r)
        assert r["kind"] in label.OPTIONS and r["rates"] == []
        assert "%" not in r["text"]
        assert set(r) == {"text", "kind", "rates"}
    with pytest.raises(FileExistsError):
        rates.freeze(t.folder, t.ref)
    with pytest.raises(ValueError):
        rates.run("verify", t.folder, "f" * 64)


def test_no_hidden_fallthrough_for_malformed_inputs():
    prompts = {}
    assert rates.prompt(prompts, "column", "") is None
    assert rates.prompt(prompts, "period", "t" * 701) is None
    assert not prompts
    with pytest.raises(ValueError):
        rates.prompt(prompts, "rate", "7,3%")
    with pytest.raises(ValueError):
        rates.selection(dict(eligible=True, entries=[]))
    with pytest.raises(ValueError):
        rates.selection(
            dict(
                eligible=False,
                entries=[dict(series="rates", decision="pending", digest="d")] * 2,
            )
        )


@pytest.mark.parametrize("filename", ["questions.json", "readings.json", "design.json"])
def test_cannot_modify_after_pinning(package, filename):
    path = package.target / filename
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError):
        rates.run("verify", package.folder, package.plan)


def test_plan_fails_closed_on_a_changed_dependency(package, monkeypatch):
    monkeypatch.setattr(cells, "MIN_CONFIDENCE", 0)
    with pytest.raises(ValueError):
        rates.run("verify", package.folder, package.plan)


def test_model_votes_are_separate_from_expert_and_completeness(package):
    t = package
    key = t.record["questions"]
    sample.vote(t.target, key, MODELS[0])
    with pytest.raises(ValueError):
        rates.run("compare", t.folder, t.plan)
    dest, ballots = sample.vote(t.target, key, MODELS[1], 2)
    combined = rates.run("compare", t.folder, t.plan)
    assert combined["votes"] == {
        "period": {"disagree": 1},
        "column": {"disagree": 2},
        "method": {"disagree": 1},
    }
    assert set(combined["files"]) == set(MODELS)
    assert combined["review"] == 2 and combined["eligible"] is False
    dest.write_text(json.dumps(ballots[0]) + "\n")
    with pytest.raises(ValueError):
        rates.run("compare", t.folder, t.plan)


@pytest.mark.parametrize(
    "bad",
    [
        "revision",
        "answer",
        "model",
        "weights",
        "questions",
        "prompt",
        "id",
        "scores",
        "options",
    ],
)
def test_model_answers_bound_to_one_prompt(package, bad):
    q = package.record["questions"]
    path, items = sample.vote(package.target, q, MODELS[0])
    items[-1][bad] = "changed"
    path.write_text("".join(json.dumps(v) + "\n" for v in items))
    with pytest.raises(ValueError):
        label.validated(package.target, q, package.tasks["questions"], MODELS[0])


def test_training_set_is_only_for_synthetic_examples(tmp_path):
    root = tmp_path.resolve()
    result = practice.prepare(root)
    assert result["total"] == 30
    items = practice.sample()
    assert sum(r["kind"] == "rate" for r, _ in items.values()) == 10
    for m in MODELS:
        sample.vote(root, result["sha256"], m, 0)
    comparison = practice.compare(root)
    for row in comparison.values():
        assert row["rate"] == {"correct": 1, "error": 9}
        assert sum(sum(c.values()) for c in row.values()) == 30


def test_reverse_order_and_abstention_in_negative_control():
    row = dict(kind="rate", text="1,2%", rates=["1,2%", "1,3%"])
    a, b = MODELS
    assert label.reply(row, a, "t", [0, 1, 0])["answer"] == 1
    assert label.reply(row, b, "t", [0, 0, 1])["answer"] == 1
    assert label.reply(row, b, "t", [0.2, 0.2, 0.6])["answer"] is None
    for invalid in ([1], [2, -1, 0], [0, 0, 0], [True, 0, 0], [0, float("nan"), 1]):
        with pytest.raises(ValueError):
            label.reply(row, a, "t", invalid)
    with pytest.raises(ValueError):
        label.prompt(row, "unknown")
    assert "<|word|>" not in label.prompt({**row, "text": "<|word|>"}, a)


@pytest.mark.parametrize(
    "row",
    [
        dict(kind="period", text="Start", rates=["5%"]),
        dict(kind="column", text="Date", rates=[], bank="hint"),
        dict(kind="column", text=" 11 days", rates=[]),
        dict(kind="rate", text="5%", rates=[]),
        dict(kind="rate", text="5%", rates=["5%", "5%"]),
        dict(kind="rate", text="5%", rates=["5", "8%"]),
    ],
)
def test_untrusted_extra_context_rejected(tmp_path, row):
    value = dict(protocol=label.PROTOCOL, questions={label.identity(row): row})
    raw = encoded(value)
    (tmp_path / "questions.json").write_bytes(raw)
    with pytest.raises(ValueError):
        label.load_questions(tmp_path.resolve(), digest(raw))
