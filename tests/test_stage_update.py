"""The code-only updater is exercised through a fake, single-project Docker engine."""

import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from qa import stage_update as u

CURRENT = "a" * 12
TARGET = "b" * 12
OLD = "sha256:" + "a" * 64
NEW = "sha256:" + "b" * 64
HISTORY = "0" * 64
LABEL = "stage-recovery-20261201T204215Z"
VERSION = "1.0.0-dev"
MIGRATE = "c" * 64
OWNER = u.guard.PROJECT
CONFIG = b"example"
CONFIG_SHA = hashlib.sha256(CONFIG).hexdigest()


@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    root = Path.cwd()
    monkeypatch.setattr(u.guard, "ROOT", root)
    for key in ("DOCKER_HOST", "DOCKER_CONTEXT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(
        u.shutil, "disk_usage", lambda path: SimpleNamespace(free=10 * 1024**3)
    )
    env = root / ".env.test"
    env.write_bytes(b"")
    env.chmod(0o600)
    for key in (CURRENT, TARGET):
        base = root / "versions" / key
        base.mkdir(parents=True)
        (base / "compose.test.yaml").write_bytes(CONFIG)
    point = root / "backups" / LABEL
    point.mkdir(parents=True)
    lines = []
    for key in ("test.dump", "files.tar"):
        path = point / key
        path.write_bytes(b"test")
        lines.append(hashlib.sha256(path.read_bytes()).hexdigest() + "  " + key)
    (point / "SHA256SUMS").write_text("\n".join(lines) + "\n")
    state = SimpleNamespace(
        active=CURRENT, fail=None, trace=[], commands=[], prepared=0
    )

    def docker(*args, env=None, timeout=50):
        state.trace.append(args)
        if args[:2] == ("image", "inspect"):
            return {OWNER + ":" + TARGET: NEW, OWNER + ":" + CURRENT: OLD}[args[-1]]
        if args[0] == "compose":
            assert args[:4] == ("compose", "-p", OWNER, "--env-file")
            rev = env["TEST_BUILD"]
            assert env["COLLECTOR_BUILD"] == rev and env["TEST_VERSION"] == VERSION
            assert args[5:7] == (
                "-f",
                str(root / "versions" / rev / "compose.test.yaml"),
            )
            cmd = args[7:]
            if cmd == ("config", "--quiet"):
                return ""
            if cmd == ("ps", "--all", "--quiet", "radar-test-migrate"):
                return MIGRATE
            assert env["TEST_SCHEDULER"] == "off"
            assert cmd[:6] == ("up", "-d", "--no-deps", "--pull", "never", "--no-build")
            assert "radar-test-db" not in cmd and "radar-test-speech" not in cmd
            state.commands.append((rev, cmd[6:]))
            if cmd[-1] == "radar-test-migrate":
                state.prepared += 1
                return ""
            assert cmd[6:9] == ("--wait", "--wait-timeout", "165")
            assert set(cmd[9:]) == {"radar-test-" + role for role in u.APPLICATIONS}
            state.active = rev
            if state.fail == "startup" and rev == TARGET:
                raise RuntimeError("unhealthy")
            return ""
        if args[0] == "inspect":
            assert args[-1] == MIGRATE
            if "State.Status" in args[2]:
                return "exited 0"
            if state.fail == "foreign":
                return "unrelated"
            return f"{OWNER} radar-test-migrate {NEW}"
        if args == ("wait", MIGRATE):
            return "1" if state.fail == "migration" else "0"
        raise AssertionError(args)

    def snapshot(rev, target, digest):
        assert rev == target == state.active
        assert digest == (OLD if rev == CURRENT else NEW)
        roles = {
            k: (k, "start", digest if k in u.APPLICATIONS else k) for k in u.guard.ROLES
        }
        history = HISTORY
        if state.fail == "busy" and state.prepared:
            raise RuntimeError("queued")
        if state.fail == "changed" and rev == TARGET:
            history = "9" * 64
        if state.fail == "wrong" and rev == TARGET:
            roles["web"] = ("web", "start", OLD)
        if state.fail == "restart" and rev == TARGET:
            roles["speech"] = ("speech", "later", "speech")
        return roles, history

    monkeypatch.setattr(u.guard, "docker", docker)
    monkeypatch.setattr(u.guard, "snapshot", snapshot)
    state.opts = dict(
        current=CURRENT,
        candidate=TARGET,
        version=VERSION,
        previous_image=OLD,
        image=NEW,
        config_hash=CONFIG_SHA,
        history=HISTORY,
        backup=LABEL,
    )
    state.root = root
    return state


def test_preview_never_starts_a_container(host):
    assert u.update(**host.opts)["mode"] == "preview"
    assert not host.commands
    assert all("up" not in c for c in host.trace)


def test_only_named_test_applications_and_migration(host):
    result = u.update(**host.opts, apply=True)
    assert result["mode"] == "applied" and result["target"] == TARGET
    assert result["migration"] == 0 and result["db_and_asr_preserved"]
    assert result["history_after"] == result["history_before"] == HISTORY
    assert [c[0] for c in host.commands] == [TARGET, TARGET]
    assert host.active == TARGET


@pytest.mark.parametrize(
    "issue", ["foreign", "migration", "busy", "startup", "changed", "restart", "wrong"]
)
def test_failed_preparation_or_switch_returns_to_the_previous_test_image(host, issue):
    host.fail = issue
    with pytest.raises(RuntimeError):
        u.update(**host.opts, apply=True)
    assert host.active == CURRENT
    versions = [v for v, _ in host.commands]
    if issue in {"foreign", "migration", "busy"}:
        assert versions == [TARGET]
    else:
        assert versions == [TARGET, TARGET, CURRENT]


@pytest.mark.parametrize(
    "issue",
    [
        "unpinned",
        "image",
        "compose",
        "other",
        "current",
        "same",
        "version",
        "recovery",
        "manifest",
        "digest",
        "history",
        "permission",
        "space",
        "context",
        "symlink",
    ],
)
def test_preflight_failure_does_not_change_any_containers(host, monkeypatch, issue):
    if issue == "unpinned":
        host.opts["current"] = "latest"
    if issue == "image":
        host.opts["image"] = "sha256:" + "9" * 64
    if issue == "compose":
        (host.root / "versions" / TARGET / "compose.test.yaml").write_bytes(b"changed")
    if issue == "other":
        monkeypatch.chdir(host.root / "backups")
    if issue == "current":
        host.opts["previous_image"] = NEW
    if issue == "same":
        host.opts["candidate"] = CURRENT
    if issue == "version":
        host.opts["version"] = "1.0.0"
    if issue == "recovery":
        host.opts["backup"] = "../" + LABEL
    if issue == "manifest":
        (host.root / "backups" / LABEL / "SHA256SUMS").write_text("other")
    if issue == "digest":
        (host.root / "backups" / LABEL / "files.tar").write_bytes(b"changed")
    if issue == "history":
        host.opts["history"] = "3" * 64
    if issue == "permission":
        (host.root / ".env.test").chmod(0o644)
    if issue == "space":
        monkeypatch.setattr(
            u.shutil, "disk_usage", lambda path: SimpleNamespace(free=9 * 1024**3 - 1)
        )
    if issue == "context":
        monkeypatch.setenv("DOCKER_CONTEXT", "other")
    if issue == "symlink":
        path = host.root / "versions" / TARGET / "compose.test.yaml"
        path.rename(path.with_suffix(".other"))
        path.symlink_to(path.with_suffix(".other"))
    with pytest.raises((ValueError, RuntimeError, u.subprocess.CalledProcessError)):
        u.update(**host.opts, apply=True)
    assert not host.commands
