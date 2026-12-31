"""Dry run of the blinded reader on tuning data. No reference answers or release scores."""

import argparse
import hashlib
import json
import secrets
from collections import Counter, defaultdict
from pathlib import Path

from qa import quality, release


def inspect(folder):
    path = folder / "observations.json"
    raw = path.read_bytes()
    inputs = json.loads(raw, object_pairs_hook=quality.unique)
    if set(inputs) != {"split", "observations"} or inputs["split"] != "tuning":
        raise ValueError("Допустим только проверочный набор без ответов")
    rows = [quality.Observation.model_validate(r) for r in inputs["observations"]]
    if not rows or len(rows) != len({o.id for o in rows}):
        raise ValueError("Нет оригиналов или повторяются вопросы")
    nonce = secrets.token_hex(32)
    digest = hashlib.sha256(raw).hexdigest()
    output = quality.Predictions.model_validate(
        release.execute(
            {
                "dataset": digest,
                "nonce": nonce,
                "inputs": [o.model_dump(mode="json") for o in rows],
            },
            folder / "originals",
        )
    )
    if (output.nonce, output.dataset) != (nonce, digest) or list(output.results) != [
        o.id for o in rows
    ]:
        raise ValueError("Изменился состав контрольных вопросов")
    groups = defaultdict(Counter)
    seen = set()
    files = set()
    for row in rows:
        result = output.results[row.id]
        result.check_kind(row.kind)
        unit = (
            row.product,
            row.kind,
            tuple(
                tuple(sorted(v.digest for v in ref.files())) for ref in row.materials
            ),
        )
        if unit in seen:
            raise ValueError("Повтор редакции")
        seen.add(unit)
        files.update(v.digest for ref in row.materials for v in ref.files())
        totals = groups[row.product]
        totals[row.kind] += 1
        if row.kind == "terms":
            totals["values"] += len(result.facts)
            totals["auto"] += sum(f.auto for f in result.facts)
            totals["empty"] += int(not result.facts)
        if row.kind == "pair":
            totals["changes"] += len(result.changes)
        if row.kind == "news":
            totals["included"] += int(result.relevant)
    return {
        "split": "tuning",
        "eligible": False,
        "dataset": digest,
        "tuning_digests": sorted(files),
        "observations": len(rows),
        "products": dict(groups),
    }


def main():
    args = argparse.ArgumentParser()
    args.add_argument("folder", type=Path)
    result = inspect(args.parse_args().folder)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
