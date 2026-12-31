"""Pre-register and reproduce the sample of archive rows before independent labelling."""

import argparse
import json
import os
from collections import Counter
from pathlib import Path

from qa import book_pool, editions, sheet_cells, vtb_frame
from qa.news_pool import digest, dump, encoded

VERSION = "sheet-fees-v1"
MAX_ITEMS = 2400
MAX_ANCHORS = 20_000


def design(frame):
    return dict(
        frame=frame,
        version=VERSION,
        selector=digest(Path(sheet_cells.__file__).read_bytes()),
        series="vtb.smb.xlsx",
        selection="all-pending",
        label=sheet_cells.LABEL.pattern,
        sheet=sheet_cells.SHEET,
        columns=["D", "E", "F", "G"],
        context="D of preceding physical row, for orientation only",
        sampling="all exact text groups, include blank adjacent cells",
        labels="expression of package fee on this row only",
        maxQuestions=MAX_ITEMS,
        maxAnchors=MAX_ANCHORS,
        eligible=False,
    )


def freeze(folder, frame):
    folder = book_pool.root(folder)
    pinned = vtb_frame.verify(folder, frame)
    plan = design(frame)
    if (
        pinned["series"] != plan["series"]
        or pinned["split"] != "intake"
        or pinned["eligible"] is not False
    ):
        raise ValueError("Требуется исходная отложенная серия ВТБ")
    target = folder / VERSION
    target.mkdir(mode=0o700, exist_ok=False)
    return dump(target / "design.json", plan)


def collect(folder, frame, prepared, *, reader=sheet_cells.clips):
    """Neither section numbering nor an empty price counts as a confirmed condition."""
    documents = {}
    unique = {}
    refs = {}
    total = blank = 0
    for entry in frame["entries"]:
        if entry["review"] != "pending":
            continue
        sha = entry["digest"]
        if sha in documents:
            raise ValueError("Дублирование отложенной редакции")
        raw = editions.original(folder / "originals", sha)
        try:
            clips = reader(raw)
        except sheet_cells.Unsupported as err:
            documents[sha] = dict(status=str(err), rows=0, blank=0)
            continue
        empty = 0
        for question, pointer in clips:
            key = digest(encoded([VERSION, question]))
            if not any(question["values"]):
                empty += 1
            total += 1
            unique[key] = question
            refs.setdefault(key, []).append(dict(document=sha, **pointer))
            if total > MAX_ANCHORS or len(unique) > MAX_ITEMS:
                raise ValueError(
                    "Достигнута граница пакета. Требуется новый план отбора"
                )
        blank += empty
        documents[sha] = dict(
            status="rows" if clips else "noMatch", rows=len(clips), blank=empty
        )
    if not documents or len(documents) != frame["stats"]["terms"]:
        raise ValueError("Изменился набор отложенных таблиц")
    questions = dict(protocol=VERSION, questions=unique)
    sources = dict(
        design=prepared,
        eligible=False,
        documents=documents,
        questions=digest(encoded(questions)),
        refs=refs,
        stats=dict(
            workbooks=len(documents),
            status=dict(Counter(r["status"] for r in documents.values())),
            occurrences=total,
            blankCells=blank,
            groups=len(unique),
            blankGroups=sum(not any(q["values"]) for q in unique.values()),
            expertVerified=0,
        ),
    )
    return questions, sources


def build(folder, prepared):
    folder = book_pool.root(folder)
    plan = book_pool.verified_json(
        book_pool.root(folder / VERSION), "design.json", prepared
    )
    if encoded(plan) != encoded(design(plan.get("frame"))):
        raise ValueError("Изменились правила отбора")
    frame = vtb_frame.verify(folder, plan["frame"])
    if (
        frame["series"] != plan["series"]
        or frame["split"] != "intake"
        or frame["eligible"] is not False
    ):
        raise ValueError("Не совпадает исходное назначение серии")
    return collect(folder, frame, prepared)


def package(folder, prepared, *, verify=False):
    questions, sources = build(folder, prepared)
    return save(folder, VERSION, questions, sources, verify=verify)


def save(folder, version, questions, sources, *, verify):
    target = book_pool.root(folder / version)
    for name, value in [("questions.json", questions), ("evidence.json", sources)]:
        path = target / name
        raw = encoded(value)
        if len(raw) > (4_000_000 if name == "questions.json" else 12_000_000):
            raise ValueError("Слишком большой объём документации")
        if verify:
            if (
                path.is_symlink()
                or not path.is_file()
                or path.stat().st_size != len(raw)
                or path.read_bytes() != raw
            ):
                raise ValueError("Пакет не совпал с исходными ячейками")
        else:
            dump(path, value)
    return dict(
        questions=sources["questions"],
        evidence=digest(encoded(sources)),
        **sources["stats"],
    )


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("freeze", "package", "verify"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    if args.operation == "freeze":
        print(json.dumps(dict(design=freeze(args.folder, args.sha256))))
    else:
        print(
            json.dumps(
                package(args.folder, args.sha256, verify=args.operation == "verify"),
                sort_keys=True,
            )
        )
