"""Blind, local human review of a prospective press sample. Does not unlock a release."""

import argparse
import hashlib
import json
import math
import os
import re
from pathlib import Path

if __package__:
    from .news_label import LABELS, MODELS, PRODUCTS, frame, sha, validated
else:
    from news_label import LABELS, MODELS, PRODUCTS, frame, sha, validated


def consensus(answers):
    values = set(answers)
    if len(values) == 1:
        value = values.pop()
        if isinstance(value, str) and re.fullmatch("[01]{5}", value):
            return value
    return None


# A single predicted topic cannot rule out a second one. Even a unanimous
# negative must be read when the text names a tariff, a product or a service.
TOPIC_WORDS = re.compile(
    r"\b(?:рко\b|расч[её]тн\w*[- ]кассов\w*|расч[её]тн\w+\s+сч[её]т\w*|"
    r"тариф\w*|комисси\w*|эквайринг\w*|овернайт\w*|депозит\w*|"
    r"вклад(?:ы|а|у|ом|е|ов|ам|ами|ах)?\b|накопительн\w*|копилк\w*|"
    r"процент\w*\s+на\s+остат\w*|резерв\w*.{0,30}налог\w*)",
    re.IGNORECASE,
)


def selection(rows, answers, seed):
    """Sample only straightforward negatives. Capture multi-topic stories in full."""
    if len(answers) < 2 or any(set(group) != set(rows) for group in answers.values()):
        raise ValueError("Для каждого материала нужны независимые ответы")
    disputes = set()
    topics = set()
    masks = {}
    for key, row in rows.items():
        mask = consensus(group[key] for group in answers.values())
        if mask is None:
            disputes.add(key)
        elif mask != "00000" or TOPIC_WORDS.search(row["text"]):
            topics.add(key)
        else:
            masks[key] = mask

    def random_order(key):
        return hashlib.sha256((seed + ":" + key).encode()).digest()

    sample = set(sorted(masks, key=random_order)[: math.ceil(len(masks) / 5)])
    selected = sorted(disputes | topics | sample, key=random_order)
    return (
        selected,
        masks,
        dict(
            total=len(rows),
            disputes=len(disputes),
            topics=len(topics),
            audit=len(sample),
            required=len(selected),
        ),
    )


def unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Повтор ключа")
    return data


def assemble(folder, expected):
    rows = frame(folder, expected)
    answers = {m: validated(folder, expected, rows, m) for m in MODELS}
    selected, masks, counts = selection(rows, answers, expected)
    answer_hash = sha(
        "".join(sha((folder / (m + ".jsonl")).read_bytes()) for m in MODELS).encode()
    )
    packet = dict(
        version=1,
        batch=expected,
        labels=LABELS,
        articles=[
            dict(id=k, bank=rows[k]["bank"], url=rows[k]["url"], text=rows[k]["text"])
            for k in selected
        ],
    )
    packet["key"] = sha((expected + answer_hash + json.dumps(selected)).encode())
    return rows, masks, packet, counts


def publish(folder, expected):
    _, _, packet, summary = assemble(folder, expected)
    # The portable document never includes the proposed labels or sampling stratum.
    template = Path(__file__).with_name("news_review.html").read_text()
    payload = json.dumps(packet, ensure_ascii=False).replace("<", "\\u003c")
    output = template.replace("/*BATCH*/", payload)
    path = folder / "review.html"
    if path.exists() and path.read_text() != output:
        raise ValueError("Для текущего файла нужна отдельная копия")
    if not path.exists():
        with path.open("x", encoding="utf-8") as f:
            f.write(output)
    print(json.dumps(dict(summary, eligible=False), ensure_ascii=False))
    return path


def checked(packet, data):
    if (
        not isinstance(data, dict)
        or set(data) != {"key", "version", "answers"}
        or type(data["version"]) is not int
        or data["version"] != packet["version"]
        or data["key"] != packet["key"]
        or not isinstance(data["answers"], dict)
    ):
        raise ValueError("Ответы относятся к другой выборке")
    answers = data["answers"]
    if set(answers) != {x["id"] for x in packet["articles"]}:
        raise ValueError("Получены не все решения или обнаружены лишние карточки")
    if any(
        not isinstance(x, str) or not re.fullmatch("[01]{5}", x)
        for x in answers.values()
    ):
        raise ValueError("Остались вопросы или неопределённые темы")
    return answers


def review(folder, expected, results):
    rows, masks, packet, counts = assemble(folder, expected)
    raw = results.read_bytes()
    accepted = checked(packet, json.loads(raw, object_pairs_hook=unique))
    # Never copy the model labels over the audited decisions. An incorrect
    # consensus sends the remaining stratum back for full human inspection.
    failed = {masks[k] for k in accepted if k in masks and masks[k] != accepted[k]}
    outstanding = {k for k, v in masks.items() if v in failed and k not in accepted}
    summary = dict(counts, eligible=False, secondReview=len(outstanding))
    if outstanding:
        repeat = packet.copy()
        repeat["articles"] = [
            dict(id=k, bank=rows[k]["bank"], url=rows[k]["url"], text=rows[k]["text"])
            for k in sorted(outstanding)
        ]
        repeat["key"] = sha((packet["key"] + sha(raw)).encode())
        html = (
            Path(__file__)
            .with_name("news_review.html")
            .read_text()
            .replace(
                "/*BATCH*/",
                json.dumps(repeat, ensure_ascii=False).replace("<", "\\u003c"),
            )
        )
        path = folder / ("second-" + repeat["key"][:12] + ".html")
        if not path.exists():
            with path.open("x", encoding="utf-8") as out:
                out.write(html)
        return summary, repeat, None
    return summary, None, masks | accepted


def assess(folder, expected, results, second=None):
    summary, repeat, labels = review(folder, expected, results)
    if second and not repeat:
        raise ValueError("Для этой выборки повторная проверка не назначена")
    if repeat and second:
        extra = checked(
            repeat, json.loads(second.read_bytes(), object_pairs_hook=unique)
        )
        _, masks, packet, _ = assemble(folder, expected)
        first = checked(
            packet, json.loads(results.read_bytes(), object_pairs_hook=unique)
        )
        labels = masks | first | extra
        summary.update(secondReview=0, reviewedAgain=len(extra))
    if labels:
        summary["storiesByProduct"] = {
            name: sum(mask[i] == "1" for mask in labels.values())
            for i, name in enumerate(PRODUCTS)
        }
        summary["next"] = (
            "Проверить группы повторных публикаций и план включения в независимую выборку"
        )
    print(json.dumps(summary, ensure_ascii=False))
    return summary


if __name__ == "__main__":
    os.umask(0o077)
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("fingerprint")
    p.add_argument("--answers", type=Path)
    p.add_argument("--second", type=Path)
    args = p.parse_args()
    if args.answers:
        assess(args.folder, args.fingerprint, args.answers, args.second)
    else:
        publish(args.folder, args.fingerprint)
