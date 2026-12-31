"""Compare a restored test journal to its pre-run snapshot, without importing data.

The isolated reader only emits totals. COPY streams scalar records, never a
database-wide jsonb_agg, a sorted payload or conversion of a whole collection.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
from collections import Counter
from pathlib import Path

PROJECT = "tariff-radar-test"
ROOT = Path("/opt") / PROJECT
TABLES = {
    "radar_journal": 'collection, "position", payload',
    "radar_news": '"position", payload',
}
DB_IMAGE = "pgvector/pgvector:pg17"
MAX = 96 * 1024**2
MEMBER = re.compile(r"stage-recovery-20\d{6}T\d{6}Z")


def check(value):
    if not value:
        raise ValueError("Не удалось подтвердить целостность журналов теста")


# COPY text escapes backslashes in JSONB. Any JSON escape (including \n)
# therefore has two leading backslashes in the stream. A raw JSON line has
# neither literal newlines nor tabs. Do not interpret a string as a command.
NEWS_FIELDS = {
    "identity": ("url", "id", "source"),
    "publication": ("date", "dayOnly", "dateSource", "undated"),
    "observation": ("observed",),
    "discovered": ("discoveredAt",),
    "title": ("title",),
    "summary": ("summary",),
    "revision": ("rssEdit",),
    "rule": ("rulesRevision",),
    "classification": (
        "topic",
        "rawTopic",
        "model",
        "event",
        "confidence",
        "bank",
        "directions",
        "official",
        "reason",
        "rule",
        "editorial",
        "importance",
        "meaning",
        "category",
    ),
    "copy": ("duplicate", "novelty"),
    "lastCheck": ("dateChecked",),
    "pressCard": ("pressCard",),
    "feed": ("rss",),
}


def fingerprint(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()
    ).digest()


def news_signature(value):
    check(b"\\" not in value.replace(b"\\\\", b""))
    try:
        item = json.loads(value.replace(b"\\\\", b"\\"))
    except (ValueError, RecursionError):
        raise ValueError("Некорректная запись новостей") from None
    check(isinstance(item, dict) and isinstance(item.get("url"), str) and item["url"])
    # Only field names from a fixed list can appear in the summary. Hash
    # everything else as one group, including future unrecognised attributes.
    url = fingerprint(item["url"])
    digests = []
    for fields in NEWS_FIELDS.values():
        digests.append(fingerprint({k: item.pop(k) for k in fields if k in item}))
    return url, *digests, fingerprint(item)


def news_totals(before, after):
    # Count repeated URLs with multiplicity, even if internal positions moved.
    old = {k: x[1] for k, x in before.items() if k[0] == b"news"}
    new = {k: x[1] for k, x in after.items() if k[0] == b"news"}
    urls = Counter(row[0] for row in old.values()) & Counter(
        row[0] for row in new.values()
    )
    same = {key for key in old.keys() & new.keys() if old[key][0] == new[key][0]}

    # Join records that moved only when there is exactly one remaining row
    # for that URL on either side. Ambiguity must never look like equality.
    def remaining(collection):
        buckets = {}
        for pos, row in collection.items():
            if pos not in same:
                buckets.setdefault(row[0], []).append(row)
        return buckets

    extras = remaining(new)
    pairs = [(old[key], new[key]) for key in same]
    for url, records in remaining(old).items():
        if len(records) == 1 and len(extras.get(url, [])) == 1:
            pairs.append((records[0], extras[url][0]))
    changes = Counter()
    edits = 0
    for prior, now in pairs:
        edits += prior != now
        for i, field in enumerate((*NEWS_FIELDS, "other"), 1):
            if prior[i] != now[i]:
                changes[field] += 1
    return dict(
        urlsMatched=sum(urls.values()),
        samePosition=len(same),
        compared=len(pairs),
        revised=edits,
        changed=dict(changes),
    )


def rows(raw, table, archive):
    check(
        table in TABLES
        and isinstance(raw, bytes)
        and 0 < len(raw) <= MAX
        and raw.endswith(b"\n")
    )
    if archive:
        header = f"COPY public.{table} ({TABLES[table]}) FROM stdin;\n".encode()
        check(raw.count(header) == 1)
        data = raw.split(header, 1)[1]
        check(data.count(b"\n\\.\n") == 1)
        raw = data.split(b"\n\\.\n", 1)[0] + b"\n"
    result = {}
    for line in raw[:-1].split(b"\n"):
        if table == "radar_journal":
            cols = line.split(b"\t")
            check(len(cols) == 3 and cols[0] in (b"digests", b"check_history"))
            key, pos, value = cols
        else:
            cols = line.split(b"\t")
            check(len(cols) == 2)
            pos, value = cols
            key = b"news"
        check(
            re.fullmatch(rb"[1-9]\d{0,18}", pos)
            and value.startswith(b"{")
            and value.endswith(b"}")
        )
        k = key, int(pos)
        check(k not in result)
        result[k] = (
            hashlib.sha256(value).digest(),
            news_signature(value) if key == b"news" else None,
        )
    return result


def compare(before, after):
    result = {}
    for name in (b"check_history", b"digests", b"news"):
        old = Counter(v for k, v in before.items() if k[0] == name)
        new = Counter(v for k, v in after.items() if k[0] == name)
        total = sum(old.values())
        check(total > 0 and sum(new.values()) >= total)
        same = sum(before[k] == after.get(k) for k in before if k[0] == name)
        item = dict(
            prior=total,
            now=sum(new.values()),
            intact=same,
            matched=sum((old & new).values()),
        )
        if name != b"news":
            check(same == total)
            last = max(k[1] for k in before if k[0] == name)
            check(
                all(k[1] > last for k in after.keys() - before.keys() if k[0] == name)
            )
        else:
            item.update(news_totals(before, after))
        result[name.decode()] = item
    return result


def run(*args, **kwargs):
    result = subprocess.run(
        ["docker", *args], capture_output=True, timeout=120, **kwargs
    )
    check(result.returncode == 0 and len(result.stdout) <= MAX)
    return result.stdout


def identity():
    fields = (
        'index .Config.Labels "com.docker.compose.project"',
        'index .Config.Labels "com.docker.compose.service"',
        ".Config.Image",
        ".State.Health.Status",
        ".Id",
        ".State.StartedAt",
        ".RestartCount",
    )
    info = (
        run(
            "inspect",
            "--type",
            "container",
            "--format",
            " ".join("{{" + k + "}}" for k in fields),
            PROJECT + "-radar-test-db-1",
        )
        .decode()
        .strip()
        .split()
    )
    check(
        len(info) == 7
        and info[:4] == [PROJECT, "radar-test-db", DB_IMAGE, "healthy"]
        and re.fullmatch("[a-f0-9]{64}", info[4])
    )
    return info[4:]


def current(db, sql):
    return run(
        "exec",
        "-e",
        "PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=6000 -c work_mem=1MB -c max_parallel_workers_per_gather=0",
        db,
        "psql",
        "-XAtq",
        "-v",
        "ON_ERROR_STOP=1",
        "-d",
        "radar_test",
        "-U",
        "radar_reader",
        "-c",
        sql,
    )


def restore_args(table):
    check(table in (*TABLES, "radar"))
    return (
        "run",
        "--rm",
        "--pull=never",
        "--network=none",
        "--read-only",
        "--user=postgres",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--memory=112m",
        "--memory-swap=112m",
        "--cpus=0.25",
        "--pids-limit=16",
        "--log-driver=none",
        "--label=radar.qa.project=" + PROJECT,
        "--label=radar.qa.journals=1",
        "-i",
        "--entrypoint=pg_restore",
        DB_IMAGE,
        "--data-only",
        "--schema=public",
        "--table=" + table,
        "--file=-",
    )


def archived(dump, table):
    check(table in TABLES)
    with dump.open("rb", buffering=0) as f:
        return run(*restore_args(table), stdin=f)


# A single row may be larger than the application. Measure the COPY wire
# format in the verified offline archive, in chunks, without involving the DB.
PROFILE_GROUPS = frozenset(
    "docs history rko_days rko_offers official_pages notifications checks jobs "
    "queue audit news check_history digests aliases pages".split()
)


def profile_rows(raw):
    header = b"COPY public.radar (collection, payload) FROM stdin;\n"
    result = {}
    started = ended = False
    total = 0
    while True:
        part = raw.readline(65536)
        if not part:
            break
        total += len(part)
        check(total <= 2 * 1024**3)
        if part == header:
            check(not started)
            started = True
            continue
        if not started or ended:
            continue
        if part == b"\\.\n":
            ended = True
            continue
        label, sep, chunk = part.partition(b"\t")
        check(sep and 0 < len(label) <= 128)
        field = label.decode("ascii")
        group = field if field in PROFILE_GROUPS else "other"
        length = len(chunk)
        while not chunk.endswith(b"\n"):
            chunk = raw.readline(65536)
            total += len(chunk)
            length += len(chunk)
            check(chunk and length <= 512 * 1024**2 and total <= 2 * 1024**3)
        length -= 1
        check(length > 0)
        out = result.setdefault(group, dict(rows=0, largest=0, total=0))
        out["rows"] += 1
        out["largest"] = max(out["largest"], length)
        out["total"] += length
    check(ended and "docs" in result)
    return result


def profile(dump):
    with (
        dump.open("rb", buffering=0) as f,
        subprocess.Popen(
            ["docker", *restore_args("radar")],
            stdin=f,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as child,
    ):
        try:
            result = profile_rows(child.stdout)
            check(child.wait(timeout=10) == 0)
        except BaseException:
            child.kill()
            raise
    return dict(eligible=False, scope="archive-only", copyBytes=result)


def checked_dump(backup, size):
    check(
        MEMBER.fullmatch(backup)
        and Path.cwd() == ROOT
        and ROOT.resolve() == ROOT
        and not any(os.getenv(x) for x in ("DOCKER_HOST", "DOCKER_CONTEXT"))
    )
    path = ROOT / "backups" / backup
    check(path.resolve() == path)
    manifest = path / "SHA256SUMS"
    dump = path / "test.dump"
    check(
        manifest.resolve() == manifest
        and manifest.is_file()
        and manifest.stat().st_size <= 512
    )
    files = path / "files.tar"
    check(files.is_file() and files.resolve() == files)
    check(
        dump.resolve() == dump
        and dump.is_file()
        and 0 < dump.stat().st_size < size <= 8 * 1024**3
        and size == dump.stat().st_size + files.stat().st_size + manifest.stat().st_size
    )
    first = manifest.read_text().splitlines()[0]
    check(re.fullmatch(r"[a-f0-9]{64}  test\.dump", first))
    sha = hashlib.sha256()
    with dump.open("rb") as f:
        for block in iter(lambda: f.read(262144), b""):
            sha.update(block)
    check(first == sha.hexdigest() + "  test.dump")
    return dump


def verify(backup, size, *, archive_sizes=False):
    dump = checked_dump(backup, size)
    if archive_sizes:
        return profile(dump)
    db = identity()
    before = {}
    after = {}
    for table, cols in TABLES.items():
        before.update(rows(archived(dump, table), table, True))
        check(
            current(
                db[0],
                "SELECT current_database(),current_user,current_setting('transaction_read_only'),pg_is_in_recovery()",
            )
            == b"radar_test|radar_reader|on|f\n"
        )
        cmd = f"COPY public.{table} ({cols}) TO STDOUT"
        after.update(rows(current(db[0], cmd), table, False))
    check(db == identity())
    return dict(eligible=False, scope="test", **compare(before, after))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("backup")
    p.add_argument("--size", type=int, required=True)
    p.add_argument(
        "--archive-sizes",
        action="store_true",
        help="Measure the dump only, no connection to PostgreSQL",
    )
    args = p.parse_args()
    print(
        json.dumps(
            verify(args.backup, args.size, archive_sizes=args.archive_sizes),
            sort_keys=True,
        )
    )
