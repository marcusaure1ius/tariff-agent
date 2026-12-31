"""Offline double reading of deposit contracts, repeated clauses and adjacent editions.

No hints about date order from file names, source addresses or machine labels.
Pictures are stored only once, even when many questions point to a page.
"""

import argparse
import json
import os
import re
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date
from pathlib import Path

import pypdfium2 as pdfium

from qa import book_evidence, book_passages, book_pool, editions
from qa import wb_conditions as protocol
from qa import wb_review as rules
from qa.labels import condition_label as label
from qa.news_pool import digest, encoded, save

TEMPLATE = Path(__file__).with_suffix(".html")
VERSION = 1
MAX_ROWS = 80
MAX_DISPLAY = 95_000_000
TOPICS = {
    "scope": "Клиенты и валюта",
    "minimum": "Минимальная сумма",
    "maximum": "Максимальная сумма",
    "maturity": "Срок размещения",
    "rate": "Ставка и способ расчёта",
    "time": "Время приёма и регистрации",
    "option": "Пополнение и списание",
    "renewal": "Продление",
    "early": "Досрочный возврат",
    "interest": "Начисление и выплата",
    "date": "Срок действия документа",
    "other": "Другое условие",
}


def require(ok):
    if not ok:
        raise ValueError("Проверьте пакет документов, ссылки на страницы и ответы")


def pictures(blob, pages):
    texts = book_passages.pages(blob)
    with closing(pdfium.PdfDocument(blob)) as doc:
        require(len(doc) == len(pages) > 0)
        for index, (raw, meta) in enumerate(zip(texts, pages, strict=True)):
            text = book_passages.normalized(raw)
            require(
                index + 1 == meta["number"] and digest(text.encode()) == meta["sha256"]
            )
            with closing(doc[index]) as page:
                yield book_evidence.image(page), text


def assemble(path, expected):
    folder = book_pool.root(path)
    target = book_pool.root(folder / protocol.VERSION)
    tasks, record = protocol.build(folder, expected)
    protocol.verify(target, tasks, record)
    votes, files = protocol.votes(target, tasks, record)
    binding = dict(
        version=VERSION,
        design=expected,
        record=digest(encoded(record)),
        votes=files,
        reader=digest(Path(__file__).read_bytes()),
        form=digest(TEMPLATE.read_bytes()),
        rules=digest(Path(rules.__file__).read_bytes()),
    )
    documents, ids, clauses, questions, pairs = [], {}, [], {}, []
    links = defaultdict(list)
    size = 0
    for sha, pages in record["documents"].items():
        code = digest(encoded([expected, "document", sha]))
        ids[sha] = code
        card = dict(id=code, pages=[])
        raw = editions.original(folder / "originals", sha)
        for page, (image, text) in zip(pages, pictures(raw, pages), strict=True):
            size += len(image)
            require(size <= MAX_DISPLAY)
            card["pages"].append(image)
            for fragment in page["items"]:
                key = fragment["question"]
                if not key:
                    continue
                offset = fragment["offset"]
                original = text[offset : offset + fragment["size"]]
                require(
                    tasks["questions"][key]
                    == dict(kind=fragment["kind"], text=original)
                )
                links[key].append(dict(doc=code, page=page["number"], offset=offset))
        documents.append(card)
    require(links.keys() == tasks["questions"].keys())
    for key, row in tasks["questions"].items():
        code = digest(encoded([expected, "clause", key]))
        refs = sorted(links[key], key=lambda x: (x["doc"], x["page"], x["offset"]))
        questions[code] = key
        clauses.append(dict(id=code, links=refs, **row))
    for pair in record["pairs"]:
        old, new = (ids[pair[k]] for k in ("before", "after"))
        code = digest(encoded([expected, "pair", old, new]))
        pairs.append(dict(id=code, left=old, right=new))
    for group in (documents, clauses, pairs):
        group.sort(key=lambda x: x["id"])
    all_ids = [c["id"] for c in documents + clauses + pairs]
    require(len(all_ids) == len(set(all_ids)))
    packet = dict(
        version=VERSION,
        maxRows=MAX_ROWS,
        topics=TOPICS,
        headings=label.HEADINGS,
        choices={key: list(items) for key, items in label.TITLES.items()},
        documents=documents,
        clauses=clauses,
        pairs=pairs,
    )
    packet["key"] = digest(encoded([binding, packet]))
    return packet, questions, votes


def render(packet):
    template = TEMPLATE.read_text()
    require(template.count("/*BATCH*/") == 1)
    raw = json.dumps(packet, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return template.replace("/*BATCH*/", raw.replace("<", "\\u003c")).encode()


def publish(path, expected):
    packet, _, _ = assemble(path, expected)
    html = render(packet)
    dest = book_pool.root(path) / protocol.VERSION / "review.html"
    save(dest, html)
    return dict(
        key=packet["key"],
        sha256=digest(html),
        bytes=len(html),
        documents=len(packet["documents"]),
        pages=sum(len(c["pages"]) for c in packet["documents"]),
        questions=len(packet["clauses"]),
        locations=sum(len(c["links"]) for c in packet["clauses"]),
        pairs=len(packet["pairs"]),
        eligible=False,
    )


def page(n, doc):
    require(type(n) is int and 1 <= n <= len(doc["pages"]))


def field(value):
    require(type(value) is str and value in TOPICS)


def rows(item):
    data = item["rows"]
    require(type(data) is list and 0 < len(data) <= MAX_ROWS)
    unique = set()
    for r in data:
        require(type(r) is dict)
        field(r.get("topic"))
        key = digest(encoded(r))
        require(key not in unique)
        unique.add(key)
        yield r


def unclear(item):
    require(type(item) is dict)
    if item.get("mode") != "unclear":
        return False
    rules.fields(item, "mode note")
    rules.text(item["note"], 500, 8)
    return True


def document(item, card):
    if unclear(item):
        return "unclear"
    rules.fields(item, "mode period start end boundary rows note")
    require(item["mode"] in ("classic", "overnight", "general", "other"))
    rules.dates(item)
    rules.text(item["note"], 500, 8 if item["mode"] == "other" else 0)
    for r in rows(item):
        rules.fields(r, "topic page value")
        page(r["page"], card)
        rules.text(r["value"], 500, 2)
    return item["mode"]


def compare_pair(item, card, docs, decisions):
    if unclear(item):
        return "unclear"
    left, right = card["left"], card["right"]
    require(all(decisions[ref]["mode"] != "unclear" for ref in (left, right)))
    if item["mode"] == "same":
        rules.fields(item, "mode note leftPage rightPage")
        rules.text(item["note"], 500, 8)
        page(item["leftPage"], docs[left])
        page(item["rightPage"], docs[right])
        return "same"
    rules.fields(item, "mode rows note")
    require(item["mode"] == "changed")
    rules.text(item["note"], 500)
    for r in rows(item):
        rules.fields(r, "topic leftPage rightPage before after effective")
        page(r["leftPage"], docs[left])
        page(r["rightPage"], docs[right])
        for key in ("before", "after"):
            rules.text(r[key], 500, 1)
        a, b = (" ".join(r[k].casefold().split()) for k in ("before", "after"))
        require(a != b)
        day = r["effective"]
        rules.text(day, 10)
        if day:
            require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day))
            require(date.fromisoformat(day).isoformat() == day)
    return "changed"


def check(packet, data, questions, votes):
    rules.fields(data, "version key reviewer answers")
    require(
        type(data["version"]) is int
        and data["version"] == packet["version"]
        and data["key"] == packet["key"]
    )
    rules.text(data["reviewer"], 32, 2)
    require(rules.ID.fullmatch(data["reviewer"]))
    cards = packet["documents"] + packet["clauses"] + packet["pairs"]
    decisions = data["answers"]
    require(
        type(decisions) is dict
        and set(decisions) == {x["id"] for x in cards}
        and len(decisions) == len(cards)
    )
    require(set(questions) == {c["id"] for c in packet["clauses"]})
    require(
        set(votes) == set(label.base.MODELS)
        and all(set(v) == set(questions.values()) for v in votes.values())
    )
    docs = {c["id"]: c for c in packet["documents"]}
    status = Counter(document(decisions[k], c) for k, c in docs.items())
    results = Counter()
    for card in packet["clauses"]:
        key = card["id"]
        item = decisions[key]
        rules.fields(item, "choice note")
        chosen = item["choice"]
        require(
            type(chosen) is int and 0 <= chosen < len(packet["choices"][card["kind"]])
        )
        rules.text(item["note"], 500, 8 if not chosen else 0)
        values = [result[questions[key]] for result in votes.values()]
        category = protocol.agreement(values)
        if not chosen:
            outcome = "unclear"
        elif category == "agree":
            outcome = "confirmed" if values[0] == chosen else "overruled"
        else:
            outcome = category
        results[outcome] += 1
    pairs = Counter(
        compare_pair(decisions[c["id"]], c, docs, decisions) for c in packet["pairs"]
    )
    return dict(
        documents=status,
        clauses=results,
        pairs=pairs,
        unresolved=sum(r["unclear"] for r in (status, results, pairs)),
        answers=digest(encoded(data)),
        eligible=False,
    )


def validate(path, expected, answer_file):
    packet, questions, votes = assemble(path, expected)
    data = json.loads(
        label.base.content(answer_file), object_pairs_hook=label.base.unique
    )
    try:
        return check(packet, data, questions, votes)
    except (KeyError, ValueError, TypeError, OverflowError):
        raise ValueError("Проверьте сохранённые ответы и состав карточек") from None


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--answers", type=Path)
    args = parser.parse_args()
    if args.answers:
        result = validate(args.folder, args.sha256, args.answers)
    else:
        result = publish(args.folder, args.sha256)
    print(json.dumps(result, sort_keys=True))
