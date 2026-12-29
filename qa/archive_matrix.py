"""Reconstruct a past matrix from two tariff exports and an archived extraction cache.

No database access, restore, file extraction, external requests or mutation. The
result is an estimate because a cache mtime is not a row insertion timestamp.
"""

import argparse
import hashlib
import json
import re
import tarfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from app import store, triage
from qa.review import legacy_filter


def at(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("Укажите время и часовой пояс")
    return dt.astimezone(store.TZ)


def versions(docs, cutoff):
    before = [d for d in docs if at(d["date"]) <= cutoff]
    superseded = {d.get("previous") for d in before}
    future = {d.get("previous") for d in docs if at(d["date"]) > cutoff}
    return [
        dict(d, active=True)
        for d in before
        if d["id"] not in superseded
        and (d["active"] or d["id"] in future)
        and not d.get("duplicateOf")
    ]


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False)


def key(row, location=True):
    # IDs are assigned anew when a parsed fragment is attached to a document.
    omit = {"id", "sameEvidence", "reusedFrom", "revision"}
    if not location:
        omit.add("loc")
    text = canonical({k: v for k, v in row.items() if k not in omit})
    return hashlib.sha256(text.encode()).digest()


def archive_rows(path):
    with tarfile.open(path, mode="r|gz") as archive:
        for member in archive:
            if not member.isfile() or not re.fullmatch(
                r"(?:\./)?extracted/(?:v2-)?[a-f0-9]{64}", member.name
            ):
                continue
            if not 0 < member.size <= 4000000:
                raise ValueError("Проверьте размер сохранённого фрагмента")
            stamp = datetime.fromtimestamp(member.mtime, store.TZ)
            with archive.extractfile(member) as stream:
                for row in json.load(stream)[0]:
                    yield row, stamp


def signature(doc, row):
    return canonical([doc["id"], doc["hash"], row])


def reconstruct(prior, later, evidence, cutoff):
    day = cutoff.astimezone(store.TZ).date().isoformat()
    earlier = {
        signature(d, r) for d in prior for r in d["rows"] if at(d["date"]) <= cutoff
    }
    docs = versions(later, cutoff)
    index = defaultdict(set)
    wanted = {key(r, False) for d in docs for r in d["rows"]}
    for row, stamp in evidence:
        if key(row, False) in wanted:
            index[key(row)].add(stamp)
            index[key(row, False)].add(stamp)
    origins = Counter()
    excluded = Counter()
    selected = []
    signatures = []
    banks = Counter()
    for d in docs:
        rows = []
        for r in d["rows"]:
            if r.get("approved") or r.get("status") == "rejected":
                rows.append(r)
                continue
            if not legacy_filter(d, r, day):
                continue
            identity = signature(d, r)
            loose = index.get(key(r, False))
            exact = index.get(key(r))
            times = exact or loose
            if identity in earlier:
                source = "earlier"
            elif r.get("method") == "parser":
                source = "atIngest"
            elif (
                not times
                or min(times) <= cutoff < max(times)
                or (loose and (min(times) <= cutoff) != (min(loose) <= cutoff))
            ):
                origins["unknown"] += 1
                continue
            elif min(times) > cutoff:
                excluded[(d["bank"], min(times).date().isoformat())] += 1
                continue
            else:
                source = "cache" if exact else "sameText"
            origins[source] += 1
            signatures.append(identity)
            banks[d["bank"]] += 1
            rows.append(r)
        selected.append(dict(d, rows=rows))
    review = triage.summarize(
        {"docs": selected}, day, filter_row=lambda d, r: legacy_filter(d, r, day)
    )
    assert len(signatures) == review["pending"]
    return dict(
        estimate=True,
        at=cutoff.isoformat(),
        documents=len(docs),
        pending=review["pending"],
        unknown=origins["unknown"],
        origins=dict(origins),
        excluded=[
            dict(bank=b, date=k, rows=n) for (b, k), n in sorted(excluded.items())
        ],
        banks=dict(banks),
        counts={g: review["counts"][g] for g in triage.GROUPS},
        missing=review["missing"],
        questions=review["total"],
        fingerprint=hashlib.sha256("\n".join(sorted(signatures)).encode()).hexdigest(),
    )


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("prior", type=Path)
    args.add_argument("later", type=Path)
    args.add_argument("fragments", type=Path)
    args.add_argument("--at", required=True, type=at)
    cli = args.parse_args()
    report = reconstruct(
        json.loads(cli.prior.read_bytes())["docs"],
        json.loads(cli.later.read_bytes())["docs"],
        archive_rows(cli.fragments),
        cli.at,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
