"""Offline account answers from public documents excluded from grading."""

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import (
    alfa_savings,
    balance_answers,
    placement_notices,
    psb_balance,
    research_tools,
    scenarios,
    source_map,
    sources,
    store,
)
from qa import release
from qa.balance_replay import fixture

AT = datetime.fromisoformat("2026-12-30T19:00:00+03:00")
COUNTS = dict(alfa=8, sber=2, ubrr=3, delo=2, sovcom=1, psb=2)


def require(ok):
    if not ok:
        raise ValueError("Проверьте воспроизведение условий накопительных счетов")


def inputs():
    rows = json.loads(Path(__file__).with_name("placement_examples.json").read_bytes())
    rows = [
        r
        for r in rows
        if r["bank"] in ("delo", "sber", "ubrr")
        and "savings" in sources.placement_topics(r["bank"], r["url"])
    ]
    rows.extend(
        dict(bank="alfa", url=url, kind="book", sha256=scenarios.EDITIONS[code])
        for url, code in alfa_savings.book_urls().items()
    )
    rows.extend(
        dict(bank="psb", url=url, kind="docx", sha256=sha)
        for url, sha in psb_balance.SUPPLEMENTS.items()
    )
    rows.append(
        dict(
            bank="sovcom",
            url=source_map.SOVCOM_SAVINGS_RULES,
            kind="docx",
            sha256=placement_notices.SOVCOM_DOCX,
        )
    )
    require(len(rows) == len({r["sha256"] for r in rows}) == sum(COUNTS.values()))
    require({r["sha256"] for r in rows} <= release.known_editions())
    return rows


def run(folder):
    rows = inputs()
    checks = 0

    def ask(data, bank, q, now, expected):
        nonlocal checks
        require(research_tools.balance_target(q) == (bank, "savings"))
        text, refs = balance_answers.answer(data, bank, "savings", q, now)
        require(len(refs) == expected)
        if expected:
            require(
                {r["url"] for r in refs}
                <= {r["url"] for r in rows if r["bank"] == bank}
            )
            require(all(r["loc"] and r["fragments"] for r in refs))
        else:
            require("%" not in text)
        checks += 1
        return text, refs

    with TemporaryDirectory() as temp, patch.object(store, "ROOT", Path(temp)):
        data = fixture([folder], rows, AT)

        def query(bank, amount="1 млн"):
            return f"Какая ставка по накопительному счёту {sources.BANKS[bank][0]} при открытии сегодня с остатком {amount} ₽?"

        for bank, conditions in {
            "sber": ("7% годовых", "минимум за день", "сборник", "входящий остаток"),
            "sovcom": ("Каждый день", "Каждый месяц", "не заполнена дата"),
            "ubrr": ("1,5% годовых", "Бизнес-Класс", "Премиум-Класс"),
            "delo": ("ДелоПро", "4,9%", "месяц закрытия", "09.03.2026"),
            "psb": ("28.12.2026", "13,5% годовых", "9% годовых"),
            "alfa": (
                "8 из 8",
                "подключение закрыто",
                "0 ₽ в месяц",
                "процентную ставку",
            ),
        }.items():
            text, refs = ask(
                data,
                bank,
                query(bank),
                AT,
                1 if bank in ("delo", "psb") else COUNTS[bank],
            )
            require(all(t in text for t in conditions))
            if bank in ("sovcom", "alfa"):
                require("%" not in text)
            if bank == "sber":
                require(
                    any("7 (" in f["text"] for ref in refs for f in ref["fragments"])
                )
            ask(data, bank, query(bank), AT + timedelta(days=4), 0)
        for amount, interest in (
            ("500 тыс.", "строго выше"),
            ("500 000,01", "1,5%"),
            ("1 000 000,01", "2%"),
            ("2 000 000", "2%"),
            ("2 000 000,01", "3%"),
            ("3 000 000", "3%"),
            ("3 000 000,01", "3,2%"),
            ("5 000 000", "3,2%"),
            ("5 000 000,01", "3,5%"),
        ):
            text, _ = ask(data, "ubrr", query("ubrr", amount), AT, 3)
            require(interest in text)
        text, _ = ask(data, "delo", query("delo", "50 млн"), AT, 1)
        require("между диапазонами" in text and "%" not in text)
        for amount in ("10 тыс.", "1,5 млн", "10 млн"):
            text, _ = ask(data, "psb", query("psb", amount), AT, 1)
            require("границе" in text and "%" not in text)
        for bank, day in (("delo", 1), ("psb", 11)):
            after = datetime(2027, 1, day, tzinfo=store.TZ)
            before = after - timedelta(seconds=1)
            # Simulate one consistent observation. Only the question clock advances.
            pool = [r for r in rows if r["bank"] == bank]
            data = fixture([folder], pool, before)
            q = query(bank)
            old, old_refs = ask(data, bank, q, before, 1)
            new, new_refs = ask(data, bank, q, after, 2 if bank == "delo" else 1)
            if bank == "delo":
                require("4,9%" in old and "4,9%" in new)
                require("01.01.2027" not in old and "01.01.2027" in new)
                require(new_refs[0]["url"] == source_map.DELO_JANUARY)
                current = source_map.DELO_JANUARY
            else:
                require("13,5%" in old and "12%" in new and "13,5%" not in new)
                require(
                    old_refs[0]["url"] == source_map.PSB_DECEMBER
                    and new_refs[0]["url"] == source_map.PSB_JANUARY
                )
                current = source_map.PSB_JANUARY
            receipt = next(
                r for r in data["checks"][bank]["files"] if r["url"] == current
            )
            receipt["parseFailure"] = "unreadable"
            ask(data, bank, q, after, 0)
        return dict(
            inputs=len(rows), banks=len(COUNTS), questions=checks, editionChanges=2
        )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    print(json.dumps(run(cli.parse_args().directory), ensure_ascii=False))
