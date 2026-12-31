"""Moscow-time run slots, summary cutoffs and observable execution times."""

import os
from datetime import datetime, timedelta

from . import roster, rss_schedule, store
from .observations import instant

DEFAULT = ("06:00", "12:00", "18:00")


def times(schedule):
    return sorted(set(schedule.get("times") or [schedule["time"]]))


def slot(day, time):
    return datetime.fromisoformat(f"{day}T{time}").replace(tzinfo=store.TZ)


def descriptors(schedule, dt):
    local = dt.astimezone(store.TZ)
    if local.weekday() not in schedule["days"]:
        return
    day = local.date().isoformat()
    for time in times(schedule):
        start = slot(day, time)
        # Old clients POST a single "time" and persist one key per date.
        key = day + "T" + time if schedule.get("times") else day
        yield key, start


def scheduled_at(job, schedule):
    if job.get("planned"):
        return instant(job["planned"])
    key = job.get("scheduled")
    if not key:
        return None
    return slot(key[:10], key[11:] or schedule["time"])


def choose(jobs):
    """Show a running job even when a later slot has been enqueued."""
    for status in ["running", "queued"]:
        for j in reversed(jobs):
            if j["status"] == status:
                return j
    return None


def seconds(start, end):
    return max(0, int((end - start).total_seconds())) if start and end else None


def _source_set(values):
    if not isinstance(values, list) or not all(
        isinstance(x, str) and x for x in values
    ):
        return None
    keys = set(values)
    return keys if len(keys) == len(values) else None


def _job_time(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value)
    except (ValueError, OverflowError):
        return None
    return stamp if stamp.tzinfo else None


def _previous_sweep(jobs, keys, started):
    # Compare elapsed time only. A bank can have a different list of URLs
    # today, so never reuse historical totals to estimate today's coverage.
    previous = None
    for item in jobs:
        if item.get("target") != "all" or item.get("status") not in ("done", "partial"):
            continue
        ended = _job_time(item.get("finished"))
        if not ended or ended > started or (previous and ended <= previous[0]):
            continue
        began = _job_time(item.get("started"))
        if (
            not began
            or began >= ended
            or _source_set(item.get("keys")) != keys
            or _source_set(item.get("done")) != keys
        ):
            continue
        previous = (
            ended,
            dict(
                seconds=seconds(began, ended),
                partial=item["status"] == "partial" or bool(item.get("partial")),
            ),
        )
    return previous[1] if previous else None


def _completed_roster(done, results):
    # Frozen registered URLs of the completed sources only. The current
    # download has no receipt yet. Missing evidence must not become zeroes.
    if not isinstance(results, dict):
        return None
    parts = []
    for key in done:
        row = results.get(key)
        part = row.get("roster") if isinstance(row, dict) else None
        if not isinstance(part, dict) or any(
            type(part.get(k)) is not int or part[k] < 0 for k in roster.FIELDS
        ):
            return None
        if (
            part["attempted"] != part["read"] + part["errors"]
            or part["total"] != part["attempted"] + part["deferred"] + part["missing"]
        ):
            return None
        parts.append(part)
    return roster.combined(parts)


def live_sweep(job, jobs, now):
    """Safe, lightweight projection for the ongoing full market check."""
    if not job or job.get("status") != "running" or job.get("target") != "all":
        return None
    keys = _source_set(job.get("keys"))
    done = _source_set(job.get("done"))
    if not keys or done is None or not done <= keys:
        return None
    start = _job_time(job.get("started"))
    if start and start > now:
        start = None
    return dict(
        total=len(keys),
        completed=len(done),
        seconds=seconds(start, now),
        previous=_previous_sweep(jobs, keys, start) if start else None,
        roster=_completed_roster(done, job.get("results")),
    )


def describe(job, schedule, now):
    planned = scheduled_at(job, schedule)
    started = instant(job.get("started"))
    finished = instant(job.get("finished"))
    waiting = job.get("status") == "queued"
    return dict(
        id=job["id"],
        planned=planned.isoformat() if planned else None,
        started=job.get("started"),
        finished=job.get("finished"),
        status=job["status"],
        stage=job.get("stage"),
        scheduled=job.get("scheduled"),
        delay=seconds(planned, now if waiting else started),
        duration=seconds(
            started, finished or (now if job["status"] == "running" else None)
        ),
        done=len(set(job["done"]).intersection(job["keys"])),
        total=len(job["keys"]),
        errors=job.get("errors", {}),
        cost=job.get("cost"),
        **(
            {"extractionSummary": job["extractionSummary"]}
            if job.get("extractionSummary")
            else {}
        ),
        recovered={
            k: v["recovered"]
            for k, v in job.get("results", {}).items()
            if v.get("recovered")
        },
        roster=roster.combined(
            job.get("results", {}).get(k, {}).get("roster") for k in job["keys"]
        )
        if len(job["done"]) == len(job["keys"])
        else None,
        files=sum(i.get("files", 0) for i in job.get("results", {}).values()),
        deferred=sum(i.get("pending", 0) for i in job.get("results", {}).values()),
    )


def timeline(s, now=None, *, processor=None):
    now = (now or instant(store.now())).astimezone(store.TZ)
    schedule = s["schedule"]
    full = [j for j in s["jobs"] if j.get("target") == "all"]
    today = now.date().isoformat()
    actual = {j.get("scheduled"): j for j in full if j.get("scheduled")}
    # This is a display projection. Only the processing service runs the timer.
    configured = os.getenv("RADAR_SCHEDULER", "on") == "on"
    signal = (
        processor.get("extraction")
        if processor and processor.get("state") == "current"
        else None
    )
    running = signal["scheduler"] if signal else configured
    enabled = running and bool(schedule["days"])
    result = []
    if schedule.get("times") and today in actual:
        actual.setdefault(today + "T" + schedule["time"], actual[today])
    for key, time in descriptors(schedule, now):
        if key in actual:
            result.append(describe(actual[key], schedule, now))
        else:
            result.append(
                dict(
                    planned=time.isoformat(),
                    scheduled=key,
                    status="off"
                    if not enabled
                    else "upcoming"
                    if time > now
                    else "late",
                    delay=seconds(time, now) if enabled and time < now else None,
                )
            )
    upcoming = (
        next(
            (
                start.isoformat()
                for offset in range(8)
                for key, start in descriptors(schedule, now + timedelta(days=offset))
                if start > now and key not in actual
            ),
            None,
        )
        if enabled
        else None
    )
    return dict(
        enabled=enabled,
        paused=not running,
        schedulerMismatch=running != configured,
        next=upcoming,
        rss=rss_schedule.view(schedule, s["jobs"], now, enabled),
        slots=result,
        today=today,
        runs=[describe(j, schedule, now) for j in full[:12]],
        queued=sum(1 for j in full if j["status"] == "queued"),
        cutoff=next(
            (
                d["created"]
                for d in s["digests"]
                if d["day"] == today and d.get("cutoff")
            ),
            None,
        ),
    )
