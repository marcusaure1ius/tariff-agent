"""Verify a pinned BSPB archive and count workbook identities without reading cells."""

import argparse
import json
import re
import unicodedata
from collections import Counter, defaultdict
from io import BytesIO
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

from app.archive_reference import _safe_name, safe_list
from qa import book_pool, editions, release
from qa import bspb_archive as archive
from qa.news_pool import digest, dump, encoded

MAX_PARTS = 150
MAX_EXPANDED = 32_000_000
MAX_MEMBER = 8_000_000
HEADER = b"PK\x03\x04"
ALLOWED = {
    "saved",
    "denied",
    "redirect",
    "unavailable",
    "format",
    "limit",
    "deferred",
    "budget",
}


def workbook(data, kind):
    # Only record container signatures, never read a sheet or evaluate formulae.
    if kind == "xls":
        return data.startswith(bytes.fromhex("d0cf11e0a1b11ae1"))
    if kind != "xlsx" or not data.startswith(HEADER):
        return False
    with ZipFile(BytesIO(data)) as book:
        return (
            safe_list(book, 600, 64_000_000, unicode_names=True)
            and "[Content_Types].xml" in book.namelist()
            and "xl/workbook.xml" in book.namelist()
            and any(
                re.fullmatch(r"xl/worksheets/sheet[0-9]+\.xml", k)
                for k in book.namelist()
            )
        )


def zip_parts(raw):
    with ZipFile(BytesIO(raw)) as z:
        archive.require(safe_list(z, MAX_PARTS, MAX_EXPANDED, unicode_names=True))
        for item in z.infolist():
            if item.is_dir():
                continue
            archive.require(0 < item.file_size <= MAX_MEMBER)
            data = z.read(item)
            archive.require(len(data) == item.file_size)
            yield item.filename, data


def seven_parts(raw):
    # Optional QA-only dependency. No file is extracted to a path from the archive.
    try:
        import libarchive
        from libarchive.exception import ArchiveError
    except (ImportError, OSError):
        raise RuntimeError(
            "Для сверки 7z установите libarchive-c 5.3 и системную libarchive"
        ) from None
    try:
        seen = set()
        total = 0
        with libarchive.memory_reader(raw, format_name="7zip", filter_name="none") as z:
            for item in z:
                archive.require(
                    len(seen) < MAX_PARTS and isinstance(item.pathname, str)
                )
                name = unicodedata.normalize("NFC", item.pathname)
                archive.require(
                    _safe_name(name)
                    and name.casefold() not in seen
                    and not item.linkpath
                )
                seen.add(name.casefold())
                if item.isdir:
                    continue
                archive.require(
                    item.isreg
                    and type(item.size) is int
                    and 0 < item.size <= MAX_MEMBER
                )
                total += item.size
                archive.require(total <= MAX_EXPANDED)
                data = bytearray()
                for chunk in item.get_blocks():
                    archive.require(len(data) + len(chunk) <= item.size)
                    data.extend(chunk)
                archive.require(len(data) == item.size)
                yield name, bytes(data)
    except ArchiveError:
        raise ValueError("Не удалось прочитать контейнер 7z") from None


def parts(raw, kind):
    if kind == "xlsx":
        yield "xlsx", raw
        return
    reader = zip_parts if kind == "zip" else seven_parts
    for name, entry in reader(raw):
        yield name.rpartition(".")[-1].casefold(), entry


def members(raw, kind):
    found = []
    try:
        for fmt, content in parts(raw, kind):
            if workbook(content, fmt):
                found.append(dict(kind=fmt, digest=digest(content), size=len(content)))
            else:
                found.append(dict(kind="unsupported"))
        return found
    except (
        ValueError,
        BadZipFile,
        EOFError,
        NotImplementedError,
        ZlibError,
        OverflowError,
        OSError,
    ):
        return []


def read(folder, expected):
    folder = book_pool.root(folder)
    snapshot = book_pool.verified_json(folder, "capture.json", expected)
    spec = archive.verify(folder, snapshot["design"])
    targets = archive.links(spec)
    rows = snapshot["results"]
    archive.require(len(targets) == len(rows))
    previous = book_pool.instant(spec["observed"])
    stopped = False
    size = 0
    for i, (link, row) in enumerate(zip(targets, rows, strict=True), 1):
        stamp = book_pool.instant(row["at"])
        archive.require(
            link == row["url"] and previous <= stamp and row["status"] in ALLOWED
        )
        previous = stamp
        archive.require((row["status"] == "deferred") == stopped)
        if row["status"] in ("denied", "format", "limit"):
            stopped = True
        f = folder / "attempts" / f"{i:03d}.json"
        archive.require(
            f.is_file()
            and f.resolve() == f
            and f.stat().st_size < 8192
            and f.read_bytes() == encoded(row)
        )
        fields = {"url", "at", "status"}
        if row["status"] == "saved":
            fields.update({"size", "digest"})
            raw = editions.original(folder / "originals", row["digest"])
            archive.require(
                type(row["size"]) is int
                and len(raw) == row["size"] <= archive.MAX_FILE
                and raw.startswith(archive.MAGIC[archive.file_type(link)])
            )
            size += len(raw)
            archive.require(size <= archive.MAX_TOTAL)
        archive.require(set(row) == fields)
    archive.require(previous <= book_pool.instant(snapshot["finished"]))
    return spec, dict(zip(targets, rows, strict=True))


def group_editions(records):
    # Keep workbooks in a dated bundle together for sampling. Different
    # publication dates may also share an identical workbook. Group them
    # transitively before assigning any observation to a reviewer.
    graph = defaultdict(set)
    lookup = {}
    for row in records:
        ids = {m["digest"] for m in row["members"] if m.get("digest")}
        if not ids:
            continue
        key = row["caption"]
        for sha in ids:
            other = lookup.setdefault(sha, key)
            graph[key].add(other)
            graph[other].add(key)
    groups = {}
    for start in sorted(graph):
        if start in groups:
            continue
        pending = [start]
        while pending:
            key = pending.pop()
            if key not in groups:
                groups[key] = start
                pending.extend(graph[key])
    for row in records:
        row["group"] = groups.get(row["caption"])
    return len(set(groups.values()))


def frame(path, expected):
    folder = book_pool.root(path)
    spec, visits = read(folder, expected)
    blocked = release.known_editions()
    records = []
    candidates = set()
    observed = set()
    summary = Counter()
    years = defaultdict(Counter)
    repeats = Counter()
    seen_containers = set()
    for index in spec["entries"]:
        visit = visits[index["url"]]
        event = dict(
            caption=index["caption"],
            yearCheck=index["check"],
            format=index["format"],
            status=visit["status"],
            members=[],
        )
        records.append(event)
        if visit["status"] == "saved":
            key = visit["digest"]
            event["container"] = key
            raw = editions.original(folder / "originals", key)
            attached = members(raw, index["format"])
            seen_containers.add(key)
            event["members"] = attached
            if not attached:
                event["status"] = "unreadable"
            elif any("digest" not in item for item in attached):
                event["status"] = "incomplete"
            else:
                event["status"] = "indexed"
            for item in attached:
                if "digest" not in item:
                    continue
                sha = item["digest"]
                observed.add(sha)
                repeats[sha] += 1
                item["overlap"] = sha in blocked or key in blocked
                if not item["overlap"]:
                    candidates.add(sha)
        summary[event["status"]] += 1
        years[event["caption"][:4]][event["status"]] += 1
    # A member already seen in a blocked archive cannot be restored through a mirror.
    blocked_inside = {
        part["digest"]
        for row in records
        for part in row["members"]
        if part.get("overlap")
    }
    candidates -= blocked_inside
    for row in records:
        for member in row["members"]:
            if member.get("digest") in blocked_inside:
                member["overlap"] = True
    groups = group_editions(records)
    return dict(
        version=1,
        split="intake",
        eligible=False,
        capture=expected,
        design=digest(encoded(spec)),
        blocked=spec["blocked"],
        entries=records,
        summary=dict(
            rows=len(records),
            visits=len(visits),
            status=dict(summary),
            containers=len(seen_containers),
            intakeGroups=groups,
            workbooks=sum(repeats.values()),
            unique=len(observed),
            duplicates=sum(repeats.values()) - len(observed),
            overlapping=len(observed - candidates),
            pending=len(candidates),
            years={k: dict(v) for k, v in years.items()},
        ),
    )


def package(path, expected):
    folder = book_pool.root(path)
    data = frame(folder, expected)
    return dict(
        frame=dump(folder / "frame.json", data), eligible=False, **data["summary"]
    )


def verify(path, expected):
    folder = book_pool.root(path)
    raw = book_pool.verified_json(folder, "frame.json", expected)
    rebuilt = frame(folder, raw["capture"])
    archive.require(encoded(raw) == encoded(rebuilt))
    return rebuilt


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("frame", "verify"))
    p.add_argument("folder")
    p.add_argument("--sha256", required=True)
    args = p.parse_args()
    result = (
        package(args.folder, args.sha256)
        if args.action == "frame"
        else dict(
            frame=args.sha256,
            eligible=False,
            **verify(args.folder, args.sha256)["summary"],
        )
    )
    print(json.dumps(result, sort_keys=True))
