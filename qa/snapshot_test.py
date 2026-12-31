"""Take a read-only snapshot of an idle, isolated, exclusively test installation.

Run only on the test host, with no scheduled jobs due during the operation.
A directory is marked ready by rename after verifying the dump, file structure,
aggregate history fingerprint and identities of both containers.
"""

import argparse
import hashlib
import ipaddress
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/opt/tariff-radar-test")
PROJECT = "tariff-radar-test"
MIN_FREE_BYTES = 9 * 1024**3
READER = ("-e", "PGOPTIONS=-c default_transaction_read_only=on")
IDLE = """
SELECT (select count(*) from radar cross join lateral
   jsonb_array_elements(case when collection='jobs' then payload else '[]'::jsonb end) j
   where j->>'status' in ('queued','running')),
   (select count(*) from capture_attempts where finished_at is null
      and started_at>now()-interval '2 hours'),
   (select count(*) from radar_access.assignment_runs where status='running'),
   (select count(*) from radar_access.research where status in ('running','queued')),
   current_database(),current_user,current_setting('transaction_read_only')
"""
# Keep this identical to the recovery check. No individual values leave the DB.
HISTORY = """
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
"""


def docker(*args, **kwargs):
    return subprocess.run(
        ["docker", *args],
        check=True,
        timeout=540,
        stdout=kwargs.pop("stdout", subprocess.PIPE),
        **kwargs,
    ).stdout


def running(role, revision):
    service = "radar-test-" + role
    fmt = (
        '{"id":"{{.Id}}", "image":"{{.Config.Image}}",'
        '"project":"{{index .Config.Labels "com.docker.compose.project"}}",'
        '"service":"{{index .Config.Labels "com.docker.compose.service"}}",'
        '"state":"{{.State.Health.Status}}","mounts":{{json .Mounts}}}'
    )
    record = json.loads(docker("inspect", "--format", fmt, f"{PROJECT}-{service}-1"))
    db = role == "db"
    image = "pgvector/pgvector:pg17" if db else f"{PROJECT}:{revision}"
    volume = PROJECT + ("_test-db" if db else "_test-files")
    directory = "/var/lib/postgresql/data" if db else "/data"
    if (
        record["project"] != PROJECT
        or record["service"] != service
        or record["image"] != image
        or record["state"] != "healthy"
        or not re.fullmatch("[a-f0-9]{64}", record["id"])
    ):
        raise RuntimeError("Unexpected test service or build")
    items = [m for m in record["mounts"] if m["Type"] != "tmpfs"]
    if (
        len(items) != 1
        or items[0]["Type"] != "volume"
        or items[0]["Name"] != volume
        or items[0]["Destination"] != directory
    ):
        raise RuntimeError("Unexpected volume")
    return record["id"]


def checkpoint(revision):
    db = running("db", revision)
    files = running("processor", revision)

    def select(sql):
        return (
            docker(
                "exec",
                *READER,
                db,
                "psql",
                "-XAt",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                "radar_test",
                "-d",
                "radar_test",
                "-c",
                sql,
            )
            .decode()
            .strip()
        )

    if select(IDLE) != "0|0|0|0|radar_test|radar_test|on":
        raise RuntimeError("Wait for the test job to finish")
    digest = select(HISTORY)
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise RuntimeError("No history to protect")
    return db, files, digest


def checksum(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(262144), b""):
            h.update(block)
    return h.hexdigest()


def inspect_files(path):
    count = total = 0
    found = False
    names = set()
    with tarfile.open(path, "r|") as archive:
        for entry in archive:
            name = Path(entry.name)
            if (
                not (entry.isdir() or entry.isfile())
                or name.is_absolute()
                or ".." in name.parts
                or name in names
            ):
                raise ValueError("Invalid file in test snapshot")
            names.add(name)
            if (
                entry.isfile()
                and name.parts[:1] == ("page-text",)
                and name.suffix == ".txt"
            ):
                if (
                    len(name.parts) != 2
                    or not re.fullmatch("[0-9a-f]{64}", name.stem)
                    or not 0 < entry.size <= 160000
                ):
                    raise ValueError("Invalid page file in test snapshot")
                with archive.extractfile(entry) as stream:
                    data = stream.read(entry.size + 1)
                if (
                    len(data) != entry.size
                    or hashlib.sha256(data).hexdigest() != name.stem
                    or len(data.decode("utf-8")) > 40000
                ):
                    raise ValueError("Damaged page text in test snapshot")
            count += 1
            total += entry.size
            if count > 250000 or total > 8 * 1024**3:
                raise ValueError("Test archive exceeds recovery limits")
            if entry.isfile() and entry.size and name.parts[:1] == ("files",):
                found = True
    if not found:
        raise ValueError("No original documents")


def export_database(db, stream):
    """Keep the pg_dump client and result buffers outside the DB memory limit."""
    args = ("inspect", "--format", "{{json .NetworkSettings.Networks}}", db)
    private = PROJECT + "_private"
    networks = json.loads(docker(*args))
    if set(networks) != {private}:
        raise RuntimeError("Expected the private test network only")
    network = networks[private]
    if not re.fullmatch("[a-f0-9]{64}", network.get("NetworkID", "")):
        raise RuntimeError("Unknown test network")
    if (
        docker("network", "inspect", "--format", "{{.Id}} {{.Internal}}", private)
        .decode()
        .strip()
        != network["NetworkID"] + " true"
    ):
        raise RuntimeError("Isolated database required")
    address = ipaddress.IPv4Address(network["IPAddress"])
    if not any(
        address in ipaddress.ip_network(net)
        for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    ):
        raise RuntimeError("Invalid test database address")
    tag = "pgvector/pgvector:pg17"
    image = docker("image", "inspect", "--format", "{{.Id}}", tag).decode().strip()
    if (
        not re.fullmatch("sha256:[a-f0-9]{64}", image)
        or image != docker("inspect", "--format", "{{.Image}}", db).decode().strip()
    ):
        raise RuntimeError("Different pg_dump image")
    env_file = ROOT / ".env.test"
    if (
        env_file.resolve() != env_file
        or not env_file.is_file()
        or env_file.stat().st_mode & 0o077
        or env_file.stat().st_uid != os.geteuid()
        or env_file.stat().st_nlink != 1
    ):
        raise RuntimeError("Private test configuration required")
    # Only the Compose process reads .env.test. Neither the password nor a
    # rendered config is included in script arguments, output or snapshots.
    spec = dict(
        services={
            "snapshot-client": {
                "image": image,
                "pull_policy": "never",
                "networks": ["private"],
                "environment": dict(
                    PGPASSWORD="${TEST_DB_PASSWORD:?test database required}",
                    PGOPTIONS="-c default_transaction_read_only=on -c statement_timeout=480000",
                    PGCONNECT_TIMEOUT="10",
                    PGAPPNAME="radar-test-snapshot",
                ),
                "entrypoint": ["pg_dump"],
                "command": [
                    "--no-password",
                    "--lock-wait-timeout=5000",
                    "-h",
                    str(address),
                    "-U",
                    "radar_test",
                    "-d",
                    "radar_test",
                    "-Fc",
                ],
                "user": "postgres",
                "read_only": True,
                "cap_drop": ["ALL"],
                "security_opt": ["no-new-privileges:true"],
                "pids_limit": 16,
                "mem_limit": "256m",
                "cpus": 0.35,
                "logging": {"driver": "none"},
            }
        },
        networks={"private": {"name": private, "external": True}},
    )
    env = {k: os.environ[k] for k in ("HOME", "LANG", "PATH") if k in os.environ}
    try:
        docker(
            "compose",
            "--ansi",
            "never",
            "--project-name",
            PROJECT,
            "--env-file",
            str(env_file),
            "-f",
            "-",
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "snapshot-client",
            input=json.dumps(spec).encode(),
            env=env,
            stdout=stream,
            stderr=subprocess.PIPE,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        raise RuntimeError("Test database export failed") from None


# Stream only the entries below /data. Its own mtime changes whenever the
# processor atomically replaces .heartbeat. A changing file, new document or
# renamed directory must still abort the whole snapshot, even after tar has
# already read it. Hash the inventory on both sides of the file transfer.
ARCHIVE_FILES = r"""
import hashlib, os, re, stat, subprocess
from pathlib import Path

def inventory():
    digest = hashlib.sha256()
    entries = []
    count = total = 0
    def visit(path):
        nonlocal count, total
        for item in sorted(path.iterdir()):
            if path == Path(".") and (item.name in (".heartbeat", ".worker.lock")
                    or re.fullmatch(r"\.pulse-[a-z0-9_]{8}", item.name)):
                continue
            info = item.lstat()
            is_dir = stat.S_ISDIR(info.st_mode)
            if not is_dir and not stat.S_ISREG(info.st_mode):
                raise ValueError("Only ordinary documents and directories")
            count += 1
            total += 0 if is_dir else info.st_size
            if count > 250000 or total > 8 * 1024**3:
                raise ValueError("Test archive exceeds recovery limits")
            name = b"./" + os.fsencode(item) + b"\0"
            if path == Path("."):
                entries.append(name)
            digest.update(name)
            digest.update(str((info.st_dev, info.st_ino, info.st_mode,
                info.st_size, info.st_mtime_ns, info.st_ctime_ns)).encode())
            if is_dir:
                visit(item)
    visit(Path("."))
    return digest.digest(), b"".join(entries)

before, names = inventory()
if not names:
    raise ValueError("Empty document store")
subprocess.run(["tar", "-cf", "-", "--null", "-T", "-"], input=names, check=True,
    env={"PATH": os.defpath, "COPYFILE_DISABLE": "1", "LANG": "C.UTF-8"})
if (before, names) != inventory():
    raise RuntimeError("Document tree changed during test snapshot")
"""


def copy_files(temp, db, files):
    dump = temp / "test.dump"
    with dump.open("xb") as out:
        export_database(db, out)
    # pg_restore receives the descriptor itself. A buffered seek can leave
    # the OS offset past the header even though Python reports position zero.
    with dump.open("rb", buffering=0) as inp:
        if inp.read(5) != b"PGDMP":
            raise ValueError("Expected a PostgreSQL custom archive")
        inp.seek(0)
        tables = docker("exec", "-i", db, "pg_restore", "--list", stdin=inp)
        if not all(
            key in tables
            for key in (
                b"TABLE DATA public radar ",
                b"TABLE DATA radar_access accounts ",
            )
        ):
            raise ValueError("Incomplete test database")
    archive = temp / "files.tar"
    with archive.open("xb") as out:
        docker(
            "exec",
            "-w",
            "/data",
            files,
            "python",
            "-I",
            "-B",
            "-c",
            ARCHIVE_FILES,
            stdout=out,
        )
    inspect_files(archive)
    (temp / "SHA256SUMS").write_text(
        "".join(f"{checksum(p)}  {p.name}\n" for p in (dump, archive))
    )
    subprocess.run(
        ["sha256sum", "--check", "--quiet", "SHA256SUMS"],
        cwd=temp,
        check=True,
        timeout=180,
    )


def take(revision):
    if (
        Path.cwd() != ROOT
        or ROOT.resolve() != ROOT
        or not re.fullmatch("[a-f0-9]{12}", revision)
    ):
        raise ValueError("Run from the test project with an exact commit")
    backups = ROOT / "backups"
    if backups.resolve() != backups or backups.is_symlink():
        raise ValueError("Local backups directory required")
    if shutil.disk_usage(ROOT).free < MIN_FREE_BYTES:
        raise RuntimeError("Not enough disk space for test and restore")
    backups.mkdir(mode=0o700, exist_ok=True)
    db, files, digest = checkpoint(revision)
    label = datetime.now(timezone.utc).strftime("stage-recovery-%Y%m%dT%H%M%SZ")
    destination = backups / label
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(label)
    with tempfile.TemporaryDirectory(dir=backups, prefix=".snapshot-") as sandbox:
        temp = Path(sandbox) / "pending"
        temp.mkdir(mode=0o700)
        copy_files(temp, db, files)
        if checkpoint(revision) != (db, files, digest):
            raise RuntimeError("Test build or data changed during snapshot")
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(label)
        temp.rename(destination)
    return {
        "backup": label,
        "revision": revision,
        "history_version": 2,
        "history_sha256": digest,
        "bytes": sum(f.stat().st_size for f in destination.iterdir()),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("revision")
    os.umask(0o077)
    print(json.dumps(take(parser.parse_args().revision)))
