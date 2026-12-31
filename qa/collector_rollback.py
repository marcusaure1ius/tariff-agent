"""Test-only drill. Replace exactly one idle collector and restore its original build."""

import argparse
import json
import os
import re
import subprocess
import time
from pathlib import Path

ROOT = Path("/opt/tariff-radar-test")
PROJECT = "tariff-radar-test"
SERVICE = "radar-test-collector"
ROLES = ("web", "agent", "processor", "db", "browser", "speech", "collector")
REV = re.compile("[a-f0-9]{12}")
IMAGE = re.compile("sha256:[0-9a-f]{64}")
# Only a fingerprint and queue lengths leave the database.
IDLE = """
SELECT (select count(*) from radar cross join lateral
   jsonb_array_elements(case when collection='jobs' then payload else '[]'::jsonb end) j
   where j->>'status' in ('queued','running')),
   (select count(*) from capture_attempts where finished_at is null and started_at>now()-interval '2 hours'),
   (select count(*) from capture_requests q where q.payload->>'schema_version'='1' and
      not exists(select 1 from capture_results r where r.request_id=q.id)),
   (select count(*) from radar_access.assignment_runs where status='running'),
   (select count(*) from radar_access.research where status in ('running','queued')),
   current_database(),current_user,current_setting('transaction_read_only'),
   (
SELECT encode(sha256(convert_to(string_agg(collection || ':' || pos || ':' || signature,
                   ',' order by collection collate "C",pos), 'UTF8')), 'hex')
FROM (
  SELECT collection, 0::bigint as pos,
         encode(sha256(convert_to(payload::text,'UTF8')), 'hex') as signature
  FROM public.radar WHERE collection IN ('docs','history','rko_days','rko_offers','official_pages','notifications')
  UNION ALL
  SELECT collection, position, encode(sha256(convert_to(payload::text,'UTF8')), 'hex')
  FROM public.radar_journal WHERE collection IN ('check_history','digests')
  UNION ALL
  SELECT 'news'::text, row_number() OVER (ORDER BY position),
         encode(sha256(convert_to(payload::text,'UTF8')), 'hex')
  FROM public.radar_news
) protected
   )
"""
FMT = """{"id":"{{.Id}}","image":"{{.Config.Image}}","digest":"{{.Image}}","started":"{{.State.StartedAt}}",
"status":"{{.State.Health.Status}}","project":"{{index .Config.Labels "com.docker.compose.project"}}",
"service":"{{index .Config.Labels "com.docker.compose.service"}}","networks":{{json .NetworkSettings.Networks}},
"ports":{{json .NetworkSettings.Ports}},"mounts":{{json .Mounts}}}"""


def docker(*args, env=None, timeout=40):
    try:
        return subprocess.run(
            ["docker", *args],
            check=True,
            capture_output=True,
            text=True,
            env=env,
            timeout=timeout,
        ).stdout.strip()
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        raise RuntimeError("Docker test check failed: " + args[0]) from None


def snapshot(current, target, digest):
    rows = {}
    for role in ROLES:
        service = "radar-test-" + role
        record = json.loads(
            docker("inspect", "--format", FMT, PROJECT + "-" + service + "-1")
        )
        if (
            record["project"] != PROJECT
            or record["service"] != service
            or record["status"] != "healthy"
            or not re.fullmatch("[a-f0-9]{64}", record["id"])
            or not record["started"]
        ):
            raise RuntimeError("Wrong test service or unhealthy: " + role)
        if role not in ("db", "speech"):
            expected = target if role == "collector" else current
            if record["image"] != PROJECT + ":" + expected:
                raise RuntimeError("Unexpected active test build")
        if role == "collector":
            if (
                record["digest"] != digest
                or record["ports"]
                or any(m["Type"] != "tmpfs" for m in record["mounts"])
                or set(record["networks"])
                != {PROJECT + "_outbound", PROJECT + "_private"}
            ):
                raise RuntimeError("Collector isolation or artifact mismatch")
        rows[role] = (record["id"], record["started"], record["digest"])
    # The environment is checked inside the container. Do not log credentials.
    for process in ("processor", "web"):
        docker(
            "exec",
            rows[process][0],
            "python",
            "-c",
            'import os,sys; sys.exit(0 if os.environ["RADAR_ENV"]=="test" and os.environ["RADAR_SCHEDULER"]=="off" else 1)',
        )
    docker(
        "exec",
        rows["collector"][0],
        "python",
        "-c",
        'import os,sys,time; sys.exit(0 if os.environ["RADAR_ENV"]=="test" and os.environ["RADAR_BUILD"]==sys.argv[1] '
        'and time.time()-os.stat("/tmp/collector-ready").st_mtime<20 else 1)',
        target,
    )
    sql = docker(
        "exec",
        "-e",
        "PGOPTIONS=-c default_transaction_read_only=on",
        rows["db"][0],
        "psql",
        "-XAt",
        "-v",
        "ON_ERROR_STOP=1",
        "-U",
        "radar_test",
        "-d",
        "radar_test",
        "-c",
        IDLE,
    )
    if not re.fullmatch(
        r"0\|0\|0\|0\|0\|radar_test\|radar_test\|on\|[a-f0-9]{64}", sql
    ):
        raise RuntimeError("Test database is busy or outside the expected scope")
    return rows, sql.split("|")[-1]


def compose(current, target, version, *, check=False):
    folder = ROOT / "versions" / current
    file = folder / "compose.test.yaml"
    env_file = ROOT / ".env.test"
    if (
        not file.is_file()
        or file.resolve() != file
        or not env_file.is_file()
        or env_file.resolve() != env_file
        or env_file.stat().st_mode & 0o077
    ):
        raise RuntimeError("Unverified test configuration")
    env = {
        key: os.environ[key] for key in ("PATH", "HOME", "LANG") if key in os.environ
    }
    env.update(TEST_BUILD=current, COLLECTOR_BUILD=target, TEST_VERSION=version)
    cmd = ("compose", "-p", PROJECT, "--env-file", str(env_file), "-f", str(file))
    if check:
        docker(*cmd, "config", "--quiet", env=env)
    else:
        docker(
            *cmd,
            "up",
            "-d",
            "--no-deps",
            "--pull",
            "never",
            "--no-build",
            "--wait",
            "--wait-timeout",
            "120",
            SERVICE,
            env=env,
            timeout=160,
        )


def unchanged(before, after):
    first, history = before
    latest, fingerprint = after
    if (
        fingerprint != history
        or first["collector"][0] == latest["collector"][0]
        or any(first[k] != latest[k] for k in ROLES if k != "collector")
    ):
        raise RuntimeError("Unexpected change in services or history")


def run(current, previous, version):
    if (
        not REV.fullmatch(current)
        or not REV.fullmatch(previous)
        or current == previous
        or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-dev)?", version)
        or Path.cwd() != ROOT
        or any(os.getenv(k) for k in ("DOCKER_HOST", "DOCKER_CONTEXT"))
    ):
        raise ValueError("Expected the local Docker engine in the test project")
    images = []
    for rev in (current, previous):
        image = docker("image", "inspect", "--format", "{{.Id}}", PROJECT + ":" + rev)
        if not IMAGE.fullmatch(image):
            raise RuntimeError("Missing local image")
        images.append(image)
        compose(current, rev, version, check=True)
    if len(set(images)) != 2:
        raise ValueError("Use a known compatible predecessor with a different artifact")
    initial = snapshot(current, current, images[0])
    start = time.monotonic()
    try:
        compose(current, previous, version)
        middle = snapshot(current, previous, images[1])
        unchanged(initial, middle)
    finally:
        # Never leave a successful or a partially failed rollback in place.
        compose(current, current, version)
        final = snapshot(current, current, images[0])
    unchanged(middle, final)
    unchanged(initial, final)
    return dict(
        revision=current,
        previous=previous,
        images=images,
        history_version=2,
        history_sha256=final[1],
        unchanged_services=len(ROLES) - 1,
        restored=True,
        seconds=round(time.monotonic() - start, 2),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("current")
    parser.add_argument("previous")
    parser.add_argument("version")
    a = parser.parse_args()
    print(json.dumps(run(a.current, a.previous, a.version)))
