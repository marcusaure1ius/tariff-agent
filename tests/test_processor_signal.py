"""The processor exposes its own switches, never the secrets or queue text."""

import json
from datetime import datetime, timedelta

import pytest

from app import desk, queue_metrics, store
from app import processor_signal as pulse


def now():
    return datetime.now(store.TZ)


def test_old_workers_and_late_signals_never_look_enabled():
    path = store.ROOT / ".heartbeat"
    assert desk.heartbeat(now()) == {"at": None, "state": "unknown"}
    path.touch()
    assert desk.heartbeat(now())[
        "state"
    ] == "current" and "extraction" not in desk.heartbeat(now())
    pulse.publish()
    at = datetime.fromtimestamp(path.stat().st_mtime, tz=store.TZ)
    for delta in (-1, 150, 3000):
        out = desk.heartbeat(at + timedelta(seconds=delta))
        assert out["state"] == "late" and "extraction" not in out


def test_only_worker_limits_and_switches_cross_the_boundary(monkeypatch):
    monkeypatch.setenv("MODEL_BATCH", "12")
    monkeypatch.setenv("DAILY_BATCH", "0")
    monkeypatch.setenv("RADAR_SCHEDULER", "off")
    monkeypatch.setenv("POLZA_DAILY_LIMIT", "7")
    monkeypatch.delenv("POLZA_BONUS_DAY", raising=False)
    monkeypatch.setattr(pulse.config, "key", lambda: "synthetic text not allowed in UI")
    pulse.publish()
    path = store.ROOT / ".heartbeat"
    assert path.stat().st_mode & 0o077 == 0
    expected = dict(
        version=1, provider=True, manual=12, scheduled=0, scheduler=False, limit=7
    )
    assert json.loads(path.read_bytes()) == expected
    assert desk.activity()["processor"]["extraction"] == expected
    monkeypatch.setattr(pulse.config, "key", lambda: None)
    monkeypatch.setenv("POLZA_DAILY_LIMIT", "0")
    monkeypatch.setenv("RADAR_SCHEDULER", "on")
    assert desk.heartbeat(now())["extraction"] == expected
    pulse.publish()
    assert desk.heartbeat(now())["extraction"] == dict(
        expected, provider=False, scheduler=True, limit=0
    )
    assert not list(store.ROOT.glob(".pulse-*"))


@pytest.mark.parametrize(
    "change",
    [
        {"provider": "data"},
        {"scheduler": 1},
        {"limit": -1},
        {"limit": float("inf")},
        {"limit": float("nan")},
        {"manual": False},
        {"manual": 1 << 33},
        {"scheduled": -2},
        {"version": 2},
        {"version": True},
        {"unrelated": "unknown"},
    ],
)
def test_reject_invalid_policy_without_losing_liveness(change):
    plan = dict(
        version=1, provider=True, manual=1, scheduled=1, scheduler=True, limit=4
    )
    path = store.ROOT / ".heartbeat"
    path.write_text(json.dumps(dict(plan, **change)))
    info = desk.heartbeat(now())
    assert info["state"] == "current" and "extraction" not in info


def test_special_files_and_partial_writes(tmp_path):
    path = store.ROOT / ".heartbeat"
    target = tmp_path / "other.txt"
    target.write_text("unrelated")
    path.symlink_to(target)
    assert desk.heartbeat(now()) == dict(state="unknown", at=None)
    pulse.publish()
    assert not path.is_symlink() and target.read_text() == "unrelated"
    for payload in (b"not json", b"{}", b"\xff", b" " * 321):
        path.write_bytes(payload)
        out = desk.heartbeat(now())
        assert out["state"] == "current" and "extraction" not in out


def test_bad_batch_cannot_hide_a_live_processor(monkeypatch):
    monkeypatch.setenv("DAILY_BATCH", "?")
    pulse.publish()
    assert desk.heartbeat(now())["state"] == "current"
    assert "extraction" not in desk.heartbeat(now())


def test_summarize_operations_not_human_questions():
    sample = [
        dict(
            doc="private", loc="redacted", index=1, image=True, attempts=1, focus=False
        ),
        dict(
            doc="private",
            parts=[[1, "text", True], [2, "another", False]],
            image=False,
            focus=True,
        ),
        dict(doc="other", index=3, image=False, focus=True, attempts=2),
        dict(doc="other", index=4, image=True, focus=True, attempts=3),
        dict(doc="other", index=5, image=True, attempts=12),
    ]
    compact = queue_metrics.summarize(sample)
    assert compact.stages() == dict(
        first=1, retry=2, ready=3, stalled=2, pictures=1, text=2, priority=2
    )
    assert compact.fragments == 5 and compact.groups == 1 and compact.grouped == 2
    assert "private" not in repr(compact) and "redacted" not in repr(compact)
    assert not any(queue_metrics.summarize([]).stages().values())


def test_job_clock_cannot_predate_an_updated_signal(monkeypatch):
    prior = (now() - timedelta(seconds=1)).isoformat(timespec="seconds")
    monkeypatch.setattr(store, "now", lambda: prior)
    pulse.publish()
    assert desk.activity()["processor"]["state"] == "current"


@pytest.mark.parametrize("timer", [False, True])
def test_actual_worker_drives_full_and_rss_schedules(monkeypatch, timer):
    from app import cadence

    state = store.defaults({})
    state["schedule"].update(
        days=list(range(7)), rssMinutes=30, times=["08:00", "18:00"]
    )
    at = datetime.fromisoformat("2027-01-04T09:11:00+03:00")
    monkeypatch.setenv("RADAR_SCHEDULER", "off" if timer else "on")
    worker = dict(state="current", extraction={"scheduler": timer})
    result = cadence.timeline(state, at, processor=worker)
    assert result["enabled"] == timer and result["paused"] != timer
    assert result["schedulerMismatch"]
    assert bool(result["next"]) == timer and bool(result["rss"]["next"]) == timer
    assert (result["slots"][-1]["status"] == "upcoming") == timer
    for stale in [None, {"state": "current"}, dict(worker, state="late")]:
        result = cadence.timeline(state, at, processor=stale)
        assert result["enabled"] != timer and not result["schedulerMismatch"]


def test_home_snapshot_keeps_queue_separate_from_expert_review(monkeypatch):
    from app import main

    store.initialize()
    with store.LOCK:
        data = store.load()
        data["queue"] = [
            dict(doc="redacted", image=False, index=i, attempts=i // 2)
            for i in range(8)
        ]
        store.commit(data)
    monkeypatch.setenv("RADAR_SCHEDULER", "off")
    pulse.publish()
    monkeypatch.setenv("RADAR_SCHEDULER", "on")
    for compact in (False, True):
        snapshot = main.state(compact=compact)
        assert snapshot["pending"] == 8 and snapshot["review"]["total"] == 0
        q = snapshot["extractionQueue"]
        assert q["first"] == 2 and q["retry"] == 4 and q["stalled"] == 2
        assert snapshot["extractionWorker"]["extraction"]["scheduler"] is False
        assert snapshot["monitoring"]["paused"] and not snapshot["monitoring"]["next"]
        assert "redacted" not in str(snapshot)


@pytest.mark.parametrize("role", ["lead", "editor", "observer"])
def test_queue_totals_are_read_only_for_workspace_members(role):
    from types import SimpleNamespace

    from app import access_api

    staff = SimpleNamespace(admin=False, teams={"rko": role})
    assert access_api.allowed(staff, "GET", "/api/overview/activity")
    assert access_api.allowed(staff, "GET", "/api/state")
    assert not any(
        access_api.allowed(staff, "POST", "/api/run/" + key)
        for key in ["extract", "drain", "portraits"]
    )
    assert access_api.allowed(SimpleNamespace(admin=True), "POST", "/api/run/drain")
