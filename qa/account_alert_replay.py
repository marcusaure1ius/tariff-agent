"""Replay an unchanged file pair across its calendar cutover. No network or login."""

import argparse
import json
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import account_archive, db, inbox, market, store
from app import account_editions as editions
from qa.account_replay import inputs, require
from qa.balance_replay import fixture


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
            for step, expected in zip(sequence, [1, 1, 1, 2, 2, 3, 3, 3], strict=True):
                market.save_check(bank, deepcopy(step))
                state = store.load()
                require(len(state["notifications"]) == expected)
                require(
                    not state["history"]
                    and not state.get("document_events")
                    and not state["news"]
                )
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
