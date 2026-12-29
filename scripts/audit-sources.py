"""Independent discovery snapshot. It never reads production predictions or secrets."""

import argparse
import hashlib
import json
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from app import collect, documents
from app.browser import valid_url
from app.source_map import (
    ARCHIVES,
    BOOK_INDEX,
    BUSINESS_NEWS,
    PLACEMENT_FILES,
    PLACEMENT_PAGES,
    PLACEMENTS,
)
from app.sources import BANKS, DIRECT, EXTRA, PRESS

NEWS_EXAMPLE = "https://www.sberbank.ru/ru/s_m_business/news/article?blockID=0112&lang=ru&newsID=3bcb86e4-3e28-4c18-a5f6-46826a5e9b31&regionID=77&type=NEWS"

KEYS = {
    "rko": "обслуживан|расч[её]тн.{0,3} сч[её]т|тариф|комисси|плат[её]ж|рко",
    "savings": "накопительн|неснижаем|процент.{0,30}остат",
    "deposit": "депозит|срочн.{0,3} вклад",
    "overnight": "овернайт|overnight|на одну ночь",
    "tax": "налогов.{0,4} копил|копил.{0,100}налог",
    "news": "новост|изменени|сообщени",
    "archive": "архив|тариф|ставк|действовал|действу(ет|ют) с|редакци",
}


def candidates():
    for bank, (_, urls) in BANKS.items():
        yield bank, "rko", urls[0]
    for bank, url in BOOK_INDEX.items():
        if url != BANKS[bank][1][0]:
            yield bank, "rko", url
    for bank, url in DIRECT.items():
        yield bank, "rko", url
    for bank, urls in PLACEMENTS.items():
        for name, url in urls.items():
            yield bank, name, url
    for bank, urls in PLACEMENT_PAGES.items():
        for url, directions in urls.items():
            for name in directions:
                yield bank, name, url
    for bank, urls in PLACEMENT_FILES.items():
        for url, (_, directions) in urls.items():
            for name in directions:
                yield bank, name, url
    for bank, urls in ARCHIVES.items():
        for url in urls:
            yield bank, "archive", url
    for bank, url in PRESS.items():
        yield bank, "news", url
    for bank, urls in BUSINESS_NEWS.items():
        for url in urls:
            yield bank, "news", url
    yield "sber", "news", NEWS_EXAMPLE


def inspect(blob, url):
    if blob.startswith((b"%PDF", b"PK", b"\xd0\xcf")):
        kind, pages = documents.read_file(blob)
        return kind, "\n".join(pages.values()), []
    soup = BeautifulSoup(blob, "html.parser")
    refs = []
    for a in soup.select("a[href]"):
        target = urljoin(url, a["href"]).split("#")[0]
        if not valid_url(target):
            continue
        caption = " ".join(a.stripped_strings)
        if re.search(
            "архив|тариф|ставк|действовал|действу(ет|ют) с|редакци|услови|овернайт|депозит|копил",
            caption,
            re.I,
        ):
            refs.append([target, caption[:200]])
    for tag in soup.select("script,style,noscript,template"):
        tag.decompose()
    return "html", " ".join(soup.stripped_strings), refs[:200]


def probe(bank, kind, url, target):
    result = dict(
        bank=bank,
        category=kind,
        url=url,
        at=datetime.now(UTC).isoformat(timespec="seconds"),
    )
    try:
        # Match the collector's trust boundary, including the one approved
        # document prefix on BSPB's multi-tenant storage.
        domains = [
            urlsplit(root).hostname.removeprefix("www.") for root in BANKS[bank][1]
        ] + EXTRA.get(bank, [])
        blob, final = collect.fetch(url, domains)
        digest = hashlib.sha256(blob).hexdigest()
        (target / digest).write_bytes(blob)
        fmt, plain, links = inspect(blob, final)
        blocked = re.search(
            r"access denied|проверка браузера|подтвердите, что вы не робот|captcha|доступ ограничен",
            plain[:500],
            re.I,
        )
        status = (
            "challenge"
            if blocked
            else "matched"
            if re.search(KEYS[kind], plain, re.I)
            else "unclear"
        )
        result.update(
            status=status,
            digest=digest,
            final=final,
            size=len(blob),
            fmt=fmt,
            chars=len(plain),
            links=links,
        )
        if bank == "sber" and kind == "news":
            result["hasArticle"] = (
                "3bcb86e4-3e28-4c18-a5f6-46826a5e9b31"
                in blob.decode("utf-8", "replace")
            )
            result["hasTitle"] = bool(
                re.search(
                    r"Изменения в тарифах для корпоративных клиентов", plain, re.I
                )
            )
    except Exception as exc:
        result.update(
            status="error", reason=collect.error_text(exc), exception=type(exc).__name__
        )
    return result


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--output", default="data/qa-source-audit")
    args.add_argument("--bank")
    options = args.parse_args()
    target = Path(options.output) / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
    target.mkdir(parents=True)
    grouped = defaultdict(list)
    for bank, kind, url in candidates():
        if not options.bank or bank == options.bank:
            grouped[bank].append((bank, kind, url))

    def group(items):
        output = []
        for item in items:
            r = probe(*item, target)
            output.append(r)
            (target / (item[0] + ".json")).write_text(
                json.dumps(output, ensure_ascii=False)
            )
            time.sleep(0.3)
        print(items[0][0], dict(Counter(r["status"] for r in output)), flush=True)
        return output

    with ThreadPoolExecutor(max_workers=3) as pool:
        scores = [item for row in pool.map(group, grouped.values()) for item in row]
    report = defaultdict(Counter)
    for row in scores:
        report[row["category"]][row["status"]] += 1
    (target / "summary.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2)
    )
    print(target, json.dumps(report))


if __name__ == "__main__":
    main()
