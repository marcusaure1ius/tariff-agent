"""Bind a full sweep, two parallel sessions and cgroup snapshots to one test build."""

import hashlib
import json
import re
from datetime import datetime

from app import roster
from app.sources import feeds, registry
from qa import compare_load, receipts
from qa.monitoring_snapshot import manifest
from qa.ops_receipts import load_file
from qa.quality import unique
from qa.stage_resources import ROLES

SUITE = "runtime_load"
IDENTITY = ("id", "started", "image", "limit")
COUNTERS = ("cpuUse", "limited", "peak", "oom", "oomKill", "restarts")
READINGS = ("current", "anon", "file", "kernel", "limit", *COUNTERS)


def moment(value):
    result = datetime.fromisoformat(value)
    if not result.tzinfo:
        raise ValueError("Укажите часовой пояс наблюдения")
    return result


def check_sweep(build, job, report):
    profiles = manifest({}, build)["profiles"]
    fingerprint = roster.identity(
        *(roster.measure(profiles[k], {})["revision"] for k in sorted(profiles))
    )
    count = sum(map(len, profiles.values()))
    coverage = report["registered"]
    if (
        not re.fullmatch("[a-f0-9]{32}", job)
        or report["job"] != job
        or report["build"] != build
        or report["banks"] != len(registry({}))
        or report["feeds"] != len(feeds({}))
        or report["banks"] < 20
        or report["feeds"] < 3
        or report["covered"] is not True
        or report["status"] not in ("done", "partial")
        or report["reconstructed"] is not False
        or report["registryRevision"] != fingerprint
        or report["unlinked"] != []
        or any(
            type(report[k]) not in (float, int) or report[k] != 0
            for k in ("cost", "reserved")
        )
        or not coverage
        or any(type(coverage[k]) is not int or coverage[k] < 0 for k in roster.FIELDS)
        or coverage["total"] != count
        or coverage["attempted"] != count
        or coverage["read"] <= 0
        or coverage["errors"] + coverage["read"] != count
        or coverage["missing"]
        or coverage["deferred"]
    ):
        raise ValueError("Не подтверждён весь реестр тестовой сборки или расходы")
    return count


def check_sample(build, item, previous):
    start, end = map(moment, (item["begin"], item["end"]))
    data = item["services"]
    if (
        item["build"] != build
        or end < start
        or set(data) != set(ROLES)
        or len({r["id"] for r in data.values()}) != len(ROLES)
        or len({r["image"] for k, r in data.items() if k not in ("speech", "db")}) != 1
    ):
        raise ValueError("Ожидаются семь тестовых контейнеров одной сборки")
    for name, row in data.items():
        if (
            not re.fullmatch("[0-9a-f]{12}", row["id"])
            or not re.fullmatch("sha256:[0-9a-f]{64}", row["image"])
            or not moment(row["started"]) <= start <= moment(row["at"]) <= end
            or row["health"] != "healthy"
            or row["killed"] is not False
            or any(type(row[k]) is not int or row[k] < 0 for k in READINGS)
            or min(row["peak"], row["current"], row["limit"]) <= 0
            or row["restarts"]
            or row["oom"]
            or row["oomKill"]
        ):
            raise ValueError(
                f"{name} · неполные данные, нехватка памяти или перезапуск"
            )
        if previous:
            old = previous["services"][name]
            if any(row[k] != old[k] for k in IDENTITY) or any(
                row[k] < old[k] for k in COUNTERS
            ):
                raise ValueError(f"{name} · контейнер заменён или счётчики сброшены")
    used, live, maximum = map(int, item["connections"].split("|"))
    if not 0 <= live <= used < maximum:
        raise ValueError("В тестовой базе не осталось свободных подключений")
    return used, maximum


def validate(revision, idle, active, run, baseline, mixed, end):
    build = revision[:12]
    load = compare_load.compare(idle, active)
    if (
        not re.fullmatch("[0-9a-f]{40}", revision)
        or load["build"] != build
        or idle.get("job") is not None
    ):
        raise ValueError("Сборки или режимы не совпадают")
    count = check_sweep(build, active["job"], run)
    start, finish = map(moment, (run["started"], run["ended"]))
    if not (
        moment(baseline["end"]) <= moment(idle["started"])
        and moment(idle["ended"]) <= start <= moment(active["started"])
        and moment(active["ended"]) <= finish <= moment(end["begin"])
        and start <= moment(mixed["begin"]) <= moment(mixed["end"]) <= finish
        and run["seconds"] == int((finish - start).total_seconds()) > 0
    ):
        raise ValueError("Замеры не охватывают один непрерывный полный обход")
    samples = [baseline, mixed, end]
    counts = [
        check_sample(build, cur, prev)
        for cur, prev in zip(samples, [None, baseline, mixed], strict=True)
    ]
    if len({cap for _, cap in counts}) != 1:
        raise ValueError("Сменился лимит подключений")
    case = receipts.result
    result = [
        case(
            f"Проверили {count} адресов · прочитано {run['registered']['read']} · ошибок {run['registered']['errors']}"
        ),
        case(
            f"Семь одновременных сценариев · без сбора {idle['elapsed']} с · при сборе {active['elapsed']} с"
        ),
        case(
            f"Подключения к БД в трёх замерах · максимум {max(v for v, _ in counts)} из {counts[0][1]}"
        ),
    ]
    for name in ROLES:
        row = end["services"][name]
        result.append(
            case(
                f"{name} · пик с кешем {row['peak'] / 1048576:.1f} МиБ · лимит {row['limit'] / 1048576:.1f} МиБ · без OOM и перезапусков"
            )
        )
    return result


def collect(folder):
    rev = receipts.clean_revision()
    build = rev[:12]
    base = folder / rev / "checks"
    receipts.write_reports(
        base, rev, {SUITE: [receipts.result("Ожидается проверка", "fail")]}, SUITE
    )
    raw = [
        load_file(folder / name)
        for name in (
            f"idle-{build}.log",
            f"active-{build}.log",
            f"runtime-{build}.json",
            *(f"resource-{build}-{tag}.json" for tag in ("baseline", "mixed", "end")),
        )
    ]
    cases = validate(rev, *(json.loads(x, object_pairs_hook=unique) for x in raw))
    if rev != receipts.clean_revision():
        raise ValueError("За время проверки версия изменилась")
    origin = dict(mode=SUITE, sources=[hashlib.sha256(x).hexdigest() for x in raw])
    receipts.write_reports(base, rev, {SUITE: cases}, origin)
    print(SUITE, len(cases), build)


if __name__ == "__main__":
    collect(receipts.ROOT / ".local" / "reports")
