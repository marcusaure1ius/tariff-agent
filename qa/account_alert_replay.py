"""Replay an unchanged file pair across its calendar cutover. No network or login."""

import argparse
import json
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import (
    account_archive,
    account_change,
    db,
    inbox,
    market,
    research_tools,
    store,
    task_signals,
)
from app import account_editions as editions
from app.task_spec import Task
from qa.account_replay import inputs, require
from qa.balance_replay import fixture

QUESTIONS = {
    "psb": "Что изменится по накопительному счёту ПСБ с 11 января 2027 года?",
    "delo": "Сравни редакции по накопительному счёту Делобанка с 01.01.2027",
}


def compare(state, bank, at, expected):
    question = QUESTIONS[bank]
    require(research_tools.edition_bank(question) == bank)
    count = 0

    def ask(q, now=at, available=True):
        nonlocal count
        count += 1
        text, refs = account_change.answer(state, bank, q, now)
        if not available:
            require(not refs and "%" not in text)
            return text
        require([r["url"] for r in refs] == list(editions.PAIRS[bank]))
        require(
            all(r["fragments"] and r["date"] == at.date().isoformat() for r in refs)
        )
        require(" [1] → [2]" in text)
        require(("будущие условия" in text) == (now.date() < editions.START[bank]))
        return text

    if expected == 2:
        require(ask(question, available=False) == account_change.MISSING)
        return count
    current = next(iter(inbox.public_changes(state)))["edition"]
    overview = ask(question)
    require("%" not in overview)
    bands = (
        [9000, 1000000, 2000000, 12000000]
        if bank == "psb"
        else [1, 1000000, 10000000, 60000000]
    )
    for i, amount in enumerate(bands):
        detail = ask(f"{question} Остаток {amount} ₽")
        for group in current["groups"]:
            row = group["rows"][i]
            a, b = row["before"], row["after"]
            pair = f"{a} → {b}" if row["changed"] else f"{a} (без изменений)"
            require(f"{group['name']} — {pair}." in detail)
    if bank == "delo":
        for group in current["groups"]:
            answer = ask(f"{question} Пакет «{group['name']}», 2 млн ₽")
            require(sum(g["name"] in answer for g in current["groups"]) == 1)
            require(group["name"] in answer)
    edge = 10000 if bank == "psb" else 50000000
    require("граница" in ask(f"{question} {edge} ₽", available=False))
    require(ask(question, at + timedelta(days=1), False) == account_change.MISSING)
    return count


def run(folder):
    rows = inputs()
    result = {}
    with (
        TemporaryDirectory() as home,
        patch.object(store, "ROOT", Path(home)),
        patch.object(db, "url", return_value=""),
    ):
        for bank, day in editions.START.items():
            start = datetime.combine(day, datetime.min.time(), tzinfo=store.TZ)
            before = start - timedelta(minutes=5)
            s = fixture([folder], [r for r in rows if r["bank"] == bank], before)
            template = s["checks"].pop(bank)
            with store.LOCK:
                store.commit(s)

            def visit(at, broken=False):
                c = deepcopy(template)
                c.update(
                    date=at.isoformat(),
                    started=at.isoformat(),
                    captureId=store.uid(),
                    count=2,
                    logs=[],
                    failed=[],
                )
                for attempt in c["attempts"]:
                    attempt["at"] = c["date"]
                for f in c["files"]:
                    f.update(id=c["captureId"], observed=c["date"])
                    if broken and f["url"] == editions.PAIRS[bank][1]:
                        f["parseFailure"] = "unreadable"
                return c

            first = visit(before)
            last = visit(start + timedelta(minutes=10))
            sequence = [
                first,
                first,
                visit(before + timedelta(seconds=1)),
                visit(start, True),
                visit(start + timedelta(minutes=2), True),
                last,
                last,
                visit(start + timedelta(days=1)),
            ]
            questions = 0
            choice = account_change.select(bank, QUESTIONS[bank], before.date())
            task = Task.model_validate(choice.draft())
            baseline = None
            signals = []
            for step, expected in zip(sequence, [1, 1, 1, 2, 2, 3, 3, 3], strict=True):
                market.save_check(bank, deepcopy(step))
                state = store.load()
                require(len(state["notifications"]) == expected)
                at = datetime.fromisoformat(step["date"])
                text, refs, signal = account_change.resolve(state, choice, at)
                out = research_tools.balance_result(bank, "savings", text, refs, True)
                out.update(tool="placement", editionSignal=signal)
                baseline, alarm, _, gap = task_signals.edition_update(
                    task.condition, baseline, [out], choice
                )
                require(gap == (expected == 2))
                signals.append(alarm)
                questions += compare(
                    state, bank, datetime.fromisoformat(step["date"]), expected
                )
                require(
                    not state["history"]
                    and not state.get("document_events")
                    and not state["news"]
                )
            require(signals == [False, False, False, False, False, True, False, False])
            verified = account_archive.verify(state)
            require(
                verified
                == dict(
                    alerts=3, documents=2, banks=1, published=1, waiting=1, effective=1
                )
            )
            feed = list(inbox.public_changes(state))
            require(len({n["id"] for n in feed}) == len(feed) == 3)
            require(len(state["check_history"]) == 6)
            current, failed, announced = (n["edition"] for n in feed)
            require(
                [current["phase"], failed["phase"], announced["phase"]]
                == ["effective", "waiting", "published"]
            )
            require("groups" not in failed and "%" not in feed[1]["body"])
            require(current["groups"] == announced["groups"])
            changes = [g["changed"] for g in current["groups"]]
            if bank == "psb":
                new, prior, _, later = current["groups"]
                require(changes == [4, 3, 3, 0])
                require(
                    new["rows"][1]["before"] == "13,5%"
                    and new["rows"][1]["after"] == "12%"
                )
                require(
                    prior["rows"][1]["after"] == "13,5%"
                    and later["rows"][1]["after"] == "9%"
                )
                require(new["rows"][0]["after"] == "Без начисления")
            else:
                require(changes == [0, 0, 0] and "совпали" in feed[0]["body"])
            result[bank] = dict(
                questions=questions,
                alerts=sum(signals),
                calls=len(sequence),
                checks=len(state["check_history"]),
                notices=len(feed),
                differences=changes,
            )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    print(json.dumps(run(parser.parse_args().directory), ensure_ascii=False))
