"""Recovery must never certify a partial or mislinked public archive."""

import copy
import hashlib
import io
import tarfile

import pytest
from test_page_alerts import RKO, save

from app import official_pages, page_archive, store
from qa import snapshot_test


@pytest.fixture
def state():
    store.initialize()
    save(1, "10")
    save(2, "12")
    save(3, "12")
    save(4, "10")
    save(5, "Ведение счёта 880 ₽ в месяц", link=RKO)
    s = store.load()
    s["notifications"].append(dict(kind="document.revised"))
    return s


def test_restored_site_keeps_one_file_per_text_and_each_return_to_an_older_rate(
    state, monkeypatch
):
    read = official_pages.read_text
    originals = []

    def once(item):
        assert item["hash"] not in originals
        originals.append(item["hash"])
        return read(item)

    monkeypatch.setattr(official_pages, "read_text", once)
    prior = copy.deepcopy(state)
    assert page_archive.verify(state) == dict(editions=4, texts=3, series=2, alerts=2)
    assert len(originals) == 3 and state == prior
    assert page_archive.verify({}) == dict(editions=0, texts=0, series=0, alerts=0)


@pytest.mark.parametrize(
    "bad",
    [
        "missing",
        "bytes",
        "remove",
        "skip",
        "fork",
        "head",
        "previous_active",
        "same_id",
        "title_type",
        "clipped_type",
        "time",
        "backwards",
        "range",
        "scope",
        "series",
        "self_cycle",
        "switch",
        "unlinked",
        "wrong_pair",
        "cross_bank",
        "misdated",
        "early",
        "receipt",
        "missing_receipt",
        "event_id",
        "scope_note",
        "duplicate",
        "other_edition",
    ],
)
def test_invalid_recovery_never_logs_private_details(state, bad):
    versions = state["official_pages"]
    other, now, old, start = versions
    notes = state["notifications"]
    note = notes[0]
    if bad == "missing":
        official_pages.text_path(old["hash"]).unlink()
    elif bad == "bytes":
        official_pages.text_path(now["hash"]).write_bytes(b"other")
    elif bad == "remove":
        versions.remove(old)
    elif bad == "skip":
        now["previous"] = start["id"]
    elif bad == "fork":
        old["previous"] = None
    elif bad == "head":
        now["active"] = False
    elif bad == "previous_active":
        start["active"] = True
    elif bad == "same_id":
        other["id"] = old["id"]
    elif bad == "title_type":
        start["title"] = None
    elif bad == "clipped_type":
        now["clipped"] = "no"
    elif bad == "time":
        now["first"] = "2026-12-04"
    elif bad == "backwards":
        old["last"] = other["last"]
    elif bad == "range":
        old["last"] = start["last"]
    elif bad == "scope":
        start["region"] = "Изменённый регион"
    elif bad == "series":
        now["series"] = other["series"]
    elif bad == "self_cycle":
        now["previous"] = now["id"]
    elif bad == "switch":
        versions.reverse()
    elif bad == "unlinked":
        note["previous"] = "sensitive-reference"
    elif bad == "wrong_pair":
        note["previous"] = start["id"]
    elif bad == "cross_bank":
        note["bank"] = other["bank"]
    elif bad == "misdated":
        note["date"] = other["last"]
    elif bad == "early":
        note["date"] = old["last"]
    elif bad == "receipt":
        now["siteReceipt"] = old["siteReceipt"]
    elif bad == "missing_receipt":
        start.pop("siteReceipt")
    elif bad == "event_id":
        note["id"] = old["id"]
    elif bad == "scope_note":
        note["scope"] = "personal"
    elif bad == "duplicate":
        notes.append(note)
    else:
        note.update(event=other["id"], id="site:" + other["id"])
    with pytest.raises(ValueError) as exc:
        page_archive.verify(state)
    assert str(exc.value) == "Не удалось сверить историю страниц банков"
    assert exc.value.__suppress_context__


def pack(path, entries):
    with tarfile.open(path, "w") as out:
        for name, data in [("./files/example.pdf", b"x"), *entries]:
            item = tarfile.TarInfo(name)
            item.size = len(data)
            out.addfile(item, io.BytesIO(data))


def test_snapshot_stream_checks_pages_and_distinguishes_text_from_byte_limits(tmp_path):
    path = tmp_path / "files.tar"
    data = ("📈" * official_pages.LIMIT).encode()

    def name(body):
        return "page-text/" + hashlib.sha256(body).hexdigest() + ".txt"

    good = name(data)
    pack(path, [(good, data)])
    snapshot_test.inspect_files(path)
    for entries in (
        [(good, data), ("./" + good, data)],
        [(good, b"other")],
        [(good, b"")],
        [(good, data + b"x")],
        [(name(b"\xff"), b"\xff")],
        [(name(b"z" * 40001), b"z" * 40001)],
        [("page-text/nested/" + good, data)],
        [("page-text/broken.txt", data)],
        [("files/example.pdf", b"second")],
    ):
        pack(path, entries)
        with pytest.raises(ValueError):
            snapshot_test.inspect_files(path)
