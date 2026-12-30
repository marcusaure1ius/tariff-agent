"""The staging archive is a narrow, revision-bound snapshot, never a workspace export."""

import hashlib
import io
import subprocess
import tarfile
from pathlib import Path

import pytest

from qa import stage_package as pkg

REV = "a" * 40


def sample(extra=None, drop=None, commit=REV, link=False):
    data = io.BytesIO()
    with tarfile.open(
        fileobj=data,
        mode="w",
        format=tarfile.PAX_FORMAT,
        pax_headers={"comment": commit},
    ) as file:
        names = sorted(pkg.REQUIRED - {drop})
        if extra:
            names.append(extra)
        for key in names:
            row = tarfile.TarInfo(name=key)
            if link and key == extra:
                row.type = tarfile.SYMTYPE
                row.linkname = "/outside"
                file.addfile(row)
            else:
                row.size = len(key)
                file.addfile(row, io.BytesIO(key.encode()))
    value = data.getvalue()
    return value, hashlib.sha256(value).hexdigest()


def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(pkg, "TEST", Path.cwd())
    Path("versions").mkdir()


@pytest.mark.parametrize(
    "opts",
    [
        {"drop": "public/pcm-recorder.js"},
        {"extra": "app/main.py"},
        {"commit": "f" * 40},
        {"extra": "src/../bad.js"},
        {"extra": "app/.env"},
        {"extra": "src/key.pem"},
        {"extra": "public/link.svg", "link": True},
        {"extra": "qa/browser/token.json"},
        {"extra": "app/side.py", "link": True},
        {"extra": "/tmp/bad"},
        {"extra": "compose.yaml"},
        {"extra": "data/x.svg"},
        {"extra": "scripts/no.py"},
        {"extra": "app/x/side.py"},
        {"extra": "public/demo/.local/secret.svg"},
    ],
)
def test_rejected_package_leaves_no_files(tmp_path, monkeypatch, opts):
    project(tmp_path, monkeypatch)
    data, sig = sample(**opts)
    with pytest.raises(ValueError):
        pkg.unpack(REV, sig, io.BytesIO(data))
    assert list(Path("versions").iterdir()) == []


def test_check_bytes_before_unpack_and_never_replace_an_existing_build(
    tmp_path, monkeypatch
):
    data, sig = sample()
    with pytest.raises(ValueError):
        pkg.unpack(REV, sig, io.BytesIO(data))
    project(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        pkg.unpack(REV, sig, io.BytesIO(data + b"x"))
    result = pkg.unpack(REV, sig, io.BytesIO(data))
    assert result == dict(commit=REV, sha256=sig, files=len(pkg.REQUIRED))
    tree = Path("versions") / REV[:12]
    for name in pkg.REQUIRED:
        item = tree / name
        assert item.read_text() == name
        assert item.stat().st_mode & 0o777 == 0o644
    with pytest.raises(ValueError):
        pkg.unpack(REV, sig, io.BytesIO(data))
    assert list(Path("versions").iterdir()) == [tree]


def test_refuse_linked_version_directory(tmp_path, monkeypatch):
    project(tmp_path, monkeypatch)
    Path("versions").rename("other")
    Path("versions").symlink_to("other", target_is_directory=True)
    data, sig = sample()
    with pytest.raises(ValueError):
        pkg.unpack(REV, sig, io.BytesIO(data))
    assert not list(Path("other").iterdir())


def test_pack_only_the_frozen_commit_from_a_clean_checkout(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(pkg, "__file__", str(Path.cwd() / "qa/stage_package.py"))
    payload, digest = sample()
    log = []

    def run(cmd):
        log.append(cmd)
        return {"rev-parse": REV.encode(), "archive": payload, "status": b""}[cmd[1]]

    monkeypatch.setattr(subprocess, "check_output", run)
    result = pkg.pack()
    assert result["sha256"] == digest
    archive = Path(result["path"])
    assert archive.read_bytes() == payload
    assert log[-1] == ["git", "archive", "--format=tar", REV, "--", *pkg.TOP, *pkg.TREE]
    assert pkg.pack() == result
    archive.write_bytes(b"different")
    with pytest.raises(ValueError):
        pkg.pack()
    assert archive.read_bytes() == b"different"
    monkeypatch.setattr(subprocess, "check_output", lambda cmd: b" M app/main.py")
    with pytest.raises(ValueError):
        pkg.pack()
