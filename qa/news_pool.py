"""Freeze a local audit of public news listings independently of Market Watch.

Reads only the public press registry. No application database, search terms,
story scores or decisions. A snapshot is an intake frame, never an approval.
"""

import argparse
import hashlib
import io
import json
import os
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlsplit

import feedparser
from bs4 import BeautifulSoup

from app import collect
from app.source_map import BUSINESS_NEWS
from app.sources import FEEDS, PRESS

WINDOW = 24
MAX_ARTICLE = 7000
SBER_CONTROL = "3bcb86e4-3e28-4c18-a5f6-46826a5e9b31"
PRESS_PATH = re.compile(
    r"/(?:news|novosti(?:-banka)?|press|press-centr|press-center|releases?|novosti-banka|newsroom|article|blog)/",
    re.I,
)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def compact(value):
    return " ".join(value.replace("\x00", "").split())


def save(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Нужен обычный файл без ссылок")
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError("Изменился оригинал")
        return
    with path.open("xb") as stream:
        stream.write(raw)


def encoded(obj):
    return (
        json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
    ).encode()


def dump(path, obj):
    raw = encoded(obj)
    save(path, raw)
    return digest(raw)


def entries():
    for bank, url in sorted(PRESS.items()):
        for src in (url, *BUSINESS_NEWS.get(bank, ())):
            yield dict(bank=bank, url=src, kind="press")
    for name, url in sorted(FEEDS.items()):
        yield dict(bank=name, url=url, kind="rss")


def domain(url):
    return urlsplit(url).hostname.removeprefix("www.")


def safe_link(root, target):
    try:
        link = urldefrag(urljoin(root, target.strip()))[0]
        if len(link) > 4096 or re.search(r"[\s\x00-\x1f\\]", link):
            return ""
        # Public stories must be anchored on the same outlet. No implicit
        # http upgrades and no follow-up requests to discovered links.
        if link.rstrip("/") == root.rstrip("/") or not collect.trusted(
            link, [domain(root)]
        ):
            return ""
        if re.search(
            r"\.(pdf|docx?|xlsx?|zip|png|jpe?g|css|js)$", urlsplit(link).path, re.I
        ):
            return ""
        return link
    except (ValueError, AttributeError):
        return ""


def rss(raw, root):
    parsed = feedparser.parse(io.BytesIO(raw))
    if not parsed.entries:
        raise ValueError("В ленте нет записей")
    for item in parsed.entries:
        link = safe_link(root, item.get("link", ""))
        title = compact(item.get("title", ""))
        body = BeautifulSoup(item.get("summary", ""), "html.parser").get_text(
            " ", strip=True
        )
        if link and title:
            yield link, title, compact(body)


def cards(raw, root):
    soup = BeautifulSoup(raw.decode("utf-8", "replace"), "html.parser")
    for element in soup.select(
        'script,style,noscript,iframe,template,nav,footer,form,svg,[hidden],[aria-hidden="true"]'
    ):
        element.decompose()
    if re.search(
        "проверка браузера|access denied|подтвердите, что вы не робот|доступ ограничен|captcha",
        soup.get_text(" ", strip=True)[:450],
        re.I,
    ):
        raise ValueError("Страница ограничила доступ")
    container = soup.select_one("main,[role=main]") or soup
    for node in container.select("a[href]"):
        link = safe_link(root, node["href"])
        if not link:
            continue
        path = urlsplit(link).path
        module = domain(
            root
        ) == "delo.modulbank.ru" and "search-item__title" in node.get("class", [])
        if not (module or PRESS_PATH.search(path)) or re.search(
            r"/(?:page|tags?|category|rubric)/", path
        ):
            continue
        text = compact(node.get_text(" ", strip=True))
        if domain(root) == "tochka.com" and text.casefold() in {
            "подробнее",
            "читать",
            "читать далее",
        }:
            text = compact(node.parent.get_text(" ", strip=True))
        if len(text) < 22 or not re.search("[А-Яа-яЁё]{3}", text):
            continue
        heading = node.find(["h1", "h2", "h3", "h4", "h5", "h6"])
        title = compact(heading.get_text(" ", strip=True)) if heading else text
        if not title:
            continue
        yield link, title, compact(text.replace(title, "", 1)) if text != title else ""


def pull(row, folder):
    data = dict(row, at=datetime.now(UTC).isoformat(timespec="seconds"))
    try:
        blob, final = collect.fetch(row["url"], [domain(row["url"])])
        data.update(final=final, digest=digest(blob))
        save(folder / "listings" / data["digest"], blob)
        data["status"] = "ok"
    except Exception as e:
        data.update(status="error", error=collect.error_text(e))
    return data


def capture(folder):
    folder.mkdir(parents=True, exist_ok=False, mode=0o700)
    specs = list(entries())
    fingerprint = dump(
        folder / "design.json",
        dict(
            method=1,
            split="intake",
            window=WINDOW,
            scope="first distinct publisher cards per listing in document order",
            all=specs,
            exclusions=[
                "known calibration inputs",
                "duplicate URLs and exact text",
                "non-article links",
                "unreadable listings",
                "incomplete text above input limit",
            ],
            captured=datetime.now(UTC).isoformat(timespec="seconds"),
        ),
    )

    def group(host):
        result = []
        for row in specs:
            if domain(row["url"]) == host:
                if result:
                    time.sleep(1)
                result.append(pull(row, folder))
        return result

    hosts = sorted({domain(item["url"]) for item in specs})
    with ThreadPoolExecutor(max_workers=3) as pool:
        recorded = [r for group in pool.map(group, hosts) for r in group]
    proof = dump(folder / "listings.json", dict(design=fingerprint, results=recorded))
    print(len(recorded), dict(Counter(x["status"] for x in recorded)), proof)
    return proof


def frame(folder):
    data = json.loads((folder / "listings.json").read_bytes())
    design = (folder / "design.json").read_bytes()
    plan = json.loads(design)
    if (
        digest(design) != data["design"]
        or plan["window"] != WINDOW
        or plan["split"] != "intake"
        or plan["all"] != list(entries())
        or Counter((r["bank"], r["url"], r["kind"]) for r in data["results"])
        != Counter((r["bank"], r["url"], r["kind"]) for r in plan["all"])
    ):
        raise ValueError("Изменился план отбора или состав источников")
    tuning = set(
        json.loads(Path(__file__).with_name("tuning_digests.json").read_text())
    )
    items = []
    urls = set()
    signatures = set()
    report = []
    for entry in data["results"]:
        r = dict(
            bank=entry["bank"], url=entry["url"], status=entry["status"], selected=0
        )
        report.append(r)
        if r["status"] != "ok":
            continue
        if not re.fullmatch("[0-9a-f]{64}", entry["digest"]):
            raise ValueError("Неизвестная редакция")
        raw = (folder / "listings" / entry["digest"]).read_bytes()
        if digest(raw) != entry["digest"]:
            raise ValueError("Контрольная сумма страницы не совпала")
        if entry["digest"] in tuning:
            r["status"] = "tuning"
            continue
        found = {}
        try:
            extract = rss if entry["kind"] == "rss" else cards
            for url, title, body in extract(raw, entry["final"]):
                if url not in found:
                    found[url] = (title, body)
        except ValueError:
            r["status"] = "unreadable"
            continue
        r["sourceCount"] = len(found)
        r["window"] = min(len(found), WINDOW)
        if not found:
            r["status"] = "empty"
            continue
        skip = Counter()
        for pos, (url, (title, body)) in enumerate(list(found.items())[:WINDOW], 1):
            article = (title + "\n" + body).encode()
            sha = digest(article)
            signature = digest(
                re.sub(r"[\W_]+", "", title.casefold().replace("ё", "е")).encode()
            )
            if SBER_CONTROL in url or sha in tuning:
                skip["tuning"] += 1
            elif url in urls or signature in signatures:
                skip["duplicate"] += 1
            elif len(title) + len(body) > MAX_ARTICLE:
                skip["limit"] += 1
            else:
                save(folder / "originals" / sha, article)
                items.append(
                    dict(
                        id="press-" + sha,
                        source=entry["digest"],
                        position=pos,
                        bank=entry["bank"],
                        kind=entry["kind"],
                        url=url,
                        observed=entry["at"][:10],
                        digest=sha,
                        cluster="story-" + signature,
                    )
                )
                r["selected"] += 1
                urls.add(url)
                signatures.add(signature)
        r["excluded"] = dict(skip)
    if not items:
        raise ValueError("Нет карточек для разметки")
    result = dict(
        version=1,
        split="intake",
        eligible=False,
        items=items,
        report=report,
        listings=digest((folder / "listings.json").read_bytes()),
    )
    stamp = dump(folder / "frame.json", result)
    print(
        stamp,
        len(items),
        dict(Counter(x["status"] for x in report)),
        dict(Counter(x["kind"] for x in items)),
    )
    return result


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["capture", "frame"])
    p.add_argument("folder", type=Path)
    args = p.parse_args()
    (capture if args.mode == "capture" else frame)(args.folder)


if __name__ == "__main__":
    main()
