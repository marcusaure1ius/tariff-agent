"""Round trip only on synthetic files. No network, real rates or human answers."""

import json
from copy import deepcopy

import pytest
from wb_example import sample
from wb_fixture import package, vote

from qa import wb_review as review
from qa.labels import wb_label as label
from qa.news_pool import digest


def rates():
    return dict(
        mode="grid",
        period="1",
        start="2025-01-11",
        end="",
        boundary="",
        method="4",
        context="1000–4000 RUB, last day",
        note="",
        rows=[
            dict(page=1, term="19 days", kind="3", rate="2,11"),
            dict(page=1, term="39 days", kind="3", rate="2.17"),
        ],
    )


def answers(packet):
    by_id = {
        c["id"]: dict(rates(), mode="grid" if c["anchors"] else "manual")
        for c in packet["cards"]
    }
    return dict(version=1, key=packet["key"], reviewer="QA-01", answers=by_id)


def test_answer_roundtrip_and_reproducible_private_render(tmp_path, monkeypatch):
    batch = package(tmp_path, monkeypatch)
    for model in label.base.MODELS:
        vote(batch.target, batch.record["questions"], model)
    report = review.publish(batch.folder, batch.plan)
    assert report == review.publish(batch.folder, batch.plan)
    assert report["documents"] == report["pages"] == 2 and report["anchored"] == 1
    assert report["eligible"] is False
    packet, sources, votes = review.assemble(batch.folder, batch.plan)
    assert packet["key"] == report["key"]
    assert len(sources) == 2 and len(votes) == 2
    for card in packet["cards"]:
        assert set(card) == {"id", "pages", "anchors"}
        assert all(p.startswith("iVBOR") for p in card["pages"])
    html = (batch.target / "review.html").read_text()
    assert digest(html.encode()) == report["sha256"]
    assert "connect-src 'none'" in html
    assert "img-src data:" in html
    for private in [
        "2,11%",
        "2.11%",
        "2,17%",
        "2,71%",
        "2025-01-11",
        "Qwen3",
        "granite-4.0",
        batch.plan,
        *batch.record["documents"],
    ]:
        assert private not in html
    data = answers(packet)
    outfile = tmp_path / "answers.json"
    outfile.write_text(json.dumps(data))
    result = review.validate(batch.folder, batch.plan, outfile)
    assert result["documents"] == 2 and not result["eligible"]
    assert result["modes"] == {"grid": 1, "manual": 1}
    assert result["cells"] == {"manual": 2, "confirmed": 1, "singleOrConflict": 1}
    assert result["occurrences"] == {"confirmed": 1, "overruled": 3}
    assert "QA-01" not in str(result)
    outfile.write_text('{"key":1,"key":2}')
    with pytest.raises(ValueError):
        review.validate(batch.folder, batch.plan, outfile)


def test_answers_must_be_bound_to_the_individual_model_files(tmp_path, monkeypatch):
    batch = package(tmp_path, monkeypatch)
    for model in label.base.MODELS:
        vote(batch.target, batch.record["questions"], model)
    p, s, v = review.assemble(batch.folder, batch.plan)
    data = answers(p)
    model = next(iter(label.base.MODELS))
    vote(batch.target, batch.record["questions"], model, 4)
    other, s2, v2 = review.assemble(batch.folder, batch.plan)
    assert p["cards"] == other["cards"] and p["key"] != other["key"]
    with pytest.raises(ValueError):
        review.check(other, data, s2, v2)


def test_untrusted_text_cannot_end_an_inline_script():
    html = review.render(dict(test="</script><img src=x onerror=alert(0)>")).decode()
    assert html.count("</script>") == 1 and "<img src=x" not in html


def test_unsupported_or_unresolved_does_not_confirm_a_cell(tmp_path, monkeypatch):
    p, s, v = sample(tmp_path, monkeypatch)
    data = answers(p)
    item = data["answers"][p["cards"][0]["id"]]
    item["rows"][0]["rate"] = "2,12"
    item["rows"][1]["rate"] = "—"
    data["answers"][p["cards"][1]["id"]] = dict(
        mode="unclear", note="Половина строки отсутствует"
    )
    report = review.check(p, data, s, v)
    assert report["unresolved"] == 1 and report["cells"] == {
        "overruled": 1,
        "missing": 1,
    }
    assert not report["eligible"]


def test_manual_correction_requires_a_reason():
    card = dict(anchors=[True, True], pages=[True])
    row = rates()
    row.update(mode="manual")
    with pytest.raises(ValueError):
        review.structure(row, card)
    row.update(note="В исходнике один столбец", rows=row["rows"][:1])
    review.structure(row, card)


@pytest.mark.parametrize(
    "edit",
    [
        dict(mode="skip"),
        dict(mode=True),
        dict(mode="unclear"),
        dict(header="secret"),
        dict(start="2025-02-29"),
        dict(period="3", end="2025-02-01"),
        dict(period="3", end="2025-01-10", boundary="inclusive"),
        dict(period="3", end="2025-01-11", boundary="exclusive"),
        dict(period="2", end="2025-01-10", boundary="unspecified"),
        dict(period="1", boundary="exclusive"),
        dict(period="0"),
        dict(period=True),
        dict(method="5"),
        dict(context=""),
        dict(note="\u202e???"),
        dict(rows=[]),
        dict(rows=rates()["rows"][:1]),
        dict(rows=rates()["rows"][:1] * 2),
    ],
)
def test_bad_bounds_invalid_votes_and_count(edit):
    with pytest.raises(ValueError):
        review.structure(dict(rates(), **edit), dict(anchors=[1, 2], pages=[1]))


@pytest.mark.parametrize(
    "edit",
    [
        dict(rate=2.11),
        dict(rate="="),
        dict(rate="11%"),
        dict(rate=" 9"),
        dict(rate="7,1,3"),
        dict(term="39 DAYS"),
        dict(term=""),
        dict(term="xx\nab"),
        dict(kind="05"),
        dict(kind=0),
        dict(page=2),
        dict(page=0),
        dict(page=True),
        dict(page="1"),
        dict(other=1),
    ],
)
def test_bad_cell(edit):
    value = rates()
    value["rows"][0].update(edit)
    with pytest.raises(ValueError):
        review.structure(value, dict(anchors=[1, 2], pages=[1]))


def test_complete_packet_required_for_each_version(tmp_path, monkeypatch):
    p, s, v = sample(tmp_path, monkeypatch)
    t = answers(p)
    for edit in (
        dict(version=True),
        dict(version=2),
        dict(key="wrong"),
        dict(reviewer=""),
        dict(reviewer="bad@email"),
        dict(answers={}),
        dict(omit=True),
    ):
        with pytest.raises(ValueError):
            review.check(p, {**t, **edit}, s, v)
    for name in ("extra", "missing"):
        data = deepcopy(t)
        if name == "extra":
            data["answers"]["unknown"] = rates()
        else:
            del data["answers"][p["cards"][0]["id"]]
        with pytest.raises(ValueError):
            review.check(p, data, s, v)
    with pytest.raises(ValueError):
        review.check(p, t, s, {})
