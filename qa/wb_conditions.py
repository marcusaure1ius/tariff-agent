"""Freeze, reproduce and check the independent business deposit contract intake.

Keep all candidate documents, even those without recognised clauses. The
number of text questions is never used as the number of independent cases.
"""

import argparse
import json
import os
from collections import Counter
from importlib.metadata import version
from pathlib import Path

from qa import book_pool, editions, wb_frame
from qa import condition_passages as passages
from qa.labels import condition_label as label
from qa.news_pool import digest, dump, encoded

VERSION = "wb-conditions-v1"
SERIES = ("classic", "overnight", "general")
MAX_DOCS = 90


def require(ok):
    if not ok:
        raise ValueError("Проверьте пакет условий депозитов и версию методики")


def design(frame):
    here = Path(__file__).resolve().parent
    return dict(
        version=VERSION,
        frame=frame,
        series=SERIES,
        selection="all pending editions in the three series, no substitutions",
        inspection="each document and each page including manual or missing anchors",
        units="whole PDF, no credit per page, anchor or question",
        pairs="retain original neighbouring candidates without inferring a change or effective date",
        context="full normalized clause within a single page, no truncation of long text",
        deduplication="one semantic vote per identical kind and text, preserve all locations",
        numbers="transcribe from original pages, language models are never numerical validators",
        agreement="both return the same non-unknown class above threshold, never automatic truth",
        models=label.base.MODELS,
        weights=label.base.WEIGHTS,
        threshold=label.base.CONFIDENCE,
        protocol=label.PROTOCOL,
        maxDocuments=MAX_DOCS,
        eligible=False,
        dependencies={"pypdfium2": version("pypdfium2")},
        sources={
            name: digest((here / name).read_bytes())
            for name in (
                "wb_conditions.py",
                "condition_passages.py",
                "book_passages.py",
                "labels/condition_label.py",
                "labels/choice_packet.py",
                "labels/book_label.py",
                "labels/choices.py",
                "labels/fetch.py",
            )
        },
    )


def selection(frame):
    require(frame["eligible"] is False)
    rows = [
        row
        for row in frame["entries"]
        if row["series"] in SERIES and row["decision"] == "pending"
    ]
    require(0 < len(rows) <= MAX_DOCS)
    require(
        len({r["digest"] for r in rows}) == len({r["order"] for r in rows}) == len(rows)
    )
    return rows


def freeze(path, expected):
    folder = book_pool.root(path)
    frame = wb_frame.verify(folder, expected)
    rows = selection(frame)
    target = folder / VERSION
    target.mkdir(mode=0o700, exist_ok=False)
    key = dump(target / "design.json", design(expected))
    return dict(sha256=key, documents=len(rows), eligible=False)


def collect(folder, frame, expected):
    questions, documents, mapping = {}, {}, {}
    pages = candidates = 0
    for row in selection(frame):
        sha = row["digest"]
        mapping[row["order"]] = (sha, row["series"])
        doc = passages.document(editions.original(folder / "originals", sha), questions)
        pages += len(doc)
        candidates += sum(len(p["items"]) for p in doc)
        require(pages <= passages.MAX_PAGES and candidates <= passages.MAX_CANDIDATES)
        require(len(questions) <= label.base.MAX_ITEMS)
        documents[sha] = doc

    pairs = []
    for pair in frame["candidatePairs"]:
        if pair["series"] not in SERIES:
            continue
        a, b = pair["before"], pair["after"]
        require(a in mapping and b in mapping and a != b)
        (old, s), (new, t) = mapping[a], mapping[b]
        require(s == t == pair["series"])
        pairs.append(dict(before=old, after=new))
    require(len({tuple(p.values()) for p in pairs}) == len(pairs))
    batch = dict(protocol=label.PROTOCOL, questions=questions)
    record = dict(
        version=VERSION,
        design=expected,
        questions=digest(encoded(batch)),
        documents=documents,
        pairs=pairs,
        eligible=False,
    )
    require(len(encoded(record)) <= book_pool.MAX_INDEX)
    require(len(encoded(batch)) <= label.base.LIMIT)
    return batch, record


def build(path, expected):
    folder = book_pool.root(path)
    target = book_pool.root(folder / VERSION)
    plan = book_pool.verified_json(target, "design.json", expected)
    require(digest(encoded(design(plan["frame"]))) == expected)
    return collect(folder, wb_frame.verify(folder, plan["frame"]), expected)


def verify(target, batch, record):
    target = book_pool.root(target)
    for name, value in (("questions.json", batch), ("readings.json", record)):
        require(book_pool.verified_json(target, name, digest(encoded(value))) == value)
    require(digest(encoded(batch)) == record["questions"])
    if batch["questions"]:
        require(label.packet.load(target, record["questions"]) == batch["questions"])


def overview(batch, record):
    docs = record["documents"].values()
    pages = [page for doc in docs for page in doc]
    items = [item for page in pages for item in page["items"]]
    return dict(
        readings=digest(encoded(record)),
        questions=record["questions"],
        review=len(docs),
        pairs=len(record["pairs"]),
        pages=Counter(p["status"] for p in pages),
        candidates=Counter(item["reason"] for item in items),
        unique=Counter(row["kind"] for row in batch["questions"].values()),
        eligible=False,
    )


def votes(target, batch, record):
    rows = batch["questions"]
    answers, files = {}, {}
    for model in label.base.MODELS:
        answers[model] = (
            label.packet.validated(target, record["questions"], rows, model)
            if rows
            else {}
        )
        if rows:
            files[model] = digest(label.base.content(label.packet.path(target, model)))
    return answers, files


def agreement(values):
    a, b = values
    if a is None or b is None:
        return "abstain"
    if not a or not b:
        return "unknown"
    return "agree" if a == b else "disagree"


def counts(rows, answers):
    require(len(answers) == 2 and set(answers) == set(label.base.MODELS))
    require(all(set(rows) == set(v) for v in answers.values()))
    stats = {}
    for key, row in rows.items():
        result = agreement([values[key] for values in answers.values()])
        stats.setdefault(row["kind"], Counter())[result] += 1
    return stats


def run(action, path, expected):
    os.umask(0o077)
    if action == "freeze":
        return freeze(path, expected)
    require(action in ("package", "verify", "compare"))
    target = book_pool.root(book_pool.root(path) / VERSION)
    batch, record = build(path, expected)
    if action == "package":
        dump(target / "questions.json", batch)
        dump(target / "readings.json", record)
    verify(target, batch, record)
    result = overview(batch, record)
    if action == "compare":
        answers, files = votes(target, batch, record)
        result.update(votes=counts(batch["questions"], answers), files=files)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("freeze", "package", "verify", "compare"))
    p.add_argument("folder", type=Path)
    p.add_argument("--sha256", required=True)
    args = p.parse_args()
    print(json.dumps(run(args.action, args.folder, args.sha256), sort_keys=True))
