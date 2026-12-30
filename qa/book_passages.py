"""Prepare local, blinded questions from every independent PDF in an intake frame."""

import argparse
import json
import os
import re
from collections import Counter
from pathlib import Path

import pypdfium2 as pdf

from qa import book_pool, editions
from qa.labels import book_label as labels
from qa.news_pool import digest, dump

# Deliberately small tasks, not a full document parser or a coverage estimate.
PATTERNS = {
    "date": re.compile(r"(?<!\d)[0-3]?\d\s*\.\s*[01]?\d\s*\.\s*(?:19|20)\d{2}(?!\d)"),
    "fee": re.compile(
        r"\bплата\s+за\s+ведение\s+(?:(?:расч[её]тного|банковского|корпоративного)\s+)?сч[её]та\b",
        re.I,
    ),
}
MAX_PAGES = 200
MAX_TEXT = 5_000_000
MAX_ANCHORS = 10_000
VERSION = "passages-v1"


def pages(blob):
    with pdf.PdfDocument(blob) as doc:
        if not 0 < len(doc) <= MAX_PAGES:
            raise ValueError("Проверьте число страниц")
        size = 0
        for page in doc:
            try:
                layer = page.get_textpage()
                try:
                    size += layer.count_chars()
                    if size > MAX_TEXT:
                        raise ValueError("Слишком большой текстовый слой")
                    text = layer.get_text_bounded()
                finally:
                    layer.close()
            finally:
                page.close()
            yield text


def normalized(value):
    return " ".join(
        re.sub(
            r"[\x00-\x1f\u007f-\u009f\u200b\u202a-\u202e\u2066-\u2069\ufeff]",
            " ",
            value,
        ).split()
    )


def extract(text):
    for topic, pattern in PATTERNS.items():
        for match in pattern.finditer(text):
            yield (
                match.start(),
                dict(
                    kind=topic,
                    left=text[max(0, match.start() - 100) : match.start()],
                    mark=match[0],
                    right=text[match.end() : match.end() + 130],
                ),
            )


def build(folder, expected):
    folder = book_pool.root(folder)
    frame = book_pool.verified_json(folder, "frame.json", expected)
    actual = book_pool.frame(folder, frame["capture"])
    if (
        digest(labels.encoded(actual)) != expected
        or frame["eligible"] is not False
        or frame["split"] != "intake"
    ):
        raise ValueError("Изменились условия отбора или реестр исключений")
    rows = {}
    sources = {}
    summary = {}
    total = 0
    for item in frame["observations"]:
        if item["kind"] != "terms":
            continue
        (ref,) = item["materials"]
        sha = ref["digest"]
        if sha in summary:
            raise ValueError("Повторная редакция")
        blob = editions.original(folder / "originals", sha)
        counts = Counter()
        empty = []
        last = 0
        try:
            for n, page in enumerate(pages(blob), 1):
                text = normalized(page)
                last = n
                if not text:
                    empty.append(n)
                    continue
                origin = digest(text.encode())
                for offset, row in extract(text):
                    total += 1
                    key = labels.identity(row)
                    rows[key] = row
                    if len(rows) > labels.MAX_ITEMS or total > MAX_ANCHORS:
                        raise ValueError("Слишком много фрагментов для одной серии")
                    counts[row["kind"]] += 1
                    sources.setdefault(key, []).append(
                        dict(document=sha, page=n, text=origin, offset=offset)
                    )
        except pdf.PdfiumError as error:
            raise ValueError(f"Не удалось прочитать PDF {sha}") from error
        summary[sha] = dict(
            pages=last, empty=empty, counts={k: counts[k] for k in PATTERNS}
        )
    if not rows:
        raise ValueError("Нет фрагментов для разметки")
    questions = {"protocol": labels.PROTOCOL, "questions": rows}
    evidence = dict(
        frame=expected,
        protocol=labels.PROTOCOL,
        eligible=False,
        questions=digest(labels.encoded(questions)),
        documents=summary,
        sources=sources,
    )
    return questions, evidence


def package(folder, expected):
    questions, evidence = build(folder, expected)
    target = folder / VERSION
    if target.is_symlink():
        raise ValueError("Проверьте путь результатов")
    target.mkdir(exist_ok=True, mode=0o700)
    book_pool.root(target)
    if len(labels.encoded(questions)) > labels.LIMIT:
        raise ValueError("Слишком большой пакет")
    for filename, data in [("questions.json", questions), ("sources.json", evidence)]:
        if (target / filename).is_symlink():
            raise ValueError("Недопустимая ссылка на результаты")
        dump(target / filename, data)
    docs = evidence["documents"]
    return dict(
        questions=evidence["questions"],
        evidence=digest(labels.encoded(evidence)),
        documents=len(docs),
        pages=sum(v["pages"] for v in docs.values()),
        empty=sum(len(v["empty"]) for v in docs.values()),
        found={k: sum(v["counts"][k] for v in docs.values()) for k in PATTERNS},
        distinct=dict(Counter(v["kind"] for v in questions["questions"].values())),
        eligible=False,
    )


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("frame")
    args = parser.parse_args()
    print(json.dumps(package(args.folder, args.frame)))
