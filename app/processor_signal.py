"""Processor heartbeat for the desk. Never send provider identifiers or credentials."""

import json
import os
import stat
from datetime import datetime, timedelta
from tempfile import NamedTemporaryFile

from . import config, polza, store


def batch(scheduled):
    return (
        int(os.getenv("DAILY_BATCH", "240"))
        if scheduled
        else int(os.getenv("MODEL_BATCH", "24"))
    )


def known(settings):
    if type(settings) is not dict or set(settings) != {
        "version",
        "provider",
        "limit",
        "scheduler",
        "manual",
        "scheduled",
    }:
        return False
    return (
        type(settings["version"]) is int
        and settings["version"] == 1
        and all(type(settings[k]) is bool for k in ("provider", "scheduler"))
        and type(settings["limit"]) in (int, float)
        and 0 <= settings["limit"] <= 1000
        and all(
            type(settings[k]) is int and 0 <= settings[k] <= 2**31 - 1
            for k in ("manual", "scheduled")
        )
    )


def describe():
    try:
        settings = dict(
            version=1,
            provider=bool(config.key()),
            limit=polza.limit(),
            scheduler=os.getenv("RADAR_SCHEDULER", "on") == "on",
            manual=batch(False),
            scheduled=batch(True),
        )
    except (TypeError, ValueError, OverflowError):
        return None
    return settings if known(settings) else None


def publish():
    # Keep mtime compatible with older readers and the container health check.
    # A rolling restart may have web and processor on different revisions.
    file = store.ROOT / ".heartbeat"
    payload = describe()
    with NamedTemporaryFile(dir=store.ROOT, prefix=".pulse-", delete=False) as tmp:
        try:
            if payload:
                tmp.write(json.dumps(payload, separators=(",", ":")).encode("ascii"))
            tmp.close()
            os.replace(tmp.name, file)
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)


def heartbeat(at=None):
    try:
        fd = os.open(
            store.ROOT / ".heartbeat", os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
        )
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                return dict(state="unknown", at=None)
            seen = datetime.fromtimestamp(info.st_mtime, tz=store.TZ)
            # Use wall time after opening the signal. A job snapshot may
            # predate a concurrent write and its timestamp is rounded to seconds.
            if at is None:
                at = datetime.now(store.TZ)
            current = timedelta(0) <= at - seen < timedelta(seconds=150)
            result = dict(
                state="current" if current else "late",
                at=seen.isoformat(timespec="seconds"),
            )
            if current and 0 < info.st_size <= 320:
                try:
                    settings = json.loads(os.read(fd, 321))
                    if known(settings):
                        result["extraction"] = settings
                except (ValueError, TypeError):
                    pass
            return result
        finally:
            os.close(fd)
    except (OSError, ValueError, OverflowError):
        return dict(state="unknown", at=None)
