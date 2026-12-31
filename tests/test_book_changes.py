"""Immutable, consecutive text excerpts. A PDF comparison cannot authorize a price."""

import hashlib
import json
from copy import deepcopy

import pytest

from app import book_changes as bc
from app import fingerprints, main, store
from app.capture_contract import identity

URL = "https://example.org/business/tariff.pdf"


@pytest.fixture
def books(monkeypatch, tmp_path):
    root = tmp_path.resolve()
    monkeypatch.setattr(store, "ROOT", root)
    (root / "files").mkdir()
    (root / "fingerprints").mkdir()

    def add(is_new):
        data = b"%PDF-illustration-" + str(is_new).encode()
        sha = hashlib.sha256(data).hexdigest()
        stamp = "2026-12-" + ("21" if is_new else "14") + "T19:00:00+03:00"
        fee = "1,30" if is_new else "1,50"
        pages = {
            "Стр. 1": "Региональные условия",
            "Стр. 2": "Ведение счёта\nВключено 5 поручений\nДалее за одно поручение\n"
            + ("\n".join([fee + " % от суммы\nперевода"] * 4)),
            "Стр. 3" if is_new else "Стр. 11": "Приложение к договору",
        }
        d = dict(
            id=("d" if is_new else "c") * 32,
            hash=sha,
            date=stamp,
            active=is_new,
            bank="bank",
            kind="pdf",
            url=URL,
            key=URL,
            rows=[],
            profile={},
            capture=dict(
                id="visit",
                observed=stamp,
                revision=identity("revision.v1", "bank", URL, "", "", sha),
            ),
        )
        (root / "files" / (sha + ".pdf")).write_bytes(data)
        store.save_text(sha, pages)
        index = fingerprints.build("pdf", pages)
        fingerprints.describe(d, index)
        fingerprints.manifest_path(root, d).write_text(json.dumps(index))
        return d

    prior, current = add(False), add(True)
    current["previous"] = prior["id"]
    return [current, prior]


def test_original_uses_only_file_metadata(books, monkeypatch):
    new, prior = books
    monkeypatch.setattr(main.snapshots, "read", lambda *_: {"docs": books})
    assert main.snapshots.document(new["id"], file_only=True) == (
        {"hash": new["hash"], "kind": "pdf"},
        [],
    )
    with pytest.raises(ValueError):
        main.snapshots.document(new["id"], file_only=True, compare=True)
    with pytest.raises(main.HTTPException) as exc:
        main.download("absent")
    assert exc.value.status_code == 404
    assert main.snapshots.document("\x00") == (None, [])
    assert main.snapshots.document(prior["id"], compare=True) == (prior, [])
    books.append(deepcopy(prior))
    assert len(main.snapshots.document(new["id"], compare=True)[1]) == 2
    assert main.find(new["id"], compare=True)["textChanges"] is None
    lookup = main.snapshots.document
    calls = []

    def trace(edition, **kwargs):
        calls.append((edition, kwargs))
        return lookup(edition, **kwargs)

    monkeypatch.setattr(main.snapshots, "document", trace)
    assert main.download(new["id"]).path == store.ROOT / "files" / (
        new["hash"] + ".pdf"
    )
    assert calls == [(new["id"], dict(file_only=True, compare=False))]


def test_explicit_comparison_is_a_projection_of_one_snapshot(books, monkeypatch):
    new, old = books
    original = deepcopy(books)
    calls = []

    def snap(*keys):
        calls.append(keys)
        return {"docs": books}

    monkeypatch.setattr(main.snapshots, "read", snap)
    assert main.find(new["id"]) == new
    x = json.loads(main.read_state("document", new["id"], compare=True).body)
    view = x["textChanges"]
    assert calls == [("docs",)] * 2
    assert view["previous"] == old["id"] and view["current"] == new["id"]
    assert view["total"] == 3
    page, insert, delete = view["pages"]
    assert [p["loc"] for p in view["pages"]] == ["Стр. 2", "Стр. 3", "Стр. 11"]
    [edit] = page["blocks"]
    assert edit["context"].endswith("Далее за одно поручение")
    for field, expected in (("before", "1,50"), ("after", "1,30")):
        assert edit[field]["text"].count(expected) == 4
        assert edit[field]["text"].endswith("перевода")
        assert not edit[field]["truncated"]
    assert (
        insert["right"]
        and not insert["left"]
        and not insert["blocks"][0]["before"]["text"]
    )
    assert (
        not delete["right"]
        and delete["left"]
        and not delete["blocks"][0]["after"]["text"]
    )
    assert books == original
    assert "history" not in view and "approved" not in view and "start" not in view


@pytest.mark.parametrize(
    "field,value",
    [
        ("url", URL + "#table-23"),
        ("active", True),
        ("ocr", True),
        ("clipped", True),
        ("referenceOnly", True),
        ("key", "different"),
        ("kind", "docx"),
        ("bank", "foreign"),
        ("detached", True),
        ("duplicateOf", "other"),
        ("channel", "news"),
        ("date", "2027-01-05"),
        ("id", "bad"),
        ("capture", None),
        ("hash", "../../data"),
        ("profile", {"region": "Москва"}),
        ("plan", "another"),
        ("textKey", "../escape"),
        ("indexVersion", 0),
    ],
)
def test_wrong_series_or_unreadable_previous(books, field, value):
    new, old = books
    old[field] = value
    assert bc.preview(new, books) is None


@pytest.mark.parametrize("where", [0, 1])
@pytest.mark.parametrize(
    "which", ["original", "meta", "text", "symlink", "integrity", "scope", "incomplete"]
)
def test_conflicting_evidence_hides_both_sides(books, where, which):
    doc = books[where]
    base = store.ROOT / "files"
    path = base / (doc["hash"] + ".pdf")
    if which == "original":
        path.write_bytes(b"truncated")
    if which == "meta":
        fingerprints.manifest_path(store.ROOT, doc).write_text("{}")
    if which == "text":
        path.with_suffix(".json").write_text('{"Стр. 1":"10 %"}')
    if which == "symlink":
        target = base / "moved"
        path.rename(target)
        path.symlink_to(target)
    if which == "integrity":
        doc["capture"]["revision"] = "d" * 64
    if which == "scope":
        doc["profile"] = {"segment": "ИП"}
    if which == "incomplete":
        doc["capture"]["parseFailure"] = "pdf"
    assert bc.preview(books[0], books) is None


def test_layout_no_archive_or_duplicate_id(books):
    new, old = books
    assert bc.preview(new, [new]) is None
    assert bc.preview(new, [*books, dict(old)]) is None
    assert bc.preview(old, books) is None
    assert bc.preview(dict(new, changeType="layout"), books) is None
    assert bc.preview(dict(new, hash=old["hash"]), books) is None


def test_bound_page_count_and_oversize(monkeypatch, books):
    new, old = books

    def read(doc):
        return {"Стр. " + str(i): doc["id"] + "\n" * 400 for i in range(1, 42)}

    monkeypatch.setattr(bc, "read", read)
    result = bc.preview(new, books)
    assert result["total"] == 41
    assert len(result["pages"]) == bc.MAX_PAGES
    assert all(p["more"] and not p["blocks"] for p in result["pages"])
    assert bc.preview(dict(new, kind="zip"), books) is None


def test_limits_never_look_complete():
    diff = bc.compare_page("", "8" * 353)
    [item] = diff["blocks"]
    assert not item["after"]["text"] and item["after"]["truncated"]
    assert bc.excerpt(["после подключения", "с" * 345 + " 100 000 ₽"]) == {
        "text": "после подключения",
        "truncated": True,
    }
    assert not item["before"]["text"]
    assert bc.compare_page("a" * 25000, "b") is None

    def page(token):
        return "\n".join(f"{i} {token}\nЛимит {i}\nСноска {i}" for i in range(40))

    diff = bc.compare_page(page(1), page(2))
    assert len(diff["blocks"]) == bc.MAX_BLOCKS and diff["more"]
