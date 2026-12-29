"""Emit a minimal Docker context on stdout from a pinned TinyASR working tree."""

import hashlib
import io
import subprocess
import sys
import tarfile
from pathlib import Path

REVISION = "39021c5372df3d311c9968583c60331e03ab097b"
FILES = {
    "models/en-ru-uk.tzf.gz": "5215d4e6c90b9c119f1267862d83833ba5b6ea9c28c5df4ebefe4265e26f2f53",
    "models/silero_vad.onnx.gz": "4f4fd094f7d05a852d037c5c190c91fd2c0b87047f4f788da63ad7322e7fbc13",
}


def manifest(root):
    data = subprocess.check_output(
        [
            "git",
            "--no-replace-objects",
            "-C",
            str(root),
            "ls-tree",
            "-r",
            REVISION,
            "--",
            "src",
            "Cargo.toml",
            "LICENSE",
            "README.md",
            *FILES,
        ],
        text=True,
    )
    entries = {}
    for line in data.splitlines():
        mode, kind, oid, name = line.split()
        if kind != "blob" or mode != "100644" or ".." in name or name.startswith("/"):
            raise ValueError("Unexpected file in source manifest")
        entries[name] = oid
    if (
        not (FILES.keys() | {"src/lib.rs", "Cargo.toml", "LICENSE", "README.md"})
        <= entries.keys()
    ):
        raise ValueError("Incomplete source tree")
    return entries


def add(archive, name, content):
    info = tarfile.TarInfo(name)
    info.size = len(content)
    archive.addfile(info, io.BytesIO(content))


def package(root, output):
    base = Path(__file__).parent
    entries = manifest(root)
    with tarfile.open(fileobj=output, mode="w|") as archive:
        for name, oid in entries.items():
            source = root / name
            if source.is_symlink() or not source.resolve().is_relative_to(
                root.resolve()
            ):
                raise ValueError("Invalid path")
            content = source.read_bytes()
            current = (
                subprocess.check_output(
                    ["git", "hash-object", "--stdin"], input=content
                )
                .decode()
                .strip()
            )
            if current != oid or (
                name in FILES and hashlib.sha256(content).hexdigest() != FILES[name]
            ):
                raise ValueError("Source does not match pinned revision")
            add(archive, "upstream/" + name, content)
        add(archive, "Dockerfile", (base / "Dockerfile").read_bytes())
        for path in ("server.py", "decoder.py"):
            add(archive, "asr/" + path, (base / path).read_bytes())


if __name__ == "__main__":
    package(Path(sys.argv[1]), sys.stdout.buffer)
