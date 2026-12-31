"""Exercise candidate I/O on four public tuning documents. This is never a grade."""

import argparse
import hashlib
import json
import secrets
from datetime import date
from decimal import Decimal
from pathlib import Path

from app import account_editions as ed
from app import source_map

from . import quality, release
from .account_replay import inputs, require


def samples():
    known = {r["url"]: r for r in inputs() if r["bank"] in ed.PAIRS}
    for bank, urls in ed.PAIRS.items():
        a, b = [
            quality.Related(
                url=url,
                digest=known[url]["sha256"],
                observed=date(2026, 12, 31),
                format="document",
            )
            for url in urls
        ]

        def ref(row, *related):
            return quality.Source(
                **row.model_dump(),
                related=list(related),
                locator="*",
                region="",
                segment="",
            )

        old = ref(a)
        new = ref(b, a)
        for name, materials in (
            ("first", [old]),
            ("next", [new]),
            ("pair", [old, new]),
            ("no-parent", [ref(b)]),
            ("reverse", [ref(a, b)]),
        ):
            yield quality.Observation(
                id=f"{bank}-{name}",
                bank=bank,
                product="savings",
                kind="pair" if name == "pair" else "terms",
                materials=materials,
            )


def verify_cells(before, after, old, new):
    # Independent expected positions for the public development examples only.
    # Row order on the wire is irrelevant. A missing numeral stays absent.
    bands = [
        "до 10 000 рублей",
        "от 10 000 до 1 500 000 рублей",
        "от 1 500 000 до 10 000 000 рублей",
        "от 10 000 000 рублей",
    ]
    early = "первые 60 дней · открытого до 28.12.2026"
    mid = "первые 60 дней · открытого с 28.12.2026"
    later = "с 61-го дня"

    def check(cells, columns, rows):
        expected = {
            (str(i + 7), f"RUB · {bands[i]} · {column}"): Decimal(value)
            for i, row in enumerate(rows)
            for column, value in zip(columns, row, strict=True)
            if value is not None
        }
        observed = {(f.anchor.split()[-1], f.condition): f.number for f in cells}
        require(len(observed) == len(cells) and expected == observed)

    standard = ["13.5", "13.5", None]
    check(
        before,
        [early, mid, later],
        [standard, ["12", "13.5", "9"], ["13.5", "13.5", "9"], standard],
    )
    blank = [None] * 4
    check(
        after,
        [
            early,
            mid + " до 11.01.2027",
            "первые 60 дней · открытого с 11.01.2027",
            later,
        ],
        [blank, ["12", "13.5", "12", "9"], ["9"] * 4, blank],
    )
    rates = {
        "ДелоЛайт": ["0", "4.4", "6.4", "8.8"],
        "ДелоПро": ["0", "4.9", "7.1", "9.4"],
        "ДелоУльтра": ["0", "6.1", "7.8", "10.5"],
    }
    for edition in (old, new):
        require(
            {
                (f.plan.split()[-1], f.condition.split(" · ")[-1]): f.number
                for f in edition
            }
            == {
                (plan, label): Decimal(value)
                for plan, row in rates.items()
                for label, value in zip(ed.BANDS["delo"], row, strict=True)
            }
        )


def run(folder):
    cases = list(samples())
    raw = [c.model_dump(mode="json") for c in cases]
    dataset = hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest()
    nonce = secrets.token_hex(32)
    payload = dict(inputs=raw, dataset=dataset, nonce=nonce)
    batch = quality.Predictions.model_validate(release.execute(payload, folder))
    require((batch.dataset, batch.nonce) == (dataset, nonce))
    require(batch.revision == release.git("rev-parse", "HEAD"))
    require(set(batch.results) == {c.id for c in cases})
    amounts = {
        source_map.PSB_DECEMBER: 10,
        source_map.PSB_JANUARY: 8,
        source_map.DELO_REFERENCE: 12,
        source_map.DELO_JANUARY: 12,
    }
    for case in cases:
        result = batch.results[case.id]
        result.check_kind(case.kind)
        require(not result.changes)
        if case.kind == "pair":
            continue
        primary = case.materials[0]
        quotes = result.facts
        if case.id == "delo-no-parent":
            require(not quotes)
            continue
        require(len(quotes) == amounts[primary.url])
        require(
            all(
                f.anchor.startswith(primary.digest[:12] + " · ")
                and f.unit == "% годовых"
                and not f.auto
                and f.service == case.product
                for f in quotes
            )
        )
        require(len({f.mapping() for f in quotes}) == len(quotes))
        if case.id.endswith("reverse"):
            require(quotes == batch.results[case.bank + "-first"].facts)
    psb_before = batch.results["psb-first"].facts
    psb_after = batch.results["psb-next"].facts
    require(batch.results["psb-no-parent"].facts == psb_after)
    require(
        all(f.start == date(2026, 12, 28) for f in psb_before)
        and all(f.start == date(2027, 1, 11) for f in psb_after)
        and all(f.number > 0 for f in psb_before + psb_after)
    )
    old = batch.results["delo-first"].facts
    new = batch.results["delo-next"].facts
    require(
        all(
            f.start is None
            and f.end == date(2026, 12, 31)
            and f.anchor.endswith("Стр. 271")
            for f in old
        )
        and all(
            f.start == date(2027, 1, 1)
            and f.end is None
            and f.anchor.endswith("Стр. 272")
            for f in new
        )
        and [(f.plan, f.condition, f.number) for f in old]
        == [(f.plan, f.condition, f.number) for f in new]
    )
    verify_cells(psb_before, psb_after, old, new)
    return dict(
        purpose="tuning",
        inputs=len(cases),
        documents=4,
        cells=dict(psb=len(psb_before) + len(psb_after), delo=len(old) + len(new)),
        automatic=0,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    print(json.dumps(run(parser.parse_args().directory)))
