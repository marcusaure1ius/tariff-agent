"""Only generated catalogue metadata and dummy payloads. No bank or candidate."""

import json

import pytest

from qa import bspb_archive as archive

NEW = archive.OBJECT + "01_02_2022_abcdef0123.zip"
YEAR = archive.OBJECT + "rko_2020_abcdef0123.zip"
PAGE = archive.MEDIA + "01_01_2023_1234567890.7z"


def body(links=(NEW, PAGE), *, rendered=None):
    markup = "<h1>Архив тарифов за 2023 год</h1>" + "".join(
        f'<p><a href="{link}">01.0{2 - i}.2023</a></p>' for i, link in enumerate(links)
    )
    data = dict(
        props=dict(
            pageProps=dict(
                collectionData=dict(
                    status="published",
                    slug="business/settlement-service/tariffs/archive",
                    contentSections=[
                        dict(
                            __component="sections.rich-text",
                            content=markup,
                            isHidden=False,
                        ),
                        dict(
                            __component="sections.document-list-section",
                            list=[
                                dict(
                                    label="Тарифы за 2020 год",
                                    url=None,
                                    status="ACTIVE",
                                    file=dict(url=YEAR, ext=".zip"),
                                )
                            ],
                        ),
                    ],
                )
            )
        )
    )
    urls = rendered if rendered is not None else (*links, YEAR)
    view = "".join(
        f'<a href="{url.replace(archive.MEDIA, "/media/")}">Открыть</a>' for url in urls
    )
    return (
        '<script id="__NEXT_DATA__" type="application/json">'
        + json.dumps(data, ensure_ascii=False)
        + "</script>"
        + view
        + view
    ).encode()


def freeze(folder, monkeypatch):
    monkeypatch.setattr(archive.collect, "fetch", lambda url, hosts: (body(), url))
    return archive.freeze(folder)


def test_duplicated_markup_and_monthly_vs_annual(tmp_path, monkeypatch):
    folder = tmp_path.resolve() / "batch"
    sha = freeze(folder, monkeypatch)
    spec = archive.verify(folder, sha)
    assert archive.links(spec) == [NEW, PAGE, YEAR]
    assert archive.summary(spec) == dict(
        eligible=False,
        rows=3,
        unique=3,
        formats=dict(zip=2, **{"7z": 1}),
        yearCheck=dict(check_year=1, same_year=2),
        years={"2020": 1, "2023": 2},
    )
    assert [row["caption"] for row in spec["entries"]] == [
        "2023-02-01",
        "2023-01-01",
        "2020",
    ]
    assert (
        archive.cue("https://example.org/20_05_1234567890.7z", "2022-05-20")
        == "unknown"
    )
    with pytest.raises(ValueError):
        archive.freeze(folder)
    (folder / "index" / spec["index"]).write_bytes(b"changed")
    with pytest.raises(ValueError):
        archive.verify(folder, sha)


@pytest.mark.parametrize(
    "url",
    [
        archive.OBJECT + "../j_abcdef0123.zip",
        archive.OBJECT + "j_abcdef0123.zip?other=x",
        archive.OBJECT + "j_abcdef0123.zip#first",
        archive.OBJECT + "j_abcdef0123.pdf",
        archive.OBJECT + "other/a_abcdef0123.zip",
        "http://bspb.ru/media/a_abcdef0123.zip",
        "https://example.org/a_abcdef0123.zip",
        "https://s3.ru-msk.k2.cloud/private/a_abcdef0123.zip",
        "https://other.bspb.ru/media/a_abcdef0123.zip",
    ],
)
def test_exact_object_scope_before_network(url, monkeypatch):
    monkeypatch.setattr(
        archive.collect, "public", lambda u: pytest.fail("untrusted request")
    )
    with pytest.raises(ValueError):
        archive.listing(body((url,)))
    with pytest.raises(ValueError):
        archive.download(url)


def test_untracked_or_hidden_catalogue_is_rejected():
    for raw in (
        body(rendered=[NEW, YEAR]),
        body(rendered=[NEW, PAGE, YEAR, "https://example.org/extra.zip"]),
        body().replace(b'"published"', b'"draft"'),
        body().replace(b'"isHidden": false', b'"isHidden": true'),
        body().replace(b"01.01.2023", b"01.02.2023"),
        body().replace(b"01.01.2023", b"01.01.2024"),
        body().replace(b"01.01.2023", b"31.02.2023"),
        body().replace(b'"status": "published"', b'"status":"a","status":"published"'),
    ):
        with pytest.raises(ValueError):
            archive.listing(raw)


@pytest.mark.parametrize("status", ["denied", "format", "limit"])
def test_halt_keeps_failed_position_and_following_entries(
    status, tmp_path, monkeypatch
):
    folder = tmp_path.resolve() / "batch"
    sha = freeze(folder, monkeypatch)
    monkeypatch.setattr(archive.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        archive.shutil,
        "disk_usage",
        lambda _: type("Stats", (), dict(free=8 * 1024**3)),
    )
    calls = []

    def fetch(url):
        calls.append(url)
        return (status, None) if url == PAGE else ("saved", b"PK\x03\x04file")

    monkeypatch.setattr(archive, "download", fetch)
    digest = archive.capture(folder, sha)
    data = archive.book_pool.verified_json(folder, "capture.json", digest)
    assert [row["status"] for row in data["results"]] == ["saved", status, "deferred"]
    assert calls == [NEW, PAGE]
    with pytest.raises(ValueError):
        archive.capture(folder, sha)


def test_capture_does_not_start_if_pinned_digests_or_index_change(
    tmp_path, monkeypatch
):
    folder = tmp_path.resolve() / "batch"
    sha = freeze(folder, monkeypatch)
    (folder / archive.book_pool.EXCLUSIONS).write_text("changed")
    with pytest.raises(ValueError):
        archive.capture(folder, sha)
    assert not (folder / "attempts").exists()


def test_same_attachment_has_one_archival_visit_but_both_lines():
    spec = archive.plan(body((NEW, NEW)), "2026-12-31T15:00:00+00:00")
    assert archive.links(spec) == [NEW, YEAR]
    assert len(spec["entries"]) == 3


def zip_data(files):
    from io import BytesIO
    from zipfile import ZipFile

    raw = BytesIO()
    with ZipFile(raw, "w") as z:
        for title, data in files.items():
            z.writestr(title, data)
    return raw.getvalue()


def workbook():
    return zip_data(
        {
            "xl/workbook.xml": b"no table data",
            "[Content_Types].xml": b"test",
            "xl/worksheets/sheet1.xml": b"<example/>",
        }
    )


def test_members_avoid_path_writes_or_duplicate_filenames(tmp_path, monkeypatch):
    from qa import bspb_edition_pool as pool

    wb = workbook()
    good = {"foo/a.xlsx": wb}
    result = pool.members(zip_data(good), "zip")
    assert result == [dict(kind="xlsx", digest=archive.digest(wb), size=len(wb))]
    for path in ("../bad.xlsx", "/absolute.xlsx", "foo/A.xlsx", "other\\bad.xlsx"):
        assert pool.members(zip_data(dict(good, **{path: wb})), "zip") == []
    assert pool.members(zip_data({"file.bin": b"dummy"}), "zip") == [
        dict(kind="unsupported")
    ]
    assert pool.members(b"PK\x03\x04not a zip", "zip") == []
    assert pool.members(wb, "xlsx") == result
    assert not list(tmp_path.iterdir())
    monkeypatch.setattr(pool, "MAX_MEMBER", 8)
    assert pool.members(zip_data(good), "zip") == []


def test_intake_grouping_joins_transitive_overlaps_and_tracks_missing():
    from qa import bspb_edition_pool as pool

    def data(key, parts):
        return dict(caption=key, members=[dict(digest=s) for s in parts])

    rows = [
        data("e", "xy"),
        data("c", "ab"),
        data("a", "bc"),
        data("b", "ce"),
        data("d", ""),
    ]
    assert pool.group_editions(rows) == 2
    assert [r["group"] for r in rows] == ["e", "a", "a", "a", None]


def test_container_in_tuning_excludes_its_repeated_table_everywhere(
    tmp_path, monkeypatch
):
    from qa import bspb_edition_pool as pool

    folder = tmp_path.resolve() / "bank"
    one = zip_data({"first.xlsx": workbook()})
    two = zip_data({"second.xlsx": workbook()})
    monkeypatch.setattr(
        archive.release, "known_editions", lambda: {archive.digest(one)}
    )
    sha = freeze(folder, monkeypatch)
    monkeypatch.setattr(archive.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        archive.shutil,
        "disk_usage",
        lambda _: type("Stats", (), dict(free=8 * 1024**3)),
    )
    monkeypatch.setattr(
        archive,
        "download",
        lambda u: (
            ("redirect", None) if u == PAGE else ("saved", one if u == NEW else two)
        ),
    )
    capture = archive.capture(folder, sha)
    result = pool.package(folder, capture)
    verified = pool.verify(folder, result["frame"])
    assert verified["eligible"] is False and result["eligible"] is False
    assert result["status"] == dict(indexed=2, redirect=1)
    assert (
        result["workbooks"] == 2 and result["duplicates"] == 1 and result["unique"] == 1
    )
    assert (
        result["intakeGroups"] == 1
        and result["overlapping"] == 1
        and result["pending"] == 0
    )
    assert all(
        item["overlap"] for row in verified["entries"] for item in row["members"]
    )
    assert "first.xlsx" not in json.dumps(verified)
    (folder / "attempts" / "001.json").write_text("{}")
    with pytest.raises(ValueError):
        pool.verify(folder, result["frame"])


def test_7z_reader_checks_actual_size_without_printing_names(monkeypatch):
    import sys
    from contextlib import nullcontext
    from types import SimpleNamespace

    from qa import bspb_edition_pool as pool

    data = workbook()
    obj = SimpleNamespace(
        pathname="test.xlsx",
        isdir=False,
        isreg=True,
        linkpath=None,
        size=len(data),
        get_blocks=lambda: [data],
    )

    def memory_reader(raw, format_name, filter_name):
        assert (format_name, filter_name) == ("7zip", "none")
        return nullcontext([obj])

    monkeypatch.setitem(
        sys.modules, "libarchive", SimpleNamespace(memory_reader=memory_reader)
    )
    monkeypatch.setitem(
        sys.modules, "libarchive.exception", SimpleNamespace(ArchiveError=RuntimeError)
    )
    assert pool.members(b"dummy", "7z")[0]["digest"] == archive.digest(data)
    for key, wrong in [
        ("pathname", "../invalid.xlsx"),
        ("linkpath", "symlink"),
        ("size", 1),
        ("size", len(data) + 1),
        ("isreg", False),
    ]:
        good = getattr(obj, key)
        setattr(obj, key, wrong)
        assert pool.members(b"dummy", "7z") == []
        setattr(obj, key, good)
