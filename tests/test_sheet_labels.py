"""Regression cases for the blind fee pilot. No bank document or weights required."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from qa import book_review, sheet_styled
from qa import sheet_review as review
from qa.labels import sheet_exercises
from qa.labels import sheet_label as label
from qa.news_pool import digest, encoded

MODELS = tuple(label.base.MODELS)


def packet(tmp_path, adjust=lambda q: None):
    raw, expected = sheet_exercises.practice()
    data = json.loads(raw)
    adjust(data)
    raw = encoded(data)
    (tmp_path / "questions.json").write_bytes(raw)
    return digest(raw), expected


def test_questions_and_tokens_are_stable(tmp_path):
    ref, expected = packet(tmp_path)
    rows = label.load_questions(tmp_path, ref)
    assert set(rows) == set(expected) and len(rows) == 15
    assert {i: list(expected.values()).count(i) for i in range(5)} == dict.fromkeys(
        range(5), 3
    )
    row = next(iter(rows.values()))
    assert label.prompt(row, MODELS[0]) != label.prompt(row, MODELS[1])
    assert label.prompt({**row, "label": "<|fake|>"}, MODELS[0]).find("<|fake|>") == -1
    with pytest.raises(ValueError):
        label.replies(tmp_path, "../missing")
    with pytest.raises(ValueError):
        label.prompt(row, "not a model")
    with pytest.raises(ValueError):
        label.load_questions(tmp_path, "a" * 64)
    with pytest.raises(ValueError):
        label.reply(row, MODELS[0], ref, [1.0, 1.0, 0, 0, 0])
    assert label.reply(row, MODELS[0], ref, [0.2] * 5)["answer"] is None


@pytest.mark.parametrize(
    "mutation",
    [
        lambda q: q.update(protocol="rko-passages-v1"),
        lambda q: q.update(file="x"),
        lambda q: next(iter(q["questions"].values())).update(model="hint"),
        lambda q: next(iter(q["questions"].values())).update(context="other"),
        lambda q: next(iter(q["questions"].values())).update(values=["a"]),
    ],
)
def test_questions_are_strict_even_with_new_file_hash(tmp_path, mutation):
    ref, _ = packet(tmp_path, mutation)
    with pytest.raises(ValueError):
        label.load_questions(tmp_path, ref)


def make_predictions(root, rows, ref, answer, model):
    path = label.replies(root, model)
    items = []
    for key, row in rows.items():
        scores = (
            [int(answer[key] == i) for i in range(5)]
            if answer[key] is not None
            else [0.2] * 5
        )
        items.append(json.dumps(label.reply(row, model, ref, scores)).encode() + b"\n")
    path.write_bytes(b"".join(items))
    return path, items


def test_model_cannot_skip_reorder_or_resume_corrupt_output(tmp_path):
    ref, answers = packet(tmp_path)
    rows = label.load_questions(tmp_path, ref)
    model = MODELS[0]

    def read(**kw):
        return label.validated(tmp_path, ref, rows, model, **kw)

    assert read(partial=True) == {}
    path, items = make_predictions(tmp_path, rows, ref, answers, model)
    assert read() == answers
    path.write_bytes(items[0])
    assert read(partial=True) == {k: answers[k] for k in list(rows)[:1]}
    with pytest.raises(ValueError, match="Незаконченная"):
        read()
    for payload in (
        items[0].rstrip(),
        items[1],
        b"".join(items + [items[0]]),
        items[0].replace(label.READER.encode(), b"unexpected"),
        items[0].replace(model.encode(), MODELS[1].encode()),
    ):
        path.write_bytes(payload)
        with pytest.raises(ValueError):
            read(partial=True)


def test_only_matching_empty_insufficient_rows_are_sampled():
    rows = {str(i): dict(values=["", "", ""]) for i in range(15)}
    v = dict.fromkeys(rows, 0)
    v["0"] = 1
    rows["1"]["values"][0] = "См. тарифы"
    w = {**v, "2": None, "3": 4}
    votes = dict(zip(MODELS, [v, w], strict=True))
    selected, agree, sample, stats = review.select(rows, votes, "seed")
    assert stats == dict(total=15, mandatory=2, disputes=2, sample=3, required=7)
    assert set(selected) == {"0", "1", "2", "3"} | sample
    assert set(agree) == set(rows) - {"2", "3"}
    assert review.select(rows, votes, "seed")[0] == selected
    assert len(review.select(rows, votes, "seed", all_rows=True)[0]) == 15
    with pytest.raises(ValueError):
        review.select(rows, {MODELS[0]: v}, "seed")


def test_review_hides_predictions_and_preserves_source_and_answers(
    tmp_path, monkeypatch
):
    root = tmp_path / sheet_styled.VERSION
    root.mkdir()
    ref, answers = packet(root)
    rows = label.load_questions(root, ref)
    for model in MODELS:
        make_predictions(root, rows, ref, answers, model)
    doc = "d" * 64
    url = "https://www.vtb.ru/media-files/vtb.ru/sitepages/tarify/korporativnym-klientam/2020-01-01-sbornik-tarifov_smb.xlsx"
    data = {
        "questions": ref,
        "refs": {
            k: [dict(document=doc, sheet="1_17", address="D9:G9", row=9)] for k in rows
        },
    }
    monkeypatch.setattr(sheet_styled, "build", lambda *_: (rows, data))
    monkeypatch.setattr(review.sheet_plan, "save", lambda *a, **k: None)
    frame = dict(entries=[dict(digest=doc, review="pending", url=url)])
    monkeypatch.setattr(
        review.book_pool,
        "verified_json",
        lambda folder, name, expected: (
            frame if name == "frame.json" else dict(previous="p", frame="f")
        ),
    )
    batch, summary, consensus, sample = review.assemble(tmp_path, "fixed")
    assert summary["sample"] == 1
    assert batch["subject"] == "rko-sheet-rows"
    assert {row["address"] for row in batch["passages"]} == {"D9:G9"}
    raw = book_review.render(batch)
    assert not any(model in raw for model in MODELS)
    assert not any("scores" in row or "answer" in row for row in batch["passages"])
    result = review.review(tmp_path, "fixed")
    assert not result["eligible"] and result["required"] == 15
    assert (root / result["file"]).read_text() == raw
    payload = dict(
        version=1, key=batch["key"], answers={k: str(v) for k, v in consensus.items()}
    )
    output = Path(tmp_path, "choices.json")
    output.write_bytes(encoded(payload))
    assert review.review(tmp_path, "fixed", answers=output)["disagreements"] == 0
    bad = deepcopy(payload)
    bad["answers"][next(iter(sample))] = "?"
    with pytest.raises(ValueError):
        book_review.check(batch, bad, consensus, sample)
    with pytest.raises(ValueError):
        book_review.check(batch, {**payload, "key": "other"}, consensus, sample)
    payload["answers"][next(iter(sample))] = "1"
    assert book_review.check(batch, payload, {**consensus, "extra": 0}, sample)[
        "repeat_all"
    ]
    frame["entries"][0]["url"] = "https://www.vtb.ru.invalid/file.xlsx"
    with pytest.raises(ValueError, match="Ссылка"):
        review.assemble(tmp_path, "fixed")
