"""Allow-listed per-direction aggregates for the local board. No release action."""

import json
import re
from datetime import datetime
from pathlib import Path
from subprocess import SubprocessError

from qa import quality, release
from qa.parallel import STAGE

PROBLEMS = (
    ValueError,
    TypeError,
    KeyError,
    OSError,
    SubprocessError,
    OverflowError,
    RecursionError,
)


def require(ok):
    if not ok:
        raise ValueError("Неполный отчёт о покрытии")


def number(value, bound=1_000_000):
    require(type(value) is int and 0 <= value <= bound)
    return value


def coverage(folder: Path, revision: str):
    path = folder / "rehearsal.json"
    if not path.exists():
        return {"state": "absent"}
    try:
        require(not path.is_symlink() and path.stat().st_size <= 2_000_000)
        data = json.loads(path.read_bytes(), object_pairs_hook=quality.unique)
        require(
            data["revision"] == revision
            and data["build"] == revision[:12]
            and data["stage"] == STAGE
        )
        at = datetime.fromisoformat(data["asOf"])
        require(at.utcoffset() is not None)
        products = quality.PRODUCTS
        require(set(data["directions"]) == set(data["checks"]) == set(products))
        rows = {}
        total = number(data["news"])
        selected = number(data["selected"], total)
        explained = number(data["explained"], selected)
        for key in products:
            row = data["directions"][key]
            trials = data["checks"][key]
            require(type(trials) is list and type(row["status"]) is dict)
            require(
                number(row["banks"])
                == sum(number(x, 20) for x in row["status"].values())
                == 20
            )
            sourced = number(row["sourced"], 20)
            comparable = number(row["comparable"], sourced)
            complete = number(row["complete"], sourced)
            links = number(row["links"])
            require(sourced <= links and bool(links) == bool(sourced))
            read = number(row["read"], links)
            errors = number(row["errors"], links - read)
            require(
                len(trials) == number(row["checks"]) and type(row["failures"]) is list
            )
            require(
                all(
                    t["outcome"] in ("pass", "fail") and type(t["case"]) is str
                    for t in trials
                )
            )
            failures = [t["case"] for t in trials if t["outcome"] != "pass"]
            require(failures == row["failures"])
            rows[key] = dict(
                sourced=sourced,
                comparable=comparable,
                complete=complete,
                links=links,
                read=read,
                errors=errors,
                news=number(row["news"], selected),
                checks=len(trials),
                passed=len(trials) - len(failures),
            )
        return dict(
            state="present",
            at=at.isoformat(timespec="seconds"),
            rows=rows,
            total=total,
            selected=selected,
            explained=explained,
        )
    except PROBLEMS:
        return {"state": "invalid"}


def independent(folder: Path, revision: str):
    # Do not trust a cached grade. The actual release checker owns selection,
    # matching, replay of sealed inputs and evaluation of the current build.
    try:
        lock = json.loads(
            (release.ROOT / "qa/acceptance.lock.json").read_bytes(),
            object_pairs_hook=quality.unique,
        )
        require(lock["method"] == 1)
        if lock["sha256"] is None:
            return {"state": "unsealed"}
        require(re.fullmatch("[a-f0-9]{64}", lock["sha256"]))
        if not (folder / "acceptance.json").is_file():
            return {"state": "absent"}
        report = release.assess(folder, revision)
        require(report["revision"] == revision and report["dataset"] == lock["sha256"])
        return dict(
            state="measured",
            rows={
                p: {
                    key: {
                        name: report["metrics"][p][key][name]
                        for name in (
                            "ratio",
                            "total",
                            "clusters",
                            "effective",
                            "deficit",
                            "passed",
                        )
                    }
                    for key in quality.LIMITS
                }
                for p in quality.PRODUCTS
            },
        )
    except PROBLEMS:
        return {"state": "invalid"}


def panel(folder: Path, revision: str):
    if not re.fullmatch("[a-f0-9]{40}", revision):
        raise ValueError("Нужна полная версия")
    limits = {
        key: dict(
            threshold=threshold, minimum=quality.Bucket().report(threshold)["minimum"]
        )
        for key, threshold in quality.LIMITS.items()
    }
    return dict(
        limits=limits,
        coverage=coverage(folder, revision),
        independent=independent(folder, revision),
    )
