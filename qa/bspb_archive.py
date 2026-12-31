"""Blind intake of public historical business tariffs of Bank Saint Petersburg.

The caption is an index label, never an effective date. Only a snapshot from
the bank can supply file URLs. No text, prices or model labels are read.
"""

import argparse
import json
import os
import re
import shutil
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import httpx
from bs4 import BeautifulSoup

from app import bank_tls, bspb_rules, collect
from qa import book_pool, editions, quality, release
from qa.news_pool import compact, digest, dump, encoded, save

INDEX = bspb_rules.REGISTER + "/archive"
OBJECT = "https://s3.ru-msk.k2.cloud/bucket-cms-prod/"
MEDIA = "https://bspb.ru/media/"
FILE = re.compile(r"[0-9a-zA-Z_-]{1,140}_[0-9a-f]{10}\.(zip|7z|xlsx)")
MAGIC = {"zip": b"PK\x03\x04", "xlsx": b"PK\x03\x04", "7z": b"7z\xbc\xaf\x27\x1c"}
MAX_FILE = min(collect.MAX_BYTES, 16_000_000)
MAX_TOTAL = 160_000_000


def require(ok):
    if not ok:
        raise ValueError("Не удалось сверить архив тарифов РКО с каталогом банка")


def file_type(link):
    require(isinstance(link, str))
    base = next((prefix for prefix in (OBJECT, MEDIA) if link.startswith(prefix)), None)
    match = base and FILE.fullmatch(link[len(base) :])
    require(match)
    return match[1]


def cue(url, caption):
    """Flag a possible conflict, without guessing the year of a short label."""
    name = url.rsplit("/", 1)[-1].rsplit("_", 1)[0]
    tokens = re.findall(r"\d+", name)
    # Compare unambiguous years only. Names with two-digit years can follow
    # either ordering, so they remain unresolved until the document is read.
    years = [token for token in tokens if re.fullmatch(r"20[0-9]{2}", token)]
    if len(tokens) == 1 and len(tokens[0]) == 8:
        years = [
            token for token in (tokens[0][:4], tokens[0][-4:]) if token.startswith("20")
        ]
    if len(years) != 1:
        return "unknown"
    return "same_year" if years[0] == caption[:4] else "check_year"


def listing(raw):
    require(0 < len(raw) <= 3_000_000)
    soup = BeautifulSoup(raw, "html.parser")
    (script,) = soup.select('script#__NEXT_DATA__[type="application/json"]')
    content = json.loads(script.string, object_pairs_hook=quality.unique)
    collection = content["props"]["pageProps"]["collectionData"]
    require(
        collection.get("status") == "published"
        and "https://www.bspb.ru/" + collection["slug"] == INDEX
    )
    rows = []
    seen = set()

    def add(caption, link):
        require(caption not in seen)
        seen.add(caption)
        rows.append(
            dict(
                caption=caption,
                url=link,
                format=file_type(link),
                check=cue(link, caption),
            )
        )

    for part in collection["contentSections"]:
        require(not part.get("isHidden"))
        if part["__component"] == "sections.rich-text":
            node = BeautifulSoup(part["content"], "html.parser")
            (title,) = node.select("h1")
            match = re.fullmatch(
                r"Архив тарифов за (20[0-9]{2}) год", compact(title.get_text())
            )
            require(match and len(node.select("a")) > 0)
            for a in node.select("a"):
                text = compact(a.get_text())
                require(
                    re.fullmatch(r"\d\d\.\d\d\.\d{4}", text) and text.endswith(match[1])
                )
                add(datetime.strptime(text, "%d.%m.%Y").date().isoformat(), a["href"])
        else:
            require(
                part["__component"] == "sections.document-list-section" and part["list"]
            )
            for row in part["list"]:
                match = re.fullmatch(
                    r"Тарифы за (20[0-9]{2}) год", compact(row["label"])
                )
                require(
                    match
                    and row.get("status") == "ACTIVE"
                    and not row.get("url")
                    and row["file"]["ext"] == ".zip"
                )
                link = row["file"]["url"]
                require(file_type(link) == "zip")
                add(match[1], link)
    require(0 < len(rows) <= 140)
    # The responsive page repeats links. The browser-facing set must agree
    # with the data island before we accept a single download target.
    rendered = set()
    for a in soup.select("a[href]"):
        link = a["href"]
        if link.startswith("/media/"):
            link = "https://bspb.ru" + link
        if link.startswith((MEDIA, OBJECT)) or re.search(
            r"\.(zip|7z|xlsx)(?:[?#]|$)", link, re.I
        ):
            rendered.add(link)
    require(rendered == {row["url"] for row in rows})
    return rows


def plan(raw, observed):
    book_pool.instant(observed)
    rows = listing(raw)
    return dict(
        version=1,
        scope="bspb.business.archived",
        eligible=False,
        url=INDEX,
        index=digest(raw),
        observed=observed,
        blocked=digest(book_pool.registry_bytes(release.known_editions())),
        maxFile=MAX_FILE,
        maxTotal=MAX_TOTAL,
        entries=rows,
    )


def freeze(path):
    folder = Path(path).absolute()
    require(
        folder.resolve() == folder and not folder.exists() and not folder.is_symlink()
    )
    raw, final = collect.fetch(INDEX, ["www.bspb.ru"])
    require(final == INDEX)
    spec = plan(raw, book_pool.stamp())
    folder.mkdir(mode=0o700, parents=True)
    save(folder / "index" / spec["index"], raw)
    book_pool.pin_registry(folder, spec)
    return dump(folder / "design.json", spec)


def verify(path, expected):
    folder = book_pool.root(path)
    spec = book_pool.verified_json(folder, "design.json", expected)
    raw = editions.original(folder / "index", spec["index"])
    require(encoded(spec) == encoded(plan(raw, spec["observed"])))
    blocked = folder / book_pool.EXCLUSIONS
    require(
        not blocked.is_symlink()
        and blocked.is_file()
        and blocked.stat().st_size < 10_000_000
    )
    require(digest(blocked.read_bytes()) == spec["blocked"])
    return spec


def download(link):
    kind = file_type(link)
    try:
        collect.public(link)
        start = time.monotonic()
        with httpx.Client(
            verify=bank_tls.context(False),
            timeout=12,
            trust_env=False,
            follow_redirects=False,
        ) as client:
            with client.stream(
                "GET", link, headers={"Accept-Encoding": "identity"}
            ) as res:
                if res.status_code in (401, 403, 429):
                    return "denied", None
                if res.is_redirect:
                    return "redirect", None
                if res.status_code != 200:
                    return "unavailable", None
                if res.headers.get("Content-Encoding", "identity") != "identity":
                    return "format", None
                data = bytearray()
                for block in res.iter_raw(65536):
                    if (
                        len(data) + len(block) > MAX_FILE
                        or time.monotonic() - start > 40
                    ):
                        return "limit", None
                    data.extend(block)
                if not data.startswith(MAGIC[kind]):
                    return "format", None
                return "saved", bytes(data)
    except (ValueError, OSError, TimeoutError, httpx.HTTPError):
        return "unavailable", None


def links(spec):
    return list(dict.fromkeys(row["url"] for row in spec["entries"]))


def capture(path, expected):
    folder = book_pool.root(path)
    spec = verify(folder, expected)
    targets = links(spec)
    for name in ("originals", "attempts", "capture.json"):
        require(not (folder / name).exists() and not (folder / name).is_symlink())
    (folder / "attempts").mkdir(mode=0o700)
    visits = []
    stopped = False
    size = 0
    for i, link in enumerate(targets, 1):
        if stopped:
            status, raw = "deferred", None
        elif (
            size + MAX_FILE > MAX_TOTAL or shutil.disk_usage(folder).free < 3 * 1024**3
        ):
            status, raw = "budget", None
        else:
            time.sleep(1.5)
            status, raw = download(link)
            if status in ("denied", "format", "limit"):
                stopped = True
        row = dict(url=link, at=book_pool.stamp(), status=status)
        if raw:
            size += len(raw)
            sha = digest(raw)
            save(folder / "originals" / sha, raw)
            row.update(digest=sha, size=len(raw))
        dump(folder / "attempts" / f"{i:03d}.json", row)
        visits.append(row)
        if i % 10 == 0:
            print(i, len(targets), size, status, flush=True)
    return dump(
        folder / "capture.json",
        dict(design=expected, results=visits, finished=book_pool.stamp()),
    )


def summary(spec):
    entries = spec["entries"]
    return dict(
        eligible=False,
        rows=len(entries),
        unique=len(links(spec)),
        formats=dict(Counter(r["format"] for r in entries)),
        yearCheck=dict(Counter(r["check"] for r in entries)),
        years=dict(Counter(r["caption"][:4] for r in entries)),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("freeze", "verify", "capture"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--sha256")
    args = parser.parse_args()
    os.umask(0o077)
    if args.action == "freeze":
        if args.sha256:
            parser.error("Укажите новую папку без контрольной суммы")
        args.sha256 = freeze(args.folder)
    elif not args.sha256:
        parser.error("Нужна контрольная сумма")
    if args.action == "capture":
        report = dict(capture=capture(args.folder, args.sha256))
    else:
        report = dict(design=args.sha256, **summary(verify(args.folder, args.sha256)))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
