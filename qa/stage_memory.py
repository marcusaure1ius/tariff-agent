"""Isolated maintenance of the test DB's memory settings. Dry run by default.

This one-time transition is separate from code-only updates. No pull, build,
volume creation/removal or copying of database contents is requested. Both
versions must refer to the exact named test volume and the same image ID.
"""

import argparse
import json
import re

if __package__:
    from . import stage_update as upgrade
else:
    import stage_update as upgrade

guard = upgrade.guard
DB = "radar-test-db"
VOLUME = guard.PROJECT + "_test-db"
IMAGE = "pgvector/pgvector:pg17"
SERVICES = tuple("radar-test-" + role for role in upgrade.APPLICATIONS)
OLD_CONFIG = "a67acb372b7e403203207cc158c4cf00ff814496fdd9469616e17d0b69b7809a"
NEW_CONFIG = "e370c81298cfcc6fd788a46622af106bd2a2bb5c5cc8464757902db9a683a823"
WAIT = (*upgrade.UP, "--wait", "--wait-timeout", "165")
VOLUME_FMT = (
    '{{.Name}} {{index .Labels "com.docker.compose.project"}} '
    '{{index .Labels "com.docker.compose.volume"}} {{.CreatedAt}}'
)


def storage(expected):
    if (
        not guard.IMAGE.fullmatch(expected)
        or guard.docker("image", "inspect", "--format", "{{.Id}}", IMAGE) != expected
    ):
        raise RuntimeError("The local PostgreSQL image changed")
    line = guard.docker("volume", "inspect", "--format", VOLUME_FMT, VOLUME)
    values = line.split()
    if len(values) != 4 or values[:3] != [VOLUME, guard.PROJECT, "test-db"]:
        raise RuntimeError("Missing or foreign test database volume")
    return line


def database(expected, volume, previous=None, *, tuned=False):
    if storage(expected) != volume:
        raise RuntimeError("Database volume replaced")
    item = json.loads(
        guard.docker("inspect", "--format", guard.FMT, guard.PROJECT + "-" + DB + "-1")
    )
    if (
        item["project"] != guard.PROJECT
        or item["service"] != DB
        or not re.fullmatch("[0-9a-f]{64}", item["id"])
        or item["image"] != IMAGE
        or item["digest"] != expected
        or item["status"] != "healthy"
        or not item["started"]
        or any(item["ports"].values())
        or set(item["networks"]) != {guard.PROJECT + "_private"}
        or len(item["mounts"]) != 1
    ):
        raise RuntimeError("Unexpected database image, network or status")
    mount = item["mounts"][0]
    if (
        mount["Type"] != "volume"
        or mount["Name"] != VOLUME
        or mount["Destination"] != "/var/lib/postgresql/data"
        or mount["RW"] is not True
    ):
        raise RuntimeError("Unexpected database mount")
    identity = (item["id"], item["started"], item["digest"])
    if previous is not None and previous != identity:
        raise RuntimeError("Database changed before maintenance")
    if tuned:
        guard.docker(
            "exec",
            item["id"],
            "sh",
            "-ec",
            'test "$MALLOC_MMAP_THRESHOLD_" = "4194304" && test "$MALLOC_TRIM_THRESHOLD_" = "4194304"',
        )
    return identity


def alone(db, history):
    # The HTTP service is stopped, the scheduler remains disabled. Do not
    # change a DB with any other attached clients or an unfinished job.
    flags = (
        "exec",
        "-e",
        "PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=12000",
        db[0],
        "psql",
        "-XAtq",
        "-v",
        "ON_ERROR_STOP=1",
        "-U",
        "radar_test",
        "-d",
        "radar_test",
        "-c",
    )
    clients = guard.docker(
        *flags,
        "SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend' AND pid <> pg_backend_pid()",
    )
    if (
        clients != "0"
        or guard.docker(*flags, guard.IDLE)
        != "0|0|0|0|0|radar_test|radar_test|on|" + history
    ):
        raise RuntimeError("Database in use or history mismatch")


def transition(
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
    # The two pinned hashes allow only the audited memory settings. Do not
    # use this command for code-only switches, schema or future config changes.
    if config_hash != NEW_CONFIG:
        raise ValueError("Expected the reviewed memory settings")
    old, new, before, result = upgrade.prepare(
        current,
        candidate,
        version,
        previous_image=previous_image,
        image=image,
        previous_config=OLD_CONFIG,
        config_hash=NEW_CONFIG,
        history=history,
        backup=backup,
    )
    previous = before["db"]
    pg = previous[2]
    volume = storage(pg)
    database(pg, volume, previous)
    result.update(maintenance="test-memory", database_image=pg, volume=VOLUME)
    if not apply:
        return dict(result, mode="preview")
    upgrade.migrate(new, image)
    if upgrade.inspect(current, previous_image, history) != before:
        raise RuntimeError("Services changed during migration")
    database(pg, volume, previous)

    def start(command, rev, digest, db):
        upgrade.artifact(rev, digest)
        command(*WAIT, *SERVICES)
        observed = upgrade.inspect(rev, digest, history)
        if observed["speech"] != before["speech"] or observed["db"] != db:
            raise RuntimeError(
                "A persistent service changed during application startup"
            )

    def swap(command, *, tuned):
        if storage(pg) != volume:
            raise RuntimeError("Refuse to recreate a missing DB volume")
        command(*WAIT, "--force-recreate", DB)
        changed = database(pg, volume, tuned=tuned)
        if tuned and changed[0] == previous[0]:
            raise RuntimeError("DB settings were not applied")
        alone(changed, history)
        return changed

    switching_db = False
    clients_started = False
    try:
        old("stop", "--timeout", "45", *SERVICES)
        database(pg, volume, previous)
        alone(previous, history)
        switching_db = True
        fresh = swap(new, tuned=True)
        clients_started = True
        start(new, candidate, image, fresh)
    except Exception:
        if clients_started:
            new("stop", "--timeout", "45", *SERVICES)
            database(pg, volume, fresh, tuned=True)
            alone(fresh, history)
        if switching_db:
            fallback = swap(old, tuned=False)
        else:
            fallback = database(pg, volume, previous)
        start(old, current, previous_image, fallback)
        raise
    return dict(
        result,
        mode="applied",
        database_recreated=True,
        volume_preserved=True,
        speech_preserved=True,
        history_after=history,
        migration=0,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("current", "candidate", "version"):
        parser.add_argument(key)
    for key in ("previous-image", "image", "config-hash", "history", "backup"):
        parser.add_argument("--" + key, required=True)
    parser.add_argument("--apply", action="store_true")
    print(json.dumps(transition(**vars(parser.parse_args())), sort_keys=True))
