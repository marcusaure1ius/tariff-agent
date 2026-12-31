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
