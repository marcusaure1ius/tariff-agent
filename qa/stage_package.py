"""Prepare or unpack one immutable Git source set for the isolated test image.

Only Python's standard library is needed on the host. Never accepts a host,
Compose project, environment file or target path from an external caller.
"""

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

TEST = Path("/opt/tariff-radar-test")
LIMIT = 32 * 1024 * 1024
TOP = (
    "Dockerfile",
    ".dockerignore",
    "compose.test.yaml",
    "pyproject.toml",
    "uv.lock",
    "package.json",
    "package-lock.json",
    "vite.config.js",
    "index.html",
    "scripts/init-test.py",
    "qa/collector_rollback.py",
    "qa/stage_update.py",
    "qa/stage_memory.py",
    "qa/browser/pyproject.toml",
    "qa/browser/uv.lock",
)
TREE = ("app", "src", "public")
REQUIRED = set(TOP) | {
    "app/main.py",
    "app/bank-root.crt",
    "public/pcm-recorder.js",
    "src/login/index.html",
}
EXTENSIONS = {
    "app": {".py"},
    "public": {".svg", ".woff2", ".jpg", ".png"},
    "src": {".js", ".jsx", ".html", ".css"},
}


def validate(content, commit, sha):
    if not re.fullmatch("[0-9a-f]{40}", commit) or not re.fullmatch(
        "[0-9a-f]{64}", sha
    ):
        raise ValueError("Укажите полную ревизию и контрольную сумму пакета")
    if len(content) > LIMIT or hashlib.sha256(content).hexdigest() != sha:
        raise ValueError("Пакет повреждён или слишком велик")
    files = {}
    seen = set()
    size = 0
    with tarfile.open(fileobj=io.BytesIO(content), mode="r:") as package:
        if package.pax_headers.get("comment") != commit:
            raise ValueError("Коммит архива отличается от проверяемой версии")
        for entry in package:
            name = entry.name
            if (
                name in seen
                or len(seen) >= 5000
                or not re.fullmatch(
                    r"(?:\.dockerignore|[a-zA-Z0-9_-][a-zA-Z0-9_.-]*(?:/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*)*)",
                    name,
                )
            ):
                raise ValueError("Неожиданный путь в архиве")
            seen.add(name)
            parts = name.split("/")
            if entry.isdir():
                if name not in ("qa", "qa/browser", "scripts") and parts[0] not in TREE:
                    raise ValueError("Каталог вне состава сборки")
                continue
            if not entry.isfile() or entry.issparse() or entry.size < 0:
                raise ValueError("Допускаются только обычные файлы")
            if name not in REQUIRED and (
                parts[0] not in TREE
                or len(parts) < 2
                or Path(name).suffix not in EXTENSIONS[parts[0]]
                or parts[0] == "app"
                and len(parts) != 2
            ):
                raise ValueError("Файл не относится к тестовой сборке")
            size += entry.size
            if size > LIMIT:
                raise ValueError("Слишком много данных в архиве")
            files[name] = package.extractfile(entry).read()
    if not REQUIRED <= files.keys() or any(
        not any(k.startswith(p + "/") for k in files) for p in TREE
    ):
        raise ValueError("Неполная тестовая сборка")
    return files


def pack():
    def git(*args):
        return subprocess.check_output(["git", *args])

    if Path.cwd() != Path(__file__).resolve().parents[1] or git(
        "status", "--porcelain"
    ):
        raise ValueError("Запустите в корне чистой рабочей копии")
    revision = git("rev-parse", "HEAD").decode().strip()
    payload = git("archive", "--format=tar", revision, "--", *TOP, *TREE)
    sha = hashlib.sha256(payload).hexdigest()
    files = validate(payload, revision, sha)
    folder = Path(".local/reports") / revision
    if folder.resolve() != Path.cwd() / folder:
        raise ValueError("Нужен локальный каталог отчётов без ссылок")
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / "test-source.tar"
    if archive.is_symlink():
        raise ValueError("Ссылка вместо тестового пакета")
    if archive.exists():
        if (
            not archive.is_file()
            or archive.stat().st_size != len(payload)
            or archive.read_bytes() != payload
        ):
            raise ValueError("Для этого коммита уже сохранён другой пакет")
    else:
        with archive.open("xb") as out:
            out.write(payload)
    return dict(commit=revision, sha256=sha, files=len(files), path=str(archive))


def unpack(commit, sha, stream):
    if Path.cwd() != TEST or TEST.resolve() != TEST:
        raise ValueError("Только тестовый проект")
    base = TEST / "versions"
    if base.resolve() != base or not base.is_dir():
        raise ValueError("Нужен каталог версий стенда")
    files = validate(stream.read(LIMIT + 1), commit, sha)
    dest = base / commit[:12]
    if dest.exists() or dest.is_symlink():
        raise ValueError("Каталог версии уже существует")
    # No tar paths, metadata, links or permissions are forwarded to tar.extract.
    with tempfile.TemporaryDirectory(dir=base, prefix=".incoming-") as sandbox:
        prepared = Path(sandbox) / "source"
        prepared.mkdir()
        for name, data in files.items():
            path = prepared / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as out:
                out.write(data)
            # The non-root application user must be able to read copied files.
            path.chmod(0o644)
            for parent in path.parents:
                if parent == prepared:
                    break
                parent.chmod(0o755)
        if dest.exists() or dest.is_symlink():
            raise ValueError("Версия уже подготовлена")
        prepared.rename(dest)
    return dict(commit=commit, sha256=sha, files=len(files))


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("pack")
    receive = actions.add_parser("unpack")
    receive.add_argument("revision")
    receive.add_argument("sha256")
    args = parser.parse_args()
    result = (
        pack()
        if args.action == "pack"
        else unpack(args.revision, args.sha256, sys.stdin.buffer)
    )
    print(json.dumps(result))
