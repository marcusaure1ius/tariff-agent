"""Review intake and model proofs entirely on artificial clauses and PDFs."""

import json
from itertools import chain

import pytest
import wb_fixture

from qa import condition_passages as passages
from qa import wb_conditions as conditions
from qa.labels import condition_exercises
from qa.labels import condition_label as label
from qa.news_pool import digest, encoded

PACKET = label.packet
MODELS = list(label.base.MODELS)
EXAMPLE = (
    "Действует с 01.01.2025 года Условия банковских депозитов "
    "Наименование продукта Депозит «Ночной» № п/п Наименование статьи "
    "2 Валюта депозита Рубли 3 Минимальная сумма депозита 15 000 рублей "
    "4 Максимальная сумма депозита 200 000 рублей 6 Срок депозита 35 дней "
    "7 Пополнение депозита Не предусмотрено 8 Пролонгация депозита Допускается "
    "9 Расходные операции Один раз 10 Порядок начисления процентов По условиям "
    "13 Досрочное расторжение депозитного договора По заявлению при согласии банка "
    "14 Порядок выплаты процентов При досрочном возврате по условиям договора"
)


def test_nested_and_adjacent_sections_have_offsets_and_complete_text():
    questions = {}
    rows, status = passages.locate(EXAMPLE, questions)
    assert status == "read"
    assert len(questions) == 9
    assert [r["kind"] for r in rows if r["question"] is None] == ["other", "payment"]
    for r in rows:
        start = r["offset"]
        assert EXAMPLE[start:].startswith(r["mark"])
        if key := r["question"]:
            sample = questions[key]
            assert sample["text"] == EXAMPLE[start : start + r["size"]]
            assert PACKET.identity(sample) == key
    phrases = {v["text"] for v in questions.values()}
    assert "Срок депозита 35 дней" in phrases
    assert "Максимальная сумма депозита 200 000 рублей" in phrases
    assert "Пополнение депозита Не предусмотрено" in phrases
    sentence = (
        "Срок депозита Возможный срок размещения денежных средств определён договором"
    )
    items, _ = passages.locate(sentence, questions)
    assert [r["reason"] for r in items] == ["question", "nested"]
    assert questions[items[0]["question"]]["text"] == sentence


@pytest.mark.parametrize(
    "text,status",
    [
        ("", "blank"),
        ("Срок подачи заявления 12 дней", "no-anchor"),
        ("Срок регистрации вклада три дня", "no-anchor"),
        ("Время обработки заявки на открытие 4 дня", "no-anchor"),
        ("Срок рассмотрения заявления 15 дней", "no-anchor"),
        ("Срок вклада 1 день. " * 121, "many"),
    ],
)
def test_do_not_invent_deposit_durations(text, status):
    questions = {}
    assert passages.locate(text, questions) == ([], status)
    assert not questions


@pytest.mark.parametrize(
    "text,reason",
    [
        ("Срок депозита", "heading"),
        ("Пополнение депозита 9 Расходные операции", "heading"),
        ("Расходные операции " + "да " * 225 + "по соглашению банка", "context"),
        ("Максимальная сумма вклада 10\u202e0", "context"),
        ("Время регистрации 15:30", "manual"),
    ],
)
def test_avoid_clipped_qualifiers(text, reason):
    q = {}
    rows, _ = passages.locate(text, q)
    assert rows[0]["reason"] == reason
    assert not q


def frame():
    return dict(
        eligible=False,
        entries=[
            dict(order=i, series=series, decision=decision, digest=digest(bytes([i])))
            for i, (series, decision) in enumerate(
                [
                    ("classic", "pending"),
                    ("classic", "pending"),
                    ("overnight", "pending"),
                    ("general", "pending"),
                    ("general", "prior"),
                    ("rates", "pending"),
                    ("rates", "pending"),
                    ("general", "duplicate"),
                ]
            )
        ],
        candidatePairs=[
            dict(before=0, after=1, series="classic"),
            dict(before=5, after=6, series="rates"),
        ],
    )


def fixture(tmp_path, monkeypatch, *, empty=False):
    source = frame()
    monkeypatch.setattr(conditions.wb_frame, "verify", lambda *a: source)
    originals = tmp_path / "originals"
    originals.mkdir()
    for entry in conditions.selection(source):
        (originals / entry["digest"]).write_bytes(bytes([entry["order"]]))

    def pages(data):
        return (
            ["", "Другое"]
            if empty or data == b"\x03"
            else [EXAMPLE, "Срок подачи заявления 12 дней"]
        )

    monkeypatch.setattr(passages.book_passages, "pages", pages)
    plan = conditions.run("freeze", tmp_path, "a" * 64)
    assert plan["documents"] == 4
    key = plan["sha256"]
    bundle = conditions.run("package", tmp_path, key)
    return key, tmp_path / conditions.VERSION, bundle


def test_unsupported_and_duplicate_occurrences_must_stay(tmp_path, monkeypatch):
    key, target, report = fixture(tmp_path, monkeypatch)
    assert report["review"] == 4 and report["pairs"] == 1
    assert report["pages"] == {"blank": 1, "read": 3, "no-anchor": 4}
    assert report["candidates"]["question"] == 27
    assert sum(report["unique"].values()) == 9
    assert not report["eligible"]
    assert conditions.run("verify", tmp_path, key) == report
    raw = (target / "questions.json").read_text()
    assert all(
        name not in raw
        for name in ("series", "cutoff", "localhost", "digest", "url", "order")
    )
    (target / "questions.json").write_text(raw + " ")
    with pytest.raises(ValueError):
        conditions.run("verify", tmp_path, key)


def test_completely_manual_retains_all_pages(tmp_path, monkeypatch):
    key, _, report = fixture(tmp_path, monkeypatch, empty=True)
    assert report["unique"] == {}
    final = conditions.run("compare", tmp_path, key)
    assert final["files"] == final["votes"] == {}
    assert final["review"] == 4 and final["pages"]["blank"] == 4


def test_unrelated_pdf_retained_without_question():
    q = {}
    pages = passages.document(wb_fixture.pdf(), q)
    assert not q and pages and all(p["status"] == "no-anchor" for p in pages)


@pytest.mark.parametrize("bad", ["plan", "pdf", "record", "code", "path", "question"])
def test_bind_every_receipt(tmp_path, monkeypatch, bad):
    key, target, report = fixture(tmp_path, monkeypatch)
    if bad == "plan":
        (target / "design.json").write_text("{}")
    if bad == "pdf":
        item = next((tmp_path / "originals").iterdir())
        item.write_bytes(b"replacement")
    if bad == "record":
        (target / "readings.json").write_text("{}")
    if bad == "code":
        monkeypatch.setattr(conditions, "MAX_DOCS", 30)
    if bad == "path":
        (target / "readings.json").rename(tmp_path / "outside")
        (target / "readings.json").symlink_to(tmp_path / "outside")
    if bad == "question":
        (target / "questions.json").write_text("{}")
    with pytest.raises(ValueError):
        conditions.run("verify", tmp_path, key)


@pytest.mark.parametrize(
    "bad", ["same", "series", "unknown", "duplicate", "loop", "excluded", "none"]
)
def test_pairs_cannot_join_wrong_documents(bad, tmp_path, monkeypatch):
    f = frame()
    pair = f["candidatePairs"][0]
    if bad == "same":
        f["entries"][1]["digest"] = f["entries"][0]["digest"]
    if bad == "series":
        pair["after"] = 2
    if bad == "unknown":
        pair["after"] = 9
    if bad == "duplicate":
        f["candidatePairs"].append(pair)
    if bad == "loop":
        pair["after"] = 0
    if bad == "excluded":
        pair["after"] = 4
    if bad == "none":
        f["entries"] = []
    monkeypatch.setattr(conditions.editions, "original", lambda *a: b"example")
    monkeypatch.setattr(passages, "document", lambda *a: [])
    with pytest.raises(ValueError):
        conditions.collect(tmp_path, f, "b" * 64)


def write_model(target, report, model):
    key = report["questions"]
    rows = PACKET.load(target, key)
    answers = []
    for row in rows.values():
        probs = [0, 1] + [0] * (len(label.OPTIONS[row["kind"]]) - 2)
        answers.append(PACKET.reply(row, key, model, probs))
    PACKET.path(target, model).write_text(
        "".join(json.dumps(r) + "\n" for r in answers)
    )
    return rows


@pytest.mark.parametrize(
    "bad",
    [
        "model",
        "prompt",
        "score",
        "answer",
        "question",
        "order",
        "omit",
        "duplicate",
        "incomplete",
        "weights",
    ],
)
def test_check_all_model_outputs(tmp_path, monkeypatch, bad):
    key, target, report = fixture(tmp_path, monkeypatch)
    first, second = MODELS
    items = write_model(target, report, first)
    with pytest.raises(ValueError):
        conditions.run("compare", tmp_path, key)
    write_model(target, report, second)
    result = conditions.run("compare", tmp_path, key)
    assert sum(x["agree"] for x in result["votes"].values()) == len(items) == 9
    path = PACKET.path(target, first)
    entries = list(map(json.loads, path.read_text().splitlines()))
    if bad in ("prompt", "weights", "model", "answer"):
        entries[0][bad] = "wrong"
    elif bad == "score":
        entries[0]["scores"][0] = True
    elif bad == "question":
        entries[0]["id"] = entries[1]["id"]
    elif bad == "order":
        entries.reverse()
    elif bad == "omit":
        entries.pop()
    elif bad == "duplicate":
        entries.append(entries[0])
    raw = "".join(json.dumps(entry) + "\n" for entry in entries)
    path.write_text(raw.rstrip() if bad == "incomplete" else raw)
    with pytest.raises(ValueError):
        PACKET.validated(target, report["questions"], items, first)


@pytest.mark.parametrize(
    "a,b,kind",
    [
        (None, 0, "abstain"),
        (3, None, "abstain"),
        (2, 1, "disagree"),
        (0, 0, "unknown"),
        (2, 0, "unknown"),
        (1, 1, "agree"),
    ],
)
def test_unknown_is_not_confirmation(a, b, kind):
    assert conditions.agreement((a, b)) == kind


def test_abstentions_disjoint_rehearsal_and_no_metadata(tmp_path):
    folder = tmp_path / "pilot"
    tasks, expected = condition_exercises.build()
    assert len(expected) == 36 and set(label.OPTIONS) == set(passages.ANCHORS)
    assert set(label.OPTIONS) == set(label.HEADINGS) == set(label.TITLES)
    assert all(len(label.OPTIONS[k]) == len(label.TITLES[k]) for k in label.OPTIONS)
    report = condition_exercises.run(folder, False)
    key = report["questions"]
    assert key == digest(encoded(tasks))
    for model in MODELS:
        write_model(folder, report, model)
    result = condition_exercises.run(folder, True)
    assert all(
        sum(chain.from_iterable(r.values() for r in c.values())) == 36
        for c in result["counts"].values()
    )
    row = dict(kind="option", text="<abc> Что разрешено?")
    assert "<abc>" not in label.prompt(row, MODELS[0])
    assert PACKET.reply(row, key, MODELS[0], [0.2, 0.4, 0.4, 0])["answer"] is None
    for invalid in (
        [True, 0, 0, 0],
        [0, 0, 0, 0],
        [1, 0],
        [1.1, -0.1, 0, 0],
        [float("nan"), 0, 0, 0],
    ):
        with pytest.raises(ValueError):
            PACKET.reply(row, key, MODELS[1], invalid)
    for item in (dict(row, id=5), dict(row, kind="rate"), dict(row, text=" hello")):
        with pytest.raises(ValueError):
            PACKET.identity(item)
