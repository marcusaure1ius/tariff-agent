from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import cadence, jobs, main, market, polza, store


def at(hour, minute=0, day=29):
    return datetime(2026, 12, day, hour, minute, tzinfo=store.TZ)


def test_regular_day_catchup_and_concurrent_ticks():
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(jobs.tick, [at(19), at(19), at(19).astimezone(UTC)]))
    s = store.load()
    assert [j["scheduled"] for j in reversed(s["jobs"])] == [
        "2026-12-29T06:00",
        "2026-12-29T12:00",
        "2026-12-29T18:00",
    ]
    assert all(len(set(j["keys"])) == 23 for j in s["jobs"])
    assert all(
        j["scheduleAtCreation"]["times"] == list(cadence.DEFAULT) for j in s["jobs"]
    )
    assert len(s["digests"]) == 1
    assert cadence.choose(s["jobs"])["scheduled"].endswith("06:00")
    assert [j["delay"] // 3600 for j in cadence.timeline(s, at(19))["slots"]] == [
        13,
        7,
        1,
    ]


def test_ongoing_morning_work_no_duplicate_digest_or_displacement():
    jobs.tick(at(6))
    first = store.load()["jobs"][0]
    jobs.update(
        first["id"], status="running", done=["alfa"], started=at(6, 3).isoformat()
    )
    # A digest created by an unrelated manual check must not suppress the cutoff.
    market.publish(at(8, 55))
    for hour in (9, 9, 12, 12, 18, 18):
        jobs.tick(at(hour))
    s = store.load()
    assert len(s["jobs"]) == 3
    assert main.overview(s)["job"]["id"] == first["id"]
    morning = [d for d in s["digests"] if d.get("cutoff")]
    assert len(morning) == 1 and morning[0]["partial"]
    assert (
        "alfa" not in morning[0]["outstanding"] and "sber" in morning[0]["outstanding"]
    )
    assert len(morning[0]["outstanding"]) == 22
    plan = cadence.timeline(s, at(18, 2))
    assert plan["queued"] == 2 and plan["next"] == at(6, day=30).isoformat()
    assert plan["slots"][0]["delay"] == 180
    assert plan["slots"][1]["delay"] == 6 * 3600 + 120
    assert plan["slots"][0]["duration"] == 11 * 3600 + 59 * 60
    first = jobs.update(
        first["id"],
        status="partial",
        finished=at(18, 15).isoformat(),
        errors={"sber": "HTTP 403"},
    )
    next_job = cadence.choose(store.load()["jobs"])
    assert next_job["scheduled"].endswith("12:00")
    assert (
        cadence.describe(first, s["schedule"], at(19))["duration"]
        == 12 * 3600 + 12 * 60
    )
    assert cadence.timeline(store.load(), at(19))["slots"][0]["errors"] == {
        "sber": "HTTP 403"
    }


def test_restart_only_visits_unfinished_sources_and_keeps_started(monkeypatch):
    jobs.tick(at(6))
    first = store.load()["jobs"][0]
    jobs.update(
        first["id"],
        status="running",
        started=at(6, 1).isoformat(),
        done=first["keys"][:-1],
    )
    monkeypatch.setattr(store, "now", lambda: at(7, 5).isoformat())
    monkeypatch.setattr(jobs, "run_one", lambda key: 1)
    jobs.tick(at(7))
    jobs.execute(first["id"])
    jobs.tick(at(9))
    state = store.load()
    assert len(state["jobs"]) == 1
    job = state["jobs"][0]
    assert job["status"] == "partial"
    assert list(job["results"]) == first["keys"][-1:]
    assert job["started"] == at(6, 1).isoformat()
    assert state["digests"][0]["partial"]


def test_disabled_and_custom_times_and_invalid_payloads(monkeypatch):
    with TestClient(main.app, headers={"X-Tariff": "local"}) as client:

        def save(**data):
            return client.post("/api/schedule", json={"days": [1], **data})

        for times in [[], ["09:00", "09:00"], ["29:10"], ["02:00"] * 9, ["8:00"]]:
            assert save(times=times).status_code == 422
        assert save(times=["08:30", "11:00"], publish="08:00").status_code == 422
        assert save(times=["14:15", "08:30"], publish="09:15").json()["time"] == "08:30"
        jobs.tick(at(8, 29))
        assert not store.load()["jobs"]
        jobs.tick(at(14, 30))
        assert len(store.load()["jobs"]) == 2
        jobs.tick(at(18, day=30))
        assert len(store.load()["jobs"]) == 2
        assert save(days=[], times=["06:30"]).status_code == 200
        assert cadence.timeline(store.load(), at(18))["next"] is None
        assert save(times=["06:30"]).status_code == 200
        monkeypatch.setenv("RADAR_SCHEDULER", "off")
        plan = cadence.timeline(store.load(), at(19))
        assert plan["slots"][0]["status"] == "off" and not plan["enabled"]


def test_default_schedule_upgrade_no_double_morning():
    with store.LOCK:
        s = store.load()
        s["schedule"] = dict(
            time="06:00", publish="09:00", days=list(range(7)), last=""
        )
        store.commit(s)
    jobs.enqueue("all", "2026-12-29")
    jobs.tick(at(12))
    assert len(store.load()["jobs"]) == 2
    assert store.load()["jobs"][0]["scheduled"] == "2026-12-29T12:00"


def test_run_cost_is_independent_from_chat_and_midnight(monkeypatch):
    monkeypatch.setenv("POLZA_DAILY_LIMIT", "10")
    token = polza.run_id.set("one")
    try:
        spend = polza.tracked(
            lambda n: polza.settle(polza.reserve("test", 1, "test"), n, "ok")
        )
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(spend, [0.1, 0.2]))
        monkeypatch.setattr(
            polza, "day", lambda: (at(18) + timedelta(days=1)).date().isoformat()
        )
        polza.reserve("test", 1, "test")
    finally:
        polza.run_id.reset(token)
    polza.settle(polza.reserve("test", 1, "chat"), 0.8, "ok")
    assert polza.cost_for("one") == {"cost": pytest.approx(0.3), "reserved": 1}
    assert polza.cost_for("two") == {"cost": 0, "reserved": 0}


def running_sweep():
    return dict(
        id="test-live",
        target="all",
        status="running",
        started=at(7).isoformat(),
        keys=["a", "b", "feed"],
        done=["a", "feed"],
        results={
            "a": dict(
                roster=dict(
                    total=7,
                    attempted=5,
                    read=4,
                    errors=1,
                    deferred=1,
                    missing=1,
                    revision="never publish",
                ),
                error="irrelevant",
            ),
            "feed": dict(
                roster=dict(
                    total=1, attempted=1, read=1, errors=0, deferred=0, missing=0
                )
            ),
            "b": dict(roster=dict(total=900)),
        },
    )


def test_sweep_reports_current_completed_scope_and_latest_comparable_history(
    monkeypatch,
):
    from app import desk

    j = running_sweep()
    keys = list(reversed(j["keys"]))
    last = dict(
        id="last",
        target="all",
        keys=keys,
        done=keys,
        started=at(5, 11).isoformat(),
        finished=at(6, 12).isoformat(),
        status="partial",
    )
    history = [
        dict(
            last,
            id="different",
            keys=["x", "y", "z"],
            done=["x", "y", "z"],
            finished=at(6, 59).isoformat(),
        ),
        dict(last, id="truncated", done=keys[:1], finished=at(6, 58).isoformat()),
        dict(last, id="failed", status="failed", finished=at(6, 57).isoformat()),
        dict(last, id="news", target="news", finished=at(6, 56).isoformat()),
        dict(last, id="invalid", started="bad", finished=at(6, 55).isoformat()),
        dict(last, id="overlap", finished=at(7, 1).isoformat()),
        dict(last, id="earlier", finished=at(6, 9).isoformat()),
        last,
    ]
    now = at(7, 26)
    result = dict(
        total=3,
        completed=2,
        seconds=26 * 60,
        previous=dict(seconds=61 * 60, partial=True),
        roster=dict(total=8, attempted=6, read=5, errors=1, missing=1, deferred=1),
    )
    for rows in (history, list(reversed(history))):
        assert cadence.live_sweep(j, [j, *rows], now) == result
    monkeypatch.setattr(store, "now", lambda: now.isoformat())
    monkeypatch.setattr(
        store,
        "load",
        lambda: dict(jobs=[dict(j, id="later", status="queued"), j, *history]),
    )
    monkeypatch.setattr(desk, "agent_state", lambda: "local")
    monkeypatch.setattr(desk, "heartbeat", lambda: None)
    payload = desk.activity()
    assert payload["running"] and payload["checkpoint"] == [j["id"], "running", 2, 0]
    assert payload["sweep"] == result
    assert "never publish" not in str(payload) and "irrelevant" not in str(payload)


@pytest.mark.parametrize(
    "edits",
    [
        dict(status="queued"),
        dict(status="done"),
        dict(target="drain"),
        dict(target="news"),
        dict(keys=[]),
        dict(keys=["a", "a", "feed"]),
        dict(done=["a", "a"]),
        dict(done=["foreign"]),
        dict(keys=None),
        dict(done=None),
    ],
)
def test_only_current_consistent_full_sweeps_have_progress(edits):
    assert cadence.live_sweep(dict(running_sweep(), **edits), [], at(7, 1)) is None


@pytest.mark.parametrize(
    "change",
    [
        dict(missing=0),
        dict(total=1),
        dict(read=5),
        dict(errors=-1, read=6),
        dict(read=4.0),
        dict(deferred=True),
    ],
)
def test_inconsistent_completed_receipt_does_not_turn_into_success(change):
    j = running_sweep()
    j["results"]["a"]["roster"].update(change)
    part = cadence.live_sweep(j, [], at(7, 1))
    assert part["completed"] == 2 and part["roster"] is None


def test_sweep_does_not_invent_times_or_receipts():
    j = running_sweep()
    for value in (None, at(9).isoformat(), "12:00", "2026-12-30"):
        p = cadence.live_sweep(dict(j, started=value, results={}), [], at(7, 1))
        assert p == dict(completed=2, total=3, previous=None, seconds=None, roster=None)
    assert cadence.live_sweep(dict(j, done=[]), [], at(7)) == dict(
        completed=0, total=3, previous=None, seconds=0, roster=None
    )
