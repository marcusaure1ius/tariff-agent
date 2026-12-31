"""Rehearse current overnight questions on six excluded public copies.

All banks are observed at one simulated time. No site request, model,
stage receipt, external identity or expert verdict participates.
"""

import argparse
import json
import tempfile
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from app import (
    balance_answers,
    bspb_deposits,
    bspb_rules,
    placement_notices,
    research_tools,
    sources,
    store,
)
from app.source_map import TOCHKA_AUTO_RULES
from qa import balance_replay, bspb_replay, release, tochka_replay

AT = bspb_replay.AT
SBER = "83bdc583c25065a477169b512a7cd3c0aeef7853e5e69c69d31a21438f7c260d"
AUTO = "c4f48c111a2d3ebcf0b25a5d7894f0d6309955d0fb2de3d8566fe16e615b540b"
WEB = sources.PLACEMENTS
INPUTS = [
    ("sber", WEB["sber"]["overnight"], SBER),
    ("tochka", WEB["tochka"]["deposit"], tochka_replay.CALIBRATION),
    ("tochka", WEB["tochka"]["overnight"], AUTO),
    ("tochka", TOCHKA_AUTO_RULES, placement_notices.AUTO_DIGEST),
    ("bspb", bspb_rules.REGISTER, bspb_replay.INDEX),
    ("bspb", bspb_rules.DEPOSITS, bspb_deposits.DOCUMENT[0]),
]


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return AT.astimezone(tz) if tz else AT


def require(condition):
    if not condition:
        raise ValueError("Проверьте свежесть, размер и режим овернайта")


def sber_history(excerpt):
    """Change the FAQ and the short-deposit section separately, then both."""
    import hashlib

    from app import official_pages, page_alerts, page_archive, site_history

    initial = official_pages.read_text(excerpt)
    split = initial.replace("500 000 ₽ — для клиентов", "650 000 ₽ — для клиентов")
    next_one = split.replace("на сумму от 500 000 ₽ до", "на сумму от 650 000 ₽ до")
    both = next_one.replace(
        "До 13,3% годовых Для новых клиентов по депозиту",
        "До 11,9% годовых Для новых клиентов по депозиту",
    )
    require(len({initial, split, next_one, both}) == 4)
    state = store.defaults({})
    for hour, text in enumerate([initial, split, both, both, initial]):
        point = AT + timedelta(hours=hour)
        stamp = point.isoformat()
        token = store.uid()
        page = dict(excerpt, text=text, hash=hashlib.sha256(text.encode()).hexdigest())
        ids = official_pages.merge(state, "sber", [page], stamp, token)
        check = dict(
            key="sber",
            date=stamp,
            captureId=token,
            pageIds=ids,
            attempts=[
                dict(
                    url=excerpt["url"],
                    kind="page",
                    state="ok",
                    channel="tariffs",
                    at=stamp,
                )
            ],
        )
        state["checks"]["sber"] = check
        state.setdefault("notifications", [])[:0] = list(
            page_alerts.revisions(state, check)
        )
        fresh = site_history.freshness(
            state, ["sber"], "overnight", "", "", int(point.timestamp())
        )
        require(fresh["fresh"] == 1 and fresh["gaps"] == (hour == 1))
        for product in ["overnight", "deposit"]:
            result = site_history.site_changes(state, product=product)
            require(result["siteTotal"] == [0, 0, 1, 1, 2][hour])
    require(page_archive.verify(state) == dict(editions=4, texts=3, series=1, alerts=4))
    versions = state["official_pages"]
    card = official_pages.details(versions[1], versions)["overnightSummary"]
    require(card["previous"] == versions[-1]["id"] and card["skipped"])
    return len(state["notifications"])


def run(folders):
    rows = [dict(bank=b, url=u, sha256=h) for b, u, h in INPUTS]
    used = release.known_editions()
    require({h for _, _, h in INPUTS} <= used and placement_notices.AUTO_TEXT in used)
    checked = 0
    with (
        tempfile.TemporaryDirectory() as d,
        patch.object(store, "ROOT", Path(d)),
        patch.object(research_tools, "datetime", Clock),
    ):
        state = balance_replay.fixture(folders, rows, AT)
        require({v["hash"] for v in state["official_pages"]} <= used)

        def ask(bank, question, scope=None, *, without=False, current=state):
            nonlocal checked
            target = research_tools.balance_target(question)
            require(target == (bank, "overnight"))
            req = research_tools.Read(question=question, tool="placement")
            with patch.object(research_tools.snapshots, "read", return_value=current):
                result = research_tools.balance_answer(question, *target)
                report = research_tools.execute(req)
            refs = result["refs"]
            wanted = (
                set()
                if without
                else scope or {url for b, url, _ in INPUTS if b == bank}
            )
            require(
                len(refs) == len(wanted)
                and {v["url"] for v in refs} == wanted
                and {v["url"] for v in report["items"]} == wanted
                and report["count"] == len(wanted)
                and not report["measurements"]
                and all(
                    not any((x["comparable"], x["rate"], x["income"], x["rank"]))
                    for x in report["items"]
                )
                and report["balanceLookup"] == "overnight"
                and not report["compared"]
                and not report["example"]
                and "scenario" not in report
                and result["text"]
                == report["summary"] + "".join(f" [{x['n']}]" for x in refs)
            )
            if not without:
                _, old = balance_answers.answer(
                    current, *target, question, AT + timedelta(days=1)
                )
                require(not old and all(v["fragments"] for v in refs))
            checked += 1
            return report["summary"], refs

        for amount, expected in (
            ("499 999,99 ₽", "меньше обоих"),
            ("500 тыс. ₽", "только для платной"),
            ("9 999 999,99 ₽", "только для платной"),
            ("10 млн ₽", "точно на границе"),
            ("10 000 000,01 ₽", "выше обоих"),
        ):
            text, refs = ask(
                "sber",
                f"Какой минимум для овернайта Сбера без подписки при сумме {amount} на 6 дней?",
            )
            require(
                expected in text
                and len(refs[0]["fragments"]) == 2
                and "более 10 млн" in text
                and "%" not in text
            )
        for amount, match in (
            ("99 999,99 ₽", "ниже"),
            ("100 тыс. ₽", "достигает"),
            ("5 млн", "достигает"),
        ):
            q = f"Точка, овернайт вручную на {amount}"
            text, refs = ask("tochka", q, {WEB["tochka"]["deposit"]})
            require(match in text and "%" not in text + str(refs) and "100 000" in text)
        auto = "Автоовернайт Точки"
        for amount, match in (
            ("2 999 999,99 ₽", "ниже минимума"),
            ("3 млн", "в пределах"),
            ("1 млрд", "в пределах"),
            ("1 000 000 000,01 ₽", "выше максимума"),
        ):
            text, refs = ask("tochka", auto + " на " + amount)
            require(
                match in text
                and "1.9" in text
                and "Селлер Про" in text
                and "8% годовых" in text
            )
        for suffix, match in (
            ("в филиале «Невский»", "14:00 МСК"),
            ("в выходной", "следующий рабочий день"),
            ("как округляют сумму?", "100 000"),
            ("если ставка отрицательная?", "0,00000001%"),
            ("когда можно подать заявление?", "15:00 МСК"),
        ):
            text, refs = ask("bspb", "Как работает автоовернайт БСПБ " + suffix)
            require(
                match in text and "18:00 МСК" in text and "Стр. 21" in refs[1]["loc"]
            )
        transitions = sber_history(
            next(v for v in state["official_pages"] if v["bank"] == "sber")
        )
        positive = checked
        for bank, url, _ in INPUTS:
            partial = deepcopy(state)
            visit = next(
                a for a in partial["checks"][bank]["attempts"] if a["url"] == url
            )
            visit.update(state="error")
            question = {
                "sber": "Минимум по овернайту Сбера",
                "tochka": auto,
                "bspb": "Ставка по овернайту БСПБ",
            }[bank]
            text, _ = ask(bank, question, without=True, current=partial)
            require("%" not in text)
        for bank, url, _ in INPUTS:
            if url not in (bspb_rules.DEPOSITS, TOCHKA_AUTO_RULES):
                continue
            doc = next(v for v in state["docs"] if v["url"] == url)
            p = Path(d) / "files" / (doc["hash"] + ".pdf")
            p.write_bytes(b"changed temporary copy")
            ask(bank, auto if bank == "tochka" else "Автоовернайт БСПБ", without=True)
    return dict(
        originals=len(rows),
        questions=positive,
        expired=positive,
        missing=checked - positive,
        reports=checked,
        syntheticChanges=transitions,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", type=Path, nargs="+")
    print(json.dumps(run(parser.parse_args().directories)))
