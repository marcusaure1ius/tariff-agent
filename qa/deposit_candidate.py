"""Reconcile published deposits against raw calibration HTML. No label or release score."""

import argparse
import hashlib
import json
import secrets
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from bs4 import BeautifulSoup

from app import deposit_grid, tochka_grid

from . import editions, quality, release, tochka_replay, ubrr_replay
from .ubrr_replay import CATALOG, DETAIL, PROMO, require

URL = tochka_grid.URL
VISIT = date(2026, 12, 30)
FILES = {
    URL: tochka_replay.CALIBRATION,
    CATALOG: ubrr_replay.FILES[CATALOG][0],
    DETAIL: ubrr_replay.FILES[DETAIL][0],
    PROMO: deposit_grid.PROMO_HASH,
}


def inputs():
    def companion(url, at=VISIT):
        return quality.Related(
            url=url,
            digest=FILES[url],
            format="document" if url == PROMO else "html",
            observed=at,
        )

    def case(name, url, *others, product="deposit", stale=False):
        ref = quality.Source(
            **companion(url).model_dump(),
            locator="*",
            segment="",
            region="",
            related=[companion(u, VISIT - timedelta(days=int(stale))) for u in others],
        )
        return quality.Observation(
            id=name,
            bank="tochka" if url == URL else "ubrr",
            product=product,
            kind="terms",
            materials=[ref],
        )

    # These copies were acquired at different times. Simulate a joint reading
    # explicitly and also run a separate control with an older catalogue.
    return [
        case("two-tabs", URL),
        case("unrelated", URL, product="savings"),
        case("auto", URL, product="overnight"),
        case("grid", DETAIL, CATALOG),
        case("catalogue", CATALOG, DETAIL),
        case("stale", DETAIL, CATALOG, stale=True),
        case("orphan", DETAIL),
        case("with-promo", DETAIL, CATALOG, PROMO),
        case("campaign", PROMO, CATALOG, DETAIL),
        case("unconfirmed", PROMO),
        case("stale-promo", PROMO, CATALOG, stale=True),
    ]


def tochka(raw):
    doc = BeautifulSoup(raw.decode(), "html.parser")
    tabs = doc.select('[data-at="rate-tabs"] [data-at="tab"]')
    slots = doc.select('[data-at="rates-table-body"] > p')
    require(len(tabs) == 3 and len(slots) == 24)
    pairs = list(zip(slots[::2], slots[1::2], strict=True))
    rows = {}
    for tab, group in zip(tabs[:2], (pairs[:6], pairs[6:11]), strict=True):
        for period, price in group:
            rows[(tab.get_text(strip=True), period.get_text(strip=True))] = Decimal(
                price.get_text(strip=True).rstrip("%").replace(",", ".")
            )
    return rows


def ubrr(raw):
    # Read the DOM's 14x5 numeric rectangle independently of the application.
    (table,) = BeautifulSoup(raw.decode(), "html.parser").select("table")
    columns, *rows = [
        [" ".join(c.stripped_strings) for c in r.select("td,th")]
        for r in table.select("tr")
    ]
    require(len(rows) == 14 and columns[1:] == list(ubrr_replay.COLUMNS))
    values = {}
    for day, *rates in rows:
        period = day.split()[0].replace("-", "–")
        for amount, price in zip(columns[1:], rates, strict=True):
            limit = amount.replace("-", "–")
            values[(period, limit.casefold())] = Decimal(
                price.rstrip("%").replace(",", ".")
            )
    return values


def period(fact):
    return fact.condition.split(" · ")[1].removeprefix("срок ").removesuffix(" дн.")


def run(folders):
    require(set(FILES.values()) <= release.known_editions())
    cases = inputs()
    records = [o.model_dump(mode="json") for o in cases]
    dataset = hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()
    nonce = secrets.token_hex(32)
    with TemporaryDirectory(prefix="radar-deposit-rehearsal-") as scratch:
        directory = Path(scratch).resolve()
        originals = {}
        for url, key in FILES.items():
            folder = next((f.resolve() for f in folders if (f / key).is_file()), None)
            raw = editions.original(folder, key)
            (directory / key).write_bytes(raw)
            originals[url] = raw
        batch = quality.Predictions.model_validate(
            release.execute(
                dict(inputs=records, dataset=dataset, nonce=nonce), directory
            )
        )
    require(
        batch.dataset == dataset
        and batch.nonce == nonce
        and batch.revision == release.git("rev-parse", "HEAD")
    )
    require(set(batch.results) == {c.id for c in cases})
    for case in cases:
        result = batch.results[case.id]
        result.check_kind(case.kind)
        if case.id not in ("two-tabs", "grid", "campaign", "with-promo"):
            require(not result.facts)
        require(
            all(
                f.anchor.startswith(case.materials[0].digest[:12] + " · ")
                and not f.auto
                and f.service == "deposit"
                and f.unit == "% годовых"
                for f in result.facts
            )
        )
    tabs = batch.results["two-tabs"].facts
    grid = batch.results["grid"].facts
    require(len(tabs) == 11 and len(grid) == 70)
    require(all(f.start is f.end is None for f in tabs + grid))
    require({(f.plan, period(f)): f.number for f in tabs} == tochka(originals[URL]))
    require(all(f.plan == "айДепозит" for f in grid))
    require(
        {(period(f), f.condition.split(" · ")[2].casefold()): f.number for f in grid}
        == ubrr(originals[DETAIL])
    )
    require(batch.results["with-promo"].facts == grid)
    [offer] = batch.results["campaign"].facts
    require(
        offer.number == Decimal("12.65")
        and offer.start == date(2026, 12, 1)
        and offer.end == date(2027, 1, 15)
    )
    return dict(
        purpose="tuning",
        inputs=len(cases),
        tabs=len(tabs),
        grid=len(grid),
        campaign=1,
        automatic=0,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", type=Path, nargs="+")
    print(json.dumps(run(parser.parse_args().directories)))
