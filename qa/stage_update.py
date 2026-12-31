"""Apply one code-only test update. No rebuilds, data rollback or production target."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

if __package__:
    from . import collector_rollback as guard
else:
    import collector_rollback as guard

APPLICATIONS = ("web", "processor", "collector", "browser", "agent")
FIXED = ("db", "speech")
MIN_FREE_BYTES = 9 * 1024**3
HEX = re.compile(r"[a-f0-9]{64}")
BACKUP = re.compile(r"stage-recovery-20\d{6}T\d{6}Z")


def check_backup(label):
    root = guard.ROOT / "backups" / label
    if not BACKUP.fullmatch(label) or root.resolve() != root:
        raise ValueError("A test recovery point is required")
    for name in ("SHA256SUMS", "files.tar", "test.dump"):
        path = root / name
        if not path.is_file() or path.is_symlink() or not path.stat().st_size:
            raise ValueError("Missing test recovery file")
    if not re.fullmatch(
        r"[a-f0-9]{64}  test\.dump\n[a-f0-9]{64}  files\.tar\n?",
        (root / "SHA256SUMS").read_text(),
    ):
        raise ValueError("Invalid test recovery manifest")
    subprocess.run(
        ["sha256sum", "--check", "--quiet", "SHA256SUMS"],
        cwd=root,
        check=True,
        capture_output=True,
        timeout=180,
    )


def compose(rev, version, config_hash):
    # Reuse the drill's config path and private environment checks. Neither
    # credentials nor a rendered Compose configuration enter the transcript.
    root = guard.ROOT
    file = root / "versions" / rev / "compose.test.yaml"
    if (
        file.resolve() != file
        or hashlib.sha256(file.read_bytes()).hexdigest() != config_hash
    ):
        raise ValueError("Deploy only matching, reviewed test Compose configurations")
    guard.compose(rev, rev, version, check=True)
    env = {k: os.environ[k] for k in ("HOME", "PATH", "LANG") if k in os.environ}
    env.update(
        TEST_BUILD=rev, COLLECTOR_BUILD=rev, TEST_VERSION=version, TEST_SCHEDULER="off"
    )
    cmd = (
        "compose",
        "-p",
        guard.PROJECT,
        "--env-file",
        str(root / ".env.test"),
        "-f",
        str(file),
    )

    def run(*args):
        return guard.docker(*cmd, *args, env=env, timeout=200)

    return run


def artifact(rev, expected):
    found = guard.docker(
        "image", "inspect", "--format", "{{.Id}}", guard.PROJECT + ":" + rev
    )
    if found != expected:
        raise RuntimeError("Unexpected local test image")


UP = ("up", "-d", "--no-deps", "--pull", "never", "--no-build")


def migrate(command, image):
    # Launch only the short-lived migration and wait for this container ID.
    name = "radar-test-migrate"
    command(*UP, name)
    mid = command("ps", "--all", "--quiet", name)
    if not HEX.fullmatch(mid):
        raise RuntimeError("Missing migration container")
    fmt = '{{index .Config.Labels "com.docker.compose.project"}} {{index .Config.Labels "com.docker.compose.service"}} {{.Image}}'
    if (
        guard.docker("inspect", "--format", fmt, mid)
        != f"{guard.PROJECT} {name} {image}"
    ):
        raise RuntimeError("Unexpected migration container")
    if (
        guard.docker("wait", mid, timeout=150) != "0"
        or guard.docker(
            "inspect", "--format", "{{.State.Status}} {{.State.ExitCode}}", mid
        )
        != "exited 0"
    ):
        raise RuntimeError("Test migration did not finish successfully")


def inspect(rev, digest, history, prior=None):
    rows, observed = guard.snapshot(rev, rev, digest)
    if observed != history:
        raise RuntimeError("The protected history changed")
    if any(rows[k][2] != digest for k in APPLICATIONS):
        raise RuntimeError("Application digest mismatch")
    if prior and any(prior[k] != rows[k] for k in FIXED):
        raise RuntimeError("A persistent test service changed")
    return rows


def prepare(
    current,
    candidate,
    version,
    *,
    previous_image,
    image,
    config_hash,
    previous_config,
    history,
    backup,
):
    if (
        Path.cwd() != guard.ROOT
        or guard.ROOT.resolve() != guard.ROOT
        or any(os.getenv(k) for k in ("DOCKER_HOST", "DOCKER_CONTEXT"))
        or not all(guard.REV.fullmatch(r) for r in (current, candidate))
        or current == candidate
        or not all(guard.IMAGE.fullmatch(v) for v in (previous_image, image))
        or not re.fullmatch(r"\d+\.\d+\.\d+-dev", version)
        or previous_image == image
        or not HEX.fullmatch(history)
        or not HEX.fullmatch(config_hash)
        or not HEX.fullmatch(previous_config)
    ):
        raise ValueError(
            "Only separate test builds with a confirmed history are accepted"
        )
    if shutil.disk_usage(guard.ROOT).free < MIN_FREE_BYTES:
        raise RuntimeError("Preserve 9 GiB for a test snapshot and restoration")
    artifact(current, previous_image)
    artifact(candidate, image)
    old = compose(current, version, previous_config)
    new = compose(candidate, version, config_hash)
    check_backup(backup)
    before = inspect(current, previous_image, history)
    result = dict(
        target=candidate,
        prior=current,
        image=image,
        previous_image=previous_image,
        version=version,
        history_version=2,
        history_before=history,
        backup=backup,
    )
    return old, new, before, result


def update(
    current,
    candidate,
    version,
    *,
    previous_image,
    image,
    config_hash,
    history,
    backup,
    apply=False,
):
    # Ordinary updates must still reject any drift, even for the test DB.
    old, new, before, result = prepare(
        current,
        candidate,
        version,
        previous_image=previous_image,
        image=image,
        config_hash=config_hash,
        previous_config=config_hash,
        history=history,
        backup=backup,
    )
    if not apply:
        return dict(result, mode="preview")

    def switch(command, rev, digest):
        artifact(rev, digest)
        command(
            *UP,
            "--wait",
            "--wait-timeout",
            "165",
            *("radar-test-" + k for k in APPLICATIONS),
        )
        inspect(rev, digest, history, before)

    migrate(new, image)
    # Recheck idle workers and history after the migration but before the first switch.
    if inspect(current, previous_image, history) != before:
        raise RuntimeError("Services changed during migration")
    try:
        switch(new, candidate, image)
    except Exception:
        # Roll back only the five test services. Never overwrite storage.
        switch(old, current, previous_image)
        raise
    return dict(
        result,
        mode="applied",
        db_and_asr_preserved=True,
        migration=0,
        history_after=history,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("current", "candidate", "version"):
        parser.add_argument(key)
    for key in ("previous-image", "image", "config-hash", "history", "backup"):
        parser.add_argument("--" + key, required=True)
    parser.add_argument("--apply", action="store_true")
    print(json.dumps(update(**vars(parser.parse_args())), sort_keys=True))
