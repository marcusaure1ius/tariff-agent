"""Check the chat against the original HTML cells from three calibration files.

A single visit is simulated from already excluded public copies. Nothing is
fetched, no account is used, and these rows cannot enter the acceptance set.
"""

import argparse
import json
import re
import tempfile
from copy import deepcopy
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup

from app import deposit_answers, deposit_grid, official_pages, source_map, store
from qa import editions, release
from qa.placement_public import add_pdf

AT = datetime.fromisoformat("2026-12-30T07:24:30+03:00")
CATALOG = source_map.PLACEMENTS["ubrr"]["deposit"]
DETAIL = source_map.UBRR_DETAIL
PROMO = source_map.UBRR_PROMOTION
FILES = {
    CATALOG: (
        "718882dd4afeab591f278dbb3c011f4d609bd1544fda496c00a36731024e5eb6",
        "f3d17ed958dbf24bc661e2c756a1072d251e150d8046fe2650e1932a21aad766",
    ),
    DETAIL: (
        "5e47d8a54cc263e494fd484d32c8bf09013dedd674531bbd24a83e6dd57d61d2",
        "de1a77a38ebd30ef7d3ec5650081d9d3953daf675de67b3f549134cddc7f16bf",
    ),
}
COLUMNS = (
    "100-500 тыс. ₽",
    "500 тыс. - 1 млн ₽",
    "1-10 млн ₽",
    "10-30 млн ₽",
    "от 30 млн ₽",
)
AMOUNTS = (100000, 750000, 2200000, 11500000, 33000000)
LIMITS = (500000, 1000000, 10000000, 30000000)


def require(ok):
    if not ok:
        raise ValueError("Проверьте таблицу, акцию и ответы по срокам УБРиР")


def expected(html):
    """The test oracle reads HTML cell structure, never the text-layer parser."""
    (table,) = BeautifulSoup(html, "html.parser").select("table")
    header, *rows = (
        [" ".join(cell.stripped_strings) for cell in row.select("th,td")]
        for row in table.select("tr")
    )
    require(header == ["Срок депозита", *COLUMNS] and len(rows) == 14)
    days = {}
    for interval, *cells in rows:
        require(len(cells) == 5)
        a, b = map(int, interval.split()[0].split("-"))
        require(a == len(days) + 1 and a <= b)
        for d in range(a, b + 1):
            days[d] = cells
    require(len(days) == 180)
    return days


def fixture(catalog, detail, documents):
    keys = {k for pair in FILES.values() for k in pair} | {deposit_grid.PROMO_HASH}
    require(keys <= release.known_editions())
    pages = []
    for folder, url in ((catalog, CATALOG), (detail, DETAIL)):
        sha, text = FILES[url]
        html = editions.original(folder, sha).decode()
        record = official_pages.sample(html, dict(url=url, kind="page"), url)
        require(record and record["hash"] == text)
        pages.append(record)
        if url == DETAIL:
            days = expected(html)
    state = store.defaults({})
    stamp = AT.isoformat()
    role = store.uid()
    page_ids = official_pages.merge(state, "ubrr", pages, stamp, role)
    require(len(page_ids) == 2)
    pdf = editions.original(documents, deposit_grid.PROMO_HASH)
    receipt = add_pdf(state, "ubrr", role, PROMO, pdf, stamp)
    state["checks"]["ubrr"] = dict(
        key="ubrr",
        date=stamp,
        captureId=role,
        files=[receipt],
        pageIds=page_ids,
        attempts=[
            dict(url=x, kind=kind, at=stamp, channel="tariffs", state="ok")
            for x, kind in ((CATALOG, "page"), (DETAIL, "page"), (PROMO, "file"))
        ],
    )
    return state, days


def grid_answer(state, amount, days, columns, expected):
    q = f"УБРиР, ставка по айДепозиту на {amount} руб. на {days} дней?"
    text, ref = deposit_answers.answer(state, "ubrr", q, AT)
    require(ref and ref["url"] == DETAIL)
    require(
        any(
            x["id"] == ref["page"] and x["url"] == DETAIL
            for x in state["official_pages"]
        )
    )
    rates = re.findall(r"\d+(?:,\d+)?%", text)
    require(rates == [expected[i] for i in columns])
    require(("границе" in text) == (len(columns) == 2))
    return 1


def run(catalog, detail, documents):
    with tempfile.TemporaryDirectory() as root, patch.object(store, "ROOT", Path(root)):
        state, days = fixture(catalog, detail, documents)
        campaign = "УБРиР, какие условия у акции «Свои в прибыли»?"
        regular = "УБРиР, айДепозит на 750 тыс. ₽ на 30 дней"
        text, ref = deposit_answers.answer(state, "ubrr", campaign, AT)
        require(
            ref and ref["url"] == PROMO and "30 декабря" in text and "15 января" in text
        )
        for i in range(3):
            broken = deepcopy(state)
            broken["checks"]["ubrr"]["attempts"][i]["state"] = "error"
            for q, affected in ((regular, i in (0, 1)), (campaign, i in (0, 2))):
                text, ref = deposit_answers.answer(broken, "ubrr", q, AT)
                require(bool(ref) != affected and ("%" in text) != affected)
        for q in (regular, campaign):
            text, ref = deposit_answers.answer(state, "ubrr", q, AT + timedelta(days=1))
            require(not ref and "%" not in text)
        # Exercise the same full reading as chat, not a cached copy of its reply.
        inside = border = around = 0
        for d, cells in days.items():
            for i, amount in enumerate(AMOUNTS):
                inside += grid_answer(state, amount, d, [i], cells)
            for i, amount in enumerate(LIMITS):
                border += grid_answer(state, amount, d, [i, i + 1], cells)
                if d in (1, 30, 180):
                    for offset in (-1, 1):
                        value = amount + Decimal(offset) / 100
                        around += grid_answer(
                            state, value, d, [i + int(offset > 0)], cells
                        )
        return dict(
            days=len(days),
            inside=inside,
            boundaries=border,
            kopecks=around,
            campaign=True,
            partialFailures=6,
            stale=2,
            eligible=False,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("catalog", "detail", "documents"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(run(**vars(args))))
