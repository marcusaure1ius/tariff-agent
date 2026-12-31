"""Offline replay of two public inputs in one simulated visit, never an accuracy score."""

import argparse
import json
import tempfile
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from app import bspb_deposits, official_pages, placements, store
from app.bspb_rules import DEPOSIT_ROW, DEPOSITS, REGISTER, REGISTRY_ROW
from app.savings import Scenario
from qa import editions
from qa.placement_public import add_pdf

INDEX = "75ef06dada368a066f06fe55e60416fb9b3ac7cf797c79815af7c25d6bbf7551"
PAGE = "466b9e05072456f3a0ad75cbb23b5ba4314819f5a034215b289c93400bd85f47"
AT = datetime.fromisoformat("2026-12-31T03:10:41+03:00")
DIRECTIONS = ("deposit", "overnight")


def require(ok):
    if not ok:
        raise ValueError("Проверьте копии реестра БСПБ и приложения 2")


def fixture(index, files):
    used = set(json.loads(Path(__file__).with_name("tuning_digests.json").read_text()))
    require({INDEX, PAGE, *bspb_deposits.DOCUMENT} <= used)
    raw = editions.original(index, INDEX)
    page = official_pages.sample(
        raw.decode(), dict(url=REGISTER, kind="terms"), REGISTER
    )
    require(page and page["hash"] == PAGE)
    require(page["text"].splitlines()[:2] == [REGISTRY_ROW, DEPOSIT_ROW])
    state = store.defaults({})
    role = store.uid()
    stamp = AT.isoformat()
    refs = official_pages.merge(state, "bspb", [page], stamp, role)
    pdf = editions.original(files, bspb_deposits.DOCUMENT[0])
    file = add_pdf(state, "bspb", role, DEPOSITS, pdf, stamp)
    state["checks"]["bspb"] = dict(
        key="bspb",
        date=stamp,
        captureId=role,
        files=[file],
        pageIds=refs,
        attempts=[
            dict(
                url=url,
                kind=kind,
                at=stamp,
                channel="tariffs",
                state="ok",
            )
            for url, kind in ((REGISTER, "terms"), (DEPOSITS, "file"))
        ],
    )
    return state


def read(state, product, at=AT):
    scenario = Scenario(
        product=product,
        start=at.date(),
        amount=3000000,
        days=30 if product == "deposit" else 1,
    )
    result = placements.comparison(
        state, placements.Comparison(scenario=scenario, banks=["bspb"]), at
    )
    require(not result["rows"] and not result["groups"] and not result["compared"])
    return result["notices"]


def run(index, files):
    with tempfile.TemporaryDirectory() as root, patch.object(store, "ROOT", Path(root)):
        state = fixture(index, files)
        proof = {}
        for product in DIRECTIONS:
            (notice,) = read(state, product)
            require(notice["program"] == "bspb-" + product)
            require({row["url"] for row in notice["proof"]} == {REGISTER, DEPOSITS})
            proof[product] = len(notice["proof"])
            require(
                "01.06.2025" in notice["editionNote"]
                and "07.07.2026" in notice["editionNote"]
            )
            body = " ".join(x["quote"] for x in notice["proof"])
            if product == "deposit":
                require("365 или 366" in body and "18.00" not in body)
            else:
                require(
                    all(
                        x in body
                        for x in ("14.00", "18.00", "100 000", "0,00000001", "Невский")
                    )
                )
            require(not read(state, product, AT + timedelta(days=1)))
            for i in range(2):
                other = deepcopy(state)
                other["checks"]["bspb"]["attempts"][i]["state"] = "error"
                require(not read(other, product))
        (Path(root) / "files" / (bspb_deposits.DOCUMENT[0] + ".pdf")).write_bytes(
            b"damaged"
        )
        require(not any(read(state, product) for product in DIRECTIONS))
        return dict(proof=proof, compared=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("files", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.index, args.files)))
