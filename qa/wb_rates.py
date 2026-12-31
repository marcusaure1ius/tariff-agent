"""Freeze and reproduce an independent WB deposit schedule reading.

The whole population goes to an expert. Only classification prompts reach
the two local language models. Every PDF is retained, including unsupported
and incomplete sheets. The CLI only emits aggregate results and fingerprints.
"""

import argparse
import json
import os
from collections import Counter
from importlib.metadata import version
from pathlib import Path

from qa import book_pool, editions, wb_cells, wb_frame
from qa.labels import wb_label as label
from qa.news_pool import digest, dump, encoded

VERSION = "wb-rates-v1"
MAX_SHEETS = 75


def require(ok):
    if not ok:
        raise ValueError("Проверьте состав независимой выборки ставок")


def design(frame):
    directory = Path(__file__).resolve().parent
    return dict(
        version=VERSION,
        frame=frame,
        series="rates",
        documents="all-pending",
        inspection="all documents, headers, rates, context, validity and notes",
        selection="one grid with joint header, subheadings and one amount row, else manual",
        units="original document, no independent credit per cell",
        grouping="one question per exact (kind, normalized quotation)",
        languageTasks=["period", "method", "column"],
        numbers="PDF ruling lines + independent OCR, manual transcription required",
        visual=dict(
            model=wb_cells.RUS,
            scale=wb_cells.SCALE,
            minConfidence=wb_cells.MIN_CONFIDENCE,
            engine=wb_cells.tesserocr.tesseract_version().splitlines()[0],
        ),
        dependencies={
            n: version(n)
            for n in ("tesserocr", "pypdfium2", "pdfplumber", "pillow", "pdfminer.six")
        },
        sources={
            file: digest((directory / file).read_bytes())
            for file in (
                "wb_rates.py",
                "wb_cells.py",
                "labels/wb_label.py",
                "labels/book_label.py",
                "labels/choices.py",
                "labels/fetch.py",
            )
        },
        models=label.base.MODELS,
        weights=label.base.WEIGHTS,
        threshold=label.base.CONFIDENCE,
        maxDocuments=MAX_SHEETS,
        eligible=False,
    )


def selection(frame):
    require(frame["eligible"] is False)
    rows = [
        item
        for item in frame["entries"]
        if item["series"] == "rates" and item["decision"] == "pending"
    ]
    require(
        0 < len(rows) <= MAX_SHEETS and len({r["digest"] for r in rows}) == len(rows)
    )
    return rows


def freeze(path, expected):
    folder = book_pool.root(path)
    rows = selection(wb_frame.verify(folder, expected))
    plan = design(expected)
    target = folder / VERSION
    target.mkdir(mode=0o700, exist_ok=False)
    return dict(
        sha256=dump(target / "design.json", plan), documents=len(rows), eligible=False
    )


def prompt(questions, kind, text):
    require(kind in label.OPTIONS)
    row = dict(kind=kind, text=text, rates=[])
    if not label.valid(row):
        return None
    name = label.identity(row)
    require(questions.setdefault(name, row) == row)
    return name


def collect(folder, frame, expected, engine):
    documents = {}
    questions = {}
    for row in selection(frame):
        key = row["digest"]
        raw = editions.original(folder / "originals", key)
        doc = wb_cells.read(raw, engine)
        documents[key] = doc
        if doc["layout"] == "manual":
            continue
        doc["periodId"] = prompt(questions, "period", doc["period"])
        doc["methodId"] = prompt(questions, "method", doc["method"])
        for col in doc["columns"]:
            col["headerId"] = prompt(questions, "column", col["header"])
    require(len(questions) <= label.base.MAX_ITEMS)
    tasks = dict(protocol=label.PROTOCOL, questions=questions)
    record = dict(
        version=VERSION,
        design=expected,
        questions=digest(encoded(tasks)),
        documents=documents,
        eligible=False,
    )
    return tasks, record


def build(path, expected, *, ocr_path=wb_cells.DEFAULT_TESSDATA):
    folder = book_pool.root(path)
    target = book_pool.root(folder / VERSION)
    plan = book_pool.verified_json(target, "design.json", expected)
    require(digest(encoded(design(plan["frame"]))) == expected)
    frame = wb_frame.verify(folder, plan["frame"])
    with wb_cells.engine(ocr_path) as engine:
        return collect(folder, frame, expected, engine)


def verify(target, tasks, record):
    target = book_pool.root(target)
    for name, value in (("questions.json", tasks), ("readings.json", record)):
        staged = book_pool.verified_json(target, name, digest(encoded(value)))
        require(staged == value)
    if tasks["questions"]:
        require(label.load_questions(target, record["questions"]) == tasks["questions"])


def summary(tasks, record):
    docs = record["documents"].values()
    return dict(
        readings=digest(encoded(record)),
        questions=record["questions"],
        layouts=Counter(d["layout"] for d in docs),
        cells=Counter(c["status"] for d in docs for c in d["columns"]),
        unique=Counter(item["kind"] for item in tasks["questions"].values()),
        review=len(record["documents"]),
        eligible=False,
    )


def models(target, tasks, record):
    rows = tasks["questions"]
    votes = {}
    checks = {}
    for model in label.base.MODELS:
        result = (
            label.validated(target, record["questions"], rows, model) if rows else {}
        )
        votes[model] = result
        if rows:
            checks[model] = digest(label.base.content(label.replies(target, model)))
    return votes, checks


def counts(rows, votes):
    require(len(votes) == 2 and set(votes) == set(label.base.MODELS))
    require(all(set(rows) == set(answers) for answers in votes.values()))
    stats = {}
    for key, row in rows.items():
        values = {answers[key] for answers in votes.values()}
        if None in values:
            category = "abstain"
        elif len(values) > 1:
            category = "disagree"
        else:
            category = "agree"
        stats.setdefault(row["kind"], Counter())[category] += 1
    return stats


def run(action, path, expected):
    os.umask(0o077)
    if action == "freeze":
        return freeze(path, expected)
    require(action in ("package", "verify", "compare"))
    target = book_pool.root(book_pool.root(path) / VERSION)
    tasks, record = build(path, expected)
    if action == "package":
        dump(target / "questions.json", tasks)
        dump(target / "readings.json", record)
    verify(target, tasks, record)
    result = summary(tasks, record)
    if action == "compare":
        votes, checks = models(target, tasks, record)
        result.update(votes=counts(tasks["questions"], votes), files=checks)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("freeze", "package", "verify", "compare"))
    p.add_argument("folder", type=Path)
    p.add_argument("--sha256", required=True)
    args = p.parse_args()
    print(json.dumps(run(args.action, args.folder, args.sha256), sort_keys=True))


if __name__ == "__main__":
    main()
