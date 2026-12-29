import json
from collections import Counter

import pytest

from app import batches, extraction, ocr, store


def sheet(n, *, label="Расчёты"):
    return {f"{label} · строка {i}": f"Тариф {i} | {i} ₽" for i in range(1, n + 1)}


def init(pages, kind="xlsx"):
    d = dict(
        kind=kind,
        previous=None,
        active=True,
        rows=[],
        id="d",
        bank="alfa",
        hash="snapshot",
    )
    folder = store.ROOT / "files"
    folder.mkdir()
    (folder / "snapshot.json").write_text(json.dumps(pages, ensure_ascii=False))
    s = store.defaults(dict(docs=[d]))
    extraction.enqueue(s)
    return s, d


def test_batched_rows_preserve_every_label_and_never_cross_sheets():
    pages = {**sheet(10), **sheet(4, label="Корпоративные")}
    state, doc = init(pages)
    assert len(state["queue"]) == 4
    parts = [t for batch in state["queue"] for t in batches.expand(batch)]
    assert list(enumerate(pages)) == [(t["index"], t["loc"]) for t in parts]
    assert [len(batches.expand(t)) for t in state["queue"]] == [4, 4, 2, 4]
    parts[2].update(attempts=1)
    parts[3].update(offset=32, stop=55)
    packed = batches.bundle(doc, parts)
    assert parts[2] in packed and parts[3] in packed
    assert [p for b in packed for p in batches.expand(b)] == parts


def test_batch_row_cannot_borrow_a_value_from_another_cell(monkeypatch):
    source = sheet(2)
    a, b = source
    captured = []

    def answer(*args):
        captured.append(args)
        return extraction.Response(
            rows=[
                dict(service="payment", loc=a, first=1, last=1, amount=1),
                dict(service="payment", loc=b, first=1, last=1, amount=2),
                dict(service="payment", loc=a, quote=source[b], amount=2),
                dict(service="payment", loc="неизвестно", first=1, last=1, amount=2),
            ]
        )

    monkeypatch.setattr(extraction.polza, "structured", answer)
    doc = dict(bank="alfa", kind="xlsx", hash="sample")
    for _ in range(2):
        rows, skipped, more = extraction.run(doc, source, False)
        assert skipped == 2 and not more
        assert [(r["loc"], r["quote"]) for r in rows] == list(source.items())
    assert len(captured) == 1
    extraction.run(doc, {**source, b: "Тариф 2 | 22 ₽"}, False)
    assert len(captured) == 2


def test_model_overflow_retries_smaller_groups_without_dropping_a_row(monkeypatch):
    source = sheet(7)
    s, d = init(source)
    with store.LOCK:
        store.commit(s)
    monkeypatch.setattr(extraction.config, "key", lambda: True)
    used = Counter()

    def run(doc, content, image):
        assert not image
        if len(content) > 1:
            return [], 0, True
        used.update(content.keys())
        return [], 0, False

    monkeypatch.setattr(extraction, "run", run)
    assert extraction.process(None) == 12
    assert used == Counter({loc: 1 for loc in source}) and store.load()["queue"] == []


def test_group_transfer_keeps_unfinished_work_on_unchanged_excel_sheet():
    source = sheet(17)
    state, d = init(source)
    new = dict(d, id="e", previous=d["id"], changed=[], queued=False)
    state["docs"].append(new)
    d["active"] = False
    extraction.transfer(state, d, new, dict(reuse={k: k for k in source}, ranges={}))
    extraction.enqueue(state)
    tasks = [t for batch in state["queue"] for t in batches.expand(batch)]
    assert len(state["queue"]) == 5
    assert len(tasks) == 17 and all(t["doc"] == "e" for t in tasks)
    assert sorted(t["index"] for t in tasks) == list(range(17))


def test_new_ocr_chunks_cannot_displace_a_later_pdf_citation():
    old = {"Стр. 1": "", "Стр. 2": "Тариф | 3 ₽" * 26}
    s, d = init(old, "pdf")
    s["queue"][1].update(offset=36, stop=120)
    new = {**old, "Стр. 1": "Платёж 15 рублей\n" * 380}
    batches.remap_ocr(s, d, old, new, {"Стр. 1"})
    assert len(s["queue"]) == 3
    chunks = list(extraction.chunks(d, new))
    for task in s["queue"]:
        content, image = chunks[task["index"]]
        assert not image and [task["loc"]] == list(content)
        if task["loc"] == "Стр. 2":
            assert task["offset"] == 36 and task["stop"] == 120 and task["index"] == 2


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("10.9.\n10.10.-\n10.11.-\n10.12.\n000-800-5000." * 3, True),
        ("Стоимость обслуживания 1 000 ₽ в месяц", False),
        ("Individual rates and fees", False),
    ],
)
def test_lost_cyrillic_with_remaining_digits_is_not_normal_native_text(body, expected):
    assert ocr.broken_layer(body) == expected
