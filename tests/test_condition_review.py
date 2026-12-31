"""Check full document, excerpt and neighbouring edition links on toy examples."""

from copy import deepcopy

import condition_example as example
import pytest

from qa import condition_review as form
from qa.news_pool import digest, encoded


def first_answer():
    return dict(
        mode="classic",
        period="1",
        start="2025-07-01",
        end="",
        boundary="",
        rows=[dict(topic="maturity", page=1, value="На 19 дней")],
        note="",
    )


def second_answer():
    a = first_answer()
    a["rows"][0]["value"] = "На 39 дней"
    return a


def new_pair():
    change = dict(
        topic="maturity",
        leftPage=2,
        rightPage=1,
        before="19 дней",
        after="39 дней",
        effective="",
    )
    return dict(mode="changed", rows=[change], note="")


def completed(packet):
    (pair,) = packet["pairs"]
    (clause,) = packet["clauses"]
    return dict(
        key=packet["key"],
        version=packet["version"],
        reviewer="QA7",
        answers={
            pair["left"]: first_answer(),
            pair["right"]: second_answer(),
            clause["id"]: dict(choice=1, note=""),
            pair["id"]: new_pair(),
        },
    )


@pytest.fixture
def batch(tmp_path, monkeypatch):
    return example.example(tmp_path, monkeypatch)


def test_rebuild_observed_links_and_published_bytes(tmp_path, monkeypatch):
    design = example.setup(tmp_path, monkeypatch)
    packet, links, votes = form.assemble(tmp_path, design)
    payload = completed(packet)
    target = tmp_path / "reviewed.json"
    target.write_bytes(encoded(payload))
    report = form.validate(tmp_path, design, target)
    assert report == form.check(packet, payload, links, votes)
    assert report["documents"] == {"classic": 2}
    assert report["unresolved"] == 0 and report["eligible"] is False
    assert report["pairs"] == {"changed": 1}
    assert report["clauses"] == {"confirmed": 1}
    out = form.publish(tmp_path, design)
    assert out["pages"] == 3 and out["locations"] == 2 and out["questions"] == 1
    html = (tmp_path / form.protocol.VERSION / "review.html").read_bytes()
    assert html == form.render(packet) and digest(html) == out["sha256"]
    assert b"<script>throw 7" not in html
    assert b"\\u003cscript>" in html
    assert b"connect-src 'none'" in html
    assert not any(
        key in str(packet)
        for key in (
            "cutoff",
            "weights",
            "model",
            "scores",
            "digest",
            "http://",
            "https://",
        )
    )
    target.write_text('{"key":1,"key":2}')
    with pytest.raises(ValueError):
        form.validate(tmp_path, design, target)


def test_evidence_visible_for_every_matching_page(batch):
    packet, links, votes = batch
    (clause,) = packet["clauses"]
    (pair,) = packet["pairs"]
    assert sorted((r["doc"], r["page"]) for r in clause["links"]) == sorted(
        [(pair["left"], 2), (pair["right"], 1)]
    )
    assert len(links) == 1 and len(votes) == 2
    assert (
        len(
            {c["id"] for c in packet["documents"] + packet["clauses"] + packet["pairs"]}
        )
        == 4
    )
    assert set(links.values()).isdisjoint(links)


@pytest.mark.parametrize(
    "bad",
    [
        "key",
        "version",
        "name",
        "list",
        "missing",
        "extra",
        "origin",
        "not-linked",
        "category",
        "boundary",
        "wrong-date",
        "day",
        "page",
        "zero",
        "bool",
        "long",
        "control",
        "empty",
        "label",
        "duplicate",
        "removed",
        "min",
        "meaning",
        "column",
        "unknown",
        "unclear",
        "wrong-type",
    ],
)
def test_no_cross_form_answers_or_unverified_pages(batch, bad):
    packet, links, votes = batch
    pair = packet["pairs"][0]
    data = completed(packet)
    table = data["answers"]
    doc = table[pair["right"]]
    row = doc["rows"][0]
    question = table[packet["clauses"][0]["id"]]
    if bad == "key":
        data["key"] = "x"
    if bad == "version":
        data["version"] = True
    if bad == "name":
        data["reviewer"] = "wrong name"
    if bad == "list":
        data["answers"] = list(data["answers"])
    if bad == "missing":
        del table[pair["left"]]
    if bad == "extra":
        table["unknown"] = {}
    if bad == "origin":
        links.clear()
    if bad == "not-linked":
        votes[next(iter(votes))].clear()
    if bad == "category":
        doc["mode"] = "auto"
    if bad == "boundary":
        doc["boundary"] = "inclusive"
    if bad == "wrong-date":
        doc.update(
            start="2025-03-04", end="2025-03-03", boundary="inclusive", period="3"
        )
    if bad == "day":
        doc["start"] = "2025-02-29"
    if bad == "page":
        row["page"] = 2
    if bad == "zero":
        row["page"] = 0
    if bad == "bool":
        row["page"] = True
    if bad == "long":
        row["value"] = "a" * 501
    if bad == "control":
        row["value"] = "Образец\u202e"
    if bad == "empty":
        doc["rows"] = []
    if bad == "label":
        row["topic"] = "invented"
    if bad == "duplicate":
        doc["rows"].append(row.copy())
    if bad == "removed":
        row.pop("value")
    if bad == "min":
        row["value"] = ""
    if bad == "meaning":
        question.update(choice=True)
    if bad == "column":
        question.update(choice=5)
    if bad == "unknown":
        question.update(choice=0)
    if bad == "unclear":
        table[pair["left"]] = dict(mode="unclear", note="Нет фрагмента")
    if bad == "wrong-type":
        table[pair["right"]] = None
    with pytest.raises(ValueError):
        form.check(packet, data, links, votes)


@pytest.mark.parametrize(
    "bad",
    [
        "before",
        "after",
        "identical",
        "page-left",
        "page-right",
        "date",
        "short",
        "row",
        "link",
        "extra",
        "topic",
    ],
)
def test_both_pages_of_a_real_edit_are_required(batch, bad):
    packet, links, votes = batch
    pair = packet["pairs"][0]
    data = completed(packet)
    decision = data["answers"][pair["id"]]
    change = decision["rows"][0]
    if bad == "before":
        change["before"] = ""
    if bad == "after":
        change["after"] = ""
    if bad == "identical":
        change["after"] = "19    ДНЕЙ"
    if bad == "page-left":
        change["leftPage"] = 3
    if bad == "page-right":
        change["rightPage"] = 2
    if bad == "date":
        change["effective"] = "2025-02-29"
    if bad == "short":
        change["effective"] = "25-12-30"
    if bad == "row":
        decision["rows"].append(deepcopy(change))
    if bad == "link":
        change.pop("topic")
    if bad == "extra":
        change["doc"] = "foreign"
    if bad == "topic":
        change["topic"] = False
    with pytest.raises(ValueError):
        form.check(packet, data, links, votes)


def test_same_or_unclear_are_valid_answers_without_credit(batch):
    packet, links, votes = batch
    pair = packet["pairs"][0]
    data = completed(packet)
    answers = data["answers"]
    answers[pair["id"]] = dict(
        mode="same",
        leftPage=2,
        rightPage=1,
        note="Текст отличается только порядком строк",
    )
    clause = packet["clauses"][0]
    answers[clause["id"]] = dict(choice=2, note="")
    report = form.check(packet, data, links, votes)
    assert report["pairs"] == {"same": 1}
    assert report["clauses"] == {"overruled": 1}
    answers[clause["id"]] = dict(choice=0, note="Применимо не ко всем срокам")
    answers[pair["id"]] = dict(mode="unclear", note="Не удалось сверить")
    answers[pair["right"]] = dict(mode="unclear", note="Не видно дату")
    report = form.check(packet, data, links, votes)
    assert report["unresolved"] == 3 and not report["eligible"]


def test_unchanged_also_needs_explanation_and_valid_page(batch):
    packet, links, votes = batch
    pair = packet["pairs"][0]
    data = completed(packet)
    for note, n in (("Кратко", 1), ("Только расположение строк", 2)):
        data["answers"][pair["id"]] = dict(
            mode="same", leftPage=1, rightPage=n, note=note
        )
        with pytest.raises(ValueError):
            form.check(packet, data, links, votes)


def test_partial_pictures_never_publish(tmp_path, monkeypatch):
    design = example.setup(tmp_path, monkeypatch)
    monkeypatch.setattr(form, "MAX_DISPLAY", 100)
    with pytest.raises(ValueError):
        form.publish(tmp_path, design)
    assert not (tmp_path / form.protocol.VERSION / "review.html").exists()
