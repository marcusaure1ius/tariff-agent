import json
from io import BytesIO
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from bs4 import BeautifulSoup

from qa import book_pool, book_view, quality, release
from qa import vtb_catalog as catalog
from qa import vtb_frame as frame
from qa.news_pool import digest, dump, encoded, save

PREFIX = "/media-files/vtb.ru/sitepages/tarify/korporativnym-klientam/"


def anchor(year, day, end=0, *, address=None):
    path = (
        address
        if address is not None
        else f"{PREFIX}{year}-01-{day:02}-sbornik-tarifov_SMB.xlsx"
    )
    title = ("с" if end else "на") + f" {day:02}.01.{year}"
    if end > 0:
        title += f" по {end:02}.01.{year}"
    return f'<a href="{path}">{title} {title} 321,8 кб</a>'


def panel(year, extra=""):
    links = "".join(anchor(year, i) for i in range(1, 7))
    return f"<div><div>{catalog.TITLE}</div><div>{links}{extra}</div></div>".encode()


def table(value, extra=""):
    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", b"<Types/>")
        z.writestr("xl/workbook.xml", b"<workbook/>")
        z.writestr("xl/worksheets/sheet11.xml", f"<sheet>{value}</sheet>")
        if extra:
            z.writestr(extra, b"dummy")
    return buf.getvalue()


def run(tmp_path, monkeypatch, *, extras=None, files=None):
    folder = tmp_path / "series"

    def listing(folder):
        for year in catalog.YEARS:
            raw = panel(year, (extras or {}).get(year, ""))
            sha = digest(raw)
            save(folder / "index" / sha, raw)
            yield dict(year=year, source=sha, observed="2026-12-30T10:00:00+00:00")

    calls = []

    def download(link):
        calls.append(link)
        return (files or {}).get(len(calls), ("saved", table(link)))

    monkeypatch.setattr(catalog, "listing", listing)
    monkeypatch.setattr(catalog, "download", download)
    monkeypatch.setattr(catalog.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        catalog.shutil, "disk_usage", lambda _: SimpleNamespace(free=6 * 1024**3)
    )
    monkeypatch.setattr(book_pool, "stamp", lambda: "2026-12-30T11:00:00+00:00")
    spec = catalog.freeze(folder)
    checksum = catalog.capture(folder, spec)
    return folder, checksum, calls


def test_regular_series_keeps_only_unambiguous_pairs(tmp_path, monkeypatch):
    folder, checksum, calls = run(
        tmp_path,
        monkeypatch,
        extras={
            2024: anchor(2024, 3),
            2026: anchor(2026, 7, 10) + anchor(2026, 11, -1),
        },
    )
    assert len(calls) == len(set(calls)) == 26
    report = frame.frame(folder, checksum)
    assert report["split"] == "intake" and report["eligible"] is False
    stats = report["stats"]
    assert stats["listed"] == 27 and stats["states"] == {
        "pending": 25,
        "repeatLink": 1,
        "open": 1,
    }
    assert (
        stats["terms"] == 25 and stats["pairs"] == 21 and stats["disjointPairs"] == 12
    )
    assert stats["expertVerified"] == 0 and stats["missingPeriods"] == 3
    assert report["entries"][12]["duplicateOf"] == 9
    assert report["entries"][-1]["end"] == ""
    assert not report["overlap"]
    for item in report["observations"]:
        obs = quality.Observation.model_validate(item)
        assert obs.bank == "vtb" and obs.product == "rko" and "expected" not in item
        assert all(
            not x.text and x.format == "document" and x.locator == "*"
            for x in obs.materials
        )
    doc = BeautifulSoup(book_view.render(report), "html.parser")
    assert "ВТБ" in doc.title.text and "УБРиР" not in str(doc)
    assert len(doc.select("tbody tr")) == 27 and len(doc.select("a.pair")) == 21
    assert doc.select_one("#file-10 a.pair")["href"] == "#file-9"
    assert not doc.select("#file-13 a.pair,script,embed,form,object,iframe,link,img")
    assert all(
        a["href"].startswith(catalog.BASE + PREFIX)
        for a in doc.select("tbody a[target]")
    )
    assert "{{" not in str(doc)
    with pytest.raises(FileExistsError):
        catalog.capture(folder, digest((folder / "design.json").read_bytes()))
    with pytest.raises(ValueError):
        catalog.freeze(folder)


def test_replay_checks_current_tuning_registry_and_ignores_unrelated_changes(
    tmp_path, monkeypatch
):
    folder, checksum, _ = run(tmp_path, monkeypatch)
    original = release.known_editions()
    report = frame.frame(folder, checksum)
    book_pool.pin_registry(folder, report)
    sha = dump(folder / "frame.json", report)
    monkeypatch.setattr(release, "known_editions", lambda: original | {"a" * 64})
    assert frame.verify(folder, sha) == report
    forbidden = report["entries"][1]["digest"]
    monkeypatch.setattr(release, "known_editions", lambda: original | {forbidden})
    with pytest.raises(ValueError, match="Изменился состав"):
        frame.verify(folder, sha)
    restricted = frame.frame(folder, checksum)
    assert (
        restricted["stats"]["pairs"] == 18
        and restricted["stats"]["states"]["tuning"] == 1
    )
    assert forbidden not in str(restricted["observations"])


def test_gaps_overlaps_and_failed_visits_are_retained(tmp_path, monkeypatch):
    shared = table(7)
    extras = {
        2023: anchor(2023, 7, 10) + anchor(2023, 9, 12),
        2025: anchor(2025, 7, address="https://example.org/"),
        2026: anchor(2026, 8, -1) + anchor(2026, 9),
    }
    folder, checksum, calls = run(
        tmp_path,
        monkeypatch,
        extras=extras,
        files={
            1: ("unavailable", None),
            3: ("saved", shared),
            4: ("saved", shared),
            6: ("saved", b"PK\x03\x04invalid"),
            9: ("denied", None),
        },
    )
    report = frame.frame(folder, checksum)
    assert len(calls) == 9 and report["overlap"] == [7, 8, 28, 29]
    assert report["stats"]["states"] == {
        "unresolved": 22,
        "duplicate": 2,
        "container": 1,
        "pending": 2,
        "overlap": 2,
    }
    assert report["stats"]["pairs"] == 0
    assert report["entries"][-1]["status"] == "deferred"
    assert report["entries"][20]["skip"] == "address"
    assert "example.org" not in book_view.render(report)


@pytest.mark.parametrize("name", ["../note", "xl/vbaProject.bin", "a.exe"])
def test_rejects_unexpected_spreadsheet_members(name):
    assert not frame.spreadsheet(table(1, extra=name))


@pytest.mark.parametrize(
    "edit",
    [
        "log",
        "order",
        "status",
        "time",
        "size",
        "attempt",
        "original",
        "listing",
        "symlink",
    ],
)
def test_pinned_files_cannot_be_silently_replaced(tmp_path, monkeypatch, edit):
    folder, checksum, _ = run(tmp_path, monkeypatch)
    path = folder / "capture.json"
    batch = json.loads(path.read_bytes())
    first = batch["results"][0]
    attempt = folder / "attempts" / "001.json"
    original = folder / "originals" / first["digest"]
    if edit == "log":
        path.write_bytes(b"{}")
    elif edit == "attempt":
        attempt.write_bytes(b"{}")
    elif edit == "original":
        original.write_bytes(b"invalid")
    elif edit == "listing":
        next((folder / "index").iterdir()).write_bytes(b"other")
    elif edit == "symlink":
        original.rename(tmp_path / "copy")
        original.symlink_to(tmp_path / "copy")
    else:
        if edit == "order":
            batch["results"].reverse()
        elif edit == "size":
            first["size"] += 1
        elif edit == "time":
            first["at"] = "2026-12-30T09:00:00+00:00"
        else:
            first.clear()
            first.update(
                url=json.loads(attempt.read_bytes())["url"],
                at=batch["finished"],
                status="deferred",
            )
        attempt.write_bytes(encoded(first))
        path.write_bytes(encoded(batch))
        checksum = digest(path.read_bytes())
    with pytest.raises(ValueError):
        frame.frame(folder, checksum)


def test_catalogue_does_not_follow_changed_paths_or_incomplete_panels():
    with pytest.raises(ValueError):
        catalog.extract(panel(2023), 2025)
    with pytest.raises(ValueError):
        catalog.extract(panel(2023, "<button>Показать ещё</button>"), 2023)
    with pytest.raises(ValueError):
        catalog.extract(panel(2023).replace(catalog.TITLE.encode(), b"retail"), 2023)
    date = anchor(2023, 7, address=PREFIX + "2023-01-08-sbornik-tarifov_smb.xlsx")
    rows = catalog.extract(
        panel(2023, date + anchor(2023, 32) + '<a href="/">неизвестно</a>'), 2023
    )
    assert [r.get("skip") for r in rows[-3:]] == ["address", "dates", "caption"]
    with pytest.raises(ValueError):
        catalog.download(
            catalog.BASE
            + ".example.org"
            + PREFIX
            + "2023-01-08-sbornik-tarifov_smb.xlsx"
        )


def test_isolated_read_only_catalogue_request_filter():
    def allowed(url, method="GET", size=0, kind="fetch", navigation=False):
        return catalog.archive_request(
            SimpleNamespace(
                url=url,
                method=method,
                post_data_buffer=b"." * size,
                resource_type=kind,
                is_navigation_request=lambda: navigation,
            )
        )

    init = catalog.BASE + "/getProjectInfo"
    assert allowed(catalog.INDEX, navigation=True) and allowed(init, "POST", 50)
    assert not allowed(init, "POST", 4000) and not allowed(init, "POST", 5, "script")
    assert not allowed(init, "PUT") and not allowed(init + "?redirect=x", "POST")
    assert not allowed(catalog.BASE + "/login", navigation=True) and not allowed(
        catalog.INDEX, "POST"
    )
    assert not allowed("https://www.vtb.ru@other.invalid/")
    assert not allowed("http://www.vtb.ru/") and not allowed(
        catalog.INDEX, kind="websocket"
    )
