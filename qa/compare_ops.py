"""Compare runs without exposing source URLs or treating a new roster as equivalent."""

import argparse
import json
from collections import Counter
from pathlib import Path

from app import roster
from app.observations import instant
from app.sources import canonical, feeds


def export(s, day):
    """Only on private snapshots. Local-only addresses, counts and capture times."""
    result = []
    for job in sorted(s["jobs"], key=lambda j: j.get("started") or ""):
        if (
            job["target"] != "all"
            or not job.get("finished")
            or (job.get("scheduled") or job.get("started", ""))[:10] != day
        ):
            continue
        observations = []
        for key in job["keys"]:
            item = job.get("results", {}).get(key, {})
            start = instant(item.get("started") or job.get("started") or job["created"])
            end = instant(item.get("finished") or job["finished"])
            records = [
                c
                for c in s["check_history"]
                if c.get("key") == key
                and (
                    item["captureId"] == c.get("captureId")
                    if item.get("captureId")
                    else start <= instant(c["date"]) <= end
                )
            ]
            if len(records) != 1:
                raise ValueError(f"Проверка не связана однозначно с заданием · {key}")
            c = records[0]
            observations.append(
                dict(
                    key=key,
                    attempts=[
                        {
                            k: r[k]
                            for k in ("url", "region", "segment", "state")
                            if k in r
                        }
                        for r in c.get("attempts", [])
                    ],
                    measured=c.get("roster"),
                    date=c["date"],
                    count=c["count"],
                    urls=[entry[0] for entry in c.get("logs", [])],
                    failed=c.get("failed", []),
                    downloads=c.get("downloaded", []),
                    skipped=c.get("skipped", 0),
                    parse=len(c.get("processingErrors", [])),
                )
            )
        result.append(observations)
    return result


def grouped(rows):
    result = {r["key"]: r for r in rows}
    if len(rows) != len(result):
        raise ValueError("На банк или ленту нужна ровно одна проверка")
    return result


def footprint(items):
    addresses = {}
    for k, c in items.items():
        failed = set(c["failed"])
        for link in c["urls"]:
            if not link.startswith("https://"):
                continue
            a = k, canonical(link)
            addresses[a] = (
                addresses.get(a, True) and link not in failed and k not in failed
            )
    return addresses


def aggregate(items, wires):
    banks = [x for k, x in items.items() if k not in wires]
    targets = footprint(items)
    return dict(
        banks=len(banks),
        withFiles=sum(x["count"] > 0 for x in banks),
        fileReceipts=sum(x["count"] for x in banks),
        uniqueFiles=sum(len(set(x.get("downloads") or [])) for x in banks),
        errors=sum(len(x["failed"]) for x in items.values()),
        deferred=sum(x.get("skipped") or 0 for x in items.values()),
        parseErrors=sum(x.get("parse") or 0 for x in items.values()),
        distinct=len(targets),
        failedDistinct=sum(not ok for ok in targets.values()),
    )


def compare(base, runs):
    before = grouped(base)
    if not before or not runs:
        raise ValueError("Нет пары запусков для сравнения")
    wires = feeds({})
    ref = footprint(before)
    result = []
    for items in runs:
        data = grouped(items)
        if not data.keys() >= before.keys():
            raise ValueError("Неполная общая выборка")
        cohort = {k: data[k] for k in before}
        current = footprint(cohort)
        common = ref.keys() & current.keys()
        changes = Counter((ref[k], current[k]) for k in common)
        result.append(
            dict(
                sameCohort=aggregate(cohort, wires),
                full=aggregate(data, wires),
                common=dict(
                    count=len(common),
                    retained=changes[True, True],
                    recovered=changes[False, True],
                    regressions=changes[True, False],
                    failedBoth=changes[False, False],
                    previousOnly=len(ref) - len(common),
                    currentOnly=len(current) - len(common),
                ),
            )
        )
    common = set(ref).intersection(*(footprint(grouped(r)) for r in runs))
    return dict(
        baseline=aggregate(before, wires),
        runs=result,
        commonToAll=dict(
            count=len(common),
            errors=[
                sum(not r[k] for k in common)
                for r in [ref, *(footprint(grouped(i)) for i in runs)]
            ],
        ),
    )


def coverage(runs, manifests):
    # Historical evidence is tied to the deployed build. Never substitute today's registry.
    report = []
    for index, rows in enumerate(runs):
        items = grouped(rows)
        manifest = manifests[index] if index < len(manifests) else None
        if manifest is not None and set(items) != set(manifest["profiles"]):
            raise ValueError("Реестр не совпадает со списком источников")
        counts = []
        for k, row in items.items():
            live = row.get("measured")
            if manifest:
                planned = roster.measure(manifest["profiles"][k], row)
                if live and planned != live:
                    raise ValueError("Реестр при запуске отличался от указанного")
                live = planned
            if not live:
                raise ValueError("Нужен реестр того периода")
            counts.append(live)
        report.append(
            dict(
                build=manifest["build"] if manifest else None, **roster.combined(counts)
            )
        )
    return report


def same_registry(runs, manifests):
    """Same registered profiles across real runs. Keep failures in the denominator.

    Each full manifest is checked against the contemporaneous receipt *before*
    intersection. A new or replaced link cannot silently repair an earlier gap.
    """
    if len(runs) < 2 or len(manifests) != len(runs) or not all(manifests):
        raise ValueError("Для каждого из двух или более запусков нужен реестр")
    coverage(runs, manifests)

    def profiles(m):
        saved = {}
        for bank, rows in m["profiles"].items():
            for item in rows:
                key = (
                    bank,
                    item["kind"],
                    item["url"],
                    item.get("region", ""),
                    item.get("segment", ""),
                )
                if key in saved:
                    raise ValueError("Одна запись реестра указана дважды")
                saved[key] = item
        return saved

    indexes = list(map(profiles, manifests))
    common = set(indexes[0]).intersection(*(x.keys() for x in indexes[1:]))
    if not common:
        raise ValueError("Нет источников, общих для всех запусков")
    states = []
    stats = []
    for manifest, rows, index in zip(manifests, runs, indexes, strict=True):
        got = grouped(rows)
        if any(not row.get("measured") for row in rows):
            raise ValueError("Для сравнения нужен сохранённый результат сверки реестра")
        attempts = {}
        for key, item in index.items():
            measure = roster.measure([item], got[key[0]])
            attempts[key] = next(
                k for k in ("errors", "read", "deferred", "missing") if measure[k]
            )
        state = {k: attempts[k] for k in common}

        def summarize(keys):
            counts = Counter(attempts[k] for k in keys)
            return dict(
                total=len(keys),
                attempted=counts["read"] + counts["errors"],
                **{k: counts[k] for k in ("read", "errors", "deferred", "missing")},
            )

        stats.append(
            dict(
                build=manifest["build"],
                common=summarize(common),
                other=summarize(index.keys() - common),
            )
        )
        states.append(state)
    return dict(
        total=len(common),
        runs=stats,
        alwaysRead=sum(all(row[k] == "read" for row in states) for k in common),
        alwaysFailed=sum(all(row[k] == "errors" for row in states) for k in common),
        neverRead=sum(all(row[k] != "read" for row in states) for k in common),
        improved=sum(
            states[0][k] != "read" and states[-1][k] == "read" for k in common
        ),
        regressed=sum(
            states[0][k] == "read" and states[-1][k] != "read" for k in common
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("current", type=Path)
    parser.add_argument("--rosters", nargs="+", type=Path)
    p = parser.parse_args()
    current = json.loads(p.current.read_text())
    report = compare(json.loads(p.baseline.read_text()), current)
    if p.rosters:
        manifests = [json.loads(path.read_text()) for path in p.rosters]
        report["registry"] = coverage(current, manifests)
        if (
            len(current) > 1
            and len(manifests) == len(current)
            and all(x.get("measured") for r in current for x in r)
        ):
            report["matchingProfiles"] = same_registry(current, manifests)
    print(json.dumps(report, ensure_ascii=False, indent=2))
