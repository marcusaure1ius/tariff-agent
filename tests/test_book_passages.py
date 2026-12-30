"""Every answer must be traceable to a frozen page. Only synthetic data here."""

import json
from copy import deepcopy

import pypdfium2
import pytest
from bs4 import BeautifulSoup

from qa import book_evidence as proof
from qa import book_passages as passages
from qa import book_pool as pool
from qa import book_review as review
from qa.labels import book_label as labels


def fixture(tmp_path, monkeypatch):
    folder = tmp_path / "sample"

    def fetch(url, hosts):
        if url == pool.HOME:
            return (
                '<a href="/sites/default/files/one.pdf">PDF Тарифы в рублях с 01.01.2026 по 31.01.2026</a>'
                '<a href="/sites/default/files/two.pdf">PDF Тарифы в рублях с 01.02.2026 по 28.02.2026</a>'
            ).encode(), url
        return (b"%PDF-" + url.encode()), url

    monkeypatch.setattr(pool.collect, "fetch", fetch)
    monkeypatch.setattr(pool.time, "sleep", lambda _: None)
    stamp = pool.capture(folder)
    frame = pool.frame(folder, stamp)
    expected = pool.dump(folder / "frame.json", frame)
    assert frame["stats"]["terms"] == 2 and frame["stats"]["pairs"] == 1

    def papers(blob):
        assert blob.startswith(b"%PDF-")
        yield "Закон от 12.10.2024 </script><script>alert(1)</script>"
        yield ""
        yield "Плата за ведение счёта по тарифному плану."

    monkeypatch.setattr(passages, "pages", papers)
    return folder, expected


def answered(tmp_path, monkeypatch):
    folder, expected = fixture(tmp_path, monkeypatch)
    info = passages.package(folder, expected)
    target = folder / passages.VERSION
    raw = info["questions"]
    rows = labels.load_questions(target, raw)
    for i, m in enumerate(labels.MODELS):
        with (target / (m + ".jsonl")).open("w") as out:
            for row in rows.values():
                picked = 3 if row["kind"] == "date" else i
                data = labels.annotation(
                    row, m, raw, [int(j == picked) for j in range(5)]
                )
                print(json.dumps(data), file=out)
    return folder, expected, raw, rows


def test_all_documents_and_occurrences_but_no_multiplication_from_pairs(
    tmp_path, monkeypatch
):
    folder, ref = fixture(tmp_path, monkeypatch)
    info = passages.package(folder, ref)
    assert info["distinct"] == {"fee": 1, "date": 1} and not info["eligible"]
    assert info["found"] == {"fee": 2, "date": 2} and info["empty"] == 2
    assert passages.package(folder, ref) == info
    target = folder / passages.VERSION
    rows = labels.load_questions(target, info["questions"])
    sources = json.loads((target / "sources.json").read_bytes())
    assert set(sources["sources"]) == set(rows) and sources["frame"] == ref
    for key, row in rows.items():
        cites = sources["sources"][key]
        assert len({r["document"] for r in cites}) == 2
        assert {r["page"] for r in cites} == ({1} if row["kind"] == "date" else {3})
        for model in labels.MODELS:
            prompt = labels.question(row, model)
            assert (
                "ubrr" not in prompt
                and "2026" not in prompt
                and "script>" not in prompt
            )
    original = next((folder / "originals").iterdir())
    original.write_bytes(b"%PDF-other")
    with pytest.raises(ValueError):
        passages.package(folder, ref)


def test_regenerated_frame_and_original_are_required(tmp_path, monkeypatch):
    folder, ref = fixture(tmp_path, monkeypatch)
    data = json.loads((folder / "frame.json").read_bytes())
    data["observations"].pop()
    altered = labels.encoded(data)
    (folder / "frame.json").write_bytes(altered)
    for digest in [ref, labels.sha(altered)]:
        with pytest.raises(ValueError):
            passages.package(folder, digest)


def test_invalid_pdf_and_no_evidence_are_not_silent_exclusions(tmp_path, monkeypatch):
    with pytest.raises(pypdfium2.PdfiumError):
        list(passages.pages(b"%PDF-broken"))
    folder, ref = fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(passages, "pages", lambda blob: ["Нет дат"])
    with pytest.raises(ValueError, match="Нет фрагментов"):
        passages.package(folder, ref)


def test_only_a_complete_and_ordered_second_opinion_is_accepted(tmp_path, monkeypatch):
    folder, ref, raw, rows = answered(tmp_path, monkeypatch)
    target = folder / passages.VERSION
    first, *_ = labels.MODELS
    path = target / (first + ".jsonl")
    lines = path.read_text().splitlines()
    path.write_text(lines[0] + "\n")
    assert len(labels.validated(target, raw, rows, first, partial=True)) == 1
    with pytest.raises(ValueError):
        review.assemble(folder, ref)
    item = json.loads(lines[0])
    for bad in [
        lines[::-1],
        lines + lines,
        [lines[0], lines[0]],
        [json.dumps(dict(item, revision="changed")), lines[1]],
        [json.dumps(dict(item, weights="changed")), lines[1]],
        [json.dumps(dict(item, prompt="changed")), lines[1]],
        [json.dumps(dict(item, answer=4)), lines[1]],
        [json.dumps(dict(item, answer=False)), lines[1]],
        [json.dumps(dict(item, scores=[float("nan"), 0, 0, 0, 1])), lines[1]],
        [lines[0].replace("{", '{"model":"other",', 1), lines[1]],
    ]:
        path.write_text("\n".join(bad))
        with pytest.raises(ValueError):
            labels.validated(target, raw, rows, first)


def test_questions_cannot_accept_registry_answers_or_other_metadata(
    tmp_path, monkeypatch
):
    folder, ref, raw, rows = answered(tmp_path, monkeypatch)
    target = folder / passages.VERSION
    (target / "sources.json").write_text("{}")
    with pytest.raises(ValueError):
        review.assemble(folder, ref)
    key = next(iter(rows))
    rows[key]["effective"] = "2026-01-01"
    tampered = labels.encoded(dict(protocol=labels.PROTOCOL, questions=rows))
    (target / "questions.json").write_bytes(tampered)
    for proposed in [raw, labels.sha(tampered)]:
        with pytest.raises(ValueError):
            labels.load_questions(target, proposed)


def test_file_digest_changes_even_with_same_model_name(tmp_path, monkeypatch):
    model = next(iter(labels.MODELS))
    target = tmp_path / model
    target.mkdir()
    monkeypatch.setattr(labels, "ROOT", tmp_path)
    artifact = target / "config.json"
    artifact.write_bytes(b"{}")
    expected = labels.sha(json.dumps({"config.json": labels.sha(b"{}")}).encode())
    monkeypatch.setitem(labels.WEIGHTS, model, expected)
    assert labels.check_files(model) == target
    artifact.write_bytes(b" { }")
    with pytest.raises(ValueError):
        labels.check_files(model)


def test_blind_review_covers_disputes_and_never_confirms_a_tariff(
    tmp_path, monkeypatch
):
    folder, ref, _, rows = answered(tmp_path, monkeypatch)
    packet, report, consensus, sample = review.assemble(folder, ref)
    assert report == dict(total=2, disputes=1, sample=1, mandatory=0, required=2)
    assert all(p["occurrences"] == p["files"] == 2 for p in packet["passages"])
    template = review.render(packet)
    soup = BeautifulSoup(template, "html.parser")
    assert len(soup.select("script")) == 2 and not soup.find("script", src=True)
    raw = soup.find(id="packet").string
    assert json.loads(raw)["key"] == packet["key"]
    assert "scores" not in raw and "model" not in raw and "answers" not in raw
    data = dict(version=1, key=packet["key"], answers={k: "0" for k in rows})
    report = review.check(packet, data, consensus, sample)
    assert report["reviewed"] == 2 and report["disagreements"] == 1
    assert not report["repeat_all"] and not report["eligible"]
    for change in [
        dict(version=True),
        dict(key="another"),
        dict(answers={}),
        dict(unexpected=True),
        *[dict(answers=dict.fromkeys(rows, x)) for x in ("?", "", 1, None, "22", "5")],
    ]:
        with pytest.raises(ValueError):
            review.check(packet, {**data, **change}, consensus, sample)


def test_all_fees_and_sensitive_dates_are_reviewed_even_with_agreement():
    rows = {str(i): {"kind": "fee" if i == 0 else "date"} for i in range(16)}
    answers = {m: dict.fromkeys(rows, 3) for m in labels.MODELS}
    for group in answers.values():
        group.update({"1": 1, "2": 2, "3": 0, "4": 4, "5": None})
    selected, consensus, sample, summary = review.selection(rows, answers, "frame")
    assert {"0", "1", "2", "3", "4", "5"} == set(selected) - sample
    assert summary == dict(total=16, disputes=1, sample=2, mandatory=5, required=8)
    packet = dict(
        key="xyz", version=1, passages=[dict(id=k, **rows[k]) for k in selected]
    )
    data = dict(key="xyz", version=1, answers=dict.fromkeys(selected, "3"))
    before = deepcopy(data)
    assert not review.check(packet, data, consensus, sample)["repeat_all"]
    assert before == data
    data["answers"][next(iter(sample))] = "0"
    assert review.check(packet, data, consensus, sample)["repeat_all"]
    assert set(review.selection(rows, answers, "frame", all_rows=True)[0]) == set(rows)
    with pytest.raises(ValueError):
        review.selection(rows, {}, "frame")


@pytest.mark.parametrize(
    "raw", [[True, 0, 0, 0, 0], [0.8, 0.1, 0, 0, 0], [2, 0, 0, 0, -1], [1, 0], None]
)
def test_invalid_outcomes_stop_classification(raw):
    with pytest.raises(ValueError):
        labels.answer(dict(kind="date"), raw)
    assert labels.answer(dict(kind="date"), [0.6, 0.2, 0.2, 0, 0]) is None


def test_only_unique_matches_can_be_highlighted():
    class Page:
        def get_rotation(self):
            return 0

        def get_bbox(self):
            return (10, 10, 110, 210)

    class Layer:
        def search(self, *args, **kwargs):
            self.hits = iter([(0, 2), None])
            return self

        def get_next(self):
            return next(self.hits)

        def close(self):
            pass

        def get_text_range(self, *_):
            return "22"

        def get_charbox(self, index):
            return (15 + index, 20, 16 + index, 23)

    row = dict(mark="22", offset=0)
    assert proof.location(Page(), Layer(), "22", row) == [5, 93.5, 7, 95]
    assert proof.location(Page(), Layer(), "22 22", row) is None
    assert proof.location(Page(), Layer(), "22", {**row, "offset": 1}) is None


def test_previews_reject_impossible_dimensions():
    class Page:
        def get_size(self):
            return (float("inf"), 180)

    with pytest.raises(ValueError):
        proof.image(Page())


def test_actual_page_is_embedded_once_and_points_to_the_exact_text(tmp_path):
    # Small, one-page synthetic PDF with two distinct dates in the same sentence.
    stream = b"BT /F1 12 Tf 50 390 Td (From 13.12.2027 to 01.01.2028) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> /MediaBox [0 0 460 700] /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]
    data = b"%PDF-1.4\n"
    xref = b"xref\n0 6\n0000000000 65535 f \n"
    for index, obj in enumerate(objects, 1):
        xref += b"%010d 00000 n \n" % len(data)
        data += b"%d 0 obj\n" % index + obj + b"\nendobj\n"
    data += (
        xref
        + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n" % len(data)
        + b"%%EOF\n"
    )
    doc = labels.sha(data)
    folder = tmp_path / "originals"
    folder.mkdir()
    (folder / doc).write_bytes(data)
    [text] = passages.pages(data)
    rows = [
        dict(row, document=doc, page=1, id=labels.identity(row), offset=i)
        for i, row in passages.extract(passages.normalized(text))
    ]
    assert len(rows) == 2
    packet = proof.illustrated(tmp_path, dict(passages=rows))
    a, b = packet["passages"]
    assert len(packet["pictures"]) == 1 and a["picture"] == b["picture"]
    assert packet["pictures"][a["picture"]].startswith("iVBOR")
    assert a["box"][2] < b["box"][0]
    assert "picture" not in rows[0]
    rows[0]["offset"] += 1
    with pytest.raises(ValueError, match="фрагмент"):
        proof.illustrated(tmp_path, dict(passages=rows))


def test_added_tuning_editions_require_verified_snapshot_and_same_selection(
    tmp_path, monkeypatch
):
    old = {"a" * 64, "b" * 64}
    monkeypatch.setattr(pool.release, "known_editions", lambda: old)
    folder, ref = fixture(tmp_path, monkeypatch)
    source = json.loads((folder / "frame.json").read_bytes())
    original = passages.build(folder, ref)
    extra = "c" * 64
    expanded = old | {extra}
    monkeypatch.setattr(pool.release, "known_editions", lambda: expanded)
    with pytest.raises(ValueError, match="исключений"):
        passages.build(folder, ref)
    with pytest.raises(ValueError):
        pool.pin_registry(folder, source)
    monkeypatch.setattr(pool.release, "known_editions", lambda: old)
    pool.pin_registry(folder, source)
    monkeypatch.setattr(pool.release, "known_editions", lambda: expanded)
    assert passages.build(folder, ref) == original
    expanded.add(source["entries"][0]["digest"])
    with pytest.raises(ValueError):
        passages.build(folder, ref)
    expanded.remove(source["entries"][0]["digest"])
    expanded.remove("b" * 64)
    with pytest.raises(ValueError):
        passages.build(folder, ref)
    expanded.add("b" * 64)
    (folder / pool.EXCLUSIONS).write_text("b" * 64)
    with pytest.raises(ValueError):
        passages.build(folder, ref)


def test_new_scores_cannot_replace_prior_answers_or_expert_decisions(
    tmp_path, monkeypatch
):
    folder, ref, stamp, rows = answered(tmp_path, monkeypatch)
    target = folder / passages.VERSION
    old, _, _, _ = review.assemble(folder, ref)
    for model in labels.MODELS:
        path = labels.replies(target, model, words=True)
        path.write_bytes(labels.replies(target, model).read_bytes())
        with pytest.raises(ValueError):
            labels.validated(target, stamp, rows, model, words=True)
        entries = [
            labels.annotation(row, model, stamp, [0, 0, 0, 1, 0], words=True)
            for row in rows.values()
        ]

        def store(first):
            path.write_text(
                "".join(json.dumps(entry) + "\n" for entry in [first, *entries[1:]])
            )

        for bad in [
            dict(options=["1"] * 5),
            dict(chat=0),
            dict(reader="old"),
            dict(prompt="0" * 64),
        ]:
            store({**entries[0], **bad})
            with pytest.raises(ValueError):
                labels.validated(target, stamp, rows, model, words=True)
        store(entries[0])
    packet, _, agreed, sample = review.assemble(folder, ref, words=True)
    assert packet["key"] != old["key"] and packet["passages"] == old["passages"]
    assert review.assemble(folder, ref)[0] == old
    with pytest.raises(ValueError):
        review.check(
            packet,
            dict(key=old["key"], version=1, answers=dict.fromkeys(rows, "3")),
            agreed,
            sample,
        )
