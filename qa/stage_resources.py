"""Read-only snapshot for the isolated test deployment. Stream via python3 - SHORT_SHA."""

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT = "tariff-radar-test"
ROLES = ("web", "speech", "agent", "collector", "processor", "db", "browser")
FIELDS = (
    'index .Config.Labels "com.docker.compose.project"',
    'index .Config.Labels "com.docker.compose.service"',
    ".Id",
    ".Config.Image",
    ".Image",
    ".State.Health.Status",
    ".State.StartedAt",
    ".RestartCount",
    ".State.OOMKilled",
    ".HostConfig.Memory",
)


def docker(*args):
    return subprocess.check_output(
        ["docker", *args], stdin=subprocess.DEVNULL, timeout=12, text=True
    ).strip()


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def sample(role, rev):
    if role not in ROLES:
        raise ValueError("Unknown role")
    name = f"{PROJECT}-radar-test-{role}-1"
    fmt = " ".join("{{" + v + "}}" for v in FIELDS)
    (
        project,
        service,
        identifier,
        tag,
        digest,
        health,
        start,
        restarts,
        killed,
        limit,
    ) = docker("inspect", "--type", "container", "--format", fmt, name).split()
    if (
        project != PROJECT
        or service != "radar-test-" + role
        or (role not in ("db", "speech") and tag != PROJECT + ":" + rev)
        or killed not in ("false", "true")
    ):
        raise RuntimeError("Unexpected test service or build")
    root = "/sys/fs/cgroup/"
    raw = docker(
        "exec",
        identifier,
        "cat",
        *[
            root + k
            for k in (
                "memory.current",
                "memory.peak",
                "memory.events",
                "memory.stat",
                "cpu.stat",
            )
        ],
    ).splitlines()
    fields = dict(line.split() for line in raw[2:])
    return dict(
        id=identifier[:12],
        image=digest,
        health=health,
        started=start,
        restarts=int(restarts),
        killed=killed == "true",
        limit=int(limit),
        at=stamp(),
        current=int(raw[0]),
        peak=int(raw[1]),
        oom=int(fields["oom"]),
        oomKill=int(fields["oom_kill"]),
        cpuUse=int(fields["usage_usec"]),
        limited=int(fields["throttled_usec"]),
        **{
            key: int(fields[key])
            for key in ("anon", "file", "inactive_file", "kernel", "max")
        },
    )


def capture(rev):
    if (
        Path.cwd() != Path("/opt/tariff-radar-test")
        or any(os.getenv(v) for v in ("DOCKER_HOST", "DOCKER_CONTEXT"))
        or not re.fullmatch("[0-9a-f]{12}", rev)
    ):
        raise ValueError("Expected the local test stack and a commit")
    begin = stamp()
    services = {k: sample(k, rev) for k in ROLES}
    connections = docker(
        "exec",
        "-e",
        "PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=3000",
        services["db"]["id"],
        "psql",
        "-XAt",
        "-v",
        "ON_ERROR_STOP=on",
        "-U",
        "radar_test",
        "-d",
        "radar_test",
        "-c",
        "SELECT count(*),count(*) FILTER(WHERE state='active'),current_setting('max_connections') FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid()",
    )
    return dict(
        build=rev, begin=begin, end=stamp(), services=services, connections=connections
    )


if __name__ == "__main__":
    print(json.dumps(capture(sys.argv[1]), sort_keys=True))
