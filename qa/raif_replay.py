"""Test the pinned bank register and both public PDFs offline.

Store the temporary originals in a disposable directory. No network, login,
active database, account, real service or changes to acceptance receipts.
"""

import argparse
import hashlib
import json
import tempfile
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from app import (
    deposit_answers,
    fingerprints,
    official_pages,
    placements,
    raif_deposits,
    store,
)
from app.capture_contract import identity
from app.documents import read_file
from app.raif_register import REGISTER, RULES, TIMES
from app.savings import Scenario
from qa import editions

INDEX_ORIGINAL = "45fa4dfb9b849e1f0f420bfa7fd1e51da46715ffd82a65c6c0b2947f5de4b875"
AT = datetime.fromisoformat("2026-12-31T02:32:13+03:00")


def require(condition):
    if not condition:
        raise ValueError(
            "Проверьте контрольную копию депозитных условий и время подачи заявок"
        )


def add_pdf(state, role, url, data, at):
    key = hashlib.sha256(data).hexdigest()
    kind, body = read_file(data)
    require(kind == "pdf")
    receipt = dict(
        id=role,
        url=url,
        observed=at,
        revision=identity("revision.v1", "raif", url, "", "", key),
    )
    item = dict(
        id=store.uid(),
        kind=kind,
        url=url,
        hash=key,
        bank="raif",
        date=at,
        capture=receipt,
        rows=[],
        active=True,
        title="Формы банка",
    )
    (store.ROOT / "files").mkdir(exist_ok=True)
    store.save_text(key, body)
    (store.ROOT / "files" / (key + ".pdf")).write_bytes(data)
    fingerprints.describe(item, fingerprints.manifest(store.ROOT, item, body, data))
    state["docs"].append(item)
    return receipt


def fixture(folder):
    used = set(json.loads(Path(__file__).with_name("tuning_digests.json").read_text()))
    require(INDEX_ORIGINAL in used and raif_deposits.INDEX in used)
    raw = editions.original(folder, INDEX_ORIGINAL)
    page = official_pages.sample(
        raw.decode(), dict(url=REGISTER, kind="page"), REGISTER
    )
    require(page and page["hash"] == raif_deposits.INDEX)
    state = store.defaults({})
    role = store.uid()
    stamp = AT.isoformat()
    refs = official_pages.merge(state, "raif", [page], stamp, role)
    files = []
    for url, (key, text) in raif_deposits.DOCUMENTS.items():
        require(key in used and text in used)
        files.append(add_pdf(state, role, url, editions.original(folder, key), stamp))
    state["checks"]["raif"] = dict(
        key="raif",
        date=stamp,
        captureId=role,
        files=files,
        pageIds=refs,
        attempts=[
            dict(
                url=url,
                kind="page" if url == REGISTER else "file",
                at=stamp,
                channel="tariffs",
                state="ok",
            )
            for url in (RULES, TIMES, REGISTER)
        ],
    )
    return state


def compare(state):
    scenario = Scenario(product="deposit", start=AT.date(), amount=3000000, days=30)
    report = placements.comparison(
        state, placements.Comparison(scenario=scenario, banks=["raif"]), AT
    )
    require(not report["rows"] and not report["groups"] and not report["compared"])
    return report["notices"]


def run(folder):
    with tempfile.TemporaryDirectory() as root, patch.object(store, "ROOT", Path(root)):
        state = fixture(folder)
        (notice,) = compare(state)
        require({row["url"] for row in notice["proof"]} == {REGISTER, TIMES, RULES})
        groups = notice["submissionTimes"]
        hours = {
            name: (row["paper"], row["digital"])
            for row in groups
            for name in row["cities"]
        }
        require(len(hours) == 46 and len(groups) == 7)
        for city, paper, digital in (
            ("Москва", "14:00", "18:00"),
            ("Калининград", "13:00", "17:00"),
            ("Екатеринбург", "16:00", "20:00"),
            ("Омск", "17:00", "21:00"),
            ("Красноярск", "18:00", "22:00"),
            ("Иркутск", "19:00", "22:00"),
            ("Самара", "15:00", "19:00"),
        ):
            require(hours[city] == (paper, digital))
        for city, (paper, digital) in hours.items():
            q = f"До скольки подать заявку на депозит в Райфе? Город {city}"
            answer, ref = deposit_answers.answer(state, "raif", q, AT)
            require(ref and ref["url"] == TIMES and ref["loc"] == "Стр. 1")
            require(
                city in answer
                and f"На бумаге до {paper}, через Банк-Клиент до {digital}" in answer
            )
        for i in range(3):
            test = deepcopy(state)
            test["checks"]["raif"]["attempts"][i]["state"] = "error"
            result = compare(test)
            require(deposit_answers.answer(test, "raif", q, AT)[1] is None)
            if i == 1:
                require(len(result) == 1 and "submissionTimes" not in result[0])
            else:
                require(not result)
        for book in state["docs"]:
            file = store.ROOT / "files" / (book["hash"] + ".pdf")
            data = file.read_bytes()
            file.write_bytes(data[:-1])
            require(not any(r.get("submissionTimes") for r in compare(state)))
            file.write_bytes(data)
        require(compare(state) == [notice])
    return dict(
        scope="offline",
        eligible=False,
        publications=3,
        cities=len(hours),
        cityQuestions=len(hours),
        verifiedColumns=len(groups),
        failuresChecked=5,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    print(json.dumps(run(parser.parse_args().folder), ensure_ascii=False))
