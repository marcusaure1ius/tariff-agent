"""Publish only aggregate counters from an explicit monitoring_day snapshot."""

import argparse
import json
import re
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from planning import board
from qa.compare_load import compare

MSK = ZoneInfo("Europe/Moscow")


def count(value):
    if type(value) is not int or not 0 <= value < 100_000_000:
        raise ValueError("Некорректное значение счётчика")
    return value


def instant(value):
    when = datetime.fromisoformat(value)
    if when.utcoffset() is None:
        raise ValueError("Для проверки времени нужен часовой пояс")
    return when.astimezone(MSK)


def match_samples(payload, pairs, rows):
    # The checks must overlap the same scheduled sweep on the same build.
    # Never accept an unrelated active run or a comparison made afterwards.
    scheduled = [r for r in payload["runs"] if r.get("scheduled")]
    for idle, active in pairs:
        proof = compare(idle, active)
        low, high = instant(idle["started"]), instant(idle["ended"])
        left, right = instant(active["started"]), instant(active["ended"])
        eligible = [
            r
            for r in scheduled
            if r["build"] == proof["build"]
            and high <= instant(r["started"]) <= left
            and right <= instant(r["ended"])
        ]
        if len(eligible) != 1 or any(
            low < instant(r["ended"]) and instant(r["started"]) < high
            for r in payload["runs"]
        ):
            raise ValueError("Нужны два замера до и во время одного планового обхода")
        row = rows[eligible[0]["scheduled"]]
        if "load" in row:
            raise ValueError("Повторный замер того же обхода")
        row["load"] = dict(
            idle=round(proof["elapsed"]["idle"], 3),
            active=round(proof["elapsed"]["active"], 3),
            matched=count(proof["matches"]["active"]),
            total=count(proof["fragments"]),
        )


def summary(payload, at, day):
    item = payload.get("scheduledSummary") or {}
    if not item.get("created"):
        return None
    when = instant(item["created"])
    if when.date() != day or when > at or type(item.get("partial")) is not bool:
        raise ValueError("Сводка не соответствует отчётному дню или снимку")
    pending = item.get("needsCheck")
    outstanding = count(item["outstanding"])
    if not item["partial"] and (outstanding or pending):
        raise ValueError("Для полной сводки остались незавершённые проверки")
    return dict(
        clock=when.strftime("%H:%M:%S"),
        partial=item["partial"],
        outstanding=outstanding,
        needsCheck=count(pending) if pending is not None else None,
    )


def memory_events(payload, observations, rows):
    # Only attribute incidents between two readings taken inside a single
    # sweep. Neither a historical peak nor an isolated post-run reading proves it.
    for before, after in observations:
        a, b = (snap["services"]["collector"] for snap in (before, after))
        left, right = instant(a["at"]), instant(b["at"])
        if (
            not re.fullmatch("[a-f0-9]{12}", a["id"])
            or a["id"] != b["id"]
            or a["started"] != b["started"]
            or not instant(a["started"]) <= left < right
            or not re.fullmatch("[0-9a-f]{12}", after["build"])
            or before.get("build", after["build"]) != after["build"]
        ):
            raise ValueError("Замеры разных сборщиков или неверное время")
        (run,) = [
            r
            for r in payload["runs"]
            if r.get("scheduled")
            and r["build"] == after["build"]
            and instant(r["started"]) <= left < right <= instant(r["ended"])
        ]
        row = rows[run["scheduled"]]
        kills = count(b["oomKill"]) - count(a["oomKill"])
        if kills <= 0 or "collectorOom" in row:
            raise ValueError("Нужен один подтверждённый интервал остановки по памяти")
        row["collectorOom"] = kills


def processor_events(payload, observations, rows):
    for before, after in observations:
        a, b = (snap["services"]["processor"] for snap in (before, after))
        start = instant(b["started"])
        if (
            not re.fullmatch("[a-f0-9]{12}", a["id"])
            or a["id"] != b["id"]
            or before["build"] != after["build"]
            or count(b["restarts"]) != count(a["restarts"]) + 1
            or not instant(a["started"]) <= instant(a["at"]) < start <= instant(b["at"])
        ):
            raise ValueError("Перезапуск обработчика не подтверждён")
        (run,) = [
            r
            for r in payload["runs"]
            if r.get("scheduled")
            and r["build"] == after["build"]
            and instant(r["started"]) <= start <= instant(r["ended"])
        ]
        row = rows[run["scheduled"]]
        if "processorRestart" in row:
            raise ValueError("Перезапуск обработчика уже учтён")
        row["processorRestart"] = start.strftime("%H:%M:%S")


def project(payload, pairs=(), observations=(), restarts=()):
    """Only compare scheduled checks with the roster recorded for that check."""
    day = date.fromisoformat(payload["day"])
    snapshot = payload["snapshot"]
    at = instant(snapshot["asOf"])
    clocks = payload["plannedTimes"]
    if (
        not clocks
        or len(clocks) > 24
        or clocks != sorted(set(clocks))
        or any(time.fromisoformat(t).strftime("%H:%M") != t for t in clocks)
        or payload.get("scheduleSource") != "atCreation"
    ):
        raise ValueError("Нужна единая сохранённая версия расписания")
    rows = {}
    fingerprints = set()
    for run in payload["runs"]:
        if not run.get("scheduled"):
            continue
        key = run["scheduled"]
        if key not in {day.isoformat() + "T" + t for t in clocks} or key in rows:
            raise ValueError("Повтор или несовпадение интервала расписания")
        start, end = instant(run["started"]), instant(run["ended"])
        digest = run.get("registryRevision") or ""
        build = run.get("build") or ""
        if (
            not re.fullmatch("[a-f0-9]{64}", digest)
            or not re.fullmatch("[a-f0-9]{12}", build)
            or run.get("covered") is not True
            or run.get("unlinked")
            or start > end
            or end > at
            or start < datetime.fromisoformat(key).replace(tzinfo=MSK)
            or run["status"] not in ("done", "partial", "failed")
        ):
            raise ValueError(
                "Нужен законченный запуск с реестром и проверенной сборкой"
            )
        fingerprints.add(digest)
        reg = run["registered"]
        numbers = {
            k: count(reg[k])
            for k in ("read", "attempted", "total", "errors", "deferred", "missing")
        }
        if (
            numbers["total"] == 0
            or numbers["read"] + numbers["errors"] != numbers["attempted"]
            or numbers["attempted"] + numbers["deferred"] + numbers["missing"]
            != numbers["total"]
        ):
            raise ValueError("Сумма исходов не совпадает с размером реестра")
        aux = run["counters"]
        rows[key] = dict(
            slot=key[-5:],
            minutes=int((end - start).total_seconds() // 60),
            seconds=int((end - start).total_seconds() % 60),
            build=build,
            status=run["status"],
            tariffs=count(aux.get("tariffs.read", 0)),
            news=count(aux.get("news.read", 0)),
            feeds=count(aux.get("feeds.read", 0)),
            avoided=count(aux.get("waitingLinks", 0)),
            **numbers,
        )
    if not rows or day > at.date():
        raise ValueError("Нет завершённых плановых запусков за этот день")
    match_samples(payload, pairs, rows)
    memory_events(payload, observations, rows)
    processor_events(payload, restarts, rows)
    return dict(
        digest=summary(payload, at, day),
        day=day.isoformat(),
        at=at.isoformat(timespec="seconds"),
        changed=len(fingerprints) > 1,
        runs=[rows.get(day.isoformat() + "T" + t, dict(slot=t)) for t in clocks],
        stats={
            k: count(snapshot[k])
            for k in ("activeDocs", "onDate", "questions", "missingCitations")
        },
    )


def publish(path, sessions=(), memory=(), restarts=()):
    pairs = [
        (json.loads(before.read_text()), json.loads(during.read_text()))
        for before, during in sessions
    ]

    def snapshots(entries):
        return [
            (json.loads(before.read_text()), json.loads(after.read_text()))
            for before, after in entries
        ]

    packet = project(
        json.loads(path.read_text()), pairs, snapshots(memory), snapshots(restarts)
    )
    board.local_state("monitoring", packet)
    return packet


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("report", type=Path)
    p.add_argument(
        "--load-pair",
        nargs=2,
        type=Path,
        action="append",
        default=[],
        metavar=("IDLE", "ACTIVE"),
    )
    p.add_argument(
        "--memory-event",
        nargs=2,
        type=Path,
        action="append",
        default=[],
        metavar=("BEFORE", "AFTER"),
    )
    p.add_argument(
        "--processor-restart",
        nargs=2,
        type=Path,
        action="append",
        default=[],
        metavar=("BEFORE", "AFTER"),
    )
    args = p.parse_args()
    packet = publish(
        args.report, args.load_pair, args.memory_event, args.processor_restart
    )
    print(packet["day"], packet["at"], "OK")
