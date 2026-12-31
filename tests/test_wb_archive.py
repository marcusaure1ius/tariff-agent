"""Synthetic bank listing only. No copy of the independent documents."""

import json
from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime

import pytest

from qa import wb_catalog as wc
from qa import wb_frame as wf
from qa.news_pool import digest, dump

AT = "2025-12-29T12:00:00Z"


def file(series, day, idx, fmt="%d-%m-%Y"):
    cutoff = datetime.strptime(day, "%Y-%m-%d")
    name = wc.FAMILIES[series] + "-do-" + cutoff.strftime(fmt) + ".pdf"
    text = next(key for key, s in wc.CAPTIONS.items() if s == series)
    return dict(
        id=str(idx),
        title=f"{text} до {cutoff:%d.%m.%Y}",
        fileUrl="/documents/" + name,
        code=name,
        fileId="ref" + str(idx),
        parent="193",
        children=[],
        link="",
    )


def entries():
    return [
        file("rates", "2025-10-10", 1),
        file("rates", "2025-09-09", 2),
        file("rates", "2025-07-31", 3),
        file("classic", "2025-08-01", 4),
        file("general", "2025-02-10", 5, "%Y-%m-%d"),
        file("overnight", "2025-10-01", 6),
        file("overnight", "2025-09-14", 7, "%Y_%m_%d"),
        file("overnight", "2025-07-01", 8),
    ]


def html(rows, *, repeat=False, key=False):
    archive = dict(
        id="193",
        title="Архив",
        parent="188",
        fileUrl="",
        children=rows,
        link="",
        code="",
        fileId="",
    )
    current = dict(
        id="111",
        title="Текущие",
        parent="188",
        fileUrl="/documents/today.pdf",
        children=[],
        code="today.pdf",
        fileId="current",
    )
    dep = dict(
        id="188",
        title=wc.TITLE,
        parent="121",
        code="deposits",
        children=[current, archive],
    )
    business = dict(
        id="121", title="Бизнесу", code="business", parent=None, children=[dep]
    )
    text = json.dumps(business, ensure_ascii=False, separators=(",", ":"))
    if key:
        text = text.replace('"code":"business"', '"code":"other","code":"business"')
    script = (
        "<script>self.__next_f.push("
        + json.dumps([1, "2:" + text], ensure_ascii=False)
        + ")</script>"
    )
    return (
        f'<section id="deposits"><h3><a href="#deposits">{wc.TITLE}</a></h3>'
        '<a href="/documents/today.pdf">Сейчас</a><button>Архив</button></section>'
        + script
        * (2 if repeat else 1)
    ).encode()


def test_archive_only_caption_is_not_an_effective_period():
    raw = html(entries())
    rows = wc.listing(raw)
    assert [r["order"] for r in rows] == list(range(1, 9))
    assert [r["order"] for r in rows if r["prior"]] == [7]
    assert {r["series"] for r in rows} == set(wc.FAMILIES)
    assert all("start" not in r and "end" not in r for r in rows)
    assert "today.pdf" not in str(rows)
    with pytest.raises(ValueError):
        wc.plan(raw, "2025-01-01T00:00:00Z")


@pytest.mark.parametrize(
    "mode",
    [
        "external",
        "same-name",
        "query",
        "code",
        "parent",
        "action",
        "caption",
        "wrong-day",
        "invalid-day",
        "dup-id",
        "dup-file",
        "dup-section",
        "dup-field",
        "redirected-anchor",
        "wrong-tab",
        "wrong-document",
        "no-general",
        "too-many",
    ],
)
def test_unsafe_or_ambiguous_listing_is_not_a_smaller_archive(mode):
    rows = entries()
    row = rows[0]
    if mode == "external":
        row["fileUrl"] = "https://other.invalid" + row["fileUrl"]
    if mode == "same-name":
        row["fileUrl"] = row["fileUrl"].replace("documents", "external")
    if mode == "query":
        row["fileUrl"] += "?source"
    if mode == "code":
        row["code"] = rows[2]["code"]
    if mode == "parent":
        row["parent"] = "188"
    if mode == "action":
        row["link"] = "/retail"
    if mode == "caption":
        row["title"] = "Вклад для физических лиц"
    if mode == "wrong-day":
        row["title"] = row["title"][:-10] + "03.01.2025"
    if mode == "invalid-day":
        row["title"] = row["title"][:-10] + "31.02.2025"
    if mode == "dup-id":
        row["id"] = rows[2]["id"]
    if mode == "dup-file":
        row["fileId"] = rows[2]["fileId"]
    if mode == "no-general":
        rows.pop(4)
    if mode == "too-many":
        rows = rows * 10
    raw = html(rows, repeat=mode == "dup-section", key=mode == "dup-field")
    if mode == "redirected-anchor":
        raw = raw.replace(b"today.pdf", b"else.pdf", 1)
    if mode == "wrong-tab":
        raw = raw.replace("Архив".encode(), "Акция".encode(), 1)
    if mode == "wrong-document":
        raw = raw.replace(b'id="deposits"', b'id="deposits-2"')
    with pytest.raises(ValueError):
        wc.listing(raw)


@pytest.fixture
def archive(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "public"
    root.mkdir()
    raw = html(entries())
    key = digest(raw)
    (root / key).write_bytes(raw)
    source = dict(
        bank="wb",
        category="deposit",
        url=wc.INDEX,
        at=AT,
        status="matched",
        digest=key,
        final=wc.INDEX,
    )
    dump(root / "wb.json", [dict(source, category="rko"), source])
    folder = tmp_path.resolve() / "held"
    result = wc.freeze(folder, root, key)
    assert result["total"] == 8 and result["prior"] == 1
    local = {"0" * 64}
    monkeypatch.setattr(wf.release, "known_editions", lambda: local)
    monkeypatch.setattr(wf.time, "sleep", lambda _: None)

    def download(row):
        assert not row["prior"]
        return "saved", b"%PDF-1.7 " + str(row["order"]).encode() + b"\n%%EOF"

    monkeypatch.setattr(wf, "download", download)
    return folder, result["sha256"], local


def test_pinned_design_replay_and_later_exclusion(archive):
    folder, key, local = archive
    result = wf.capture(folder, key)
    assert result["status"] == {"prior": 1, "saved": 7}
    with pytest.raises(ValueError):
        wf.capture(folder, key)
    summary = wf.package(folder, result["sha256"])
    assert not summary["eligible"] and summary["pairs"] == {"rates": 2}
    first = wf.verify(folder, summary["sha256"])
    local.add("1" * 64)
    assert first == wf.verify(folder, summary["sha256"])
    local.add(first["entries"][1]["digest"])
    with pytest.raises(ValueError):
        wf.verify(folder, summary["sha256"])


@pytest.mark.parametrize("stop", ["denied", "redirect", "format"])
def test_no_further_gets_after_stop(archive, monkeypatch, stop):
    folder, key, _ = archive
    seen = []

    def fetch(r):
        seen.append(r["order"])
        return stop, None

    monkeypatch.setattr(wf, "download", fetch)
    r = wf.capture(folder, key)
    assert seen == [1] and r["status"] == {stop: 1, "halted": 6, "prior": 1}
    assert not wf.package(folder, r["sha256"])["pending"]


@pytest.mark.parametrize("mode", ["duplicate", "missing", "tuning"])
def test_known_missing_or_repeated_book_breaks_both_pairs(archive, monkeypatch, mode):
    folder, key, local = archive
    original = wf.download

    def fetch(r):
        if r["order"] == 2:
            if mode == "missing":
                return "missing", None
            if mode == "duplicate":
                return original(dict(r, order=4))
            local.add(digest(original(r)[1]))
        return original(r)

    monkeypatch.setattr(wf, "download", fetch)
    report = wf.package(folder, wf.capture(folder, key)["sha256"])
    assert report["decisions"][mode] == (2 if mode == "duplicate" else 1)
    assert not report["pairs"] and report["population"] == 8


@pytest.mark.parametrize(
    "what",
    [
        "file",
        "symlink",
        "extra",
        "order",
        "swap",
        "missing",
        "stamp",
        "source",
        "invented",
        "unlisted",
    ],
)
def test_modifications_to_sealed_observations_do_not_pass(archive, what):
    folder, key, _ = archive
    run = wf.capture(folder, key)
    capture = json.loads((folder / "capture.json").read_bytes())
    visits = capture["visits"]
    dest = folder / "originals" / visits[0]["digest"]
    if what == "file":
        dest.write_bytes(b"%PDF-other\n%%EOF")
    if what == "symlink":
        other = dest.rename(folder / "other")
        dest.symlink_to(other)
    if what == "extra":
        (dest.parent / "extra").write_bytes(b"more")
    if what == "order":
        visits.reverse()
    if what == "swap":
        visits[0], visits[1] = visits[1], visits[0]
    if what == "missing":
        visits.pop()
    if what == "stamp":
        visits[0]["at"] = "2025-12-01T10:00:00Z"
    if what == "source":
        next((folder / "index").iterdir()).write_bytes(b"different")
    if what == "invented":
        visits[1]["status"] = "eligible"
    if what == "unlisted":
        visits[1]["url"] = "https://example.invalid"
    if what in ("order", "swap", "missing", "stamp", "invented", "unlisted"):
        (folder / "capture.json").rename(folder / "first.json")
        run["sha256"] = dump(folder / "capture.json", capture)
    with pytest.raises((ValueError, OSError)):
        wf.package(folder, run["sha256"])


@pytest.mark.parametrize(
    "code,expected",
    [
        (403, "denied"),
        (429, "denied"),
        (301, "redirect"),
        (404, "missing"),
        (504, "unavailable"),
        (200, "format"),
    ],
)
def test_public_download_does_not_accept_an_html_challenge(monkeypatch, code, expected):
    seen = []

    class Client:
        def stream(self, method, url):
            seen.append((method, url))
            return nullcontext(wf.httpx.Response(code, content=b"<!doctype html>"))

    def init(**opts):
        assert opts["follow_redirects"] is False
        return nullcontext(Client())

    monkeypatch.setattr(wf.httpx, "Client", init)
    monkeypatch.setattr(wf, "public", lambda _: None)
    row = wc.listing(html(entries()))[0]
    assert wf.download(row) == (expected, None)
    assert seen == [("GET", row["url"])]
    other = deepcopy(row)
    other["url"] = "https://other.invalid/file.pdf"
    with pytest.raises(ValueError):
        wf.download(other)


def test_original_capture_is_pinned_by_checksum_and_position(archive):
    folder, key, _ = archive
    wf.capture(folder, key)
    capture = json.loads((folder / "capture.json").read_bytes())
    capture["version"] = 1
    for v in capture["visits"]:
        v.pop("row")
    (folder / "capture.json").rename(folder / "v2.json")
    checksum = dump(folder / "capture.json", capture)
    report = wf.package(folder, checksum)
    assert wf.verify(folder, report["sha256"])["eligible"] is False
    capture["visits"].reverse()
    (folder / "capture.json").write_text(json.dumps(capture))
    with pytest.raises(ValueError):
        wf.verify(folder, report["sha256"])


def test_budget_preserves_unreached_rows_and_exposed_items(archive, monkeypatch):
    folder, key, _ = archive
    monkeypatch.setattr(wf, "MAX_BYTES", wf.MAX_PDF)
    report = wf.capture(folder, key)
    assert report["status"] == {"saved": 1, "prior": 1, "budget": 6}
    assert not wf.package(folder, report["sha256"])["pairs"]


def test_exclusion_ledger_must_be_reproducible(archive):
    folder, key, _ = archive
    report = wf.package(folder, wf.capture(folder, key)["sha256"])
    (folder / wf.book_pool.EXCLUSIONS).write_bytes(b"altered")
    with pytest.raises(ValueError):
        wf.verify(folder, report["sha256"])


def test_intake_rechecks_the_design_and_origin_before_requests(archive):
    folder, key, _ = archive
    next((folder / "index").iterdir()).write_bytes(html(entries()[:-1]))
    with pytest.raises(ValueError):
        wf.capture(folder, key)
    assert not (folder / "originals").exists()
