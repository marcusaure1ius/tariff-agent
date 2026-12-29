"""Report finished sweeps. A schedule simulation must never be counted as a live day."""

import argparse
import json
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal

from app import cadence, regions, roster, store, triage
from app.observations import instant
from app.sources import feeds, registry


def summarize_run(job, checks, banks, wires, state=None):
    start = instant(job.get("started"))
    end = instant(job.get("finished"))
    if not start or not end or end < start:
        raise ValueError("Запуск не завершён или у него нет корректных отметок времени")
    keys = set(banks) | set(wires)
    totals = Counter()
    registry_counts = []
    reconstructed = False
    observed = {}
    unlinked = []
    for key in sorted(keys):
        item = job.get("results", {}).get(key, {})
        left = instant(item.get("started")) or start
        right = instant(item.get("finished")) or end
        candidates = [
            c
            for c in checks
            if c.get("key") == key
            and (
                c.get("captureId") == item["captureId"]
                if item.get("captureId")
                else left <= instant(c["date"]) <= right
            )
        ]
        if len(candidates) != 1:
            unlinked.append(key)
            continue
        c = candidates[0]
        profile = c.get("roster")
        if profile is None and state is not None:
            profile = roster.coverage(state, key, c)
            reconstructed = True
        registry_counts.append(profile)
        totals["webPages"] += len(c.get("pageIds", []))
        totals["failedLinks"] += len(c.get("failed", []))
        totals["processingErrors"] += len(c.get("processingErrors", []))
        totals["waitingLinks"] += c.get("skipped", 0)
        totals["requests"] += c.get("attempted", 0)
        totals["webTables"] += c.get("tableCount", 0)
        if key in banks:
            totals["files"] += c.get("count", 0)
        for ch in ("news",) if key in wires else ("tariffs", "news"):
            outcome = c.get("freshness", {}).get(ch, {})
            tag = "feeds" if key in wires else ch
            status = outcome.get("status", "unknown")
            totals[tag + "." + status] += 1
            if status in ("checked", "partial"):
                totals[tag + ".read"] += 1
                if ch == "tariffs":
                    observed[key] = cadence.seconds(start, instant(c["date"]))
    full = keys == set(job["keys"]) == set(job.get("done", [])) and not unlinked
    planned = instant(job.get("planned"))
    return dict(
        started=job["started"],
        ended=job["finished"],
        scheduled=job.get("scheduled"),
        delay=cadence.seconds(planned, start),
        delayedProcessing={
            k: cadence.seconds(end, instant(v["recovered"]))
            for k, v in job.get("results", {}).items()
            if v.get("recovered")
        },
        status=job["status"],
        seconds=cadence.seconds(start, end),
        covered=full,
        registered=roster.combined(registry_counts) if full else None,
        reconstructed=reconstructed,
        registryRevision=roster.identity(*(p["revision"] for p in registry_counts))
        if full and registry_counts and all(registry_counts)
        else None,
        unlinked=unlinked,
        cost=job.get("cost"),
        reserved=job.get("reserved", 0),
        counters=dict(totals),
        observed=observed,
    )


def model_day(runs, day, times):
    """Replay measured runtimes at intended slots. Include overnight and first-sweep lag."""
    if not runs or len(runs) != len(times) or not all(r["covered"] for r in runs):
        return None
    slots = [cadence.slot(day, t) for t in times]
    if slots != sorted(set(slots)):
        raise ValueError("Ожидались разные моменты времени по возрастанию")
    starts = []
    end = slots[0]
    for planned, run in zip(slots, runs):
        starts.append(max(planned, end))
        end = starts[-1] + timedelta(seconds=run["seconds"])
    overnight = slots[0] + timedelta(days=1)
    next_start = max(end, overnight)
    common = set.intersection(*(set(r["observed"]) for r in runs))

    # Only compare the same bank across successful reads. A new file on a deferred
    # link can be much later. This model does not bound detection of every link.
    def gaps(i, j, a, b):
        return max(
            [
                cadence.seconds(
                    a + timedelta(seconds=runs[i]["observed"][k]),
                    b + timedelta(seconds=runs[j]["observed"][k]),
                )
                for k in common
            ],
            default=None,
        )

    return dict(
        simulation=True,
        consistentBanks=len(common),
        times=times,
        queueSeconds=[
            cadence.seconds(planned, actual) for planned, actual in zip(slots, starts)
        ],
        firstReady=(starts[0] + timedelta(seconds=runs[0]["seconds"])).isoformat(),
        daytimeSeconds=[
            gaps(i, i + 1, starts[i], starts[i + 1]) for i in range(len(runs) - 1)
        ],
        overnightSeconds=gaps(-1, 0, starts[-1], next_start),
        overflowSeconds=cadence.seconds(overnight, next_start),
    )


def report(s, day):
    day = datetime.fromisoformat(day).date().isoformat()
    runs = [
        summarize_run(j, s["check_history"], registry(s), feeds(s), s)
        for j in s["jobs"]
        if j["target"] == "all"
        and j["status"] in ("done", "partial", "failed")
        and (j.get("scheduled") or j.get("started") or "")[:10] == day
        and j.get("finished")
    ]
    runs.sort(key=lambda r: r["started"])
    times = cadence.times(s["schedule"])
    actual = [r for r in runs if r["scheduled"]]
    expected = [day + "T" + t for t in times] if s["schedule"].get("times") else [day]
    slots_met = [r["scheduled"] for r in actual] == expected and all(
        r["covered"] for r in actual
    )
    digest = next(
        (d for d in s["digests"] if d.get("cutoff") and d.get("day") == day), {}
    )
    targets = actual if slots_met else runs
    today = store.now()[:10]
    rows = store.active_rows(s, today)
    contents = [r for d in s["docs"] for r in d["rows"]]
    counts = triage.summarize(s, today)
    snapshot = dict(
        asOf=store.now(),
        docs=len(s["docs"]),
        activeDocs=sum(d["active"] for d in s["docs"]),
        approved=sum(r["approved"] for r in contents),
        onDate=len(rows),
        coveredBanks=sorted({r["bank"] for r in rows}),
        missingCitations=sum(
            not all(r.get(k) for k in ["doc", "loc", "quote", "start"]) for r in rows
        ),
        history=len(regions.group_events(s["history"])),
        editions=len(s.get("document_events", [])),
        questions=counts["total"],
        classifications=counts["counts"],
        extraction=len(s["queue"]),
        articles=sum(not n.get("duplicate") for n in s["news"]),
    )
    return dict(
        day=day,
        runs=runs,
        scheduledSlotsMet=slots_met,
        allAddressesAttempted=bool(targets)
        and all(
            r["registered"]
            and r["registered"]["total"] > 0
            and r["registered"]["attempted"] == r["registered"]["total"]
            for r in targets
        ),
        stableRegistry=bool(targets)
        and all(r["registryRevision"] for r in targets)
        and len({r["registryRevision"] for r in targets}) == 1,
        scheduledSummary=dict(
            created=digest.get("created"),
            partial=digest.get("partial"),
            outstanding=len(digest.get("outstanding", [])),
        ),
        seconds=sum(r["seconds"] for r in targets),
        modelCost=str(sum(Decimal(str(r["cost"])) for r in targets))
        if targets and all(r["cost"] is not None for r in targets)
        else None,
        reserved=str(sum(Decimal(str(r["reserved"])) for r in targets)),
        scenario=model_day(targets, day, times),
        snapshot=snapshot,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--day", default=store.now()[:10])
    args = parser.parse_args()
    print(json.dumps(report(store.load(), args.day), ensure_ascii=False))
