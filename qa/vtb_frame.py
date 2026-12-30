"""Verify the SME archive offline, retaining all gaps, skips and repeat links."""

import argparse
import json
import os
import re
from collections import Counter
from datetime import date
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

from app.archive_reference import safe_list
from qa import book_pool, book_view, editions, release
from qa import vtb_catalog as catalog
from qa.news_pool import digest, dump, encoded, save

STATUS = {
    "saved",
    "format",
    "denied",
    "unconfirmed",
    "unavailable",
    "deferred",
    "budget",
}


def spreadsheet(raw):
    """Check container integrity, without opening a sheet or evaluating cells."""
    try:
        with ZipFile(BytesIO(raw)) as z:
            if not safe_list(z, 280, 64 * 1024**2):
                return False
            names = set(z.namelist())
            return (
                {"[Content_Types].xml", "xl/workbook.xml"} <= names
                and any(
                    re.fullmatch(r"xl/worksheets/sheet[0-9]+\.xml", n) for n in names
                )
                and not any(
                    n.lower().endswith(("vbaproject.bin", ".exe")) for n in names
                )
                and z.testzip() is None
            )
    except (
        BadZipFile,
        EOFError,
        ValueError,
        NotImplementedError,
        RuntimeError,
        ZlibError,
    ):
        return False


def read(folder, expected):
    folder = book_pool.root(folder)
    log = book_pool.verified_json(folder, "capture.json", expected)
    if set(log) != {"design", "results", "finished"}:
        raise ValueError("Проверьте состав журнала")
    spec = catalog.verify(folder, log["design"])
    addresses = catalog.addresses(spec)
    attempts = book_pool.root(folder / "attempts")
    files = [f"{i + 1:03d}.json" for i in range(len(addresses))]
    if [r["url"] for r in log["results"]] != addresses or sorted(
        x.name for x in attempts.iterdir()
    ) != files:
        raise ValueError("Изменился порядок или набор адресов")

    previous = book_pool.instant(spec["panels"][-1]["observed"])
    end = book_pool.instant(log["finished"])
    total = 0
    stopped = False
    visits = {}
    for name, item in zip(files, log["results"], strict=True):
        book_pool.verified_json(attempts, name, digest(encoded(item)))
        now = book_pool.instant(item["at"])
        if not previous <= now <= end:
            raise ValueError("Нарушен порядок получения файлов")
        previous = now
        status = item["status"]
        fields = {"url", "at", "status"}
        if status == "saved":
            fields.update({"digest", "size"})
        if (
            status not in STATUS
            or stopped != (status == "deferred")
            or set(item) != fields
            or (
                not stopped
                and total + catalog.MAX_BYTES > catalog.MAX_TOTAL
                and status != "budget"
            )
        ):
            raise ValueError("Неверный статус или нарушена остановка запросов")
        if status == "denied":
            stopped = True
        if status == "saved":
            raw = editions.original(folder / "originals", item["digest"])
            if (
                type(item["size"]) is not int
                or len(raw) != item["size"]
                or len(raw) > catalog.MAX_BYTES
                or not raw.startswith(b"PK\x03\x04")
            ):
                raise ValueError("Не совпал тип или размер таблицы")
            total += len(raw)
            item = dict(item, containerOK=spreadsheet(raw))
        visits[item["url"]] = item
    return spec, visits


def chronology(entries):
    """Count repeated captions once. An open interval blocks later comparisons."""
    indexed = {}
    periods = []
    for row in entries:
        if "url" in row:
            label = (row["caption"], row["url"], row["start"], row["end"])
            if label in indexed:
                row.update(review="repeatLink", duplicateOf=indexed[label])
                continue
            indexed[label] = row["position"]
        if row.get("start"):
            periods.append({**row, "end": row["end"] or date.max.isoformat()})
    return book_pool.timeline(periods)


def frame(folder, expected):
    spec, visits = read(folder, expected)
    forbidden = release.known_editions()
    rows = [
        {**entry, **visits.get(entry.get("url"), {}), "kind": "xlsx"}
        for entry in spec["entries"]
    ]
    gaps, overlaps, neighbours = chronology(rows)
    counts = Counter(
        row["digest"] for row in rows if "digest" in row and "duplicateOf" not in row
    )
    for row in rows:
        if "duplicateOf" in row:
            continue
        if "digest" not in row:
            row["review"] = "unresolved"
        elif row["digest"] in forbidden:
            row["review"] = "tuning"
        elif not row["containerOK"]:
            row["review"] = "container"
        elif counts[row["digest"]] > 1:
            row["review"] = "duplicate"
        elif row["position"] in overlaps:
            row["review"] = "overlap"
        elif not row["end"]:
            row["review"] = "open"
        else:
            row["review"] = "pending"
    observations, terms = book_pool.prepare_observations("vtb", rows, neighbours)
    # Neighbours form chains sorted by effective date. The greedy count below
    # measures disjoint files, not independence across products or publishers.
    occupied = set()
    for obs in observations:
        if obs["kind"] == "pair":
            pair = {r["digest"] for r in obs["materials"]}
            if occupied.isdisjoint(pair):
                occupied.update(pair)
    stats = dict(
        listed=len(rows),
        requests=len(visits),
        saved=sum(r["status"] == "saved" for r in visits.values()),
        containers=sum(bool(r.get("containerOK")) for r in visits.values()),
        unique=len(counts),
        states=dict(Counter(r["review"] for r in rows)),
        missingPeriods=len(gaps),
        neighbours=len(neighbours),
        terms=terms,
        pairs=len(observations) - terms,
        disjointPairs=len(occupied) // 2,
        expertVerified=0,
    )
    return dict(
        series=spec["series"],
        eligible=False,
        split="intake",
        method=1,
        capture=expected,
        stats=stats,
        registry=spec["panels"],
        started=spec["panels"][0]["observed"],
        blocked=digest(book_pool.registry_bytes(forbidden)),
        entries=rows,
        gaps=gaps,
        overlap=overlaps,
        neighbours=neighbours,
        observations=observations,
    )


def verify(folder, expected):
    pinned = book_pool.verified_json(book_pool.root(folder), "frame.json", expected)
    result = book_pool.replay(folder, pinned, select=frame)
    if digest(encoded(result)) != expected:
        raise ValueError("Изменился состав отложенных редакций")
    return result


def main():
    cmd = argparse.ArgumentParser(description=__doc__)
    cmd.add_argument("action", choices=["frame", "verify"])
    cmd.add_argument("folder", type=Path)
    cmd.add_argument("--sha256", required=True)
    args = cmd.parse_args()
    os.umask(0o077)
    path = book_pool.root(args.folder)
    if args.action == "frame":
        report = frame(path, args.sha256)
        book_pool.pin_registry(path, report)
        sha = dump(path / "frame.json", report)
        save(path / "index.html", book_view.render(report).encode())
    else:
        sha = args.sha256
        report = verify(path, sha)
        index = path / "index.html"
        if (
            index.is_symlink()
            or not index.is_file()
            or index.read_bytes() != book_view.render(report).encode()
        ):
            raise ValueError("Локальная таблица отличается от результатов сверки")
    print(
        json.dumps(
            dict(sha256=sha, eligible=False, **report["stats"]), ensure_ascii=False
        )
    )


if __name__ == "__main__":
    main()
