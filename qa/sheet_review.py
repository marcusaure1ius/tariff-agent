"""Prepare an offline, blind review of VTB package-fee expressions.

Grouping is by literal text, never by model output, package name or a guessed
amount. The review has no authority to publish terms or change release gates.
"""

import argparse
import json
import os
from pathlib import Path

from qa import book_pool, book_review, sheet_plan, sheet_styled, vtb_catalog
from qa.labels import sheet_label as label
from qa.news_pool import digest, encoded, save

PROMPT = "Как в этой строке указана плата за пакет?"
SUBJECT = "rko-sheet-rows"


def select(rows, answers, seed, *, all_rows=False):
    if set(answers) != set(label.base.MODELS) or any(
        set(a) != set(rows) for a in answers.values()
    ):
        raise ValueError("По каждому вопросу нужны ответы двух моделей")
    agreement = {}
    for key in rows:
        votes = {a[key] for a in answers.values()}
        if len(votes) == 1 and None not in votes:
            agreement[key] = votes.pop()
    disputed = set(rows) - set(agreement)
    # Only unanimous 'insufficient evidence' for E:G all empty may be sampled.
    blanks = {
        key
        for key, value in agreement.items()
        if value == 0 and not any(rows[key]["values"])
    }
    mandatory = set(rows) - blanks - disputed

    def order(k):
        return digest(encoded([seed, k]))

    n = len(blanks) if all_rows else (len(blanks) + 4) // 5
    sample = set(sorted(blanks, key=order)[:n])
    selected = sorted(mandatory | disputed | sample, key=lambda k: order("card:" + k))
    return (
        selected,
        agreement,
        sample,
        dict(
            total=len(rows),
            disputes=len(disputed),
            mandatory=len(mandatory),
            sample=len(sample),
            required=len(selected),
        ),
    )


def source_row(key, row, cites, links):
    first = cites[0]
    link = links[first["document"]]
    if not link.startswith(vtb_catalog.BASE) or not vtb_catalog.LINK.fullmatch(
        link.removeprefix(vtb_catalog.BASE)
    ):
        raise ValueError("Ссылка вне архива банка")
    return dict(
        id=key,
        kind="sheet",
        bank="ВТБ",
        **row,
        url=link,
        document=first["document"],
        sheet=first["sheet"],
        address=first["address"],
        row=first["row"],
        occurrences=len(cites),
        files=len({ref["document"] for ref in cites}),
    )


def assemble(folder, expected, *, all_rows=False):
    folder = book_pool.root(folder)
    target = book_pool.root(folder / sheet_styled.VERSION)
    questions, sources = sheet_styled.build(folder, expected)
    sheet_plan.save(folder, sheet_styled.VERSION, questions, sources, verify=True)
    fingerprint = sources["questions"]
    rows = label.load_questions(target, fingerprint)
    answers = {
        name: label.validated(target, fingerprint, rows, name)
        for name in label.base.MODELS
    }
    selected, agreement, sample, summary = select(
        rows, answers, expected, all_rows=all_rows
    )
    spec = book_pool.verified_json(target, "design.json", expected)
    previous = book_pool.verified_json(
        folder / sheet_plan.VERSION, "design.json", spec["previous"]
    )
    frame = book_pool.verified_json(folder, "frame.json", previous["frame"])
    links = {
        e["digest"]: e["url"] for e in frame["entries"] if e["review"] == "pending"
    }
    passages = [source_row(k, rows[k], sources["refs"][k], links) for k in selected]
    binding = dict(
        design=expected,
        subject=SUBJECT,
        prompt=PROMPT,
        labels=label.TITLES,
        evidence=digest(encoded(sources)),
        method=label.READER,
        replies={
            name: digest(label.base.content(label.replies(target, name)))
            for name in label.base.MODELS
        },
        all_rows=all_rows,
        selected=selected,
    )
    packet = dict(
        key=digest(encoded(binding)),
        version=1,
        subject=SUBJECT,
        labels=dict(sheet=list(label.TITLES)),
        prompts=dict(sheet=PROMPT),
        passages=passages,
    )
    return packet, summary, agreement, sample


def review(folder, expected, *, answers=None, all_rows=False):
    packet, summary, agreement, sample = assemble(folder, expected, all_rows=all_rows)
    if answers is not None:
        data = json.loads(
            label.base.content(answers), object_pairs_hook=label.base.unique
        )
        return book_review.check(packet, data, agreement, sample)
    name = "review-all.html" if all_rows else "review.html"
    target = folder / sheet_styled.VERSION / name
    if target.is_symlink():
        raise ValueError("Проверьте файл сверки")
    save(target, book_review.render(packet).encode())
    return dict(**summary, eligible=False, key=packet["key"], file=name)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("design")
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--all", action="store_true", dest="all_rows")
    args = parser.parse_args()
    print(
        json.dumps(
            review(
                args.folder, args.design, answers=args.answers, all_rows=args.all_rows
            ),
            sort_keys=True,
        )
    )
