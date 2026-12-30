import io
import json
import tarfile
from pathlib import Path

import pytest

from qa import collector_rollback
from qa import restore_test as recovery
from qa import snapshot_test as snapshot

COMMIT = "abc123" * 2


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
