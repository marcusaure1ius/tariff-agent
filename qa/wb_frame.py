"""Download only the frozen public archive, then report aggregate counts.

Do not log a filename, observation identity, document text, model output or
financial value. No retries or redirects. Never bridge a missing edition.
"""

import argparse
import json
import re
import time
from collections import Counter

import httpx

from app.browser import public
from qa import book_pool, editions, release, wb_catalog
from qa.news_pool import digest, dump, encoded, save
from qa.wb_catalog import require

MAX_PDF = 4_000_000
MAX_BYTES = 48_000_000
ERRORS = {"missing", "unavailable", "oversize", "redirect", "denied", "format"}
STOP = {"denied", "format", "redirect"}


def pdf(raw):
    return raw.startswith(b"%PDF-") and raw.rstrip().endswith(b"%%EOF")


def download(row):
    url = row["url"]
    name = wb_catalog.FAMILIES[row["series"]]
    require(
        url.startswith(wb_catalog.ORIGIN + "/documents/" + name)
        and re.fullmatch(r"https://wb-bank\.ru/documents/[a-z0-9_-]+\.pdf", url)
        and not row["prior"]
        and url.removeprefix(wb_catalog.ORIGIN) not in wb_catalog.EXPOSED
    )
    try:
        public(url)
        with httpx.Client(timeout=12, follow_redirects=False) as client:
            with client.stream("GET", url) as resp:
                if resp.is_redirect:
                    return "redirect", None
                if resp.status_code in (401, 403, 407, 429, 498):
                    return "denied", None
                if resp.status_code in (404, 410):
                    return "missing", None
                if resp.status_code != 200:
                    return "unavailable", None
                buf = bytearray()
                started = time.monotonic()
                for block in resp.iter_bytes(65536):
                    if time.monotonic() - started > 40:
                        return "unavailable", None
                    if len(buf) + len(block) > MAX_PDF:
                        return "oversize", None
                    buf.extend(block)
        if not pdf(buf):
            return "format", None
        return "saved", bytes(buf)
    except (ValueError, httpx.HTTPError, TimeoutError, OSError):
        return "unavailable", None


def next_step(row, used, halt):
    if row["prior"]:
        return "prior"
    if halt:
        return "halted"
    if used + MAX_PDF > MAX_BYTES:
        return "budget"
    return ""


def capture(path, expected):
    folder = book_pool.root(path)
    design = wb_catalog.read_plan(folder, expected)
    dest = folder / "originals"
    require(
        all(
            not p.exists() and not p.is_symlink()
            for p in (dest, folder / "capture.json")
        )
    )
    dest.mkdir(mode=0o700)
    started = book_pool.stamp()
    visits = []
    used = 0
    halt = False
    for row in design["entries"]:
        reason = next_step(row, used, halt)
        if reason:
            visits.append(dict(status=reason, row=digest(encoded(row))))
            continue
        time.sleep(1.5)
        status, raw = download(row)
        visit = dict(status=status, at=book_pool.stamp(), row=digest(encoded(row)))
        visits.append(visit)
        if status == "saved":
            require(pdf(raw) and len(raw) <= MAX_PDF)
            sha = digest(raw)
            save(dest / sha, raw)
            visit.update(digest=sha, size=len(raw))
            used += len(raw)
        else:
            require(status in ERRORS and raw is None)
            halt = status in STOP
    value = dict(
        version=2,
        design=expected,
        started=started,
        finished=book_pool.stamp(),
        visits=visits,
    )
    key = dump(folder / "capture.json", value)
    return dict(sha256=key, status=Counter(r["status"] for r in visits), bytes=used)


def read(folder, expected):
    folder = book_pool.root(folder)
    capture = book_pool.verified_json(folder, "capture.json", expected)
    require(
        type(capture) is dict
        and set(capture) == {"version", "design", "started", "finished", "visits"}
        and type(capture["version"]) is int
        and capture["version"] in (1, 2)
        and type(capture["visits"]) is list
    )
    design = wb_catalog.read_plan(folder, capture["design"])
    visit_start = book_pool.instant(capture["started"])
    finish = book_pool.instant(capture["finished"])
    require(book_pool.instant(design["sourceAt"]) <= visit_start <= finish)
    records = []
    used = 0
    halt = False
    names = set()
    last = visit_start
    for item, visit in zip(design["entries"], capture["visits"], strict=True):
        require(type(visit) is dict and type(visit.get("status")) is str)
        # The first capture binds by immutable list position. Subsequent
        # ones also bind the URL, series and caption to every response.
        if capture["version"] == 2:
            require(visit.get("row") == digest(encoded(item)))
            visit = {k: v for k, v in visit.items() if k != "row"}
        state = visit["status"]
        step = next_step(item, used, halt)
        record = dict(item, status=state)
        records.append(record)
        if step:
            require(visit == dict(status=step))
            continue
        require(state in ERRORS or state == "saved")
        require(type(visit.get("at")) is str)
        at = book_pool.instant(visit["at"])
        require(last <= at <= finish)
        last = at
        if state in ERRORS:
            require(set(visit) == {"status", "at"})
            halt = state in STOP
            continue
        require(state == "saved" and set(visit) == {"status", "digest", "size", "at"})
        key = visit["digest"]
        raw = editions.original(folder / "originals", key)
        require(
            pdf(raw)
            and type(visit["size"]) is int
            and 0 < len(raw) == visit["size"] <= MAX_PDF
        )
        used += len(raw)
        names.add(key)
        record.update(digest=key)
    originals = folder / "originals"
    require(not originals.is_symlink() and originals.is_dir())
    require({path.name for path in originals.iterdir()} == names)
    return records


def select(records, blocked):
    """Retain every row. No alternate URL or replacement for a failed observation."""
    seen = Counter(r["digest"] for r in records if r["status"] == "saved")
    for item in records:
        state = item["status"]
        reason = state
        if state == "saved":
            key = item["digest"]
            if key in blocked:
                reason = "tuning"
            elif seen[key] > 1:
                reason = "duplicate"
            else:
                reason = "pending"
        yield dict(item, decision=reason)


def chronology(rows):
    # A pair is a *question* about consecutive listed cutoffs. An actual
    # date of transition and even the presence of a change are unknown.
    for series in wb_catalog.FAMILIES:
        ordered = sorted(
            (x for x in rows if x["series"] == series), key=lambda x: x["cutoff"]
        )
        for before, after in zip(ordered, ordered[1:]):
            if before["decision"] == after["decision"] == "pending":
                yield dict(series=series, before=before["order"], after=after["order"])


def frame(folder, expected):
    blocked = release.known_editions()
    rows = list(select(read(folder, expected), blocked))
    pairs = list(chronology(rows))
    return dict(
        version=1,
        capture=expected,
        blocked=digest(book_pool.registry_bytes(blocked)),
        entries=rows,
        candidatePairs=pairs,
        eligible=False,
    )


def summary(report):
    entries = report["entries"]
    pending = [r for r in entries if r["decision"] == "pending"]
    return dict(
        population=len(entries),
        decisions=Counter(r["decision"] for r in entries),
        pending=Counter(r["series"] for r in pending),
        pairs=Counter(r["series"] for r in report["candidatePairs"]),
        eligible=False,
    )


def package(folder, expected):
    folder = book_pool.root(folder)
    report = frame(folder, expected)
    book_pool.pin_registry(folder, report)
    return dict(sha256=dump(folder / "frame.json", report), **summary(report))


def verify(folder, expected):
    folder = book_pool.root(folder)
    saved = book_pool.verified_json(folder, "frame.json", expected)
    registry = folder / book_pool.EXCLUSIONS
    require(
        not registry.is_symlink()
        and registry.is_file()
        and registry.stat().st_size <= 8_000_000
        and digest(registry.read_bytes()) == saved["blocked"]
    )
    rebuilt = book_pool.replay(folder, saved, select=frame)
    require(digest(encoded(rebuilt)) == expected)
    return rebuilt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("capture", "frame", "verify"))
    parser.add_argument("folder")
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    if args.action == "verify":
        report = summary(verify(args.folder, args.sha256))
    else:
        call = {"capture": capture, "frame": package}[args.action]
        report = call(args.folder, args.sha256)
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
