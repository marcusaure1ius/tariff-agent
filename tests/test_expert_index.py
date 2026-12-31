"""The local reviewer index must never put source texts or answers on the board."""

import json

import pytest

from planning import board
from qa import expert_index as index


def batch(root, kind, name=None, **overrides):
    area, subdir, template, group, *_ = index.FORMS[kind]
    bank = "wb" if kind in ("terms", "rates") else kind
    folder = root / area / (name or bank + "-20260209T1215") / subdir
    folder.mkdir(exist_ok=True, parents=True)
    dest = folder / "review.html"
    rows = [dict(id=str(i), text="Не передавать на доску") for i in range(3)]
    packet = {"key": f"{list(index.FORMS).index(kind):064x}", "version": 1, group: rows}
    if kind in ("ubrr", "vtb"):
        packet["subject"] = "rko-passages" if kind == "ubrr" else "rko-sheet-rows"
    elif kind == "terms":
        packet.update(clauses=[dict(id="clause")], pairs=[dict(id="pair")])
    packet.update(overrides)
    dest.write_text(
        (index.BASE / template)
        .read_text()
        .replace("/*BATCH*/", json.dumps(packet, ensure_ascii=False))
    )
    return dest


def test_local_review_shortcuts_exclude_sources_and_keep_only_counts(
    tmp_path, monkeypatch
):
    root = tmp_path.resolve()
    files = [batch(root, kind) for kind in index.FORMS]
    files[2].with_name("review-words.html").write_text(files[2].read_text())
    other = batch(root, "first", "first-20260210T1234", key="f" * 64)
    reports = {}
    monkeypatch.setattr(
        board, "local_state", lambda name, data: reports.update({name: data})
    )
    info = index.publish(root)
    assert set(reports) == {"reviews"}
    assert index.publish(root) == info
    assert reports["reviews"] == dict(info, at=reports["reviews"]["at"])
    assert info == dict(
        forms=7,
        cards=23,
        byType=dict(first=6, topics=3, rates=3, terms=5, ubrr=3, vtb=3),
    )
    html = (root / "qa-reviews.html").read_text()
    for path in [*files, other]:
        assert 'href="' + path.relative_to(root).as_posix() + '"' in html
    assert (
        "<script" not in html
        and "review-words" not in html
        and "http" not in html.replace("http-equiv", "")
    )
    assert "Не передавать" not in html and "Не передавать" not in str(reports)
    assert str(root) not in html


@pytest.mark.parametrize(
    "invalid",
    [
        "folder",
        "path",
        "template",
        "card",
        "subject",
        "size",
        "json",
        "key",
        "duplicate",
        "notitle",
        "content",
        "wrong_version",
    ],
)
def test_untrusted_form_cannot_be_indexed(tmp_path, invalid):
    root = tmp_path.resolve()
    file = batch(root, "vtb")
    if invalid == "folder":
        saved = file.parent.rename(file.parent.with_name("other"))
        file.parent.symlink_to(saved)
    elif invalid == "path":
        saved = file.rename(file.with_name("another.html"))
        file.symlink_to(saved)
    elif invalid == "template":
        file.write_text(file.read_text() + "<script></script>")
    elif invalid == "card":
        batch(root, "vtb", passages=[dict(id="42"), dict(id="42")])
    elif invalid == "subject":
        batch(root, "vtb", subject="other")
    elif invalid == "size":
        batch(root, "vtb", passages=[])
    elif invalid == "json":
        file.write_text(file.read_text().replace("Не передавать", "<b>"))
    elif invalid == "key":
        batch(root, "vtb", key="other")
    elif invalid == "duplicate":
        batch(root, "vtb", "vtb-20260212T1111")
    elif invalid == "notitle":
        batch(root, "vtb", passages=[{}])
    elif invalid == "content":
        batch(root, "vtb", passages="текст")
    elif invalid == "wrong_version":
        batch(root, "vtb", version=True)
    with pytest.raises(ValueError):
        index.inventory(root)


def test_empty_or_occupied_path_never_overwritten(tmp_path):
    root = tmp_path.resolve()
    with pytest.raises(ValueError):
        index.publish(root, board_cache=False)
    batch(root, "first")
    result = root / "qa-reviews.html"
    result.write_text("Личный файл")
    with pytest.raises(ValueError):
        index.publish(root, board_cache=False)
    assert result.read_text() == "Личный файл"
    assert not any(path for path in root.glob("*.html") if path != result)


def test_index_rejects_duplicate_keys():
    with pytest.raises(ValueError):
        index.unique([("id", "1"), ("id", "2")])


def test_private_manifest_contains_hashes_and_only_trusted_names(tmp_path):
    import base64
    import hashlib
    import re

    root = tmp_path.resolve()
    row_id = "private-clause-ident"
    key = "acde" * 16
    batch(
        root,
        "terms",
        key=key,
        clauses=[dict(id=row_id, kind="answer")],
        choices={"answer": ["Do not copy this", "Or this either"]},
    )
    index.publish(root, board_cache=False)
    page = (root / "qa-review-check.html").read_text()
    assert 'href="qa-review-check.html"' in (root / "qa-reviews.html").read_text()
    for literal in (
        row_id,
        key,
        "Do not copy",
        "Не передавать",
        str(root),
        "wb-20260209",
    ):
        assert literal not in page
    encoded, script = re.findall(r"<script[^>]*>(.*?)</script>", page, re.S)
    hash_value = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    assert "default-src 'none'; script-src 'sha256-" + hash_value + "'" in page
    assert all(
        v not in script
        for v in (
            "localStorage",
            "fetch(",
            "innerHTML",
            "sessionStorage",
            "XMLHttpRequest",
            "indexedDB",
        )
    )
    (form,) = json.loads(encoded)
    assert form["signature"] == hashlib.sha256(key.encode()).hexdigest()
    assert form["groups"][1] == dict(
        name="clauses",
        options=[2],
        codes=[hashlib.sha256((key + "\0" + row_id).encode()).hexdigest()],
    )
    assert len(set(group["codes"][0] for group in form["groups"])) == 3


@pytest.mark.parametrize(
    "ext", ["symlink", "file", "broken", "dir", "too_big", "index"]
)
def test_conflict_does_not_touch_either_file(tmp_path, ext):
    root = tmp_path.resolve()
    batch(root, "first")
    target = root / "qa-review-check.html"
    original = root / "qa-reviews.html"
    if ext == "index":
        original.write_text("Занято")
    elif ext == "dir":
        target.mkdir()
    elif ext == "file":
        target.write_text("Личные данные")
    elif ext == "too_big":
        with target.open("w") as f:
            f.write(index.review_check.MARK)
            f.truncate(32 * 1024**2 + 1)
    else:
        other = root / "reserved"
        if ext == "symlink":
            other.write_text(index.review_check.MARK)
        target.symlink_to(other)

    def footprint():
        return {
            p.name: (p.lstat().st_mode, p.lstat().st_size, p.lstat().st_mtime_ns)
            for p in root.iterdir()
        }

    initial = footprint()
    with pytest.raises(ValueError, match="Путь занят"):
        index.publish(root, board_cache=False)
    assert footprint() == initial


def test_private_check_regenerated_without_old_forms(tmp_path):
    root = tmp_path.resolve()
    key = "ab" * 32
    batch(root, "vtb", key=key)
    index.publish(root, board_cache=False)
    target = root / "qa-review-check.html"
    assert index.review_check.fingerprint(key) in target.read_text()
    batch(root, "vtb", key="ef" * 32)
    index.publish(root, board_cache=False)
    assert index.review_check.fingerprint(key) not in target.read_text()
    assert index.review_check.fingerprint("ef" * 32) in target.read_text()


def test_unwritable_second_page_leaves_no_partial_copy(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    batch(root, "terms")
    index.publish(root, board_cache=False)
    previous = {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}
    batch(root, "first")
    new = index.tempfile.NamedTemporaryFile
    count = 0

    def fail_second(**opts):
        nonlocal count
        count += 1
        if count == 2:
            raise OSError("disk")
        return new(**opts)

    monkeypatch.setattr(index.tempfile, "NamedTemporaryFile", fail_second)
    with pytest.raises(OSError, match="disk"):
        index.publish(root, board_cache=False)
    assert {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()} == previous


@pytest.mark.parametrize(
    "params",
    [
        {"choices": "bad"},
        {"choices": {"a": "bad"}, "clauses": [dict(id="c", kind="a")]},
        {"clauses": [dict(id="c", kind=[])]},
        {"documents": [dict(id="а" * 513)]},
    ],
)
def test_invalid_manifest_does_not_publish_the_index(tmp_path, params):
    root = tmp_path.resolve()
    batch(root, "terms", **params)
    with pytest.raises(ValueError):
        index.publish(root, board_cache=False)
    assert not list(root.glob("*.html"))
