"""A bounded census of the bank's own dated listings, before any model or parser.

Archive entries are evidence of what was listed, not current offers. Never run
the candidate here. A file, a contiguous period and a confirmed change are
different units. Keep missing editions in the chronology.
"""

import argparse
import json
import os
import re
import time
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

import httpx
from bs4 import BeautifulSoup

from app import collect
from app.archive_reference import safe_list
from app.source_map import ARCHIVES
from qa import editions, quality, release
from qa.news_pool import compact, digest, dump, save

HOME = ARCHIVES["ubrr"][0]
HOST = "www.ubrr.ru"
BANK = "ubrr"
SERIES = "ubrr.rko.rub"
MAX_ENTRIES = 80
MAX_TOTAL = 180_000_000
MAX_INDEX = 3_000_000
FIRST = "Тарифы в рублях"
URL = re.compile(
    r"https://www\.ubrr\.ru/sites/default/files/(?:asset/|ue/)?"
    r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.(pdf|zip|7z)"
)
DATES = re.compile(
    r"(?:\.\s*)?(pdf|zip|7z) Тарифы в рублях с (\d\d\.\d\d\.20\d\d) по "
    r"(\d\d\.\d\d\.20\d\d)(?: Скачать \([^()\n]{1,100}\))?",
    re.I,
)
FORMATS = {"pdf": b"%PDF-", "zip": b"PK\x03\x04", "7z": b"7z\xbc\xaf\x27\x1c"}


def listing(raw):
    """The source order is retained. No generated links or inferred dates."""
    if not raw or len(raw) > MAX_INDEX:
        raise ValueError("Неверный размер каталога")
    doc = BeautifulSoup(raw.decode("utf-8"), "html.parser")
    result = []
    for link in doc.find_all("a"):
        title = compact(link.get_text(" ", strip=True))
        if FIRST.casefold() not in title.casefold():
            continue
        href = link.get("href", "")
        row = dict(position=len(result) + 1, caption=digest(title.encode()))
        result.append(row)
        if len(result) > MAX_ENTRIES:
            raise ValueError("Изменился размер архива. Проверьте состав источника")
        match = DATES.fullmatch(title)
        if not match:
            row["skip"] = "caption"
            continue
        try:
            first, last = (
                datetime.strptime(s, "%d.%m.%Y").date() for s in match.groups()[1:]
            )
            if first > last:
                raise ValueError
        except ValueError:
            row["skip"] = "dates"
            continue
        row.update(start=first.isoformat(), end=last.isoformat())
        if not re.fullmatch(
            r"(?:https://www\.ubrr\.ru)?/sites/default/files/[a-zA-Z0-9_./-]+", href
        ):
            row["skip"] = "link"
            continue
        url = urljoin(HOME, href)
        matched = URL.fullmatch(url)
        if not matched or ".." in href or "//" in href.removeprefix("https://"):
            row["skip"] = "link"
            continue
        if matched[1] != match[1].lower():
            row["skip"] = "caption"
            continue
        row.update(url=url, kind=matched[1])

    if not result:
        raise ValueError("Не найдена серия рублёвых тарифов")
    return result


def stamp():
    return datetime.now(UTC).isoformat(timespec="seconds")


def root(path):
    folder = Path(path).absolute()
    if folder != folder.resolve() or not folder.is_dir():
        raise ValueError("Нужен отдельный локальный каталог без ссылок")
    return folder


def capture(path):
    path = Path(path)
    if path.exists() or path.is_symlink() or path.absolute() != path.resolve():
        raise ValueError("Выберите новый каталог для независимого сбора")
    path.mkdir(parents=True, exist_ok=False, mode=0o700)
    path = root(path)
    started = stamp()
    raw, final = collect.fetch(HOME, [HOST])
    if final != HOME:
        raise ValueError("Изменился адрес реестра")
    rows = listing(raw)
    save(path / "index" / digest(raw), raw)
    plan = dict(
        version=1,
        series=SERIES,
        index=HOME,
        source=digest(raw),
        started=started,
        population="all",
        entries=rows,
    )
    design = dump(path / "design.json", plan)
    results = []
    total = 0
    for url, kind in dict.fromkeys(
        (r["url"], r["kind"]) for r in rows if "skip" not in r
    ):
        if total >= MAX_TOTAL:
            results.append(dict(url=url, at=stamp(), status="budget"))
            continue
        time.sleep(1)
        try:
            raw, final = collect.fetch(url, [HOST])
        except (ValueError, httpx.HTTPError, OSError, TimeoutError) as exc:
            error = str(exc)
            status = (
                error if re.fullmatch("HTTP [1-5][0-9][0-9]", error) else "unavailable"
            )
            results.append(dict(url=url, at=stamp(), status=status))
            continue
        result = dict(url=url, at=stamp())
        results.append(result)
        total += len(raw)
        if final != url:
            result.update(status="redirect")
        elif total > MAX_TOTAL:
            result.update(status="budget")
        elif not raw.startswith(FORMATS[kind]):
            result.update(status="format")
        else:
            sha = digest(raw)
            save(path / "originals" / sha, raw)
            result.update(status="saved", digest=sha, size=len(raw))
    manifest = dict(design=design, results=results, finished=stamp())
    return dump(path / "capture.json", manifest)


def verified_json(folder, name, expected):
    path = folder / name
    if not re.fullmatch(r"[a-f0-9]{64}", expected) or (
        path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_INDEX
    ):
        raise ValueError("Проверьте файл и его контрольную сумму")
    raw = path.read_bytes()
    if digest(raw) != expected:
        raise ValueError("Снимок изменился")
    return json.loads(raw, object_pairs_hook=quality.unique)


def instant(value):
    ts = datetime.fromisoformat(value)
    if ts.tzinfo is None:
        raise ValueError("Время получения без часового пояса")
    return ts


def read(folder, expected):
    folder = root(folder)
    batch = verified_json(folder, "capture.json", expected)
    design = verified_json(folder, "design.json", batch["design"])
    raw = editions.original(folder / "index", design["source"])
    if (
        design["index"] != HOME
        or design["series"] != SERIES
        or design["version"] != 1
        or design["population"] != "all"
        or design["entries"] != listing(raw)
    ):
        raise ValueError("Состав не совпал с реестром банка")
    requested = {
        entry["url"]: entry["kind"]
        for entry in design["entries"]
        if "skip" not in entry
    }
    if [v["url"] for v in batch["results"]] != list(requested):
        raise ValueError("Неверный порядок или состав запросов")
    moment = instant(design["started"])
    volume = 0
    for item in batch["results"]:
        if not moment <= instant(item["at"]) <= instant(batch["finished"]):
            raise ValueError("Нарушен порядок наблюдения")
        moment = instant(item["at"])
        if item["status"] == "saved":
            blob = editions.original(folder / "originals", item["digest"])
            volume += len(blob)
            if (
                len(blob) != item["size"]
                or volume > MAX_TOTAL
                or not blob.startswith(FORMATS[requested[item["url"]]])
            ):
                raise ValueError("Неверный размер или тип оригинала")
        elif not re.fullmatch(
            "HTTP [1-5][0-9][0-9]|unavailable|budget|format|redirect", item["status"]
        ) or set(item) != {"url", "at", "status"}:
            raise ValueError("Неверный результат получения")
    return design, {item["url"]: item for item in batch["results"]}


def timeline(entries):
    """List only neighbouring, unambiguous periods. A gap is not a change."""
    ordered = sorted(
        (r for r in entries if r.get("start")), key=lambda r: (r["start"], r["end"])
    )
    gaps = []
    conflicts = set()
    for i, row in enumerate(ordered):
        for older in ordered[:i]:
            if older["end"] >= row["start"]:
                conflicts.update([older["position"], row["position"]])
    previous = None
    pairs = []
    for row in ordered:
        if previous:
            if previous["end"] == date.max.isoformat():
                continue
            following = date.fromisoformat(previous["end"]) + timedelta(days=1)
            begin = date.fromisoformat(row["start"])
            if following < begin:
                gaps.append(
                    dict(
                        start=following.isoformat(),
                        end=(begin - timedelta(days=1)).isoformat(),
                    )
                )
            elif following == begin and {
                row["position"],
                previous["position"],
            }.isdisjoint(conflicts):
                pairs.append((previous["position"], row["position"]))
        if previous is None or row["end"] > previous["end"]:
            previous = row
    return gaps, sorted(conflicts), pairs


def bundle_members(raw):
    """Identify repeated originals across editions without reading PDF text."""
    try:
        with ZipFile(BytesIO(raw)) as archive:
            if not safe_list(archive, 12, 12_000_000, unicode_names=True):
                return []
            parts = []
            for item in archive.infolist():
                if item.is_dir():
                    continue
                if (
                    not item.filename.lower().endswith(".pdf")
                    or item.file_size > 5_000_000
                ):
                    return []
                payload = archive.read(item)
                if len(payload) != item.file_size or not payload.startswith(
                    FORMATS["pdf"]
                ):
                    return []
                parts.append(digest(payload))
            return parts
    except (
        BadZipFile,
        EOFError,
        ValueError,
        NotImplementedError,
        RuntimeError,
        ZlibError,
    ):
        return []


EXCLUSIONS = "blocked-at-intake.txt"


def registry_bytes(excluded):
    return "\n".join(sorted(excluded)).encode("ascii")


def pin_registry(folder, report):
    data = registry_bytes(release.known_editions())
    dest = root(folder) / EXCLUSIONS
    if digest(data) != report["blocked"] or dest.is_symlink():
        raise ValueError("Проверьте реестр исключений при отборе")
    save(dest, data)


def replay(folder, reference, *, select=None):
    """Always select again with current exclusions, even when the archive is old."""
    actual = (select or frame)(folder, reference["capture"])
    if actual["blocked"] == reference["blocked"]:
        return actual
    path = root(folder) / EXCLUSIONS
    if (
        path.is_symlink()
        or not path.is_file()
        or not 0 < path.stat().st_size <= 8_000_000
    ):
        raise ValueError("Нужен исходный реестр исключений")
    raw = path.read_bytes()
    old = set(raw.decode("ascii").splitlines())
    current = release.known_editions()
    if (
        not old
        or digest(raw) != reference["blocked"]
        or registry_bytes(old) != raw
        or not old < current
        or digest(registry_bytes(current)) != actual["blocked"]
    ):
        raise ValueError("Изменился исходный реестр исключений")
    # The caller compares the entire regenerated frame with the pinned hash.
    # If even one new exclusion affects this series, that comparison must fail.
    return {**actual, "blocked": reference["blocked"]}


def prepare_observations(bank, entries, neighbours):
    pending = {}
    cases = []
    for row in entries:
        if row["review"] == "pending":
            ref = quality.Source(
                url=row["url"],
                digest=row["digest"],
                format="document",
                locator="*",
                region="",
                segment="",
                observed=instant(row["at"]).date(),
            )
            pending[row["position"]] = ref
            cases.append(("terms", [ref]))
    for i, j in neighbours:
        if i in pending and j in pending and pending[i].observed <= pending[j].observed:
            cases.append(("pair", [pending[i], pending[j]]))
    # A single series is never counted as this many independent successes.
    # Do not provide package names, observed prices or dates of effect to a model.
    observations = []
    for kind, materials in cases:
        key = digest((".".join(ref.digest for ref in materials)).encode())
        obs = quality.Observation(
            id=key, bank=bank, product="rko", kind=kind, materials=materials
        )
        observations.append(obs.model_dump(mode="json"))
    return observations, len(pending)


def frame(folder, expected):
    design, visits = read(folder, expected)
    excluded = release.known_editions()
    entries = []
    for source in design["entries"]:
        if "skip" in source:
            entries.append(source)
        else:
            entries.append({**source, **visits[source["url"]]})
    counts = Counter(r["digest"] for r in entries if "digest" in r)
    assets = Counter()
    packages = {}
    for row in entries:
        if "digest" not in row:
            continue
        sha = row["digest"]
        if row.get("kind") == "pdf":
            assets[sha] += 1
        if row.get("kind") == "zip":
            if sha not in packages:
                packages[sha] = bundle_members(
                    editions.original(folder / "originals", sha)
                )
            row["members"] = packages[sha]
            assets.update(row["members"])
    gaps, conflicts, neighbours = timeline(entries)
    for row in entries:
        if "digest" not in row:
            row["review"] = "unresolved"
        elif row["digest"] in excluded or excluded.intersection(row.get("members", ())):
            row["review"] = "tuning"
        elif counts[row["digest"]] > 1 or assets[row["digest"]] > 1:
            row["review"] = "duplicate"
        elif row["position"] in conflicts:
            row["review"] = "overlap"
        elif row["kind"] != "pdf":
            row["review"] = "bundle"
        else:
            row["review"] = "pending"
    observations, terms = prepare_observations(BANK, entries, neighbours)
    stats = dict(
        listed=len(entries),
        requests=len(visits),
        saved=sum(v["status"] == "saved" for v in visits.values()),
        unique=len(counts),
        memberFiles=sum(map(len, packages.values())),
        identifiablePDFs=len(assets),
        repeatedPDFs=sum(count > 1 for count in assets.values()),
        formats=dict(Counter(r.get("kind", "unknown") for r in entries)),
        states=dict(Counter(r["review"] for r in entries)),
        missingPeriods=len(gaps),
        neighbours=len(neighbours),
        terms=terms,
        pairs=len(observations) - terms,
        expertVerified=0,
    )
    contents = dict(
        series=SERIES,
        eligible=False,
        split="intake",
        method=1,
        capture=expected,
        stats=stats,
        registry=design["source"],
        started=design["started"],
        blocked=digest(registry_bytes(excluded)),
        entries=entries,
        gaps=gaps,
        overlap=conflicts,
        neighbours=neighbours,
        observations=observations,
    )
    return contents


def main():
    cmd = argparse.ArgumentParser(description=__doc__)
    cmd.add_argument("action", choices=["capture", "frame"])
    cmd.add_argument("folder", type=Path)
    cmd.add_argument("--sha256")
    args = cmd.parse_args()
    os.umask(0o077)
    if args.action == "capture":
        if args.sha256:
            cmd.error("Для нового снимка нельзя указать прежнюю сумму")
        print(capture(args.folder))
    else:
        if not args.sha256:
            cmd.error("Сначала зафиксируйте сумму capture.json")
        report = frame(args.folder, args.sha256)
        from qa.book_view import render

        pin_registry(args.folder, report)
        sha = dump(args.folder / "frame.json", report)
        save(args.folder / "index.html", render(report).encode())
        print(
            json.dumps(
                dict(sha256=sha, eligible=False, **report["stats"]), ensure_ascii=False
            )
        )


if __name__ == "__main__":
    main()
