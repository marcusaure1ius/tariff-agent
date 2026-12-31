"""Report finished sweeps. A schedule simulation must never be counted as a live day."""

import argparse
import json
import os
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from app import cadence, regions, roster, store, triage
from app.observations import instant
from app.sources import feeds, registry


def summarize_run(job, checks, banks, wires, profiles=None):
    start = instant(job.get("started"))
    end = instant(job.get("finished"))
    if not start or not end or end < start:
        raise ValueError("Запуск не завершён или у него нет корректных отметок времени")
    keys = set(banks) | set(wires)
    if profiles is not None and set(profiles) != keys:
        raise ValueError("Реестр не совпадает с составом запуска")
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
        if profiles is not None:
            measured = roster.measure(profiles[key], c)
            if profile is not None and measured != profile:
                raise ValueError("Реестр при запуске отличался от указанного")
            reconstructed |= profile is None
            profile = measured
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


def report(s, day, manifests=None):
    day = datetime.fromisoformat(day).date().isoformat()
    jobs = [
        j
        for j in s["jobs"]
        if j["target"] == "all"
        and j["status"] in ("done", "partial", "failed")
        and (j.get("scheduled") or j.get("started") or "")[:10] == day
        and j.get("finished")
    ]
    jobs.sort(key=lambda r: r["started"])
    if manifests is not None and len(jobs) != len(manifests):
        raise ValueError("Передайте снимок реестра для каждого завершённого запуска")
    runs = []
    for i, j in enumerate(jobs):
        profiles = manifests[i]["profiles"] if manifests is not None else None
        if profiles is None:
            # A current address list says nothing about an earlier build. Without
            # contemporaneous measurements leave the coverage fields unknown.
            banks, wires = registry(s), feeds(s)
        else:
            wires = [
                key
                for key, values in profiles.items()
                if values and all(v.get("kind") == "rss" for v in values)
            ]
            banks = set(profiles) - set(wires)
        run = summarize_run(j, s["check_history"], banks, wires, profiles)
        run["build"] = manifests[i]["build"] if manifests is not None else None
        runs.append(run)
    saved = [j.get("scheduleAtCreation") for j in jobs if j.get("scheduled")]
    snapshot_ok = bool(saved and saved[0]) and all(item == saved[0] for item in saved)
    schedule = saved[0] if snapshot_ok else s["schedule"]
    changed = any(saved) and not snapshot_ok
    times = cadence.times(schedule)
    actual = [r for r in runs if r["scheduled"]]
    expected = [day + "T" + t for t in times] if schedule.get("times") else [day]
    slots_met = (
        not changed
        and datetime.fromisoformat(day).weekday() in schedule["days"]
        and [r["scheduled"] for r in actual] == expected
        and all(r["covered"] for r in actual)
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
        scheduleSource="atCreation"
        if snapshot_ok
        else "mixed"
        if changed
        else "current",
        scheduledSlotsMet=slots_met,
        plannedTimes=times if not changed else None,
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
            needsCheck=len(digest["missing"]) if "missing" in digest else None,
        ),
        seconds=sum(r["seconds"] for r in targets),
        modelCost=str(sum(Decimal(str(r["cost"])) for r in targets))
        if targets and all(r["cost"] is not None for r in targets)
        else None,
        reserved=str(sum(Decimal(str(r["reserved"])) for r in targets)),
        scenario=model_day(targets, day, times) if not changed else None,
        snapshot=snapshot,
    )


def verify_reader():
    """Require the agent's actual read-only data mount and database connection."""
    from app import db

    if store.ROOT != Path("/data") or not os.statvfs("/data").f_flag & os.ST_RDONLY:
        raise ValueError("Том данных должен быть подключён только для чтения")
    with db.connect() as connection:
        identity = connection.execute(
            "SELECT current_database(),current_user,current_setting('transaction_read_only')"
        ).fetchone()
    if identity != ("radar_test", "radar_reader", "on"):
        raise ValueError("Для отчёта подключите роль чтения тестовой базы")


def runtime_snapshot(build, job_id):
    """Read one completed test sweep in an isolated agent container."""
    import re

    from psycopg.conninfo import conninfo_to_dict

    from app import db
    from app.sources import inventory

    if (
        not re.fullmatch("[0-9a-f]{12}", build)
        or not re.fullmatch("[0-9a-f]{32}", job_id)
        or os.getenv("RADAR_ENV") != "test"
        or os.getenv("RADAR_BUILD") != build
        or os.getenv("RADAR_SCHEDULER") != "off"
        or os.getenv("PGOPTIONS") != "-c default_transaction_read_only=on"
        or not db.url()
        or conninfo_to_dict(db.url()).get("dbname") != "radar_test"
    ):
        raise ValueError("Нужен агент указанной тестовой сборки только для чтения")
    verify_reader()
    state = store.load("jobs", "check_history", "sources")
    (job,) = [j for j in state["jobs"] if j["id"] == job_id and j["target"] == "all"]
    banks, wires = registry(state), feeds(state)
    profiles = {key: inventory(state, key) for key in banks}
    profiles.update({key: [dict(url=url, kind="rss")] for key, url in wires.items()})
    result = summarize_run(job, state["check_history"], banks, wires, profiles)
    return dict(result, build=build, job=job_id, banks=len(banks), feeds=len(wires))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--day", default=store.now()[:10])
    parser.add_argument("--rosters", type=Path, nargs="+")
    parser.add_argument("--runtime", nargs=2, metavar=("BUILD", "JOB"))
    args = parser.parse_args()
    if args.runtime:
        if args.rosters:
            parser.error("Для одного обхода используется реестр тестовой сборки")
        print(json.dumps(runtime_snapshot(*args.runtime), ensure_ascii=False))
        raise SystemExit()
    manifests = (
        [json.loads(x.read_text()) for x in args.rosters] if args.rosters else None
    )
    print(json.dumps(report(store.load(), args.day, manifests), ensure_ascii=False))
