"""Fail-closed release assessment. This command never deploys anything."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from pydantic import TypeAdapter

from qa.quality import Digest, Evidence, run, unique

ROOT = Path(__file__).resolve().parent.parent


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def execute(payload, originals=None):
    env = {
        k: os.environ[k]
        for k in ("PATH", "LANG", "LC_ALL", "SYSTEMROOT")
        if k in os.environ
    }
    command = [sys.executable, "-m", "qa.candidate"]
    if originals is not None:
        if any(
            src.get("format", "excerpt") == "excerpt"
            for row in payload["inputs"]
            for src in row["materials"]
        ):
            raise ValueError("Для приёмки нужны полные оригиналы всех редакций")
        command.extend(["--originals", str(originals.absolute())])
    # Store an index snapshot only in this isolated replay. A previous
    # run or a local service cannot supply an absent parent or a title.
    with tempfile.TemporaryDirectory(prefix="radar-replay-") as scratch:
        env["TARIFF_DATA"] = scratch
        proc = subprocess.run(
            command,
            cwd=ROOT,
            env=env,
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            timeout=1500,
            check=True,
        )
    return json.loads(proc.stdout, object_pairs_hook=unique)


def checks(folder):
    output = {}
    imported = {}
    if not folder.is_dir():
        return output
    for file in sorted(folder.glob("*.json")):
        if file.is_symlink() or file.stat().st_size > 25_000_000:
            raise ValueError("Недопустимый файл результата")
        raw = file.read_bytes()
        data = json.loads(raw, object_pairs_hook=unique)
        if (
            file.stem != data["name"]
            or data["name"] in output
            or not data.get("checks")
        ):
            raise ValueError("Неполный отчёт испытания")
        origin = data.get("origin")
        if isinstance(origin, dict) and origin.get("mode") == "ci-browser":
            imported[file.stem] = origin
        statuses = {value["outcome"] for value in data["checks"]}
        if not statuses <= {"pass", "fail", "skip"}:
            raise ValueError("Неизвестный исход проверки")
        status = (
            "fail" if "fail" in statuses else "skip" if "skip" in statuses else "pass"
        )
        output[file.stem] = Evidence(
            revision=data["revision"],
            report=hashlib.sha256(raw).hexdigest(),
            outcome=status,
        ).model_dump()
    if imported:
        from qa.ci_browser import validate_bundle

        validate_bundle(imported, output)
    return output


def known_editions():
    digests = TypeAdapter(list[Digest]).validate_json(
        (ROOT / "qa/tuning_digests.json").read_bytes()
    )
    if not digests or len(digests) != len(set(digests)):
        raise ValueError("Не заполнен реестр контрольных редакций")
    return set(digests)


def assess(folder, revision):
    if revision != git("rev-parse", "HEAD") or git(
        "status", "--porcelain", "--untracked-files=normal"
    ):
        raise ValueError("Сборка не совпала с чистым коммитом")
    locked = json.loads(
        (ROOT / "qa/acceptance.lock.json").read_text(), object_pairs_hook=unique
    )
    if locked["method"] != 1 or not locked.get("sha256"):
        raise ValueError("Независимый эталон ещё не утверждён")
    data = (folder / "acceptance.json").read_bytes()
    evidence = checks(folder / "checks")
    report = run(
        data,
        locked["sha256"],
        revision,
        lambda payload: execute(payload, folder / "originals"),
        evidence,
        excluded_editions=known_editions(),
    )
    if revision != git("rev-parse", "HEAD") or git(
        "status", "--porcelain", "--untracked-files=normal"
    ):
        raise ValueError("Сборка изменилась во время приёмки")
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("revision")
    args = parser.parse_args()
    try:
        result = assess(args.folder, args.revision)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ) as exc:
        # Do not print raw documents, secret environment values or model inputs.
        reason = str(exc) if type(exc) is ValueError else type(exc).__name__
        result = {
            "eligible": False,
            "requires_owner_approval": True,
            "blockers": [reason],
        }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["eligible"] else 1


if __name__ == "__main__":
    sys.exit(main())
