"""Compare two seven-action sessions on the same test build. No application connection."""

import argparse
import json
import re
from datetime import datetime
from math import isfinite
from pathlib import Path

ACTIONS = ("voice", "rates", "news", "data", "matrix", "indices", "activity")


def timings(item, active):
    if (
        item["active"] is not active
        or item["same_run"] is not active
        or not re.fullmatch("[0-9a-f]{12}", item["build"])
    ):
        raise ValueError("Не подтверждены режим сбора или версия стенда")
    start, end = [datetime.fromisoformat(item[k]) for k in ("started", "ended")]
    if not start.tzinfo or not end.tzinfo or end <= start:
        raise ValueError("Нет периода наблюдения с часовым поясом")
    elapsed = item["elapsed"]
    # The API records whole-second times around both the setup and the run.
    if (
        type(elapsed) not in (int, float)
        or not isfinite(elapsed)
        or not 0 < elapsed <= (end - start).total_seconds() + 1
    ):
        raise ValueError("Длительность не совпадает с отметками времени")
    rows = {r["name"]: r for r in item["results"]}
    if set(rows) != set(ACTIONS) or len(item["results"]) != len(ACTIONS):
        raise ValueError("Нужны семь разных сценариев")
    for row in rows.values():
        if not (
            all(type(row[k]) in (float, int) for k in ("start", "seconds"))
            and 0 <= row["start"]
            and row["seconds"] > 0
            and row["start"] + row["seconds"] <= elapsed + 0.002
        ):
            raise ValueError("Время операции за границами измерения")
    if max(row["start"] for row in rows.values()) >= min(
        row["start"] + row["seconds"] for row in rows.values()
    ):
        raise ValueError("Сценарии не выполнялись одновременно")
    if (
        rows["activity"]["collecting"] is not active
        or rows["data"]["denied"] != [401, 403]
        or min(rows["matrix"]["verified"], rows["data"]["verified"]) < 1
        or rows["indices"]["quotes"] < 1
        or any(
            rows[k]["steps"] != 1
            or rows[k]["tokens"] != 0
            or rows[k]["result_count"] < 1
            for k in ("rates", "news")
        )
    ):
        raise ValueError("Не подтверждены доступ, полезный результат и нулевой расход")
    speech = rows["voice"]
    if not 0 <= speech["matched"] <= speech["total"] or speech["total"] <= 0:
        raise ValueError("Неизвестен результат диктовки")
    return rows


def compare(before, during):
    if before["build"] != during["build"]:
        raise ValueError("Сравниваются разные сборки")
    left, right = timings(before, False), timings(during, True)
    if datetime.fromisoformat(before["ended"]) > datetime.fromisoformat(
        during["started"]
    ):
        raise ValueError("Контрольный замер должен закончиться до замера под нагрузкой")
    if left["voice"]["total"] != right["voice"]["total"]:
        raise ValueError("Разные контрольные фразы")

    def diff(a, b):
        return dict(idle=a, active=b, delta=round(b - a, 3))

    return dict(
        build=before["build"],
        elapsed=diff(before["elapsed"], during["elapsed"]),
        seconds={k: diff(left[k]["seconds"], right[k]["seconds"]) for k in ACTIONS},
        matches=diff(left["voice"]["matched"], right["voice"]["matched"]),
        fragments=left["voice"]["total"],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("idle", type=Path)
    parser.add_argument("active", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            compare(
                json.loads(args.idle.read_text()), json.loads(args.active.read_text())
            ),
            ensure_ascii=False,
            indent=2,
        )
    )
