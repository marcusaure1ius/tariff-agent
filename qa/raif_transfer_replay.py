"""Exercise city transfer grids only on a published, explicitly excluded tuning book."""

import argparse
import json
import os
import tempfile
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from app import (
    db,
    desk,
    exchange,
    fee_watch,
    raif_transfers,
    reading,
    recheck,
    regions,
    research_tools,
    sources,
    store,
    terms,
)
from app.portrait_tariffs import RAIF
from qa import editions

DIGEST = "797c81374632751129cb700cedc4db3b83e0439144de0682167bf9051596c823"
URL = "https://www.raiffeisen.ru/static/common/business/tariff_book.pdf"


def require(ok):
    if not ok:
        raise ValueError("Не совпали города, ступени комиссии или ссылки на оригинал")


def simulate(raw):
    def receive():
        return store.ingest(
            "raif",
            URL,
            raw,
            "Сборник для проверки",
            capture=dict(
                id="fixture",
                observed="2026-12-29T17:59:49+03:00",
                revision="test-revision",
            ),
        )

    with patch.object(raif_transfers, "LAYOUT", "older-reader"):
        receive()
    with store.LOCK:
        state = store.load()
        (doc,) = state["docs"]
        original = {r["id"]: r for r in doc["rows"]}
        require(sum(r["approved"] for r in original.values()) == 345)
        doc["reader"] = store.READER
        store.commit(state)
    trial = recheck.run(bank="raif")
    require(not trial["errors"] and trial["added"] == 207 and trial["auto"] == 207)
    require(store.load()["docs"][0]["reader"] == store.READER)
    stats = recheck.run(True, bank="raif")
    require(
        not stats["errors"]
        and stats["added"] == stats["auto"] == 207
        and not stats["replaced"]
    )
    require(receive() == "Без изменений")
    require(not recheck.run(True, bank="raif").get("checked"))
    state = store.load()
    (doc,) = state["docs"]
    require(not state["history"] and not state.get("notifications"))
    current = {r["id"]: r for r in doc["rows"]}
    require(all(current[k] == row for k, row in original.items()))
    prices = terms.projection(state, doc["start"])
    require(len(prices) == 552 and not terms.projection(state, "2026-10-31"))
    transfer = [r for r in prices if r["service"] == "person"]
    places = {r["region"] for r in transfer}
    require(len(places) == 69 and "Россия" not in places)
    require(Counter(r["plan"] for r in transfer) == {k: 69 for k in RAIF})
    for row in transfer:
        require(
            row["auto"]
            and row["proof"]["digest"] == DIGEST
            and "pdf_grid" in row["proof"]["checked"]
        )
        require(
            row["amount"] is None and row["unit"] == "%" and row["currency"] == "RUB"
        )
        actual = [(t["upper"], t["percent"]) for t in row["tiers"]]
        require(actual == RAIF[row["plan"]])
        require(terms.verified_numbers(row, reading.evidence_text(row)))
        require(exchange.conditions(row)["tiers"] == row["tiers"])
        require(terms.charge_for(row, 700001) is None)
    for town, loc in (("Москва", "Стр. 6"), ("Омск", "Стр. 10"), ("Томск", "Стр. 10")):
        matches = [r for r in transfer if regions.matches_region(r, town)]
        require(len(matches) == 3 and all(r["loc"] == loc for r in matches))
    require(not any(regions.matches_region(r, "Магадан") for r in transfer))
    require(len(regions.zones(transfer)) == 3)
    packed = desk.pack_evidence(dict(rows=prices))
    require(len(packed["clauses"]) == 14)
    for encoded, row in zip(packed["rows"], prices, strict=True):
        fields = dict(encoded)
        details = packed["clauses"][fields.pop("clauseRef")]
        require({**fields, **details} == row)
    ids = set()
    for offset in range(0, 600, 100):
        data = exchange.tariffs(
            exchange.TariffQuery(
                bank="raif", as_of="2026-12-31", segment="ИП", offset=offset, limit=100
            )
        )
        require(data.total == 552 and not data.gap_count)
        for item in data.items:
            require(item.id not in ids and item.evidence.sha256 == DIGEST)
            ids.add(item.id)
            if item.service == "person":
                require(item.amount is None and len(item.conditions["tiers"]) == 4)
    require(ids == {r["id"] for r in prices})
    as_of = date.fromisoformat(doc["start"])
    rows = store.active_rows(state, doc["start"])
    observed = 0
    for row in rows:
        if row["service"] != "person":
            continue
        bands = RAIF[row["plan"]]
        left = 0
        for upper, expected in bands:
            for amount in [left + 1, upper] if upper is not None else [left + 1]:
                selected = fee_watch.Selection(
                    service="person", plan=row["plan"], monthly_rub=amount
                )
                quote = fee_watch.quote(row, selected, as_of)
                require(
                    quote
                    and Decimal(quote[0]) == Decimal(str(expected))
                    and row["clause"] in quote[1]
                )
                observed += 1
            left = upper
    require(observed == 7 * 207)
    report = fee_watch.read(
        fee_watch.Selection(service="person", monthly_rub=800000),
        ["raif"],
        rows,
        sources.BANKS,
        as_of,
        research_tools.cite,
    )
    items = report["items"] + report["feeMore"]
    require(
        not report["gaps"]
        and len(items) == 207
        and len({r["series"] for r in items}) == 207
    )
    require(
        all(
            item["url"] == URL and item["location"] in {"Стр. 6", "Стр. 10"}
            for item in items
        )
    )
    require(
        Counter(Decimal(i["amount"]) for i in items)
        == {Decimal("2"): 69, Decimal("2.5"): 69, Decimal(0): 69}
    )
    return dict(
        originals=1,
        cities=len(places),
        added=stats["added"],
        retained=len(original),
        bands=sum(len(r["tiers"]) for r in transfer),
        marginal_probes=observed,
        monitored=len(items),
        alerts=0,
    )


def check(folder):
    require(
        DIGEST
        in json.loads(Path(__file__).with_name("tuning_digests.json").read_text())
    )
    raw = editions.original(folder, DIGEST)
    with (
        tempfile.TemporaryDirectory() as root,
        patch.object(store, "ROOT", Path(root)),
        patch.object(db, "url", return_value=""),
        patch.dict(os.environ, RADAR_ENV="test"),
    ):
        return simulate(raw)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    print(json.dumps(check(p.parse_args().folder)))
