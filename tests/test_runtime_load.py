import json
import os
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_compare_load import session

from app import roster
from app.sources import feeds, registry
from qa import monitoring_day, stage_resources
from qa import runtime_load as load

REV = "a" * 40
BUILD = REV[:12]
JOB = "3" * 32


def clock(hour):
    return f"2026-12-30T{hour}+03:00"


def capture(start, end):
    services = {}
    for i, name in enumerate(stage_resources.ROLES):
        services[name] = dict(
            {k: 4096 for k in load.READINGS},
            id=f"{i:012x}",
            image="sha256:" + "b" * 64,
            health="healthy",
            started=clock("04:00:00"),
            at=clock(start),
            restarts=0,
            killed=False,
            oom=0,
            oomKill=0,
        )
    return dict(
        build=BUILD,
        begin=clock(start),
        end=clock(end),
        services=services,
        connections="12|5|32",
    )


def state():
    profiles = load.manifest({}, BUILD)["profiles"]
    keys = sorted(profiles)
    history = []
    for key in keys:
        check = dict(
            key=key,
            date=clock("06:00:10"),
            attempts=[dict(row, state="ok") for row in profiles[key]],
        )
        if key == keys[0]:
            check["attempts"][0]["state"] = "error"
        check["roster"] = roster.measure(profiles[key], check)
        history.append(check)
    job = dict(
        id=JOB,
        target="all",
        status="partial",
        started=clock("05:55:00"),
        finished=clock("06:35:00"),
        keys=keys,
        done=keys,
        cost=0,
        reserved=0,
    )
    return dict(jobs=[job], check_history=history, sources=[])


@pytest.fixture
def read_only(monkeypatch):
    from app import db

    handle = Mock()
    handle.execute.return_value.fetchone.return_value = (
        "radar_test",
        "radar_reader",
        "on",
    )
    monkeypatch.setattr(db, "connect", lambda: nullcontext(handle))
    monkeypatch.setattr(monitoring_day.store, "ROOT", Path("/data"))
    volume = SimpleNamespace(f_flag=os.ST_RDONLY)
    real_statvfs = os.statvfs
    monkeypatch.setattr(
        os, "statvfs", lambda path: volume if path == "/data" else real_statvfs(path)
    )
    return handle, volume


def test_writable_mount_rejected_before_reading_database(read_only):
    handle, volume = read_only
    volume.f_flag = 0
    with pytest.raises(ValueError, match="Том"):
        monitoring_day.verify_reader()
    handle.execute.assert_not_called()


@pytest.mark.parametrize(
    "wrong",
    [
        ("other", "radar_reader", "on"),
        ("radar_test", "radar_test", "on"),
        ("radar_test", "radar_reader", "off"),
    ],
)
def test_live_connection_must_be_reader_on_test(read_only, wrong):
    handle, _ = read_only
    handle.execute.return_value.fetchone.return_value = wrong
    with pytest.raises(ValueError, match="роль"):
        monitoring_day.verify_reader()


@pytest.fixture
def evidence(monkeypatch, read_only):
    from app import db

    for name, value in [
        ("RADAR_ENV", "test"),
        ("RADAR_BUILD", BUILD),
        ("RADAR_SCHEDULER", "off"),
        ("PGOPTIONS", "-c default_transaction_read_only=on"),
    ]:
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(db, "url", lambda: "dbname=radar_test")
    monkeypatch.setattr(monitoring_day.store, "load", lambda *keys: state())
    run = monitoring_day.runtime_snapshot(BUILD, JOB)
    return (
        session(False),
        dict(session(True), job=JOB),
        run,
        capture("04:49:01", "04:49:04"),
        capture("06:00:00", "06:00:03"),
        capture("06:35:01", "06:35:10"),
    )


def test_partial_access_does_not_hide_or_invalidate_operational_load(evidence):
    run = evidence[2]
    assert (
        run["registered"]["errors"] == 1
        and run["banks"] == len(registry({}))
        and run["feeds"] == len(feeds({}))
    )
    results = load.validate(REV, *evidence)
    assert (
        len(results) == 10
        and "ошибок 1" in str(results)
        and "private" not in str(results)
    )


@pytest.mark.parametrize(
    ("name", "bad"),
    [
        ("RADAR_ENV", "production"),
        ("RADAR_BUILD", "b" * 12),
        ("RADAR_SCHEDULER", "on"),
        ("PGOPTIONS", ""),
    ],
)
def test_sweep_summary_requires_read_only_exact_build(evidence, monkeypatch, name, bad):
    monkeypatch.setenv(name, bad)
    with pytest.raises(ValueError):
        monitoring_day.runtime_snapshot(BUILD, JOB)


@pytest.mark.parametrize(
    "bad",
    [
        "killed",
        "oom",
        "oomKill",
        "restarts",
        "health",
        "id",
        "image",
        "started",
        "limit",
        "peak",
        "anon",
        "at",
        "db",
        "role",
        "build",
        "begin",
        "connections",
        "boolean",
    ],
)
def test_live_health_and_no_restarts_are_not_enough(evidence, bad):
    sample = evidence[4]
    s = sample["services"]["collector"]
    damage = dict(
        killed=True,
        oom=4,
        oomKill=1,
        restarts=1,
        health="unhealthy",
        id="a" * 12,
        image="sha256:" + "a" * 64,
        started=clock("05:19:29"),
        limit=0,
        peak=4000,
        anon=-1,
        at=clock("05:59:00"),
    )
    if bad in damage:
        s[bad] = damage[bad]
    elif bad == "db":
        sample["connections"] = "32|5|32"
    elif bad == "role":
        sample["services"].pop("db")
    elif bad == "build":
        sample["build"] = "b" * 12
    elif bad == "begin":
        sample["begin"] = clock("05:50:00")
    elif bad == "connections":
        sample["connections"] = "7|0|34"
    elif bad == "boolean":
        s["oomKill"] = False
    with pytest.raises(ValueError):
        load.validate(REV, *evidence)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("status", "failed"),
        ("unlinked", ["one"]),
        ("covered", False),
        ("reserved", 0.01),
        ("cost", None),
        ("reconstructed", True),
        ("registryRevision", "x"),
        ("banks", 19),
        ("feeds", 2),
        ("job", "a" * 32),
        ("build", "1" * 12),
        ("seconds", 2401),
        ("started", clock("06:00:01")),
        ("ended", clock("06:35:12")),
        ("missing", 1),
        ("errors", 0),
        ("attempted", 10),
        ("total", 12),
    ],
)
def test_reject_different_incomplete_or_paid_sweep(evidence, field, value):
    run = evidence[2]
    target = run["registered"] if field in roster.FIELDS else run
    target[field] = value
    with pytest.raises(ValueError):
        load.validate(REV, *evidence)


def test_receipt_replaces_success_even_when_recapture_is_missing(
    evidence, tmp_path, monkeypatch
):
    monkeypatch.setattr(load.receipts, "clean_revision", lambda: REV)
    files = [
        f"idle-{BUILD}.log",
        f"active-{BUILD}.log",
        f"runtime-{BUILD}.json",
        *(f"resource-{BUILD}-{phase}.json" for phase in ("baseline", "mixed", "end")),
    ]
    for name, content in zip(files, evidence, strict=True):
        (tmp_path / name).write_text(json.dumps(content))
    load.collect(tmp_path)
    path = tmp_path / REV / "checks" / "runtime_load.json"
    receipt = json.loads(path.read_bytes())
    assert len(receipt["origin"]["sources"]) == 6 and len(receipt["checks"]) == 10
    (tmp_path / files[-1]).unlink()
    with pytest.raises(FileNotFoundError):
        load.collect(tmp_path)
    assert "fail" in path.read_text()


def test_snapshot_reads_the_identified_test_role_and_never_trusts_status_alone(
    monkeypatch,
):
    calls = []
    role = "collector"

    def docker(*args):
        calls.append(args)
        if args[0] == "inspect":
            return " ".join(
                (
                    "tariff-radar-test",
                    "radar-test-" + role,
                    "c" * 64,
                    "tariff-radar-test:" + BUILD,
                    "sha256:" + "b" * 64,
                    "healthy",
                    "2026-12-30T02:00:00Z",
                    "0",
                    "true",
                    "629145600",
                )
            )
        return "400\n601\noom 4\noom_kill 1\nmax 6\nanon 8\nfile 2\nkernel 3\ninactive_file 4\nusage_usec 91\nthrottled_usec 17"

    monkeypatch.setattr(stage_resources, "docker", docker)
    result = stage_resources.sample("collector", BUILD)
    assert result["restarts"] == 0 and result["health"] == "healthy"
    assert result["killed"] and result["oomKill"] == 1 and result["oom"] == 4
    assert calls[0][-1] == "tariff-radar-test-radar-test-collector-1"
    assert calls[1][0:3] == ("exec", "c" * 64, "cat")
    with pytest.raises(RuntimeError):
        stage_resources.sample("web", BUILD)
    with pytest.raises(RuntimeError):
        stage_resources.sample("collector", "d" * 12)
    with pytest.raises(ValueError):
        stage_resources.sample("other", BUILD)
    assert len(calls) == 4


def test_resource_reader_excludes_other_directories_and_remote_docker(
    monkeypatch, tmp_path
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        stage_resources, "docker", lambda *a: pytest.fail("unexpected docker call")
    )
    with pytest.raises(ValueError):
        stage_resources.capture(BUILD)
    monkeypatch.setattr(
        stage_resources.Path,
        "cwd",
        lambda: stage_resources.Path("/opt/tariff-radar-test"),
    )
    monkeypatch.setenv("DOCKER_CONTEXT", "another")
    with pytest.raises(ValueError):
        stage_resources.capture(BUILD)


@pytest.mark.parametrize("failed", [False, True])
def test_summary_reports_incidents_without_affecting_gate(
    evidence, tmp_path, monkeypatch, failed
):
    monkeypatch.setattr(load.receipts, "clean_revision", lambda: REV)
    if failed:
        evidence[-1]["services"]["collector"].update(oomKill=4, oom=4)
    raw = [
        "idle-" + BUILD + ".log",
        "active-" + BUILD + ".log",
        "runtime-" + BUILD + ".json",
        *[
            "resource-" + BUILD + "-" + tag + ".json"
            for tag in ("baseline", "mixed", "end")
        ],
    ]
    for path, sample in zip(raw, evidence, strict=True):
        (tmp_path / path).write_text(json.dumps(dict(sample, private="private")))
    if failed:
        with pytest.raises(ValueError, match="collector"):
            load.collect(tmp_path)
    else:
        load.collect(tmp_path)
    data = []
    from planning import board

    monkeypatch.setattr(board, "technical_state", data.append)
    folder = tmp_path / REV / "checks"
    load.receipts.publish(folder, REV)
    receipt = data[-1]
    assert receipt["statuses"]["runtime_load"] == ("fail" if failed else "pass")
    assert JOB not in str(receipt) and "private" not in str(receipt)
    details = receipt["sweep"]
    assert details["errors"] == 1 and details["read"] + 1 == details["total"]
    assert details["incidents"] == (
        [dict(service="collector", event="oomKill", count=4)] if failed else []
    )
    assert details["seconds"] == 2400
    assert load.local_panel(folder, "c" * 40) is None
    (tmp_path / raw[-1]).write_text(json.dumps(evidence[-1]))
    load.receipts.publish(folder, REV)
    assert "sweep" not in data[-1]


@pytest.mark.parametrize(
    "bad", ["rev", "wrong_job", "reordered", "negative", "missing"]
)
def test_reject_mismatched_panel_samples(evidence, bad):
    if bad == "rev":
        evidence[5]["build"] = "b" * 12
    elif bad == "wrong_job":
        evidence[2]["job"] = "f" * 32
    elif bad == "reordered":
        evidence[4]["services"]["collector"]["oomKill"] = 1
    elif bad == "negative":
        evidence[5]["services"]["processor"]["restarts"] = -1
    elif bad == "missing":
        del evidence[5]["services"]["speech"]
    with pytest.raises(ValueError):
        load.panel(REV, *evidence)


def test_progress_read_only_anonymous_single_full_run(monkeypatch):
    values = [f"{'b' * 64}|{clock('05:55:00')}|23|11"]

    def docker(*args):
        assert args[0] == "exec" and args[3] == "test-db"
        assert "default_transaction_read_only=on" in args[2]
        assert all(
            s in args[-1]
            for s in ("'jobs'", "'all'", "'running'", "sha256(", "scheduled")
        )
        return "\n".join(values)

    monkeypatch.setattr(stage_resources, "docker", docker)
    row = stage_resources.running("test-db")
    assert row == dict(digest="b" * 64, started=clock("05:55:00"), total=23, done=11)
    values *= 2
    with pytest.raises(ValueError):
        stage_resources.running("test-db")
    values.clear()
    with pytest.raises(ValueError):
        stage_resources.running("test-db")


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "job",
        "build",
        "window",
        "done",
        "total",
        "boolean",
        "identity",
        "counter",
        "missing",
    ],
)
def test_progress_counts_never_pass_a_gate(evidence, tmp_path, monkeypatch, bad):
    from planning import board

    folder = tmp_path / REV / "checks"
    folder.mkdir(parents=True)
    a, b, run, base, _, sample = evidence
    p = dict(
        digest=load.hashlib.sha256(JOB.encode()).hexdigest(),
        started=run["started"],
        total=run["banks"] + run["feeds"],
        done=11,
        private="sensitive",
    )
    sample["progress"] = p
    sample["services"]["db"]["oomKill"] = 1
    if bad == "job":
        p["digest"] = "f" * 64
    if bad == "build":
        sample["build"] = "c" * 12
    if bad == "window":
        p["started"] = clock("06:12:00")
    if bad == "done":
        p["done"] = p["total"] + 1
    if bad == "total":
        p["total"] += 1
    if bad == "boolean":
        p["done"] = True
    if bad == "identity":
        sample["services"]["db"]["id"] = "0" * 12
    if bad == "counter":
        base["services"]["db"]["oomKill"] = 2
    if bad == "missing":
        del sample["services"]["agent"]
    for name, row in [
        (f"idle-{BUILD}.log", a),
        (f"active-{BUILD}.log", b),
        (f"resource-{BUILD}-baseline.json", base),
        (f"resource-{BUILD}-progress.json", sample),
    ]:
        (tmp_path / name).write_text(json.dumps(row))
    records = []
    monkeypatch.setattr(board, "technical_state", records.append)
    load.receipts.publish(folder, REV)
    data = records[0]
    assert data["statuses"]["runtime_load"] == "missing"
    assert "sweep" not in data
    assert not list(folder.iterdir())
    if bad:
        assert "sweepProgress" not in data
    else:
        assert data["sweepProgress"] == dict(
            measuredAt=sample["end"],
            total=p["total"],
            done=11,
            incidents=[dict(service="db", event="oomKill", count=1)],
        )
        assert not any(
            v in str(data) for v in ("sensitive", JOB, p["digest"], "private")
        )
        assert load.local_progress(folder, "b" * 40) is None
