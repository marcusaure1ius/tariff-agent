"""Generate the archive expert form without showing machine replies."""

import argparse
import json
import os
from pathlib import Path

from qa import book_pool, book_review, bspb_archive
from qa import bspb_clauses as intake
from qa.labels import bspb_label as label
from qa.news_pool import digest, encoded, save

SUBJECT = "rko-single-cell"


def choose(rows, predictions, seed, *, all_rows=False):
    if set(predictions) != set(label.base.MODELS) or any(
        set(x) != set(rows) for x in predictions.values()
    ):
        raise ValueError("Требуются оба ответа на каждый вопрос")
    matched = {}
    for key in rows:
        options = {x[key] for x in predictions.values()}
        if len(options) == 1 and None not in options:
            matched[key] = options.pop()
    sample = set()
    for kind in label.OPTIONS:
        group = sorted(
            (k for k in matched if rows[k]["kind"] == kind),
            key=lambda k: digest(encoded([seed, "sample", k])),
        )
        take = len(group) if all_rows else (len(group) + 4) // 5
        sample.update(group[:take])
    required = set(rows) - set(matched)
    selected = sorted(
        required | sample, key=lambda k: digest(encoded([seed, "card", k]))
    )
    return selected, matched, sample


def locations(root, expected):
    # Never use the profile URL as evidence for a different member.
    plan = book_pool.verified_json(
        book_pool.root(root / intake.NAME), "plan.json", expected
    )
    frame = book_pool.verified_json(root, "frame.json", plan["frame"])
    snapshot = book_pool.verified_json(root, "capture.json", frame["capture"])
    spec = bspb_archive.verify(root, snapshot["design"])
    lookup = {}
    for row, index in zip(frame["entries"], spec["entries"], strict=True):
        url = index["url"]
        bspb_archive.file_type(url)
        for position, member in enumerate(row["members"], 1):
            if member["kind"] != "xlsx" or member["overlap"]:
                continue
            lookup.setdefault(
                member["digest"], dict(edition=row["caption"], url=url, part=position)
            )
    return lookup


def make_cards(rows, evidence, links, selected):
    result = []
    for key in selected:
        refs = evidence[key]
        sha, page, cell = refs[0]
        source = links[sha]
        bspb_archive.file_type(source["url"])
        result.append(
            dict(
                id=key,
                kind=rows[key]["kind"],
                text=rows[key]["text"],
                bank="Банк «Санкт-Петербург»",
                document=sha,
                sheet=page,
                cell=cell,
                **source,
                occurrences=len(refs),
                files=len({h for h, _, _ in refs}),
            )
        )
    return result


def assemble(path, expected, *, all_rows=False):
    root = book_pool.root(path)
    part = book_pool.root(root / intake.NAME)
    summary = intake.prepare(root, expected, verify=True)
    questions = label.packet.load(part, summary["batch"])
    votes = {
        model: label.packet.validated(part, summary["batch"], questions, model)
        for model in label.base.MODELS
    }
    chosen, agreement, sample = choose(questions, votes, expected, all_rows=all_rows)
    refs = part / "evidence.json"
    if refs.is_symlink() or not refs.is_file() or refs.stat().st_size > 128 * 1024**2:
        raise ValueError("Проверьте файл подтверждений")
    raw = refs.read_bytes()
    bspb_archive.require(digest(raw) == summary["evidence"])
    evidence = json.loads(raw, object_pairs_hook=label.base.unique)
    cards = make_cards(questions, evidence, locations(root, expected), chosen)
    bind = dict(
        version=1,
        subject=SUBJECT,
        plan=expected,
        all_rows=all_rows,
        selection=digest(encoded(summary)),
        passages=digest(encoded(cards)),
        replies={model: digest(encoded(vote)) for model, vote in votes.items()},
    )
    packet = dict(
        key=digest(encoded(bind)),
        version=1,
        subject=SUBJECT,
        labels=label.TITLES,
        prompts=label.HEADINGS,
        passages=cards,
    )
    return packet, agreement, sample


def review(path, expected, *, all_rows=False, answers=None):
    packet, agreement, sample = assemble(path, expected, all_rows=all_rows)
    if answers is not None:
        values = json.loads(
            label.base.content(answers), object_pairs_hook=label.base.unique
        )
        return book_review.check(packet, values, agreement, sample)
    name = "review-all.html" if all_rows else "review.html"
    target = book_pool.root(book_pool.root(path) / intake.NAME) / name
    save(target, book_review.render(packet).encode())
    count = len(packet["passages"])
    return dict(
        eligible=False,
        file=name,
        key=packet["key"],
        selected=count,
        required=count - len(sample),
        audit=len(sample),
    )


if __name__ == "__main__":
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--sha256", required=True)
    p.add_argument("--answers", type=Path)
    p.add_argument("--all", action="store_true", dest="all_rows")
    args = p.parse_args()
    print(
        json.dumps(
            review(
                args.folder, args.sha256, all_rows=args.all_rows, answers=args.answers
            ),
            sort_keys=True,
        )
    )
