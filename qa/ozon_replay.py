"""One public business PDF, two savings directions, no independent acceptance score."""

import argparse
import json
import tempfile
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from app import (
    documents,
    ozon_terms,
    placement_data,
    placements,
    profiles,
    resolution,
    scenarios,
    store,
)
from app.savings import Scenario
from app.source_map import OZON_BOOK
from qa import editions
from qa.placement_public import add_pdf

AT = datetime.fromisoformat("2026-12-29T17:59:55+03:00")
PRODUCTS = ("deposit", "savings")


def require(value):
    if not value:
        raise ValueError("Проверьте сборник Ozon для бизнеса и протокол чтения")


def fixture(folder):
    reserved = set(
        json.loads(Path(__file__).with_name("tuning_digests.json").read_text())
    )
    require(set(ozon_terms.DOCUMENT) <= reserved)
    data = editions.original(folder, ozon_terms.DOCUMENT[0])
    state = store.defaults({})
    role = store.uid()
    stamp = AT.isoformat()
    receipt = add_pdf(state, "ozon", role, OZON_BOOK, data, stamp)
    state["checks"]["ozon"] = dict(
        key="ozon",
        date=stamp,
        captureId=role,
        files=[receipt],
        attempts=[
            dict(url=OZON_BOOK, kind="file", at=stamp, channel="tariffs", state="ok")
        ],
    )
    return state


def read(s, product, at=AT):
    scenario = Scenario(
        product=product,
        start=at.date(),
        amount=1000000,
        days=31,
    )
    result = placements.comparison(
        s, placements.Comparison(scenario=scenario, banks=["ozon"]), at
    )
    require(not result["rows"] and not result["groups"] and not result["compared"])
    return result["notices"]


def compare_rko(state, folder):
    """Check all preset costs against a second, independently pinned public edition."""
    key = scenarios.EDITIONS["ozon"]
    require(
        key in json.loads(Path(__file__).with_name("tuning_digests.json").read_text())
    )
    previous = editions.original(folder, key)
    kind, old = documents.read_file(previous)
    [current] = state["docs"]
    latest = store.pages(current)
    require(kind == "pdf" and len(old) == len(latest) == 16)
    require(set(old) == set(latest))
    require(
        {page for page, text in old.items() if latest[page] != text}
        == {"Стр. 1", "Стр. 10", "Стр. 16"}
    )
    for pages, percent in ((old, "3,74"), (latest, "3,39")):
        lines = pages["Стр. 16"].splitlines()
        require(
            lines[1] == "Сервис «Ранние выплаты»" and lines[20].endswith("без открытия")
        )
        require(
            lines[24:32]
            == [percent + " % от суммы зачисленных", "денежных средств"] * 4
        )
        require(lines[9:17] == ["3,74 % от суммы зачисленных", "денежных средств"] * 4)
    past = store.defaults({})
    add_pdf(past, "ozon", store.uid(), OZON_BOOK, previous, "2026-12-14T19:00:00+03:00")
    pairs = 0
    with patch.object(store, "now", lambda: AT.isoformat()):
        for preset in profiles.presets():
            profile = profiles.Profile(**preset["profile"])
            results = []
            for view in (past, state):
                offers = profiles.observed(view, profile)
                require(len(offers) == len(ozon_terms.PLANS))
                require(
                    {e["doc"] for r in offers for e in r["evidence"]}
                    == {view["docs"][0]["id"]}
                )
                results.append({r["plan"]: (r["total"], r["costs"]) for r in offers})
            require(
                set(results[0]) == set(ozon_terms.PLANS) and results[0] == results[1]
            )
            pairs += len(results[0])
    require(pairs == 48)
    return pairs


def run(folder, *, compare=None):
    with tempfile.TemporaryDirectory() as tmp, patch.object(store, "ROOT", Path(tmp)):
        state = fixture(folder)
        require(resolution.source_type(state["docs"][0]) == "book")
        coverage = placement_data.coverage(state, at=AT)
        for product in ("rko", *PRODUCTS):
            [direction] = [
                row
                for row in coverage["items"]
                if row["bank"] == "ozon" and row["product"] == product
            ]
            require(sum(x["url"] == OZON_BOOK for x in direction["sources"]) == 1)
            require(not direction["comparable"] and not direction["complete"])
        for product in PRODUCTS:
            [n] = read(state, product)
            require(
                n["program"] == "ozon-" + product and n["observed"] == AT.isoformat()
            )
            require(
                {p["url"] for p in n["proof"]} == {OZON_BOOK}
                and len(n["bankPlans"]) == 4
            )
            if product == "deposit":
                rows = n["termBands"]
                require(
                    len(rows) == 12
                    and rows[0]["first"] == 3
                    and rows[-1]["last"] == 364
                )
                require(
                    [r["standard"] for r in rows]
                    == "10,20 10,65 10,91 10,91 10,88 10,77 10,67 10,66 10,65 10,64 10,62 10,61".split()
                )
                require(
                    [r["withOption"] for r in rows]
                    == "9,20 9,65 9,91 9,91 9,88 9,77 9,67 9,66 9,65 9,64 9,62 9,61".split()
                )
                require(n["minimumRub"] == 1000 and n["onClosure"] == "0,01")
            else:
                require(n["nominal"] == "9,7")
                require(all("25 % годовых" not in x["quote"] for x in n["proof"]))
            require(not read(state, product, AT + timedelta(days=1)))
            for fail in ("error", "orphan", "duplicate"):
                changed = deepcopy(state)
                check = changed["checks"]["ozon"]
                if fail == "error":
                    check["attempts"][0]["state"] = "error"
                elif fail == "orphan":
                    check["files"] = []
                else:
                    changed["docs"].append(dict(changed["docs"][0], id=store.uid()))
                require(not read(changed, product))
        matched = compare_rko(state, compare) if compare is not None else 0
        (Path(tmp) / "files" / (ozon_terms.DOCUMENT[0] + ".pdf")).write_bytes(
            b"truncated"
        )
        require(not any(read(state, p) for p in PRODUCTS))
        with patch.object(store, "now", lambda: AT.isoformat()):
            require(
                not scenarios.calculate(state, scenarios.Scenario(), all_bases=True)[1]
            )
        return dict(
            packages=4,
            terms=12,
            scales=2,
            products=len(PRODUCTS),
            compared=0,
            rkoCosts=matched,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "--compare", type=Path, help="Каталог с предыдущей редакцией по SHA"
    )
    args = parser.parse_args()
    print(json.dumps(run(args.folder, compare=args.compare)))
