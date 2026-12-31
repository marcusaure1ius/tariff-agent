"""Local expert transcription. Include every page but never prefill a rate or date."""

import argparse
import json
import os
import re
from collections import Counter
from contextlib import closing
from datetime import date
from pathlib import Path

import pypdfium2 as pdfium

from qa import book_evidence, book_pool, editions, wb_cells, wb_rates
from qa.labels import wb_label as label
from qa.news_pool import digest, encoded, save

VERSION = 1
MAX_ROWS = 80
MAX_PAGES = 12
MAX_DISPLAY = 40_000_000
TEMPLATE = Path(__file__).with_suffix(".html")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{1,31}")
BOUNDARIES = {"", "inclusive", "exclusive", "unspecified"}
FORBIDDEN = re.compile(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]")


def require(ok):
    if not ok:
        raise ValueError("Проверьте файл, полноту и формат ответов эксперта")


def pages(data):
    with closing(pdfium.PdfDocument(data)) as pdf:
        require(1 <= len(pdf) <= MAX_PAGES)
        for i in range(len(pdf)):
            with closing(pdf[i]) as page:
                yield book_evidence.image(page)


def assemble(path, expected):
    folder = book_pool.root(path)
    target = book_pool.root(folder / wb_rates.VERSION)
    tasks, record = wb_rates.build(folder, expected)
    wb_rates.verify(target, tasks, record)
    votes, files = wb_rates.models(target, tasks, record)
    binding = dict(
        version=VERSION,
        design=expected,
        source=digest(encoded(record)),
        models=files,
        reader=digest(Path(__file__).read_bytes()),
        form=digest(TEMPLATE.read_bytes()),
    )
    cards = []
    sources = {}
    size = 0
    for sha, doc in record["documents"].items():
        code = digest(encoded([expected, sha]))
        require(code not in sources)
        pictures = []
        for image in pages(editions.original(folder / "originals", sha)):
            size += len(image)
            require(size <= MAX_DISPLAY)
            pictures.append(image)
        anchors = [
            [r["labelBox"][0], r["labelBox"][1], r["rateBox"][2], r["rateBox"][3]]
            for r in doc["columns"]
        ]
        sources[code] = doc
        cards.append(dict(id=code, pages=pictures, anchors=anchors))
    cards.sort(key=lambda row: row["id"])
    packet = dict(
        version=VERSION,
        maxRows=MAX_ROWS,
        choices={k: list(v) for k, v in label.TITLES.items()},
        cards=cards,
    )
    packet["key"] = digest(encoded([binding, packet]))
    return packet, sources, votes


def render(packet):
    template = TEMPLATE.read_text()
    require(template.count("/*BATCH*/") == 1)
    raw = json.dumps(packet, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return template.replace("/*BATCH*/", raw.replace("<", "\\u003c")).encode()


def publish(path, expected):
    folder = book_pool.root(path)
    packet, _, _ = assemble(folder, expected)
    html = render(packet)
    dest = folder / wb_rates.VERSION / "review.html"
    save(dest, html)
    return dict(
        key=packet["key"],
        file=dest.name,
        sha256=digest(html),
        documents=len(packet["cards"]),
        pages=sum(len(x["pages"]) for x in packet["cards"]),
        anchored=sum(bool(x["anchors"]) for x in packet["cards"]),
        eligible=False,
    )


def fields(data, names):
    require(type(data) is dict and set(data) == set(names.split()))


def text(value, limit=240, minimum=0):
    require(
        type(value) is str
        and minimum <= len(value) <= limit
        and value == value.strip()
        and not FORBIDDEN.search(value)
    )


def category(kind, value):
    require(
        type(value) is str and value in {str(n) for n in range(len(label.TITLES[kind]))}
    )


def dates(item):
    category("period", item["period"])
    has_start = item["period"] in {"1", "3"}
    has_end = item["period"] in {"2", "3"}
    for key, needed in (("start", has_start), ("end", has_end)):
        stamp = item[key]
        text(stamp, 10)
        if needed:
            require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", stamp))
            require(date.fromisoformat(stamp).isoformat() == stamp)
        else:
            require(stamp == "")
    boundary = item["boundary"]
    require(
        type(boundary) is str and boundary in BOUNDARIES and bool(boundary) == has_end
    )
    if has_start and has_end:
        require(
            item["start"] < item["end"]
            or (item["start"] == item["end"] and boundary != "exclusive")
        )


def structure(item, card):
    require(type(item) is dict)
    manual = item.get("mode") == "manual"
    if item.get("mode") == "unclear":
        fields(item, "mode note")
        text(item["note"], 500, 8)
        return
    fields(item, "mode period start end boundary method context rows note")
    require(item["mode"] == "grid" or manual)
    dates(item)
    category("method", item["method"])
    text(item["context"], 500, 2)
    text(item["note"], 500, 8 if manual and card["anchors"] else 0)
    rows = item["rows"]
    require(type(rows) is list and 0 < len(rows) <= MAX_ROWS)
    if not manual:
        require(len(rows) == len(card["anchors"]))
    identities = set()
    for row in rows:
        fields(row, "page term kind rate")
        page = row["page"]
        require(type(page) is int and 1 <= page <= len(card["pages"]))
        require(manual or page == 1)
        category("column", row["kind"])
        text(row["term"], 240, 1)
        identity = (page, " ".join(row["term"].casefold().split()))
        require(identity not in identities)
        identities.add(identity)
        text(row["rate"], 12, 1)
        require(row["rate"] == "—" or wb_cells.number(row["rate"] + "%") is not None)


def compare_question(counts, votes, key, chosen):
    if key is None:
        counts["unlinked"] += 1
        return
    results = [pred[key] for pred in votes.values()]
    if None in results:
        counts["abstain"] += 1
    elif len(set(results)) > 1:
        counts["disagree"] += 1
    elif results[0] == int(chosen):
        counts["confirmed"] += 1
    else:
        counts["overruled"] += 1


def check(packet, data, sources, votes):
    fields(data, "version key reviewer answers")
    require(
        type(data["version"]) is int
        and data["version"] == packet["version"]
        and data["key"] == packet["key"]
    )
    text(data["reviewer"], 32, 2)
    require(ID.fullmatch(data["reviewer"]))
    cards = packet["cards"]
    answers = data["answers"]
    require(
        type(answers) is dict
        and len(answers) == len(cards)
        and set(answers) == set(sources) == {c["id"] for c in cards}
    )
    require(set(votes) == set(label.base.MODELS))
    dispositions = Counter()
    terms = Counter()
    readings = Counter()
    for card in cards:
        item = answers[card["id"]]
        doc = sources[card["id"]]
        structure(item, card)
        mode = item["mode"]
        dispositions[mode] += 1
        if mode == "unclear":
            continue
        if mode == "manual":
            readings["manual"] += len(item["rows"])
            continue
        for field in ("period", "method"):
            compare_question(terms, votes, doc[field + "Id"], item[field])
        for row, col in zip(item["rows"], doc["columns"], strict=True):
            compare_question(terms, votes, col["headerId"], row["kind"])
            actual = wb_cells.number(row["rate"] + "%")
            if actual is None:
                readings["missing"] += 1
            elif col["status"] != "match":
                readings["singleOrConflict"] += 1
            elif wb_cells.number(col["native"]) == actual:
                readings["confirmed"] += 1
            else:
                readings["overruled"] += 1
    return dict(
        documents=len(answers),
        modes=dispositions,
        cells=readings,
        occurrences=terms,
        answers=digest(encoded(data)),
        unresolved=dispositions["unclear"],
        eligible=False,
    )


def validate(path, expected, answer_file):
    packet, sources, votes = assemble(path, expected)
    raw = label.base.content(answer_file)
    data = json.loads(raw, object_pairs_hook=label.base.unique)
    return check(packet, data, sources, votes)


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--sha256", required=True)
    p.add_argument("--answers", type=Path)
    args = p.parse_args()
    if args.answers:
        result = validate(args.folder, args.sha256, args.answers)
    else:
        result = publish(args.folder, args.sha256)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
