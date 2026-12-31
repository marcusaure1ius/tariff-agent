"""Replay dated tax tasks on the nine public examples already excluded from scoring."""

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import placements, research_plan, research_tools, store, task_spec
from qa import balance_replay

NAMES = dict(
    tbank="Т-Банка",
    sber="Сбера",
    bspb="Банка «Санкт-Петербург»",
    raif="Райффайзенбанка",
    tochka="Точки",
)
MAIN = "Выручка 120 000,25 ₽, через 3 дня расход 90 000 ₽. Доля 6%. Срок 10 дней."
RECEIPTS = {"собственные средства": "500", "кредит": "300", "проценты по вкладу": "900"}


def require(value):
    if not value:
        raise ValueError("Остановлена сверка операций по копилке")


def run(folders):
    now = at = balance_replay.AT
    inputs = balance_replay.inputs()
    require(len(inputs) == 9 and set(NAMES) == set(balance_replay.BANKS))
    checks = 0

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now

    with (
        TemporaryDirectory() as root,
        patch.object(store, "ROOT", Path(root)),
        patch.object(placements, "datetime", Clock),
        patch.object(research_tools, "datetime", Clock),
    ):
        data = balance_replay.fixture(folders, inputs, at)

        def read(*keys, **options):
            require(keys == research_tools.PLACEMENT_KEYS)
            return data

        def exercise(bank, example, *, old=False):
            nonlocal now, checks
            now = at + timedelta(days=5) if old else at
            text = f"Каждый день в 19:00 рассчитай налоговую копилку {NAMES[bank]}. {example}"
            task = task_spec.interpret(text, int(now.timestamp()) - 3600)
            require(task.products == ["tax"] and task.banks == [bank] and not task.area)
            when = task.when.next(int(now.timestamp()) - 3600, first=True)
            require(when == int(now.timestamp()))
            req = next(task.requests(when))
            require(req.readers == ["placement"] and req.scenario.start == now.date())
            require(req.scenario.amount == 0 and len(req.scenario.flows) == 2)
            args = research_plan.read_request(req, dict(product="tax"), "placement")
            with patch.object(research_tools.snapshots, "read", read):
                output = research_tools.execute(args)
            require(not output["example"] and not output["compared"])
            require(output["scenario"] == req.scenario.model_dump(mode="json"))
            rows = output["items"]
            require(len(rows) <= 1 and (old or rows))
            for item in rows:
                require(
                    item["bank"] == bank and item.get("url") and not item["comparable"]
                )
                require(
                    item["kind"] == "estimate"
                    and item["income"] is item["rank"] is item["rate"] is None
                )
            checks += 1
            return rows[0]["text"] if rows else ""

        for bank in NAMES:
            result = exercise(bank, MAIN)
            if bank == "bspb":
                require(
                    "в резерв поступит 0,00 ₽" in result
                    and "ожидается перевод 7 200,02 ₽" in result
                    and "30 000,25 ₽" in result
                )
            elif bank == "tochka":
                require(
                    "Доля 6% из сценария здесь не применяется" in result
                    and "7 200" not in result
                )
            else:
                require(
                    "в резерв поступит 7 200,02 ₽" in result and "22 800,23 ₽" in result
                )

            for kind, amount in RECEIPTS.items():
                text = exercise(
                    bank,
                    f"Выручка 120 000,25 ₽, {kind} {amount} ₽. Доля 6%. Срок 14 дней.",
                )
                if bank == "bspb":
                    require(
                        f"Исключённые поступления · {amount},00 ₽" in text
                        and "в резерв поступит 7 200,02 ₽" in text
                    )
                elif bank == "tochka":
                    require(
                        "Доля 6% из сценария здесь не применяется" in text
                        and "в резерв поступит" not in text
                    )
                elif bank == "tbank" and kind == "проценты по вкладу":
                    require("в резерв поступит 7 254,02 ₽" in text)
                else:
                    require("не указано" in text and "₽" not in text)
            stale = exercise(bank, MAIN, old=True)
            require(not stale or "повторно получить" in stale and "₽" not in stale)

    return dict(
        inputs=len(inputs),
        banks=len(NAMES),
        tasks=checks,
        stale=len(NAMES),
        independent=False,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", type=Path, nargs="+")
    print(json.dumps(run(parser.parse_args().directories), ensure_ascii=False))
