"""Exhaustive term lookup on a previously used business book. No model or network."""

import argparse
import json
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from app import balance_answers, deposit_answers, store
from qa.ozon_replay import AT, fixture, read, require, run

AMBIGUOUS = (
    "2 месяца",
    "от 10 до 200 дней",
    "сумма 2 млн рублей или 3 млн на 30 дней",
    "в долларах на 90 дней",
    "30 дней по акции",
    "вклад для граждан на 31 день",
)


def check(folder):
    # First compare the tables to the manually read calibration values.
    run(folder)
    with tempfile.TemporaryDirectory() as tmp, patch.object(store, "ROOT", Path(tmp)):
        state = fixture(folder)
        rows = read(state, "deposit")[0]["termBands"]
        key = state["docs"][0]["id"]
        hits = 0

        def deposit(suffix, at=AT):
            question = "Ставка по депозиту Озон Банка на " + suffix
            return deposit_answers.answer(state, "ozon", question, at)

        for days in range(1, 366):
            text, ref = deposit(f"{days} дней на 1 000 ₽")
            if days < 3 or days > 364:
                require("%" not in text and "364" in text)
                continue
            [row] = [r for r in rows if r["first"] <= days <= r["last"]]
            require(
                row["standard"] + "%" in text
                and row["withOption"] + "%" in text
                and "0,01%" not in text
                and ref
                and ref["file"] == key
                and {item["loc"] for item in ref["fragments"]} >= {"Стр. 14", "Стр. 15"}
            )
            hits += 1
        for suffix in AMBIGUOUS:
            text, ref = deposit(suffix)
            require("%" not in text and not ref)
        question = "Ставка по накопительному счёту Озон Банка для ИП?"
        text, refs = balance_answers.answer(state, "ozon", "savings", question, AT)
        require(
            "9,7%" in text
            and "25%" not in text
            and len(refs) == 1
            and refs[0]["file"] == key
        )
        stale = AT + timedelta(days=2)
        text, ref = deposit("30 дней", stale)
        require("%" not in text and not ref)
        text, refs = balance_answers.answer(state, "ozon", "savings", question, stale)
        require("%" not in text and not refs)
        return dict(days=hits, outside=3, special=len(AMBIGUOUS), savings=1, stale=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(check(parser.parse_args().folder)))
