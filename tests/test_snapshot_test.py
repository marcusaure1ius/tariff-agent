import io
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from qa import collector_rollback
from qa import restore_test as recovery
from qa import snapshot_test as snapshot

COMMIT = "abc123" * 2


@pytest.fixture
def export_config(tmp_path, monkeypatch):
    monkeypatch.setattr(snapshot, "ROOT", tmp_path)
    private = snapshot.PROJECT + "_private"
    config = tmp_path / ".env.test"
    config.write_text("TEST_DB_PASSWORD=discarded-synthetic-value\n")
    config.chmod(0o600)
    monkeypatch.setenv("TEST_DB_PASSWORD", "wrong-context")
    network = {"NetworkID": "f" * 64, "IPAddress": "172.22.0.16"}
    state = dict(
        networks={private: network},
        inspected=network["NetworkID"] + " true",
        image="sha256:" + "e" * 64,
        config=config,
        calls=[],
    )

    def docker(*args, **options):
        if args[0] == "compose":
            state["calls"].append((args, options))
            if state.get("fail"):
                raise subprocess.CalledProcessError(1, "compose", stderr=b"private")
            options["stdout"].write(b"PGDMP" + b"x" * 10000)
        elif args[0] == "network":
            assert args[-1] == private
            return state["inspected"].encode()
        elif args[0] == "image":
            assert args[-1] == "pgvector/pgvector:pg17"
            return ("sha256:" + "e" * 64).encode()
        elif args[0] == "inspect":
            assert args[-1] == "db-id"
            if args[-2] == "{{.Image}}":
                return state["image"].encode()
            return json.dumps(state["networks"]).encode()
        elif args[:4] == ("exec", "-i", "db-id", "pg_restore"):
            assert os.read(options["stdin"].fileno(), 5) == b"PGDMP"
            return b"TABLE DATA public radar \nTABLE DATA radar_access accounts "
        elif args[:5] == ("exec", "-w", "/data", "files", "python"):
            assert args[-1] == snapshot.ARCHIVE_FILES
            with tarfile.open(fileobj=options["stdout"], mode="w") as archive:
                file = tarfile.TarInfo("files/example.pdf")
                file.size = 5
                archive.addfile(file, io.BytesIO(b"%PDF-"))
        else:
            raise AssertionError(args)

    monkeypatch.setattr(snapshot, "docker", docker)
    return state


def test_database_export_has_its_own_memory_and_no_volume(export_config):
    state = export_config
    snapshot.export_database("db-id", io.BytesIO())
    ((args, opts),) = state["calls"]
    assert args[-5:] == ("run", "--rm", "--no-deps", "-T", "snapshot-client")
    assert args[args.index("--env-file") + 1] == str(state["config"])
    assert "TEST_DB_PASSWORD" not in opts["env"]
    assert opts["stderr"] == subprocess.PIPE
    assert "discarded-synthetic-value" not in repr(state["calls"])
    spec = json.loads(opts["input"])
    assert set(spec["services"]) == {"snapshot-client"}
    assert spec["networks"] == {
        "private": {"name": snapshot.PROJECT + "_private", "external": True}
    }
    client = spec["services"]["snapshot-client"]
    assert client["image"] == state["image"] and client["pull_policy"] == "never"
    assert client["read_only"] and client["networks"] == ["private"]
    assert client["cap_drop"] == ["ALL"] and client["logging"]["driver"] == "none"
    assert not client.get("volumes") and not client.get("ports")
    assert client["mem_limit"] == "256m" and client["cpus"] == 0.35
    assert client["entrypoint"] == ["pg_dump"]
    assert client["command"][-6:] == [
        "172.22.0.16",
        "-U",
        "radar_test",
        "-d",
        "radar_test",
        "-Fc",
    ]
    assert "default_transaction_read_only=on" in client["environment"]["PGOPTIONS"]
    assert client["environment"]["PGPASSWORD"].startswith("${TEST_DB_PASSWORD:")


@pytest.mark.parametrize(
    "wrong", ["network", "outside", "ip", "changed", "image", "access", "link"]
)
def test_isolation_required_before_any_export(export_config, wrong):
    state = export_config
    if wrong == "network":
        state["networks"]["edge"] = {}
    if wrong == "outside":
        state["inspected"] = "f" * 64 + " false"
    if wrong == "changed":
        state["inspected"] = "c" * 64 + " true"
    if wrong == "ip":
        next(iter(state["networks"].values()))["IPAddress"] = "203.0.113.70"
    if wrong == "image":
        state["image"] = "sha256:" + "a" * 64
    if wrong == "access":
        state["config"].chmod(0o640)
    if wrong == "link":
        state["config"].with_suffix(".linked").hardlink_to(state["config"])
    with pytest.raises(RuntimeError):
        snapshot.export_database("db-id", io.BytesIO())
    assert not state["calls"]


def test_export_rejects_invalid_header_and_hides_private_errors(
    export_config, tmp_path, monkeypatch
):
    export_config["fail"] = True
    with pytest.raises(RuntimeError, match="^Test database export failed$") as exc:
        snapshot.export_database("db-id", io.BytesIO())
    assert exc.value.__suppress_context__
    monkeypatch.setattr(
        snapshot, "export_database", lambda db, out: out.write(b"wrong")
    )
    with pytest.raises(ValueError, match="custom archive"):
        snapshot.copy_files(tmp_path, "db-id", "files")
    assert not (tmp_path / "files.tar").exists()


def test_restore_checks_archive_from_first_byte(tmp_path, export_config):
    snapshot.copy_files(tmp_path, "db-id", "files")
    assert (tmp_path / "SHA256SUMS").read_text() == "".join(
        f"{snapshot.checksum(tmp_path / name)}  {name}\n"
        for name in ("test.dump", "files.tar")
    )


def test_heartbeat_replacement_excluded_only_at_document_root(tmp_path):
    folder = tmp_path / "files"
    folder.mkdir()
    for name in (".worker.lock", ".heartbeat", ".pulse-qwvj56_1"):
        (tmp_path / name).write_bytes(b"signal")
    for name in (".heartbeat", ".pulse-qwvj56_1", "document with spaces.pdf"):
        (folder / name).write_bytes(b"original")
    (tmp_path / "-new").write_bytes(b"other")
    content = subprocess.check_output(
        [sys.executable, "-I", "-B", "-c", snapshot.ARCHIVE_FILES], cwd=tmp_path
    )
    with tarfile.open(fileobj=io.BytesIO(content)) as archive:
        names = {str(Path(member.name)) for member in archive if member.isfile()}
    assert names == {
        "-new",
        "files/.heartbeat",
        "files/.pulse-qwvj56_1",
        "files/document with spaces.pdf",
    }


@pytest.mark.parametrize(
    "change", ["signal", "new", "replacement", "content", "delete"]
)
def test_file_changes_during_transfer_abort_archive(tmp_path, monkeypatch, change):
    monkeypatch.chdir(tmp_path)
    document = tmp_path / "file"
    document.write_bytes(b"abc")

    def transfer(*args, **kwargs):
        assert kwargs["input"] == b"./file\x00" and kwargs["check"]
        if change == "signal":
            (tmp_path / ".pulse-12345678").write_text("ok")
            (tmp_path / ".pulse-12345678").replace(tmp_path / ".heartbeat")
            (tmp_path / ".worker.lock").touch()
        elif change == "new":
            (tmp_path / "added").touch()
        elif change == "replacement":
            (tmp_path / "x").write_bytes(b"abc")
            (tmp_path / "x").replace(document)
        elif change == "content":
            document.write_bytes(b"modified")
        else:
            document.unlink()

    monkeypatch.setattr(subprocess, "run", transfer)
    if change == "signal":
        exec(snapshot.ARCHIVE_FILES, {})
    else:
        with pytest.raises(RuntimeError, match="Document tree changed"):
            exec(snapshot.ARCHIVE_FILES, {})


def test_history_proof_is_required_for_the_index():
    assert snapshot.HISTORY == recovery.HISTORY
    assert snapshot.HISTORY in collector_rollback.IDLE
    assert "'history','news'" not in snapshot.HISTORY
    assert "public.radar_news" in recovery.VERIFY
    compile(recovery.VERIFY, "probe", "exec")
    assert all(
        k in snapshot.HISTORY
        for k in (
            "docs",
            "history",
            "news",
            "rko_days",
            "rko_offers",
            "official_pages",
            "notifications",
            "radar_journal",
            "radar_news",
            "row_number() OVER (ORDER BY position)",
            "position",
            "check_history",
            "digests",
        )
    )
    for key in ("", "A" * 64, "h", ".."):
        with pytest.raises(ValueError):
            recovery.run("x", COMMIT, history_sha=key, require_index=True)


def test_only_the_test_processor_with_its_volume(monkeypatch):
    mount = {
        "Type": "volume",
        "Name": "tariff-radar-test_test-files",
        "Destination": "/data",
    }
    record = dict(
        project=snapshot.PROJECT,
        service="radar-test-processor",
        id="f" * 64,
        image="tariff-radar-test:" + COMMIT,
        state="healthy",
        mounts=[mount],
    )
    monkeypatch.setattr(snapshot, "docker", lambda *args: json.dumps(record))
    assert snapshot.running("processor", COMMIT) == record["id"]
    for key, bad in (
        ("image", "wrong"),
        ("service", "worker"),
        ("state", "starting"),
        ("project", "wrong"),
        ("mounts", [{**mount, "Name": "wrong"}]),
        ("mounts", [mount, mount]),
    ):
        correct = record[key]
        record[key] = bad
        with pytest.raises(RuntimeError):
            snapshot.running("processor", COMMIT)
        record[key] = correct


def test_no_snapshot_during_work(monkeypatch):
    monkeypatch.setattr(snapshot, "running", lambda role, rev: role)
    answers = iter(
        (
            b"0|0|0|0|radar_test|radar_test|on\n",
            b"a" * 64,
            b"1|0|0|0|radar_test|radar_test|on\n",
            b"0|0|0|0|radar_test|radar_test|off\n",
        )
    )

    def query(*args):
        assert args[:4] == ("exec", *snapshot.READER, "db")
        return next(answers)

    monkeypatch.setattr(snapshot, "docker", query)
    assert snapshot.checkpoint(COMMIT) == ("db", "processor", "a" * 64)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            snapshot.checkpoint(COMMIT)


def test_reject_links_and_invalid_archives(tmp_path):
    path = tmp_path / "files.tar"
    for name in (
        "./files/doc.pdf",
        "../outside",
        "/files/doc.pdf",
        "./files/softlink",
        "./index",
    ):
        with tarfile.open(path, "w") as out:
            item = tarfile.TarInfo(name)
            if name.endswith("softlink"):
                item.type = tarfile.SYMTYPE
                item.linkname = "outside"
            else:
                item.size = 1
            out.addfile(item, io.BytesIO(b"."))
        if name == "./files/doc.pdf":
            snapshot.inspect_files(path)
        else:
            with pytest.raises(ValueError):
                snapshot.inspect_files(path)


def test_only_publish_if_revisions_and_digest_match(tmp_path, monkeypatch):
    root = tmp_path / "test"
    root.mkdir()
    monkeypatch.setattr(snapshot, "ROOT", root)
    monkeypatch.setattr(recovery, "ROOT", root)
    monkeypatch.setattr(
        snapshot.shutil,
        "disk_usage",
        lambda p: type("Disk", (), {"free": 12 * 1024**3}),
    )
    monkeypatch.chdir(root)
    a = ("db", "files", "a" * 64)
    answers = iter((a, ("db", "files", "b" * 64), a, ("db", "new", a[2]), a, a))
    monkeypatch.setattr(snapshot, "checkpoint", lambda rev: next(answers))

    def mock(temp, db, files):
        for name in ("files.tar", "test.dump"):
            (temp / name).write_bytes(b"ok")
        (temp / "SHA256SUMS").write_text(
            "0" * 64 + "  test.dump\n" + "1" * 64 + "  files.tar\n"
        )

    monkeypatch.setattr(snapshot, "copy_files", mock)
    for _ in range(2):
        with pytest.raises(RuntimeError, match="changed"):
            snapshot.take(COMMIT)
        assert not list((root / "backups").iterdir())
    response = snapshot.take(COMMIT)
    assert response["history_version"] == 2
    assert response["history_sha256"] == a[2] and response["bytes"] > 4
    frozen = recovery.directory(response["backup"], COMMIT)
    assert Path(frozen).is_dir() and frozen.stat().st_mode & 0o077 == 0
    for value in ("abcdef", "a" * 13, "x" * 12):
        with pytest.raises(ValueError):
            snapshot.take(value)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError):
        snapshot.take(COMMIT)
