"""Count registered addresses separately from discovered links and bank-level progress."""

from collections import Counter, defaultdict

from .capture_contract import identity
from .sources import canonical, feeds, inventory

FIELDS = ("total", "attempted", "read", "errors", "deferred", "missing")


def key(item):
    return canonical(item["url"]), item.get("region", ""), item.get("segment", "")


def planned_links(state, bank):
    wires = feeds(state)
    return (
        [{"url": wires[bank], "kind": "rss"}]
        if bank in wires
        else inventory(state, bank)
    )


def coverage(state, bank, check):
    return measure(planned_links(state, bank), check)


def observations(check):
    records = defaultdict(set)
    for item in check.get("attempts", []):
        if item.get("url"):
            records[key(item)].add(item["state"])
    return records


def counts(groups):
    totals = Counter()
    for folded in groups:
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
    totals["attempted"] = totals["read"] + totals["errors"]
    totals["total"] = totals["attempted"] + totals["deferred"] + totals["missing"]
    return {k: totals[k] for k in FIELDS}


def measure(planned, check):
    return registered_counts(planned, observations(check))


def registered_counts(planned, records):
    return {
        **counts(records.get(key(profile), ()) for profile in planned),
        "revision": identity(
            *sorted(
                identity(x["kind"], x["url"], x.get("region", ""), x.get("segment", ""))
                for x in planned
            )
        ),
    }


def breakdown(state, bank, check):
    """Freeze scope together with the ordered, normalised attempt log.

    Count each profile once, but retain all of its operations for diagnostics.
    Indexing the log avoids storing the same list of discovered URLs twice.
    """
    planned = planned_links(state, bank)
    records = observations(check)
    known = {key(item) for item in planned}
    return {
        "roster": registered_counts(planned, records),
        "linkScope": {
            "registered": [
                i
                for i, item in enumerate(check.get("attempts", []))
                if item.get("url") and key(item) in known
            ],
            "missing": [
                {
                    field: item[field]
                    for field in ("url", "kind", "region", "segment")
                    if item.get(field)
                }
                for item in planned
                if key(item) not in records
            ],
            "additional": counts(v for k, v in records.items() if k not in known),
        },
    }


def display_checks(state):
    """Only reconstruct a legacy split if its original registry is provably unchanged."""
    output = {}
    for bank, check in state.get("checks", {}).items():
        if "linkScope" not in check and check.get("roster", {}).get("revision"):
            split = breakdown(state, bank, check)
            if split["roster"] == check["roster"]:
                check = dict(check, **split)
        output[bank] = check
    return output


def error_origins(check, channel, errors):
    # Channel figures describe failed operations, not distinct addresses.
    if not errors or "linkScope" not in check:
        return {}
    known = set(check["linkScope"]["registered"])
    failures = [
        i
        for i, row in enumerate(check.get("attempts", []))
        if row.get("channel") == channel and row["state"] in ("error", "parse_error")
    ]
    if len(failures) != errors:
        return {}
    registered = sum(i in known for i in failures)
    return {
        "errorOrigins": {"registered": registered, "additional": errors - registered}
    }


def summary(check):
    if not check.get("roster"):
        return {}
    result = {"roster": {k: check["roster"][k] for k in FIELDS}}
    if "linkScope" in check:
        result["additional"] = check["linkScope"]["additional"]
    return result


def combined(coverages):
    parts = list(coverages)
    if not parts or any(not item for item in parts):
        return None
    return {k: sum(p[k] for p in parts) for k in FIELDS}
