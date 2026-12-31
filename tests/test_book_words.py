"""Offline labels must be independently replayable and safe to interrupt."""

import json
from collections import Counter
from types import SimpleNamespace

import pytest

from qa import book_review
from qa.labels import book_exercises as pilot
from qa.labels import book_label as labels
from qa.labels import book_words, choices


def test_local_inference_preserves_headroom_on_both_volumes(monkeypatch, tmp_path):
    observed = []
    choices.bound_cache(SimpleNamespace(set_cache_limit=observed.append))
    assert observed == [192 * 1024**2]
    for full in [tmp_path, choices.Path.home()]:
        free = 4_000_000_000
        monkeypatch.setattr(
            choices,
            "disk_usage",
            lambda p: SimpleNamespace(free=free if p == full else 10**11),
        )
        choices.require_space(tmp_path, starting=True)
        free -= 1
        with pytest.raises(RuntimeError):
            choices.require_space(tmp_path, starting=True)
        choices.require_space(tmp_path)
        free = 2_499_999_999
        with pytest.raises(RuntimeError):
            choices.require_space(tmp_path)


def test_two_views_of_a_single_mark_do_not_rewrite_the_original():
    row = dict(kind="date", left="<x> 【закон】 от ", mark="22.03.2024", right=" № 5")
    for model in labels.MODELS:
        fragment = labels.question(row, model, words=True).split("Текст: ")[-1]
        assert fragment.count("【") == fragment.count("】") == 1
        assert "<x>" not in fragment
        if model.startswith("Qwen"):
            assert "【22.03.2024】" in fragment
        else:
            assert "【дата】" in fragment and "22.03.2024" not in fragment
        assert labels.question(row, model) != labels.question(row, model, words=True)
        assert book_words.options(row)[3] == " Document"
        fee = dict(row, kind="fee", mark="45 ₽")
        assert "【45 ₽】" in labels.question(fee, model, words=True)
        assert book_words.options(fee)[3] == " Percent"
    assert row["left"] == "<x> 【закон】 от " and row["mark"] == "22.03.2024"


def test_only_supported_citations_can_enter_the_fifth_sample():
    rows = {
        str(i): dict(kind="date", left="Федерального закона от ") for i in range(10)
    }
    more = [
        "От ",
        "Прейскурант от ",
        "Вступает в силу с ",
        "письма от 02.05.2020 № 3, действует с ",
    ]
    rows.update({k: dict(kind="date", left=k) for k in more})
    rows["fee"] = dict(kind="fee", left="Приказа от ")
    rows["issuer"] = dict(kind="date", left="Положения Банка России № 56-П от ")
    answers = {m: dict.fromkeys(rows, 3) for m in labels.MODELS}
    args = (rows, answers, "replay")
    selected, _, sample, summary = book_review.selection(*args, words=True)
    assert summary == dict(total=16, disputes=0, mandatory=5, sample=3, required=8)
    assert set(selected) - sample == {*more, "fee"}
    assert selected == book_review.selection(*args, words=True)[0]
    assert set(book_review.selection(*args, words=True, all_rows=True)[0]) == set(rows)


def test_synthetic_check_balanced_and_blind(tmp_path):
    rows, truth = pilot.exercises()
    assert len(rows) == 80 and set(rows) == set(truth)
    assert Counter((row["kind"], truth[k]) for k, row in rows.items()) == {
        (topic, index): 8 for topic in ("date", "fee") for index in range(5)
    }
    stamp = pilot.prepare(tmp_path, rows)
    assert labels.load_questions(tmp_path, stamp) == rows
    assert all(set(row) == {"kind", "left", "mark", "right"} for row in rows.values())
    assert pilot.prepare(tmp_path, rows) == stamp
    with pytest.raises(ValueError):
        pilot.compare(tmp_path)
    keys = [k for k, row in rows.items() if row["kind"] == "date"]
    batches = {m: dict(truth) for m in labels.MODELS}
    for batch in batches.values():
        batch[keys[0]] = (truth[keys[0]] + 1) % 5
        batch[keys[1]] = None
    one = next(iter(batches.values()))
    one[keys[2]] = (truth[keys[2]] + 1) % 5
    score = pilot.report(rows, truth, batches)
    assert score["date"] == dict(total=40, correct=37, wrong=1, disputed=2)
    assert score["fee"] == dict(total=40, correct=40, wrong=0, disputed=0)
    one[keys[2]] = True
    with pytest.raises(ValueError):
        pilot.report(rows, truth, batches)
    one.pop(keys[2])
    with pytest.raises(ValueError):
        pilot.report(rows, truth, batches)


def test_each_method_requires_its_own_complete_results_and_neither_can_release(
    tmp_path,
):
    rows, truth = pilot.exercises()
    stamp = pilot.prepare(tmp_path, rows)
    for model in labels.MODELS:
        for words in (False, True):
            with labels.replies(tmp_path, model, words=words).open("xb") as out:
                for key in sorted(rows):
                    annotation = labels.annotation(
                        rows[key],
                        model,
                        stamp,
                        [int(j == truth[key]) for j in range(5)],
                        words=words,
                    )
                    out.write(json.dumps(annotation).encode() + b"\n")
            labels.run(tmp_path, stamp, model, words=words)
    comparison = pilot.compare(tmp_path)
    assert comparison["eligible"] is False and comparison["synthetic"] is True
    assert comparison["results"]["words"] == comparison["results"]["digits"]
    assert comparison["results"]["words"]["fee"]["correct"] == 40
