"""Check question scoping using a public development PDF and a simulated receipt."""

import argparse
import json
import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from app import db, research_tools, store, transfer_answers
from app.capture_contract import identity
from app.portrait_tariffs import RAIF
from app.task_spec import Task
from qa import editions
from qa.raif_transfer_replay import DIGEST, URL

OBSERVED = "2026-12-29T17:59:49+03:00"


def ask(state, question, clock):
    return transfer_answers.answer(state, question, research_tools.banks_for, clock)


def simulate(raw):
    capture = dict(
        id="local-example",
        observed=OBSERVED,
        url=URL,
        revision=identity("revision.v1", "raif", URL, "", "", DIGEST),
    )
    store.ingest("raif", URL, raw, "Сборник для проверки", capture=capture)
    state = store.load()
    state["checks"]["raif"] = dict(
        date=OBSERVED,
        captureId=capture["id"],
        files=[capture],
        attempts=[dict(url=URL, state="ok", at=OBSERVED, channel="tariffs")],
    )
    clock = datetime.fromisoformat(OBSERVED) + timedelta(hours=1)
    rows = [
        r
        for r in store.active_rows(state, clock.date().isoformat())
        if r.get("service") == "person"
    ]
    places = sorted({r["region"] for r in rows})
    if len(places) != 69 or len(rows) != 207:
        raise ValueError("Неполный набор городов или шкал")
    scenarios = 0
    for city in places:
        text = f"Какие ставки за переводы физлицам в Райффайзенбанке, город {city}?"
        table = ask(state, text, clock)
        if city not in table["text"] or {
            s["plan"] for s in table.get("transferScales", [])
        } != set(RAIF):
            raise ValueError(
                f"Нужна сверка шкал для города {city}. {table['text'][:116]}"
            )
        for plan, bands in RAIF.items():
            q = f"Сообщи, если в Райффайзенбанке, город {city}, по пакету «{plan}» ставка за переводы физлицам в диапазоне для 800 000 ₽ в месяц превысит 2,5 %."
            result = ask(state, q, clock)
            if not result.get("watch"):
                raise ValueError(
                    f"Не удалось подготовить задание. {city}, {plan}. {result['text'][:116]}"
                )
            task = Task.model_validate(result["watch"])
            [scale] = result["transferScales"]
            [proof] = result["refs"]
            [selected] = [
                s for s in scale["tiers"] if s["lower"] == scale["activeLower"]
            ]
            rate = next(price for limit, price in bands if not limit or 800000 <= limit)
            if (
                task.area != city
                or task.condition.fee.plan != plan
                or task.condition.fee.monthly_rub != 800000
                or selected["percent"] != rate
                or proof["url"] != URL
                or proof["loc"] not in ("Стр. 6", "Стр. 10")
                or not proof["fragments"]
            ):
                raise ValueError(f"Не совпали условия. {city}, {plan}.")
            scenarios += 1
    if ask(state, text, clock + timedelta(days=1))["refs"]:
        raise ValueError("Устаревшее наблюдение")
    return dict(
        eligible=False, documents=1, cities=len(places), drafts=scenarios, stale=1
    )


def check(folder):
    if DIGEST not in json.loads(
        Path(__file__).with_name("tuning_digests.json").read_text()
    ):
        raise ValueError("Ожидается сборник из перечня настройки")
    raw = editions.original(folder, DIGEST)
    with (
        tempfile.TemporaryDirectory() as root,
        patch.object(store, "ROOT", Path(root)),
        patch.object(db, "url", return_value=""),
        patch.dict(os.environ, RADAR_ENV="test"),
    ):
        return simulate(raw)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(check(parser.parse_args().folder)))
