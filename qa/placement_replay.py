"""Reproduce the December deposit regressions in a disposable local app.

No network, deployed account, credentials file, stage receipts or candidate
grading. Only the pinned development inputs and one synthetic illustration.
"""

import argparse
import json
import os
import secrets
import tempfile
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import bcrypt
from fastapi.testclient import TestClient

from app import (
    bspb_rules,
    business_balances,
    config,
    official_pages,
    placements,
    sources,
    store,
)
from app.capture_contract import identity
from qa import editions, placement_reference, quality, release
from qa.news_pool import digest

MANIFEST = Path(__file__).with_name("placement_examples.json")
PIN = "d3de0b2e21de71c7975a3435ec03346f677c00c301ceb949abf97d6136e07357"
AT = datetime(2026, 12, 30, 18, 30, tzinfo=store.TZ)
# Constructed from the reader's fixture vocabulary, not an archived VTB page.
EXAMPLE = """<main><h1>Накопительный счёт. Учебный пример</h1>
<p>Проценты на сумму ежедневного входящего остатка денежных средств на счете исходя из прогрессивной шкалы.</p>
<p>Рассмотрим пример с остатком 1 млн ₽. На первые 50 тыс. ₽ — проценты не начисляются.
Уровень (от 50 тыс. до 100 тыс.) по ставке 0,5%. Далее (от 100 тыс. до 500 тыс.) по ставке 1,5%.
Завершение (от 500 тыс. до 1 млн) по ставке 2,5%. На средства свыше 1 млн ₽ — проценты не начисляются.</p></main>"""


def manifest():
    raw = MANIFEST.read_bytes()
    if digest(raw) != PIN:
        raise ValueError("Изменён контрольный набор накоплений")
    rows = json.loads(raw, object_pairs_hook=quality.unique)
    keys = {r["sha256"] for r in rows}
    if (
        len(keys) != len(rows)
        or not keys <= release.known_editions()
        or Counter(r["kind"] for r in rows) != {"book": 15, "page": 7}
        or len({r["url"] for r in rows}) != len(rows)
        or any(
            not sources.placement_topics(r["bank"], r["url"])
            or not AT - timedelta(days=1) < datetime.fromisoformat(r["at"]) <= AT
            for r in rows
        )
    ):
        raise ValueError("Проверьте реестр источников, даты и исключения")
    return rows


def inputs(folder):
    for source in manifest():
        raw = editions.original(folder, source["sha256"])
        if (source["kind"] == "book") != raw.startswith(b"%PDF"):
            raise ValueError("Изменился формат источника")
        yield source, raw


def sample(bank, url, html):
    profile = next(
        r
        for r in sources.inventory({}, bank)
        if r["url"].rstrip("/") == url.rstrip("/")
    )
    row = official_pages.sample(html, profile, url)
    if not row:
        raise ValueError("Не найден текст страницы " + bank)
    return row


def record(state, bank, capture, stamp, url, *, page=None, receipt=None):
    """Replay each visit with its own file or page manifest, even on a partial round."""
    ids = []
    if page is not None:
        ids = official_pages.merge(state, bank, [page], stamp, capture)
        if len(ids) != 1:
            raise ValueError("Не записана страница " + bank)
    check = dict(
        key=bank,
        date=stamp,
        captureId=capture,
        pageIds=ids,
        files=[dict(receipt, url=url)] if receipt else [],
        attempts=[
            dict(
                url=url,
                state="ok",
                at=stamp,
                channel="tariffs",
                kind="page" if page is not None else "file",
            )
        ],
    )
    state["check_history"].append(check)
    state["checks"][bank] = check


def seed(rows):
    store.initialize()
    pages = []
    visits = []
    for meta, raw in rows:
        bank, url, stamp = meta["bank"], meta["url"], meta["at"]
        capture = store.uid()
        if meta["kind"] == "book":
            receipt = dict(
                id=capture,
                observed=stamp,
                revision=identity("revision.v1", bank, url, "", "", digest(raw)),
            )
            store.ingest(
                bank,
                url,
                raw,
                "Контрольный документ",
                capture=receipt,
            )
            visits.append(
                dict(bank=bank, url=url, stamp=stamp, capture=capture, receipt=receipt)
            )
        else:
            page = sample(bank, url, raw.decode())
            pages.append((bank, page, stamp))
            visits.append(
                dict(bank=bank, url=url, stamp=stamp, capture=capture, page=page)
            )
    url = sources.PLACEMENTS["vtb"]["savings"]
    example = sample("vtb", url, EXAMPLE)
    pages.append(("vtb", example, AT.isoformat()))
    visits.append(
        dict(
            bank="vtb", url=url, stamp=AT.isoformat(), capture=store.uid(), page=example
        )
    )
    with store.LOCK:
        s = store.load()
        for visit in visits:
            record(s, **visit)
        store.commit(s)
    return {
        page["source"]: (bank, page, datetime.fromisoformat(stamp))
        for bank, page, stamp in pages
    }


def refresh(bank, page, at):
    """Repeat exactly the same page. Previous evidence must keep its original date."""
    with store.LOCK:
        state = store.load()
        record(state, bank, store.uid(), at.isoformat(), page["source"], page=page)
        store.commit(state)


def boundary(client, clock, pages):
    def quote(bank, day):
        scenario = dict(
            product="tax",
            start=day,
            amount=0,
            days=33,
            share=6,
            flows=[dict(day=day, kind="sales", amount=2000000)],
        )
        return (
            client.post(
                "/api/placements/compare", json=dict(scenario=scenario, banks=[bank])
            )
            .raise_for_status()
            .json()
        )

    def probe(bank, active):
        sample = quote(bank, "2026-12-29")
        code = "bspb-tax" if bank == "bspb" else "sber-reserve"
        rows = [r for r in sample["rows"] if r["offer"]["code"] == code]
        if sample["compared"] or any(r["rank"] is not None for r in rows):
            raise AssertionError("В рейтинг попала предварительная оценка")
        if bank == "sber":
            if len(rows) != int(active):
                raise AssertionError("Сбер · срок подтверждения условий отчислений")
            return
        (row,) = rows
        offer = row["offer"]
        if (
            offer["transferFrom"] != ("2026-11-05" if active else None)
            or offer["rateSeen"] != "2026-12-29"
            or offer["validFrom"] is not None
        ):
            raise AssertionError("БСПБ · период правил и дата наблюдения ставки")
        earlier = quote(bank, "2026-10-19")
        if earlier["rows"] or not earlier["gaps"]:
            raise AssertionError("БСПБ · расчёт до появления правил")
        first = quote(bank, "2026-11-05")
        if bool(first["rows"]) != active:
            raise AssertionError("БСПБ · применение с подтверждённой даты")

    for source in (business_balances.MONEYBOX, bspb_rules.REGISTER):
        bank, page, first = pages[source]
        expires = first + timedelta(days=1)
        clock.value = expires - timedelta(seconds=1)
        probe(bank, True)
        clock.value = expires
        probe(bank, False)
        clock.value = expires + timedelta(seconds=1)
        refresh(bank, page, clock.value)
        probe(bank, True)

    # The registry and the service grid were checked at different times.
    # Expiration of the grid alone eliminates interest, not the transfer.
    bank, page, first = pages[bspb_rules.SERVICE]
    expires = first + timedelta(days=1)
    for seconds in (-1, 0, 1):
        clock.value = expires + timedelta(seconds=seconds)
        if seconds == 1:
            refresh(bank, page, clock.value)
        checked = quote(bank, "2026-12-29")
        (row,) = checked["rows"]
        data, calculated = row["offer"], row["result"]
        seen = seconds != 0
        if (
            data["transferFrom"] != "2026-11-05"
            or data["rateSeen"] != ("2026-12-29" if seen else None)
            or (
                calculated["income"] != "203.84"
                if seen
                else calculated["income"] is not None
            )
            or calculated["transferred"] != "120000.00"
            or any(p["url"] == bspb_rules.SERVICE for p in data["proof"]) != seen
            or row["rank"] is not None
            or checked["compared"]
        ):
            raise AssertionError(
                "БСПБ · срок проверки шкалы и независимый расчёт резерва"
            )

    # A partial sweep may have reached the address without delivering a book.
    # Use the same retained bytes for recovery, never a mock price.
    source = next(
        row for row in manifest() if row["bank"] == "sber" and row["kind"] == "book"
    )
    url = source["url"]
    revision = identity("revision.v1", "sber", url, "", "", source["sha256"])
    last = source["at"]
    for variant in ("original", "unchanged", "empty", "other", "restored"):
        if variant != "original":
            clock.value += timedelta(seconds=1)
            capture = store.uid()
            stamp = clock.value.isoformat()
            receipt = (
                None
                if variant == "empty"
                else dict(
                    id=capture,
                    observed=stamp,
                    revision="c" * 64 if variant == "other" else revision,
                )
            )
            with store.LOCK:
                state = store.load()
                record(state, "sber", capture, stamp, url, receipt=receipt)
                store.commit(state)
            if variant in {"unchanged", "restored"}:
                last = stamp
        expected = variant not in {"empty", "other"}
        data = (
            client.post(
                "/api/placements/compare",
                json=dict(
                    banks=["sber"],
                    scenario=dict(
                        product="savings", start="2026-12-30", days=1, amount=365000
                    ),
                ),
            )
            .raise_for_status()
            .json()
        )
        (row,) = data["rows"]
        (log,) = row["observations"]
        if (
            log["last"] != last
            or log["first"] != source["at"]
            or log["hash"] != source["sha256"]
            or row["offer"]["verified"] != expected
            or row["result"]["income"] != ("70.00" if expected else None)
            or not row["history"]
        ):
            raise AssertionError(
                "Сбер · повторное чтение файла и дата последней копии · " + variant
            )


def run(folder):
    class Clock(datetime):
        value = AT

        @classmethod
        def now(cls, tz=None):
            return cls.value.astimezone(tz) if tz else cls.value.replace(tzinfo=None)

    secret = secrets.token_urlsafe()
    settings = dict(
        RADAR_ENV="test",
        RADAR_WORKER="external",
        RADAR_SCHEDULER="off",
        RADAR_HOST="testserver",
        RADAR_BUILD="offline",
        POLZA_DAILY_LIMIT="0",
        RADAR_HASH=bcrypt.hashpw(secret.encode(), bcrypt.gensalt(4)).decode(),
        **{k: os.environ[k] for k in ("PATH", "LANG", "TZ") if k in os.environ},
    )
    results = {}
    with (
        tempfile.TemporaryDirectory() as work,
        patch.dict(os.environ, settings, clear=True),
        patch.object(config, "read_env", lambda: None),
        patch.object(store, "ROOT", Path(work)),
        patch.object(placements, "datetime", Clock),
    ):
        from app.main import app

        pages = seed(inputs(folder))
        with TestClient(
            app, base_url="https://testserver", headers={"X-Tariff": "local"}
        ) as client:
            client.post(
                "/api/login", json=dict(username="radar", password=secret)
            ).raise_for_status()
            try:
                files = placement_reference.validate(
                    client, results, delo=True, extended=True, balances=True
                )
                boundary(client, Clock, pages)
            finally:
                client.post("/api/logout").raise_for_status()
    return dict(
        scope="offline",
        eligible=False,
        asOf=AT.isoformat(),
        books=files,
        originalPages=len(pages) - 1,
        synthetic=["vtb-illustration"],
        checks={name: len(rows) for name, rows in results.items()},
        freshness=["sber", "bspb", "bspb-grid", "sber-pdf"],
    )


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(run(parser.parse_args().folder), sort_keys=True))
