"""Rehearse a *test* recovery without a published port, active workers or a shared volume.

Run on the test host from /opt/tariff-radar-test. Accept only the named test
backup and the local image already built from a specific commit. No pulls.
"""

import argparse
import json
import os
import re
import secrets
import subprocess
import time
from pathlib import Path

ROOT = Path("/opt/tariff-radar-test")
LABEL = "radar.qa.recovery"
DB_IMAGE = "pgvector/pgvector:pg17"
NAME = "radar_recovery"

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

UNPACK = r"""
import tarfile,sys,os
from pathlib import Path
root=Path("/restore")
if any(root.iterdir()) or os.getuid()!=11001:
    raise RuntimeError("Only a new, empty restore volume is permitted")
with tarfile.open(fileobj=sys.stdin.buffer,mode="r|") as archive:
    total=0
    n=0
    names=set()
    for member in archive:
        path=Path(member.name)
        if path in names:raise ValueError("Duplicate archive member")
        names.add(path)
        if not (member.isfile() or member.isdir()) or member.name.startswith("/") or ".." in Path(member.name).parts:
            raise ValueError("Unsupported archive member")
        total+=member.size
        n+=1
        if total>8*1024**3 or n>250000:raise ValueError("Unpack limit")
        if member.name in {".","./"}:continue
        archive.extract(member,root,filter="data",set_attrs=False)
print("restored_members",n,"restored_bytes",total)
"""
VERIFY = r"""
import os,hashlib,json,re
from pathlib import Path
from app import store,db,identity_db,snapshots,exchange,page_archive,account_archive
from psycopg.conninfo import conninfo_to_dict
cfg=conninfo_to_dict(db.url())
assert cfg["dbname"]=="radar_recovery" and cfg["host"]=="127.0.0.1"
assert os.environ["RADAR_ENV"]=="test" and store.ROOT==Path("/restore")
with db.connect() as c:
    assert c.execute("show transaction_read_only").fetchone()[0]=="on"
    assert c.execute("select current_database()").fetchone()[0]=="radar_recovery"
    for role,table,access,expected in [
        ("radar_reader","public.radar","SELECT",True),
        ("radar_reader","public.radar","UPDATE",False),
        ("radar_reader","radar_access.accounts","SELECT",False),
        ("radar_capture","public.capture_results","INSERT",True),
        ("radar_capture","radar_access.accounts","SELECT",False),
        ("radar_capture","public.radar","SELECT",False),
    ]:
        assert c.execute("select has_table_privilege(%s,%s,%s)",(role,table,access)).fetchone()[0] is expected
    assert not c.execute("select count(*) from pg_constraint where not convalidated").fetchone()[0]
    print("verified_role_rules",6)
    for role,access,expected in [
        ("radar_reader","SELECT",True),
        ("radar_reader","UPDATE",False),
        ("radar_reader","INSERT",False),
        ("radar_reader","DELETE",False),
        ("radar_capture","SELECT",False),
        ("radar_capture","INSERT",False),
    ]:
        for table in ("public.radar_journal","public.radar_news"):
            assert c.execute("select has_table_privilege(%s,%s,%s)",(role,table,access)).fetchone()[0] is expected
    checks,briefs=c.execute("SELECT count(*) FILTER(WHERE collection='check_history'), "
      "count(*) FILTER(WHERE collection='digests') FROM public.radar_journal").fetchone()
    assert checks>0 and briefs>0
    print("journal_checks",checks,"digests",briefs,"verified_permissions",6)
    articles=c.execute("SELECT count(*) FROM public.radar_news").fetchone()[0]
    print("news_rows",articles,"verified_permissions",6)
    for role,column,access,expected in [
        ("radar_capture","progress","UPDATE",True),
        ("radar_capture","request_id","UPDATE",False),
        ("radar_reader","progress","SELECT",False),
    ]:
        assert c.execute("select has_column_privilege(%s,'public.capture_attempts',%s,%s)",(role,column,access)).fetchone()[0] is expected
    print("verified_progress_permissions",3)
    if expected:=os.environ.get("HISTORY_SHA"):
        actual=c.execute(os.environ["HISTORY_SQL"]).fetchone()[0]
        assert expected==actual, "Restored history does not match the pre-backup digest"
        print("history_sha256",actual,"OK")
summary=page_archive.verify(snapshots.read("official_pages","notifications"))
print("web_history_v2 editions",summary["editions"],"texts",summary["texts"],"series",summary["series"],"alerts",summary["alerts"])
s=snapshots.read("docs","history","news","rko_days","notifications")
with db.connect() as c:
    account_summary=account_archive.restored(c,s)
print("account_history_v1 alerts",account_summary["alerts"],"documents",account_summary["documents"],"banks",account_summary["banks"],"published",account_summary["published"],"waiting",account_summary["waiting"],"effective",account_summary["effective"])
originals=set()
for d in s["docs"]:
    sha=d["hash"]
    assert re.fullmatch(r"[a-f0-9]{64}",sha)
    assert re.fullmatch(r"[a-z0-9]{1,10}",d["kind"])
    file=store.ROOT/"files"/(sha+"."+d["kind"])
    with file.open("rb") as f:
        assert hashlib.file_digest(f,"sha256").hexdigest()==sha
    originals.add(sha)
    assert re.fullmatch(r"[a-f0-9]{64}(\.[a-f0-9]{64})?",d.get("textKey",sha))
    assert isinstance(store.pages(d),dict)
assert s["docs"] and s["history"]
assert len(s["news"])==articles
print("documents",len(s["docs"]),"originals",len(originals),"events",len(s["history"]),"news",len(s["news"]),"index_days",len(s.get("rko_days",{})))
if os.environ.get("REQUIRE_INDEX")=="yes":
    assert s.get("rko_days"),"No immutable index snapshots after recovery"
del s
with identity_db.connect() as c:
    assert c.one("SELECT count(*) AS n FROM accounts WHERE active=1 AND is_admin=1")["n"]>0
    print("research",c.one("SELECT count(*) AS n FROM research")["n"],"tasks",c.one("SELECT count(*) AS n FROM assignments")["n"])
for day,expected in [("2026-12-31","1.8"),("2027-01-01","1.9")]:
    page=exchange.tariffs(exchange.TariffQuery(as_of=day,bank="bspb",plan="Деловой.Мобильный",service="person",segment="ЮЛ",region="Москва"))
    [row]=[r for r in page.items if r.evidence.cell=="F31"]
    assert row.amount==expected and row.unit=="%" and row.evidence.sha256 in originals
    print("F31",day,expected,"OK")
    if os.environ.get("CHECK_FEES")=="yes":
        page=exchange.tariffs(exchange.TariffQuery(as_of=day,bank="bspb",plan="Деловой.Мобильный",service="monthly",segment="ЮЛ",region="Москва"))
        [fee]=[r.model_dump(mode="json",by_alias=True) for r in page.items if r.evidence.cell=="F7"]
        assert fee["amount"]==("540" if day=="2026-12-31" else "590")
        assert fee["conditions"]["packagePrice"]["preferential"]=="1"
        assert fee["evidence"]["sha256"] in originals
        print("F7",day,fee["amount"],"OK")
"""


def directory(label, revision):
    if not re.fullmatch(
        r"(before-api-1-0|stage-recovery)-20\d{6}T\d{6}Z", label
    ) or not re.fullmatch("[a-f0-9]{12}", revision):
        raise ValueError("Specify a test backup and a commit")
    folder = ROOT / "backups" / label
    if (
        Path.cwd() != ROOT
        or folder.resolve() != folder
        or any(
            not (folder / name).is_file() or (folder / name).is_symlink()
            for name in ("SHA256SUMS", "test.dump", "files.tar")
        )
    ):
        raise ValueError("Only local test backups are allowed")
    if not re.fullmatch(
        r"[0-9a-f]{64}  test\.dump\n[0-9a-f]{64}  files\.tar\n?",
        (folder / "SHA256SUMS").read_text(),
    ):
        raise ValueError("Unexpected files in test manifest")
    return folder


def docker(*args, **kwargs):
    return (
        subprocess.run(
            ["docker", *args], capture_output=True, check=True, timeout=510, **kwargs
        )
        .stdout.decode()
        .strip()
    )


def run(label, revision, *, history_sha="", require_index=False, check_fees=False):
    if history_sha and not re.fullmatch("[a-f0-9]{64}", history_sha):
        raise ValueError("Invalid snapshot fingerprint")
    if require_index and not history_sha:
        raise ValueError("A pre-backup digest is required for index verification")
    start = time.monotonic()
    backup = directory(label, revision)
    subprocess.run(
        ["sha256sum", "--check", "--quiet", "SHA256SUMS"], check=True, cwd=backup
    )
    disk = os.statvfs(ROOT)
    if disk.f_bavail * disk.f_frsize < 6 * 1024**3:
        raise RuntimeError("Need 6 GiB to restore safely")
    available = int(
        re.search(r"MemAvailable:\s*(\d+)", Path("/proc/meminfo").read_text())[1]
    )
    if available < 850000:
        raise RuntimeError("Insufficient memory")
    image = "tariff-radar-test:" + revision
    artifact = docker("image", "inspect", "--format", "{{.Id}}", image)
    if not re.fullmatch("sha256:[a-f0-9]{64}", artifact):
        raise ValueError("Unverified image")
    print("test_recovery", artifact, label, revision, flush=True)
    password = secrets.token_urlsafe(42)
    nonce = secrets.token_hex(12)
    flag = LABEL + "=" + nonce
    db = docker(
        "run",
        "--pull=never",
        "--rm",
        "--detach",
        "--network=none",
        "--label",
        flag,
        "--name",
        "tariff-radar-test-recovery-" + nonce,
        "--volume",
        "/restore",
        "--memory=245m",
        "--cpus=.35",
        "-e",
        "POSTGRES_USER=radar_test",
        "-e",
        "POSTGRES_DB=" + NAME,
        "-e",
        "POSTGRES_PASSWORD",
        DB_IMAGE,
        "postgres",
        "-c",
        "shared_buffers=32MB",
        "-c",
        "work_mem=2MB",
        "-c",
        "listen_addresses=127.0.0.1",
        env=dict(os.environ, POSTGRES_PASSWORD=password),
    )
    if not re.fullmatch("[a-f0-9]{64}", db):
        raise RuntimeError("Invalid recovery ID")
    try:
        info = json.loads(docker("inspect", "--format", "{{json .Mounts}}", db))
        [volume] = [
            m["Name"]
            for m in info
            if m["Destination"] == "/restore" and m["Type"] == "volume"
        ]
        if not re.fullmatch("[a-f0-9]{64}", volume):
            raise RuntimeError("Not an anonymous restore volume")
        if docker("inspect", "--format", "{{.HostConfig.NetworkMode}}", db) != "none":
            raise RuntimeError("Network must be disabled")
        for _ in range(90):
            try:
                docker(
                    "exec",
                    db,
                    "pg_isready",
                    "-h",
                    "127.0.0.1",
                    "-U",
                    "radar_test",
                    "-d",
                    NAME,
                )
                break
            except subprocess.CalledProcessError:
                time.sleep(1)
        else:
            raise RuntimeError("Recovery database not ready")
        docker("exec", db, "chown", "11001:11001", "/restore")
        docker(
            "exec",
            db,
            "psql",
            "-X",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            "radar_test",
            "-d",
            NAME,
            "-c",
            "CREATE ROLE radar_capture NOLOGIN; CREATE ROLE radar_reader NOLOGIN;",
        )
        with (backup / "test.dump").open("rb") as dump:
            docker(
                "exec",
                "-i",
                db,
                "pg_restore",
                "--single-transaction",
                "--exit-on-error",
                "-U",
                "radar_test",
                "-d",
                NAME,
                stdin=dump,
            )
        print(
            "database_restore_seconds", round(time.monotonic() - start, 2), flush=True
        )
        base = [
            "run",
            "--pull=never",
            "--rm",
            "-i",
            "--label",
            flag,
            "--cap-drop=ALL",
            "--read-only",
            "--security-opt=no-new-privileges",
            "--cpus=.40",
            "--pids-limit=80",
        ]
        mount = "type=volume,src=" + volume + ",dst=/restore"
        with (backup / "files.tar").open("rb") as archive:
            print(
                docker(
                    *base,
                    "--network=none",
                    "--memory=112m",
                    "--mount",
                    mount,
                    artifact,
                    "python",
                    "-c",
                    UNPACK,
                    stdin=archive,
                ),
                flush=True,
            )
        print(
            "backup_and_files_seconds", round(time.monotonic() - start, 2), flush=True
        )
        print(
            docker(
                *base,
                "--network=container:" + db,
                "--memory=355m",
                "--mount",
                mount + ",readonly",
                "-e",
                "DATABASE_URL=postgresql://radar_test@127.0.0.1:5432/" + NAME,
                "-e",
                "PGPASSWORD",
                "-e",
                "PGOPTIONS=-c default_transaction_read_only=on",
                "-e",
                "RADAR_ENV=test",
                "-e",
                "TARIFF_DATA=/restore",
                "-e",
                "HISTORY_SHA=" + history_sha,
                "-e",
                "HISTORY_SQL=" + HISTORY,
                "-e",
                "REQUIRE_INDEX=" + ("yes" if require_index else "no"),
                "-e",
                "CHECK_FEES=" + ("yes" if check_fees else "no"),
                artifact,
                "python",
                "-c",
                VERIFY,
                env=dict(os.environ, PGPASSWORD=password),
            ),
            flush=True,
        )
        print("verified_seconds", round(time.monotonic() - start, 2), flush=True)
    except subprocess.CalledProcessError as e:
        print(
            "Recovery failed",
            e.returncode,
            (e.stderr or b"")
            .decode(errors="replace")
            .replace(password, "[redacted]")[-480:],
            flush=True,
        )
        raise RuntimeError("Recovery failed") from None
    finally:
        if (
            docker(
                "inspect", "--format", '{{index .Config.Labels "' + LABEL + '"}}', db
            )
            == nonce
        ):
            docker("stop", "--time", "15", db)
            print("temporary_recovery_stopped", nonce, flush=True)
        else:
            raise RuntimeError("Temporary recovery identity changed")
    if history_sha and require_index and check_fees:
        print("strict_recovery_ok", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("backup")
    parser.add_argument("revision")
    parser.add_argument("--history-sha256", default="")
    parser.add_argument("--require-index", action="store_true")
    parser.add_argument("--check-fees", action="store_true")
    args = parser.parse_args()
    run(
        args.backup,
        args.revision,
        history_sha=args.history_sha256,
        require_index=args.require_index,
        check_fees=args.check_fees,
    )
