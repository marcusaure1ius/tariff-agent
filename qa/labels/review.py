"""Produce a portable, local, blinded expert review of the tuning pilot."""

import argparse
import hashlib
import json
import math
import random
import re
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from .fetch import MODELS
    from .spans import parse
else:
    from fetch import MODELS
    from spans import parse


def select(cases, seed):
    groups = defaultdict(list)
    selected = []
    for case in cases:
        if case["reason"] == "agreement":
            groups[case["product"]].append(case)
        else:
            selected.append(case)
    rng = random.Random(seed)
    for group in sorted(groups):
        rows = sorted(groups[group], key=lambda r: r["id"])
        selected.extend(rng.sample(rows, math.ceil(len(rows) * 0.2)))
    rng.shuffle(selected)
    return selected


def build(folder):
    raw = (folder / "questions.json").read_bytes()
    questions = json.loads(raw)
    ids = {item["id"] for item in questions}
    if not questions or len(ids) != len(questions):
        raise ValueError("Пустой набор или повтор вопроса")
    answers = {}
    for name, rev in MODELS.items():
        entries = (folder / (name + ".jsonl")).read_text().splitlines()
        group = {row["id"]: row for row in map(json.loads, entries)}
        if len(group) != len(entries) or set(group) != ids:
            raise ValueError("Состав вопросов не совпал")
        if any(
            v["revision"] != rev or v["model"] != name or v["mode"] != "spans"
            for v in group.values()
        ):
            raise ValueError("Изменилась версия разметки")
        answers[name] = group
    if len(answers) < 2:
        raise ValueError("Нужны две независимые модели")
    for item in questions:
        url = urlsplit(item["url"])
        if (
            item.get("split") != "tuning"
            or not re.fullmatch("[a-f0-9]{64}", item["revision"])
            or url.scheme != "https"
            or not url.hostname
            or url.username
            or url.password
        ):
            raise ValueError("Неизвестная редакция или источник")
        evidence = [
            parse(a[item["id"]]["raw"], item["source"]) for a in answers.values()
        ]
        reason = "agreement"
        if any(v is None or v.get("absent") for v in evidence):
            reason = "no_evidence"
        elif any(v != evidence[0] for v in evidence):
            reason = "disagreement"
        item.update(reason=reason, proposals=evidence)
    seed = hashlib.sha256(raw).hexdigest()
    selected = select(questions, seed)
    report = dict(
        split="tuning",
        batch=seed,
        models=MODELS,
        total=len(questions),
        grounded=sum(q["reason"] == "agreement" for q in questions),
        questions=selected,
    )
    (folder / "audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    template = Path(__file__).with_name("review.html").read_text()
    payload = json.dumps(report, ensure_ascii=False).replace("<", "\\u003c")
    (folder / "review.html").write_text(template.replace("/*SAMPLES*/", payload))
    return {k: v for k, v in report.items() if k in ("total", "grounded")} | dict(
        expert=len(selected)
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    print(build(parser.parse_args().folder))
