"""Count registered addresses separately from discovered links and bank-level progress."""

from collections import Counter, defaultdict

from .capture_contract import identity
from .sources import canonical, feeds, inventory

FIELDS = ("total", "attempted", "read", "errors", "deferred", "missing")


def key(item):
    return canonical(item["url"]), item.get("region", ""), item.get("segment", "")


def coverage(state, bank, check):
    wires = feeds(state)
    planned = (
        [{"url": wires[bank], "kind": "rss"}]
        if bank in wires
        else inventory(state, bank)
    )
    return measure(planned, check)


def measure(planned, check):
    records = defaultdict(set)
    for item in check.get("attempts", []):
        if item.get("url"):
            records[key(item)].add(item["state"])
    totals = Counter()
    for profile in planned:
        folded = records[key(profile)]
        # A URL may open a PDF directly or an HTML index. Attribute a failed
        # parser to the same URL even if transport was successful.
        if "parse_error" in folded:
            totals["errors"] += 1
        elif "ok" in folded:
            totals["read"] += 1
        elif "error" in folded:
            totals["errors"] += 1
        elif "deferred" in folded:
            totals["deferred"] += 1
        else:
            totals["missing"] += 1
    totals["total"] = len(planned)
    totals["attempted"] = totals["read"] + totals["errors"]
    return {
        **{k: totals[k] for k in FIELDS},
        "revision": identity(
            *sorted(
                identity(x["kind"], x["url"], x.get("region", ""), x.get("segment", ""))
                for x in planned
            )
        ),
    }


def combined(coverages):
    parts = list(coverages)
    if not parts or any(not item for item in parts):
        return None
    return {k: sum(p[k] for p in parts) for k in FIELDS}
