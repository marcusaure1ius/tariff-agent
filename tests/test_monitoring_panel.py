"""The local board is an aggregate view, not a substitute for technical receipts."""

import json
from copy import deepcopy

import pytest

from planning import board
from qa import monitoring_panel as panel


def source():
    return {
        "day": "2026-12-30",
        "snapshot": {
            "asOf": "2026-12-30T09:00:00+03:00",
            "activeDocs": 5,
            "onDate": 8,
            "questions": 2,
            "missingCitations": 0,
            "private": "kept-off-board",
        },
        "scheduleSource": "atCreation",
        "plannedTimes": ["02:00", "06:00", "12:00"],
        "runs": [
            dict(
                scheduled="2026-12-30T02:00",
                started="2026-12-29T23:00:29Z",
                ended="2026-12-29T23:02:36Z",
                status="partial",
                build="a" * 12,
                registryRevision="b" * 64,
                covered=True,
                unlinked=[],
                registered=dict(
                    read=3, total=7, attempted=4, errors=1, missing=2, deferred=1
                ),
                counters={
                    "tariffs.read": 2,
                    "news.read": 3,
                    "feeds.read": 1,
                    "waitingLinks": 18,
                },
                files=["kept-off-board"],
                key="kept-off-board",
            )
        ],
        "notes": "kept-off-board",
    }


def test_only_publish_aggregates_and_keep_unreported_slots_empty():
    raw = source()
    manual = deepcopy(raw["runs"][0])
    manual.update(scheduled=None)
    raw["runs"].append(manual)
    result = panel.project(raw)
    assert "kept-off-board" not in json.dumps(result)
    assert not result["changed"]
    assert result["runs"][1:] == [dict(slot="06:00"), dict(slot="12:00")]
    first = result["runs"][0]
    assert (first["minutes"], first["seconds"]) == (2, 7)
    assert first["read"] == 3 and first["attempted"] == 4
    assert first["avoided"] == 18 and first["deferred"] == 1
    new = deepcopy(raw["runs"][0])
    new.update(
        scheduled="2026-12-30T06:00",
        started="2026-12-30T06:00:02+03:00",
        ended="2026-12-30T06:21:00+03:00",
        registryRevision="c" * 64,
    )
    raw["runs"].append(new)
    assert panel.project(raw)["changed"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("clock", "2026-12-30T03:01:00"),
        ("build", "other"),
        ("registryRevision", "private"),
        ("attempted", 5),
        ("total", 9),
        ("missing", True),
        ("errors", -1),
        ("status", "running"),
        ("unlinked", ["personal-details"]),
        ("covered", False),
        ("scheduled", "2026-12-30T01:59"),
        ("scheduleSource", "mixed"),
        ("plannedTimes", ["02:00", "02:00"]),
        ("duplicate", None),
        ("ended", "2026-12-30T11:00:01+03:00"),
    ],
)
def test_ambiguous_or_incomplete_snapshots_rejected(field, value):
    raw = source()
    r = raw["runs"][0]
    if field == "clock":
        r["started"] = value
    elif field in r["registered"]:
        r["registered"][field] = value
    elif field in raw:
        raw[field] = value
    elif field == "duplicate":
        raw["runs"].append(r)
    else:
        r[field] = value
    with pytest.raises(ValueError):
        panel.project(raw)


def test_monitoring_cannot_replace_the_task_board_or_ci_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(board, "CACHE", tmp_path / "board-cache.json")
    monkeypatch.setattr(board, "render", lambda: None)
    board.technical_state({"revision": "a" * 40})
    report = tmp_path / "source.json"
    report.write_text(json.dumps(source()))
    public = panel.publish(report)
    cache = board.read(board.CACHE)
    assert cache["monitoring"] == public
    assert cache["technical"]["revision"] == "a" * 40
    assert "kept-off-board" not in board.CACHE.read_text()
    with pytest.raises(ValueError):
        board.local_state("tasks", public)
    assert board.read(board.CACHE) == cache


def day_with_load():
    from test_compare_load import session

    raw = source()
    first = raw["runs"][0]
    first.update(
        scheduled="2026-12-30T06:00",
        started="2026-12-30T06:00:00+03:00",
        ended="2026-12-30T06:13:42+03:00",
    )
    raw["scheduledSummary"] = dict(
        created="2026-12-30T08:30:16+03:00",
        partial=True,
        outstanding=0,
        needsCheck=4,
        private="kept-off-board",
    )
    return raw, session(False), session(True)


def test_digest_is_distinct_from_unfinished_tasks_and_session_is_aggregate():
    raw, quiet, busy = day_with_load()
    result = panel.project(raw, [(quiet, busy)])
    assert "private" not in json.dumps(result) and "kept-off-board" not in json.dumps(
        result
    )
    assert result["digest"] == dict(
        clock="08:30:16", partial=True, outstanding=0, needsCheck=4
    )
    assert result["runs"][1]["load"] == dict(idle=8, active=9, matched=4, total=5)
    assert "load" not in result["runs"][0]


@pytest.mark.parametrize(
    "invalid",
    [
        "same",
        "time",
        "prev",
        "after",
        "mid",
        "active",
        "overlap",
        "today",
        "partial",
        "duration",
        "number",
    ],
)
def test_samples_require_a_matching_sweep_and_verifiable_times(invalid):
    raw, quiet, busy = day_with_load()
    if invalid == "same":
        quiet["build"] = busy["build"] = "f" * 12
    if invalid == "time":
        raw["runs"][0]["started"] = "2026-12-30T06:00:05+03:00"
    if invalid == "prev":
        raw["runs"][0]["ended"] = "2026-12-30T06:00:08+03:00"
    if invalid == "after":
        raw["scheduledSummary"]["created"] = "2026-12-30T09:30:00+03:00"
    if invalid == "mid":
        raw["scheduledSummary"]["needsCheck"] = True
    if invalid == "active":
        busy["results"][-1]["collecting"] = False
    if invalid == "overlap":
        raw["runs"].append(
            dict(
                raw["runs"][0],
                scheduled=None,
                started="2026-12-30T04:59:59+03:00",
                ended="2026-12-30T05:00:11+03:00",
            )
        )
    if invalid == "today":
        raw["scheduledSummary"]["created"] = "2026-12-29T06:00:00+03:00"
    if invalid == "partial":
        raw["scheduledSummary"]["partial"] = False
    if invalid == "duration":
        busy["elapsed"] = 60
    if invalid == "number":
        busy["results"][0]["matched"] = True
    with pytest.raises(ValueError):
        panel.project(raw, [(quiet, busy)])


def test_same_session_cannot_be_assigned_twice():
    raw, quiet, busy = day_with_load()
    with pytest.raises(ValueError):
        panel.project(raw, [(quiet, busy), (quiet, busy)])


def collector_pair():
    before = dict(
        services=dict(
            collector=dict(
                id="1" * 12,
                started="2026-12-29T21:00:00Z",
                at="2026-12-29T23:00:35Z",
                oomKill=0,
            )
        )
    )
    after = deepcopy(before)
    after["build"] = "a" * 12
    after["services"]["collector"].update(at="2026-12-29T23:02:05Z", oomKill=1)
    return before, after


def test_memory_incident_is_bound_to_sweep_and_not_a_machine_identifier():
    pair = collector_pair()
    result = panel.project(source(), observations=[pair])
    assert result["runs"][0]["collectorOom"] == 1
    assert "1" * 12 not in json.dumps(result)
    with pytest.raises(ValueError):
        panel.project(source(), observations=[pair, pair])


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("oomKill", 0),
        ("oomKill", True),
        ("started", "2026-12-29T23:00:35Z"),
        ("at", "2026-12-29T23:05:00Z"),
        ("id", "2" * 12),
        ("build", "b" * 12),
    ],
)
def test_memory_incident_cannot_mix_time_versions_or_containers(field, value):
    before, after = collector_pair()
    target = after if field == "build" else after["services"]["collector"]
    target[field] = value
    with pytest.raises(ValueError):
        panel.project(source(), observations=[(before, after)])


def test_restart_during_sweep_is_not_confused_with_a_later_deliberate_deploy():
    before, after = collector_pair()
    for i, sample in enumerate((before, after)):
        sample["build"] = "a" * 12
        row = sample["services"].pop("collector")
        row["restarts"] = i
        sample["services"]["processor"] = row
    row["started"] = "2026-12-29T23:02:01Z"
    row["at"] = "2026-12-29T23:05:05Z"
    pair = (before, after)
    payload = panel.project(source(), restarts=[pair])
    assert payload["runs"][0]["processorRestart"] == "02:02:01"
    for key, value in (
        ("restarts", 2),
        ("started", "2026-12-29T23:04:00Z"),
        ("id", "3" * 12),
    ):
        previous = row[key]
        row[key] = value
        with pytest.raises(ValueError):
            panel.project(source(), restarts=[pair])
        row[key] = previous
