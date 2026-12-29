"""Generate a stable, blinded review sample from local public observations."""

import argparse
import csv
import hashlib
import json
import random
import re
from collections import Counter
from pathlib import Path

from . import config, store
from .collect import SIGNAL_TOPICS


def generate(folder):
    s = store.load()
    folder.mkdir(parents=True, exist_ok=True)
    records = {"news": [], "fees": []}
    for item in s["news"]:
        if item.get("duplicate"):
            continue
        records["news"].append(
            (item["url"], item["title"], item["topic"], item.get("model"))
        )
    for d in s["docs"]:
        if not d["active"]:
            continue
        for loc, content in store.pages(d).items():
            for line in content.splitlines():
                if len(line) < 20 or not re.search(
                    r"\d[\s\d]*\s*(руб|₽|%\b|%\s)|бесплатно", line, re.I
                ):
                    continue
                items = [r for r in d["rows"] if r["loc"] == loc and line in r["quote"]]
                if not items:
                    records["fees"].append((d["id"] + " " + loc, line, "", "missing"))
                else:
                    for r in items:
                        records["fees"].append(
                            (
                                d["id"] + " " + loc,
                                line + " · " + r["plan"],
                                r["amount"],
                                r.get("method"),
                            )
                        )
    predictions = {}
    rng = random.Random(619)
    for name, items in records.items():
        rng.shuffle(items)
        # Oversample uncommon events and recognized conditions, retain hard negatives.
        items.sort(
            key=lambda i: (
                i[2] in ("ignore", "") if name == "news" else i[3] == "missing"
            )
        )
        unique = {}
        for src, quote, pred, method in items:
            key = hashlib.sha256((src + quote).encode()).hexdigest()[:20]
            unique.setdefault(key, (src, quote, pred, method))
        sample = list(unique.items())
        first = sample[:100]
        sample = first + rng.sample(
            sample[len(first) :], min(100, len(sample) - len(first))
        )
        with (folder / (name + ".csv")).open(
            "x", encoding="utf-8-sig", newline=""
        ) as out:
            w = csv.writer(out)
            w.writerow(["id", "source", "fragment", "expected"])
            for key, (src, quote, pred, method) in sample:
                w.writerow(
                    [
                        key,
                        src,
                        "'" + quote
                        if quote.startswith(("=", "+", "-", "@"))
                        else quote,
                        "",
                    ]
                )
                predictions[key] = [pred, method]
        print(name, len(sample))
    (folder / "predictions.json").write_text(
        json.dumps(predictions, ensure_ascii=False)
    )


def score(folder):
    predictions = json.loads((folder / "predictions.json").read_text())
    for name in ("news", "fees"):
        c = Counter()
        with (folder / (name + ".csv")).open(encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                expected = r["expected"].strip()
                if not expected or expected == "skip":
                    continue
                pred, method = predictions[r["id"]]
                c["labeled"] += 1
                if name == "news":
                    if expected not in (*SIGNAL_TOPICS, "ignore"):
                        raise ValueError("Invalid label")
                    yes = expected != "ignore"
                    hit = pred in SIGNAL_TOPICS
                    c[
                        "tp" if yes and hit else "fn" if yes else "fp" if hit else "tn"
                    ] += 1
                else:
                    c["extracted"] += int(pred not in ("", None))
                    c["correct"] += int(
                        pred not in ("", None)
                        and float(pred) == float(expected.replace(",", "."))
                    )

        def ratio(a, b):
            return round(a / b, 4) if b else None

        print(
            name,
            dict(c),
            dict(
                precision=ratio(c["tp"], c["tp"] + c["fp"]),
                recall=ratio(c["tp"], c["tp"] + c["fn"]),
            )
            if name == "news"
            else dict(
                accuracy=ratio(c["correct"], c["extracted"]),
                recall=ratio(c["correct"], c["labeled"]),
            ),
        )


if __name__ == "__main__":
    config.init()
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["generate", "score"])
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    (generate if args.command == "generate" else score)(args.folder)
