"""Offline, one-shot inference. Receives only immutable public inputs on stdin."""

import json
import subprocess
import sys
from decimal import Decimal

from app import documents, feed, terms
from app.collect import SIGNAL_TOPICS
from qa.quality import Change, Fact, Observation, Result, unique


def facts(bank, source):
    start = terms.effective(source.text)
    rows = documents.extract(bank, {source.locator: source.text})
    for row in rows:
        terms.prepare(row, {"start": start})
        if row["amount"] is None:
            continue
        yield (
            row,
            Fact(
                anchor=source.locator,
                number=Decimal(str(row["amount"])),
                unit=row["unit"],
                service=row["service"],
                plan=row["plan"],
                region=row.get("region") or source.region,
                segment=row.get("segment") or source.segment,
                start=row["start"] or None,
                end=row["end"] or None,
                condition=row.get("exception", ""),
                auto=row["approved"],
            ),
        )


def infer(obs):
    source = obs.materials[-1]
    if obs.kind == "news":
        title, _, summary = source.text.partition("\n")
        state = {"news": []}
        feed.merge(
            state,
            [
                dict(
                    bank=obs.bank,
                    title=title,
                    url=source.url,
                    summary=summary,
                    date=source.observed.isoformat(),
                )
            ],
        )
        return Result(relevant=any(n["topic"] in SIGNAL_TOPICS for n in state["news"]))
    current = list(facts(obs.bank, source))
    if obs.kind == "terms":
        return Result(facts=[v for _, v in current])
    previous = list(facts(obs.bank, obs.materials[0]))
    changes = []
    for row, fact in current:
        candidates = [
            (old, v)
            for old, v in previous
            if terms.signature(old) == terms.signature(row)
        ]
        if len(candidates) != 1:
            continue
        old, old_fact = candidates[0]
        if terms.event(old, row):
            changes.append(Change(before=old_fact, after=fact, effective=fact.start))
    return Result(changes=changes)


def main():
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    batch = json.load(sys.stdin, object_pairs_hook=unique)
    results = {}
    for record in batch["inputs"]:
        obs = Observation.model_validate(record)
        if obs.id in results:
            raise ValueError("Повторный идентификатор")
        results[obs.id] = infer(obs).model_dump(mode="json")
    print(
        json.dumps(
            dict(
                dataset=batch["dataset"],
                nonce=batch["nonce"],
                revision=revision,
                results=results,
            )
        )
    )


if __name__ == "__main__":
    main()
