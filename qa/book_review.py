"""Adjudicate grouped excerpts without giving reviewers model answers or registry dates."""

import argparse
import json
import math
import os
from collections import Counter
from pathlib import Path

from qa import book_evidence, book_passages, book_pool
from qa.labels import book_label as labels
from qa.news_pool import save


def selection(rows, answers, seed, *, all_rows=False, words=False):
    if set(answers) != set(labels.MODELS) or any(
        set(v) != set(rows) for v in answers.values()
    ):
        raise ValueError("По каждому вопросу нужны ответы обеих моделей")
    consensus = {}
    mandatory = set()
    disputes = set()
    # Only an unambiguous classification as a related document is eligible
    # for sampling. An effective/expiry date or any fee could affect a decision.
    for key, row in rows.items():
        values = {v[key] for v in answers.values()}
        if len(values) != 1 or None in values:
            disputes.add(key)
            continue
        consensus[key] = values.pop()
        if (
            row["kind"] != "date"
            or consensus[key] != 3
            or (words and not labels.book_words.cited(row))
        ):
            mandatory.add(key)

    def order(k):
        return labels.sha((seed + "|" + k).encode())

    population = sorted(set(rows) - mandatory - disputes, key=order)
    size = len(population) if all_rows else math.ceil(len(population) / 5)
    sample = set(population[:size])
    selected = sorted(mandatory | sample | disputes, key=lambda k: order("cards|" + k))
    return (
        selected,
        consensus,
        sample,
        dict(
            total=len(rows),
            disputes=len(disputes),
            mandatory=len(mandatory),
            sample=len(sample),
            required=len(selected),
        ),
    )


def assemble(folder, expected, *, all_rows=False, words=False):
    questions, sources = book_passages.build(folder, expected)
    target = folder / book_passages.VERSION
    rows = labels.load_questions(target, sources["questions"])
    if rows != questions["questions"] or labels.content(
        target / "sources.json"
    ) != labels.encoded(sources):
        raise ValueError("Разметка не соответствует оригиналам или страницам")
    answers = {
        m: labels.validated(target, sources["questions"], rows, m, words=words)
        for m in labels.MODELS
    }
    selected, consensus, sample, summary = selection(
        rows, answers, expected, all_rows=all_rows, words=words
    )
    frame = book_pool.verified_json(folder, "frame.json", expected)
    links = {
        v["digest"]: v["url"] for v in frame["entries"] if v["review"] == "pending"
    }
    passages = []
    for key in selected:
        cites = sources["sources"][key]
        hint = cites[0]
        url = links[hint["document"]]
        if not book_pool.URL.fullmatch(url):
            raise ValueError("Адрес источника вне реестра")
        passages.append(
            dict(
                id=key,
                **rows[key],
                bank="УБРиР",
                page=hint["page"],
                offset=hint["offset"],
                document=hint["document"],
                url=f"{url}#page={hint['page']}",
                occurrences=len(cites),
                files=len({cite["document"] for cite in cites}),
            )
        )
    binding = labels.encoded(
        dict(
            protocol=labels.PROTOCOL,
            **(dict(reader=labels.book_words.READER) if words else {}),
            frame=expected,
            sources=labels.sha(labels.encoded(sources)),
            replies={
                m: labels.sha(labels.content(labels.replies(target, m, words=words)))
                for m in labels.MODELS
            },
            prompts=labels.QUESTIONS,
            choices=labels.CHOICES,
            all_rows=all_rows,
            selected=selected,
        )
    )
    packet = dict(
        key=labels.sha(binding),
        subject="rko-passages",
        version=1,
        labels=labels.CHOICES,
        prompts=labels.QUESTIONS,
        passages=passages,
    )
    return packet, summary, consensus, sample


def render(packet):
    template = (
        Path(__file__).with_name("labels").joinpath("news_review.html").read_text()
    )
    payload = json.dumps(packet, ensure_ascii=False, allow_nan=False).replace(
        "<", "\\u003c"
    )
    if template.count("/*BATCH*/") != 1:
        raise ValueError("Изменился шаблон сверки")
    return template.replace("/*BATCH*/", payload)


def publish(folder, expected, *, all_rows=False, words=False):
    packet, summary, _, _ = assemble(folder, expected, all_rows=all_rows, words=words)
    name = (
        "review" + ("-words" if words else "") + ("-all" if all_rows else "") + ".html"
    )
    dest = folder / book_passages.VERSION / name
    if dest.is_symlink():
        raise ValueError("Нельзя заменить ссылку результатом сверки")
    save(dest, render(book_evidence.illustrated(folder, packet)).encode())
    return dict(**summary, eligible=False, key=packet["key"], file=name)


def check(packet, data, consensus, sample):
    if (
        not isinstance(data, dict)
        or set(data) != {"key", "version", "answers"}
        or type(data["version"]) is not int
        or data["version"] != packet["version"]
        or data["key"] != packet["key"]
        or not isinstance(data["answers"], dict)
    ):
        raise ValueError("Ответы относятся к другой разметке")
    values = data["answers"]
    expected = {row["id"] for row in packet["passages"]}
    if set(values) != expected or any(
        type(value) is not str or value not in tuple("01234")
        for value in values.values()
    ):
        raise ValueError("Остались вопросы, пропуски или лишние ответы")
    mismatch = sum(int(values[k]) != consensus[k] for k in sample)
    counts = Counter(row["kind"] for row in packet["passages"])
    return dict(
        reviewed=len(values),
        topics=dict(counts),
        audit=len(sample),
        disagreements=mismatch,
        repeat_all=bool(mismatch and set(consensus) - expected),
        eligible=False,
    )


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("frame")
    parser.add_argument("--all", action="store_true", dest="all_rows")
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--words", action="store_true")
    args = parser.parse_args()
    if args.answers:
        packet, _, consensus, sample = assemble(
            args.folder, args.frame, all_rows=args.all_rows, words=args.words
        )
        results = json.loads(
            labels.content(args.answers), object_pairs_hook=labels.unique
        )
        report = check(packet, results, consensus, sample)
    else:
        report = publish(
            args.folder, args.frame, all_rows=args.all_rows, words=args.words
        )
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
