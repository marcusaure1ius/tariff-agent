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
