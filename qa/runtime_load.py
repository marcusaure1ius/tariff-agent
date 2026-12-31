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


def check_window(revision, idle, active, run, baseline, mixed, end):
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
    return count


def validate(revision, idle, active, run, baseline, mixed, end):
    count = check_window(revision, idle, active, run, baseline, mixed, end)
    samples = [baseline, mixed, end]
    counts = [
        check_sample(revision[:12], cur, prev)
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


def sample_incidents(build, samples):
    if any(
        item["build"] != build or set(item["services"]) != set(ROLES)
        for item in samples
    ):
        raise ValueError("Сборка или состав контейнеров изменились")
    incidents = []
    for name in ROLES:
        entries = [s["services"][name] for s in samples]
        if (
            any(not re.fullmatch("[0-9a-f]{12}", e["id"]) for e in entries)
            or len({e["id"] for e in entries}) != 1
        ):
            raise ValueError("Контейнер заменён")
        for key in ("oomKill", "restarts"):
            values = [e[key] for e in entries]
            if any(type(n) is not int or n < 0 for n in values) or values != sorted(
                values
            ):
                raise ValueError("Счётчик сброшен")
            if delta := values[-1] - values[0]:
                incidents.append(dict(service=name, event=key, count=delta))
    return incidents


def panel(revision, idle, active, run, baseline, mixed, end):
    """Only public counts, never job IDs, individual logs or sampled private text.

    The panel may describe a finished sweep that failed an operational gate.
    Only validate() can generate passing evidence.
    """
    total = check_window(revision, idle, active, run, baseline, mixed, end)
    build = revision[:12]
    if type(run["seconds"]) is not int:
        raise ValueError("Неверная длительность")
    samples = (baseline, mixed, end)
    incidents = sample_incidents(build, samples)
    return dict(
        total=total,
        read=run["registered"]["read"],
        errors=run["registered"]["errors"],
        idle=idle["elapsed"],
        active=active["elapsed"],
        seconds=run["seconds"],
        incidents=incidents,
    )


def reports(folder, build):
    return [
        load_file(folder / name)
        for name in (
            f"idle-{build}.log",
            f"active-{build}.log",
            f"runtime-{build}.json",
            *(f"resource-{build}-{tag}.json" for tag in ("baseline", "mixed", "end")),
        )
    ]


def local_panel(folder, revision):
    """Read ancillary measurements only when the current check binds these bytes."""
    if folder.parent.name != revision:
        return None
    try:
        record = json.loads(
            load_file(folder / (SUITE + ".json")), object_pairs_hook=unique
        )
        raw = reports(folder.parent.parent, revision[:12])
        if record["revision"] != revision or record["origin"] != origin(raw):
            return None
        return panel(revision, *(json.loads(x, object_pairs_hook=unique) for x in raw))
    except (OSError, ValueError, AttributeError, KeyError, TypeError, OverflowError):
        return None


def local_progress(folder, revision):
    """Show a dated sample only. This has no effect on validation or receipts."""
    if folder.parent.name != revision or not re.fullmatch(r"[0-9a-f]{40}", revision):
        return None
    build = revision[:12]
    try:
        idle, active, baseline, current = (
            json.loads(load_file(folder.parent.parent / name), object_pairs_hook=unique)
            for name in (
                f"idle-{build}.log",
                f"active-{build}.log",
                f"resource-{build}-baseline.json",
                f"resource-{build}-progress.json",
            )
        )
        sweep = current["progress"]
        if (
            compare_load.compare(idle, active)["build"] != build
            or idle.get("job") is not None
            or not re.fullmatch("[0-9a-f]{32}", active["job"])
            or hashlib.sha256(active["job"].encode()).hexdigest() != sweep["digest"]
            or not moment(baseline["begin"])
            <= moment(baseline["end"])
            <= moment(idle["started"])
            or not moment(idle["ended"])
            <= moment(sweep["started"])
            <= moment(active["started"])
            or not moment(active["ended"])
            <= moment(current["begin"])
            <= moment(current["end"])
            or type(sweep["total"]) is not int
            or type(sweep["done"]) is not int
            or sweep["total"] != len(registry({})) + len(feeds({}))
            or not 0 <= sweep["done"] <= sweep["total"]
        ):
            return None
        return dict(
            measuredAt=moment(current["end"]).isoformat(timespec="seconds"),
            done=sweep["done"],
            total=sweep["total"],
            incidents=sample_incidents(build, (baseline, current)),
        )
    except (
        OSError,
        ValueError,
        AttributeError,
        KeyError,
        TypeError,
        OverflowError,
        IndexError,
    ):
        return None


def origin(raw):
    return dict(mode=SUITE, sources=[hashlib.sha256(x).hexdigest() for x in raw])


def collect(folder):
    rev = receipts.clean_revision()
    build = rev[:12]
    base = folder / rev / "checks"
    receipts.write_reports(
        base, rev, {SUITE: [receipts.result("Ожидается проверка", "fail")]}, SUITE
    )
    raw = reports(folder, build)
    try:
        cases = validate(rev, *(json.loads(x, object_pairs_hook=unique) for x in raw))
    except ValueError:
        if rev == receipts.clean_revision():
            receipts.write_reports(
                base,
                rev,
                {SUITE: [receipts.result("Проверка нагрузки не пройдена", "fail")]},
                origin(raw),
            )
        raise
    if rev != receipts.clean_revision():
        raise ValueError("За время проверки версия изменилась")
    receipts.write_reports(base, rev, {SUITE: cases}, origin(raw))
    print(SUITE, len(cases), build)


if __name__ == "__main__":
    collect(receipts.ROOT / ".local" / "reports")
