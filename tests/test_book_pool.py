import json
from io import BytesIO
from zipfile import ZipFile

import pytest
from bs4 import BeautifulSoup

from qa import book_pool as pool
from qa import book_view, quality


def anchor(n, first, last, kind="pdf"):
    return (
        f'<a href="/sites/default/files/a-{n}.{kind}">. {kind} '
        f"Тарифы в рублях с {first}.2026 по {last}.2026</a>"
    )


def pack(*payloads):
    data = BytesIO()
    with ZipFile(data, "w") as f:
        for i, b in enumerate(payloads):
            f.writestr(f"member-{i}.pdf", b)
    return data.getvalue()


def download(tmp_path, monkeypatch, body, files):
    folder = tmp_path / "intake"
    calls = []

    def fetch(link, domains):
        assert domains == [pool.HOST]
        if link == pool.HOME:
            return body.encode(), link
        calls.append(link)
        name = link.split("/")[-1]
        payload = files[name]
        if isinstance(payload, Exception):
            raise payload
        if isinstance(payload, tuple):
            return payload
        return payload, link

    monkeypatch.setattr(pool.collect, "fetch", fetch)
    monkeypatch.setattr(pool.time, "sleep", lambda pause: None)
    frozen = pool.capture(folder)
    return folder, frozen, calls


def test_archive_population_keeps_failures_duplicates_and_calendar_gaps(
    tmp_path, monkeypatch
):
    a = anchor(1, "01.01", "31.01")
    tmp = anchor(5, "01.05", "31.05", "zip")
    body = "".join(
        [
            '<a href="/extra.pdf">Тарифы в валюте</a>',
            tmp,
            anchor(4, "01.04", "30.04"),
            anchor(2, "01.02", "28.02"),
            a,
            anchor(6, "01.06", "30.06", "zip"),
            anchor(8, "01.08", "31.08"),
            anchor(9, "01.09", "30.09"),
            anchor(10, "01.10", "31.10"),
            anchor(11, "01.11", "30.11"),
        ]
    )
    one = b"%PDF-first"
    zipfile = pack(b"%PDF-one", b"%PDF-two")
    files = {
        "a-1.pdf": one,
        "a-2.pdf": b"%PDF-new",
        "a-4.pdf": ValueError("HTTP 503"),
        "a-5.zip": zipfile,
        "a-6.zip": zipfile,
        "a-8.pdf": (one, "https://other.example.org/"),
        "a-9.pdf": b"<html>Empty",
        "a-10.pdf": ValueError("internal detail"),
        "a-11.pdf": b"%PDF-test",
    }
    folder, sha, calls = download(tmp_path, monkeypatch, body, files)
    assert len(calls) == 9 and not any("extra" in k for k in calls)
    verified = pool.frame(folder, sha)
    assert verified["eligible"] is False and verified["split"] == "intake"
    assert verified["stats"]["unique"] == 4
    assert verified["stats"]["pairs"] == 1
    assert verified["stats"]["states"] == {
        "pending": 3,
        "duplicate": 2,
        "unresolved": 4,
    }
    assert verified["stats"]["memberFiles"] == 2
    assert verified["stats"]["repeatedPDFs"] == 2
    assert verified["gaps"] == [
        dict(start="2026-03-01", end="2026-03-31"),
        dict(start="2026-07-01", end="2026-07-31"),
    ]
    assert [
        v["status"] for v in verified["entries"] if v["review"] == "unresolved"
    ] == ["HTTP 503", "redirect", "format", "unavailable"]
    assert "internal detail" not in str(verified)
    pair = quality.Observation.model_validate(verified["observations"][-1])
    assert pair.kind == "pair" and pair.materials[0].digest == pool.digest(one)
    assert all(not m.text and not m.region and not m.segment for m in pair.materials)
    assert not any("expected" in obs for obs in verified["observations"])
    doc = BeautifulSoup(book_view.render(verified), "html.parser")
    assert (
        len(doc.select("tbody tr")) == 9
        and doc.select_one("a.pair")["href"] == "#file-4"
    )
    assert not doc.select("script,input,iframe,form,object")
    assert not doc.find(string=lambda s: s and "member-" in s)
    with pytest.raises(ValueError, match="новый каталог"):
        pool.capture(folder)
    with pytest.raises(ValueError, match="Снимок"):
        pool.frame(folder, "0" * 64)
    monkeypatch.setattr(pool.release, "known_editions", lambda: {pool.digest(one)})
    blocked = pool.frame(folder, sha)
    assert blocked["stats"]["pairs"] == 0
    assert blocked["stats"]["states"]["tuning"] == 1
    assert pool.digest(one) not in str(blocked["observations"])


def test_manifest_cannot_drop_an_unread_edition(tmp_path, monkeypatch):
    body = anchor(1, "01.01", "31.01") + anchor(2, "01.02", "28.02")
    folder, _, _ = download(
        tmp_path, monkeypatch, body, {"a-1.pdf": b"%PDF-1", "a-2.pdf": ValueError()}
    )
    target = folder / "capture.json"
    data = json.loads(target.read_bytes())
    data["results"].pop()
    raw = json.dumps(data).encode()
    target.write_bytes(raw)
    with pytest.raises(ValueError, match="запросов"):
        pool.frame(folder, pool.digest(raw))


def test_reused_member_is_not_an_independent_case(tmp_path, monkeypatch):
    one = b"%PDF-first"
    body = anchor(1, "01.01", "31.01") + anchor(2, "01.02", "28.02", "zip")
    files = {"a-1.pdf": one, "a-2.zip": pack(one)}
    folder, sha, _ = download(tmp_path, monkeypatch, body, files)
    frame = pool.frame(folder, sha)
    assert not frame["observations"]
    assert frame["stats"]["repeatedPDFs"] == 1
    monkeypatch.setattr(pool.release, "known_editions", lambda: {pool.digest(one)})
    assert pool.frame(folder, sha)["stats"]["states"] == {"tuning": 2}
    (folder / "originals" / pool.digest(one)).write_bytes(b"%PDF-2")
    with pytest.raises(pool.editions.MissingInput):
        pool.frame(folder, sha)


def test_malformed_row_and_repeated_requests_remain_visible(tmp_path, monkeypatch):
    one = anchor(1, "01.01", "31.01")
    wrong = anchor(2, "01.02", "28.02").replace("/sites/", "https://example.org/sites/")
    body = (
        one
        + one
        + wrong
        + anchor(3, "31.04", "30.04")
        + anchor(4, "01.05", "31.05").replace(". pdf ", ". exe ")
    )
    folder, sha, calls = download(
        tmp_path, monkeypatch, body, {"a-1.pdf": b"%PDF-once"}
    )
    report = pool.frame(folder, sha)
    assert len(calls) == 1 and report["stats"]["listed"] == 5
    assert report["overlap"] == [1, 2]
    assert not report["observations"]
    assert [r.get("skip") for r in report["entries"]] == [
        None,
        None,
        "link",
        "dates",
        "caption",
    ]
    assert "example.org" not in book_view.render(report)


def test_adjacent_pairs_do_not_bridge_ambiguities():
    entries = pool.listing(
        "".join(
            [
                anchor(1, "01.01", "31.01"),
                anchor(2, "01.02", "28.02"),
                anchor(3, "15.02", "31.03"),
                anchor(4, "01.04", "30.04"),
                anchor(5, "01.05", "31.05"),
            ]
        ).encode()
    )
    gaps, conflicts, pairs = pool.timeline(entries)
    assert not gaps and conflicts == [2, 3] and pairs == [(4, 5)]


def test_invalid_zip_is_retained_without_opening_nested_files():
    assert pool.bundle_members(b"PK\x03\x04") == []
    assert pool.bundle_members(pack(pack(b"%PDF-x"))) == []
    assert pool.bundle_members(pack(*[b"%PDF-x"] * 13)) == []
