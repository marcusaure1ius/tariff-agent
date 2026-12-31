"""No real Docker: exercise the one reviewed test-memory transition and rollback."""

import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from qa import stage_memory as m

DB_IMAGE = "sha256:" + "d" * 64
OLD = "a" * 12
NEW = "b" * 12
OLD_IMAGE = "sha256:" + "e" * 64
NEW_IMAGE = "sha256:" + "f" * 64
HISTORY = "a" * 64
ACTIVE = ("a" * 64, "old", DB_IMAGE)
FRESH = ("b" * 64, "new", DB_IMAGE)
REVERTED = ("c" * 64, "prior", DB_IMAGE)
VOLUME = f"{m.VOLUME} {m.guard.PROJECT} test-db 2026-10-01T12:00:00Z"


def test_change_is_limited_to_reviewed_allocator_and_web_pool_settings():
    config = Path("compose.test.yaml").read_bytes()
    assert m.NEW_CONFIG == hashlib.sha256(config).hexdigest()
    reverted = re.sub(
        rb'^      MALLOC_(?:MMAP|TRIM)_THRESHOLD_: "\d+"\n', b"", config, flags=re.M
    )
    reverted = re.sub(
        rb'RADAR_DB_POOL_SIZE: "\d+"', b'RADAR_DB_POOL_SIZE: "8"', reverted
    )
    assert m.OLD_CONFIG == hashlib.sha256(reverted).hexdigest()


@pytest.fixture
def host(monkeypatch):
    state = SimpleNamespace(
        db=ACTIVE, volume=VOLUME, fail=None, steps=[], traces=[], checks=0, active=OLD
    )
    before = {"db": ACTIVE, "speech": ("unchanged",)}

    def docker(*args):
        state.traces.append(args)
        if args[:2] == ("image", "inspect"):
            assert args[-1] == m.IMAGE
            return DB_IMAGE if state.fail != "tag" else "sha256:" + "1" * 64
        if args[:2] == ("volume", "inspect"):
            assert args[-1] == m.VOLUME
            return state.volume
        if args[0] == "inspect":
            assert args[-1] == m.guard.PROJECT + "-" + m.DB + "-1"
            item = dict(
                project=m.guard.PROJECT,
                service=m.DB,
                id=state.db[0],
                image=m.IMAGE,
                digest=DB_IMAGE,
                status="healthy",
                started=state.db[1],
                ports={"5432/tcp": None},
                networks={m.guard.PROJECT + "_private": {}},
                mounts=[
                    dict(
                        Name=m.VOLUME,
                        Type="volume",
                        Destination="/var/lib/postgresql/data",
                        RW=True,
                    )
                ],
            )
            if state.fail == "mount":
                item["mounts"][0]["Name"] = "other"
            if state.fail == "ports":
                item["ports"]["5432/tcp"] = [{}]
            if state.fail == "network":
                item["networks"]["other"] = {}
            if state.fail == "role":
                item["project"] = "outside"
            if state.fail == "health":
                item["status"] = "unhealthy"
            return json.dumps(item)
        assert args[0] == "exec" and state.db[0] in args
        if args[2] == "sh":
            assert state.db == FRESH and "MALLOC_MMAP_THRESHOLD_" in args[-1]
            if state.fail == "env":
                raise RuntimeError("env")
            return ""
        assert "default_transaction_read_only=on" in args[2]
        if "pg_stat_activity" in args[-1]:
            return "1" if state.fail == "connected" else "0"
        assert args[-1] == m.guard.IDLE
        state.checks += 1
        bad = (
            state.fail == "idle"
            and state.db == ACTIVE
            or state.fail == "history"
            and state.db == FRESH
        )
        return "0|0|0|0|0|radar_test|radar_test|on|" + ("wrong" if bad else HISTORY)

    def build(revision):
        def command(*args):
            assert "radar-test-speech" not in args and "down" not in args
            if args[0] == "stop":
                assert args == ("stop", "--timeout", "45", *m.SERVICES)
                state.steps.append(("stop", revision))
                state.active = None
                if state.fail == "stop" and revision == OLD:
                    raise RuntimeError("stop")
            elif args[-1] == m.DB:
                assert args == (*m.WAIT, "--force-recreate", m.DB)
                assert state.active is None
                state.steps.append(("database", revision))
                state.db = FRESH if revision == NEW else REVERTED
                if revision == NEW and state.fail == "start":
                    raise RuntimeError("start")
            else:
                assert args == (*m.WAIT, *m.SERVICES)
                state.steps.append(("clients", revision))
                state.active = revision
                if revision == NEW and state.fail == "clients":
                    raise RuntimeError("clients")

        return command

    def migrate(cmd, image):
        assert image == NEW_IMAGE
        state.steps.append(("migrate", NEW))
        if state.fail == "migration":
            raise RuntimeError("migration")
        if state.fail == "replace":
            state.volume += "123"

    def prepare(*args, **kw):
        assert args == (OLD, NEW, "1.0.0-dev")
        assert (
            kw["previous_config"] == m.OLD_CONFIG and kw["config_hash"] == m.NEW_CONFIG
        )
        return build(OLD), build(NEW), before, {"history_before": HISTORY}

    def verify(revision, digest, history):
        assert digest == (OLD_IMAGE if revision == OLD else NEW_IMAGE)
        assert history == HISTORY and state.active == revision
        if state.fail == "drift" and revision == OLD:
            raise RuntimeError("drift")
        return dict(
            before,
            db=state.db,
            speech=("changed",)
            if state.fail == "speech" and revision == NEW
            else before["speech"],
        )

    monkeypatch.setattr(m.guard, "docker", docker)
    monkeypatch.setattr(m.upgrade, "prepare", prepare)
    monkeypatch.setattr(m.upgrade, "migrate", migrate)
    monkeypatch.setattr(m.upgrade, "inspect", verify)
    monkeypatch.setattr(m.upgrade, "artifact", lambda rev, expected: None)
    state.opts = dict(
        current=OLD,
        candidate=NEW,
        version="1.0.0-dev",
        previous_image=OLD_IMAGE,
        image=NEW_IMAGE,
        config_hash=m.NEW_CONFIG,
        history=HISTORY,
        backup="stage-recovery-20261001T100000Z",
    )
    return state


def test_preview_and_pinned_config(host):
    assert m.transition(**host.opts)["mode"] == "preview"
    assert not host.steps
    host.opts["config_hash"] = "9" * 64
    with pytest.raises(ValueError):
        m.transition(**host.opts, apply=True)
    assert not host.steps


def test_success_preserves_volume_history_and_speech(host):
    result = m.transition(**host.opts, apply=True)
    assert host.steps == [
        ("migrate", NEW),
        ("stop", OLD),
        ("database", NEW),
        ("clients", NEW),
    ]
    assert host.db == FRESH and host.checks == 2 and result["volume"] == m.VOLUME
    assert result["volume_preserved"] and result["speech_preserved"]
    assert result["history_before"] == result["history_after"] == HISTORY


@pytest.mark.parametrize(
    "failure",
    [
        "ports",
        "mount",
        "network",
        "health",
        "role",
        "tag",
        "replace",
        "drift",
        "migration",
    ],
)
def test_preflight_mismatch_preserves_running_services(host, failure):
    host.fail = failure
    with pytest.raises(RuntimeError):
        m.transition(**host.opts, apply=True)
    assert host.active == OLD and host.db == ACTIVE
    assert not host.steps or host.steps == [("migrate", NEW)]


@pytest.mark.parametrize(
    "failure",
    ["stop", "idle", "connected", "start", "clients", "env", "history", "speech"],
)
def test_application_and_database_rollback_without_overwriting_data(host, failure):
    host.fail = failure
    with pytest.raises(RuntimeError):
        m.transition(**host.opts, apply=True)
    assert host.active == OLD and host.steps[-1] == ("clients", OLD)
    if failure in {"stop", "idle", "connected"}:
        assert host.db == ACTIVE
        assert ("database", NEW) not in host.steps
    else:
        assert host.db == REVERTED and host.steps[-2] == ("database", OLD)
