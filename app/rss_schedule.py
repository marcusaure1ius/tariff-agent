"""Lightweight RSS checks between full sweeps. No backfill of missed intervals."""

from datetime import timedelta

from . import store
from .observations import instant

INTERVALS = (30, 60, 120)


def interval(schedule):
    minutes = schedule.get("rssMinutes")
    return minutes if type(minutes) is int and minutes in INTERVALS else 0


def next_check(schedule, jobs, now):
    """Do not enqueue a chain of stale polling jobs after a pause or restart."""
    minutes = interval(schedule)
    days = schedule["days"]
    if not minutes or not days:
        return None
    now = now.astimezone(store.TZ)
    last = max(
        (
            observed
            for job in jobs
            if job.get("target") in ("all", "news")
            if (
                observed := instant(
                    job.get("finished") or job.get("started") or job.get("created")
                )
            )
        ),
        default=None,
    )
    due = max(now, last + timedelta(minutes=minutes)) if last else now
    for offset in range(8):
        if due.weekday() in days:
            return due
        due = (due + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
    return None


def ready(schedule, jobs, now):
    if not interval(schedule) or any(
        j.get("status") in {"queued", "running"} for j in jobs
    ):
        return False
    due = next_check(schedule, jobs, now)
    return bool(due and due <= now)


def summary(job):
    """Listing counters measure discovery before editorial filtering."""
    windows = [
        r["rssWindow"] for r in job.get("results", {}).values() if r.get("rssWindow")
    ]
    return dict(
        checked=len(windows),
        total=len(job.get("keys", [])),
        new=sum(w["new"] for w in windows),
        changed=sum(w["changed"] for w in windows),
        dated=sum(w["dated"] for w in windows),
        gaps=sum(bool(w.get("noOverlap") or w.get("limited")) for w in windows),
    )


def view(schedule, jobs, now, enabled):
    minutes = interval(schedule)
    if not minutes:
        return None
    running = any(j.get("status") in {"queued", "running"} for j in jobs)
    due = next_check(schedule, jobs, now) if enabled and not running else None
    latest = next((j for j in jobs if j.get("rssMinutes")), None)
    return dict(
        minutes=minutes,
        next=due.isoformat(timespec="minutes") if due else None,
        busy=running and enabled,
        last=(
            dict(
                **summary(latest),
                status=latest["status"],
                at=latest.get("finished")
                or latest.get("started")
                or latest.get("created"),
            )
            if latest
            else None
        ),
    )
