"""Drill safety and evidence, with Docker replaced by an in-memory recorder."""

import json

import pytest

from qa import collector_rollback as c
from qa import ops_receipts as op

REV = "a" * 40
LIVE = REV[:12]
OLD = "b" * 12
HASH = "e" * 64
IMAGES = ["sha256:" + "c" * 64, "sha256:" + "d" * 64]
VERSION = "1.0.0-dev"


def point(marker):
    return {
        r: (("z" if r != "collector" else marker) * 64, "clock", "image")
        for r in c.ROLES
    }, HASH


def host(monkeypatch, tmp_path, fail=False):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(c, "ROOT", tmp_path)
    for key in ("DOCKER_HOST", "DOCKER_CONTEXT"):
        monkeypatch.delenv(key, raising=False)
    calls = []
    monkeypatch.setattr(c, "docker", lambda *args: IMAGES[int(args[-1].endswith(OLD))])
    targets = []

    def switch(first, next, version, check=False):
        assert first == LIVE and next in {OLD, LIVE} and version == VERSION
        if not check:
            calls.append(next)

    def read(first, current, digest):
        assert first == LIVE and digest == IMAGES[int(current == OLD)]
        targets.append(current)
        if fail and current == OLD:
            raise RuntimeError("unhealthy")
        return point(str(len(targets)))

    monkeypatch.setattr(c, "compose", switch)
    monkeypatch.setattr(c, "snapshot", read)
    return calls, targets


def test_back_to_initial_collector_even_if_previous_is_unhealthy(monkeypatch, tmp_path):
    calls, targets = host(monkeypatch, tmp_path, True)
    with pytest.raises(RuntimeError, match="unhealthy"):
        c.run(LIVE, OLD, VERSION)
    assert calls == [OLD, LIVE] and targets == [LIVE, OLD, LIVE]


def test_drill_requires_distinct_local_artifacts_and_safe_project(
    monkeypatch, tmp_path
):
    calls, targets = host(monkeypatch, tmp_path)
    for old in (LIVE, "../outside", "latest"):
        with pytest.raises(ValueError):
            c.run(LIVE, old, VERSION)
    with pytest.raises(ValueError):
        c.run(LIVE, OLD, "1.0; unstable")
    monkeypatch.setenv("DOCKER_HOST", "tcp://elsewhere")
    with pytest.raises(ValueError):
        c.run(LIVE, OLD, VERSION)
    monkeypatch.delenv("DOCKER_HOST")
    monkeypatch.setattr(c, "docker", lambda *args: IMAGES[0])
    with pytest.raises(ValueError):
        c.run(LIVE, OLD, VERSION)
    assert not calls and not targets


def test_only_named_collector_no_dependencies_build_or_pull(monkeypatch, tmp_path):
    monkeypatch.setattr(c, "ROOT", tmp_path)
    loc = tmp_path / "versions" / LIVE
    loc.mkdir(parents=True)
    (loc / "compose.test.yaml").write_text("test")
    config = tmp_path / ".env.test"
    config.write_text("test")
    config.chmod(0o600)
    commands = []
    monkeypatch.setattr(
        c, "docker", lambda *args, env, timeout: commands.append((args, env))
    )
    c.compose(LIVE, OLD, VERSION)
    ((args, env),) = commands
    assert args[0:3] == ("compose", "-p", "tariff-radar-test")
    assert args[args.index("up") :] == (
        "up",
        "-d",
        "--no-deps",
        "--pull",
        "never",
        "--no-build",
        "--wait",
        "--wait-timeout",
        "120",
        "radar-test-collector",
    )
    assert env["TEST_BUILD"] == LIVE and env["COLLECTOR_BUILD"] == OLD
    config.chmod(0o644)
    with pytest.raises(RuntimeError):
        c.compose(LIVE, OLD, VERSION)
    assert len(commands) == 1


@pytest.mark.parametrize("changed", ["web", "agent", "db", "history", "same"])
def test_no_history_changes_or_unrelated_restart(changed):
    before = point("a")
    after = point("b")
    c.unchanged(before, after)
    if changed == "history":
        after = (after[0], "f" * 64)
    elif changed == "same":
        after = before
    else:
        after[0][changed] = ("changed", "now", "image")
    with pytest.raises(RuntimeError):
        c.unchanged(before, after)


@pytest.mark.parametrize(
    "fault", ["running", "network", "ports", "wrong", "busy", "changed", "none"]
)
def test_preflight_checks_scheduler_mounts_network_ports_and_pending_captures(
    fault, monkeypatch
):
    def docker(*args, **kw):
        if args[0] == "inspect":
            r = args[-1]
            service = r.removeprefix(c.PROJECT + "-").removesuffix("-1")
            record = dict(
                project=c.PROJECT,
                service=service,
                status="healthy",
                started="t",
                id="b" * 64,
                ports={},
                mounts=[],
                image=c.PROJECT + ":" + LIVE,
                digest=IMAGES[0],
                networks={c.PROJECT + "_private": {}, c.PROJECT + "_outbound": {}},
            )
            if service == c.SERVICE:
                if fault == "network":
                    record["networks"]["edge"] = {}
                if fault == "ports":
                    record["ports"] = {"1234": "1234"}
                if fault == "wrong":
                    record["mounts"] = [{"Type": "bind"}]
                if fault == "changed":
                    record["digest"] = IMAGES[1]
            return json.dumps(record)
        if "psql" in args:
            assert "PGOPTIONS=-c default_transaction_read_only=on" in args
            return (
                ("0|0|1" if fault == "busy" else "0|0|0")
                + "|0|0|radar_test|radar_test|on|"
                + HASH
            )
        if "RADAR_SCHEDULER" in args[-1] and fault == "running":
            raise RuntimeError("scheduled")
        return ""

    monkeypatch.setattr(c, "docker", docker)
    if fault == "none":
        assert c.snapshot(LIVE, LIVE, IMAGES[0])[1] == HASH
    else:
        with pytest.raises(RuntimeError):
            c.snapshot(LIVE, LIVE, IMAGES[0])


@pytest.mark.parametrize(
    "counts",
    [
        (0, 0, 0, 0, 0, 0, True),
        (1, 0, 1, 0, 1, 0, True),
        (1, 2, 1, 1, 0, 0, True),
        (2, 2, 1, 1, 0, 1, True),
        (3, 3, 1, 1, 1, 1, True),
        (3, 4, 1, 1, 1, 1, True),
        (6, 4, 2, 2, 2, 2, True),
        (0, 2, 0, 0, 0, 0, False),
        (0, 0, 1, 0, 0, 0, False),
        (1, 0, 1, 1, 0, 0, False),
        (1, 2, 1, 0, 1, 0, False),
        (1, 2, 1, 0, 1, 1, False),
        (2, 4, 1, 2, 0, 0, False),
        (2, 2, 2, 2, 0, 0, False),
        (2, 6, 1, 1, 0, 1, False),
        (2, 0, 2, 1, 1, 0, False),
        (7, 14, 7, 7, 0, 0, False),
    ],
)
def test_event_stage_totals_must_match_document_and_bank_counts(counts):
    before, log, roll = logs()
    alerts, docs, banks, published, waiting, effective, valid = counts
    statement = f"account_history_v1 alerts {alerts} documents {docs} banks {banks} published {published} waiting {waiting} effective {effective}"
    log = log.replace(
        "account_history_v1 alerts 3 documents 2 banks 1 published 1 waiting 1 effective 1",
        statement,
    )
    if valid:
        result = op.validate(REV, before, log, roll)
        assert result["db_restore"]
    else:
        with pytest.raises(ValueError, match="не согласованы"):
            op.validate(REV, before, log, roll)


def test_repeated_or_unversioned_account_history_cannot_be_accepted():
    before, log, roll = logs()
    for variant in (
        log.replace("account_history_v1", "account_history"),
        log.replace(
            "account_history_v1",
            "account_history_v1 alerts 0 documents 0 banks 0 published 0 waiting 0 effective 0\naccount_history_v1",
        ),
    ):
        with pytest.raises(ValueError):
            op.validate(REV, before, variant, roll)


def logs():
    before = dict(
        revision=LIVE,
        backup="stage-recovery-20261230T162700Z",
        bytes=40960,
        history_version=2,
        history_sha256=HASH,
    )
    log = f"""test_recovery {IMAGES[0]} {before["backup"]} {LIVE}
restored_members 21 restored_bytes 37000
verified_role_rules 6
journal_checks 50 digests 4 verified_permissions 6
news_rows 1 verified_permissions 6
verified_progress_permissions 3
history_sha256 {HASH} OK
web_history_v2 editions 5 texts 3 series 2 alerts 2
account_history_v1 alerts 3 documents 2 banks 1 published 1 waiting 1 effective 1
documents 12 originals 10 events 2 news 1 index_days 1
research 4 tasks 2
F31 2026-12-31 1.8 OK
F7 2026-12-31 540 OK
F31 2027-01-01 1.9 OK
F7 2027-01-01 590 OK
verified_seconds 14.76
temporary_recovery_stopped 5483e3cf707e94489d8281c4
strict_recovery_ok
"""
    rollback = dict(
        revision=LIVE,
        previous=OLD,
        history_version=2,
        history_sha256=HASH,
        images=IMAGES.copy(),
        unchanged_services=6,
        restored=True,
        seconds=5,
    )
    return before, log, rollback


@pytest.mark.parametrize(
    "counts",
    [
        "5 6 2 0",
        "0 1 0 0",
        "2 2 3 1",
        "3 1 1 3",
        "3 0 1 2",
        "1 1 0 0",
        "0 0 0 1",
    ],
)
def test_no_delivery_with_invalid_web_archive_counts(counts):
    before, log, roll = logs()
    editions, texts, series, alerts = counts.split()
    bad = log.replace(
        "editions 5 texts 3 series 2 alerts 2",
        f"editions {editions} texts {texts} series {series} alerts {alerts}",
    )
    with pytest.raises(ValueError, match="не согласованы"):
        op.validate(REV, before, bad, roll)


def test_success_needs_two_complete_matching_rehearsals(monkeypatch, tmp_path):
    calls, targets = host(monkeypatch, tmp_path)
    times = iter([10, 15])
    monkeypatch.setattr(
        c, "time", type("Clock", (), {"monotonic": lambda: next(times)})
    )
    actual = c.run(LIVE, OLD, VERSION)
    assert calls == [OLD, LIVE] and targets == [LIVE, OLD, LIVE]
    before, log, roll = logs()
    assert actual == roll and set(op.validate(REV, before, log, actual)) == op.SUITES
    with pytest.raises(ValueError, match="публикаций"):
        op.validate(REV, before, log.replace("news_rows 1", "news_rows 2"), roll)
    for line in log.splitlines():
        with pytest.raises(ValueError):
            op.validate(REV, before, log.replace(line, ""), roll)
    for change in (
        dict(history_version=1),
        dict(images=IMAGES[::-1]),
        dict(previous=LIVE),
        dict(images=IMAGES[:1] * 2),
        dict(restored=False),
        dict(revision=OLD),
        dict(history_sha256="f" * 64),
        dict(unchanged_services=5),
    ):
        with pytest.raises(ValueError):
            op.validate(REV, before, log, dict(roll, **change))
    for change in (
        dict(revision=OLD),
        dict(history_version=1),
        dict(backup="../staging"),
        dict(bytes=0),
        dict(history_sha256="f" * 64),
    ):
        with pytest.raises(ValueError):
            op.validate(REV, dict(before, **change), log, roll)
