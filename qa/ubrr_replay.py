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

from app import (
    deposit_answers,
    deposit_grid,
    official_pages,
    page_alerts,
    page_archive,
    site_history,
    source_map,
    store,
)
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


def revised_pages(catalog_html, detail_html, row, col, before, peak):
    """Edit one HTML cell and, only for a new maximum, both advertised ceilings."""
    doc = BeautifulSoup(detail_html, "html.parser")
    tr = doc.select("table tr")[row + 1]
    cell = tr.select("td,th")[col + 1]
    require(cell.get_text(strip=True) == before)
    new = Decimal(before.rstrip("%").replace(",", ".")) + Decimal("0.01")
    after = f"{new:.2f}%".replace(".", ",")
    cell.string = after
    result = []
    for url, html in ((CATALOG, catalog_html), (DETAIL, str(doc))):
        if before == peak:
            label = f"до {peak} годовых"
            require(label in html)
            html = html.replace(label, f"до {after} годовых")
        record = official_pages.sample(html, dict(url=url, kind="page"), url)
        require(record)
        result.append(record)
    return result, after


def replay_edit(state, pages, start, end, col, before, after):
    clone = deepcopy(state)
    for minutes in (5, 10):
        stamp = (AT + timedelta(minutes=minutes)).isoformat()
        role = store.uid()
        ids = official_pages.merge(clone, "ubrr", pages, stamp, role)
        check = dict(
            date=stamp,
            captureId=role,
            pageIds=ids,
            attempts=[
                dict(url=p["url"], kind="page", at=stamp, channel="tariffs", state="ok")
                for p in pages
            ],
        )
        notes = list(page_alerts.revisions(clone, check))
        if minutes == 5:
            (note,) = notes
            clone.setdefault("notifications", []).append(note)
        else:
            require(not notes)
    (row,) = note["termChanges"]
    require(
        (row["start"], row["end"], row["band"], row["before"], row["after"])
        == (start, end, col, before, after)
    )
    require(row["minimum"] == (100000, *LIMITS)[col])
    require(row["maximum"] == (*LIMITS, None)[col])
    current = next(p for p in clone["official_pages"] if p["id"] == note["event"])
    detail = official_pages.details(current, clone["official_pages"])
    require(detail["termChanges"] == [row])
    require(page_archive.verify(clone)["alerts"] == 1)

    def matches(amount, term):
        query = f"айДепозит на {amount} ₽ на {term} дней"
        return bool(
            site_history.site_changes(clone, product="deposit", query=query)[
                "siteChanges"
            ]
        )

    for i, amount in enumerate(AMOUNTS):
        require(matches(amount, start) == (i == col))
    for i, amount in enumerate(LIMITS):
        require(matches(amount, end) == (col in (i, i + 1)))
    if start > 1:
        require(not matches(AMOUNTS[col], start - 1))
    if end < 180:
        require(not matches(AMOUNTS[col], end + 1))


def replay_history(state, days, catalog, detail):
    """The unmodified calibration visit is the baseline of 70 independent trials."""
    require(not list(page_alerts.revisions(state, state["checks"]["ubrr"])))
    require(page_archive.verify(state)["alerts"] == 0)
    a = editions.original(catalog, FILES[CATALOG][0]).decode()
    b = editions.original(detail, FILES[DETAIL][0]).decode()
    starts = [d for d in days if days.get(d - 1) is not days[d]]
    require(len(starts) == 14)
    peak = max(
        (v for d in starts for v in days[d]),
        key=lambda v: Decimal(v[:-1].replace(",", ".")),
    )
    edits = 0
    for index, start in enumerate(starts):
        end = (starts + [181])[index + 1] - 1
        for col, before in enumerate(days[start]):
            pages, after = revised_pages(a, b, index, col, before, peak)
            replay_edit(state, pages, start, end, col, before, after)
            edits += 1
    require(edits == 70)
    return edits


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
            syntheticCellEdits=replay_history(state, days, catalog, detail),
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
