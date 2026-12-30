"""Synthetic current and announced editions, including ambiguous thresholds."""

import hashlib
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app import (
    placement_data,
    placement_notices,
    placements,
    savings,
    store,
)
from app import psb_balance as psb
from app.capture_contract import identity
from app.source_map import PSB_DECEMBER as OLD
from app.source_map import PSB_JANUARY as NEW

NOW = datetime(2026, 12, 30, 11, tzinfo=store.TZ)
DOCUMENTS = [OLD, NEW]


def sheet(new):
    header = " | открытого до 28.12.2026 | открытого с 28.12.2026"
    if new:
        header += " до 11.01.2027 | открытого с 11.01.2027"
    rows = {
        "Абзац 11": "Накопительный счёт. Малый бизнес.",
        "Абзац 27": "Тарифы вводятся в действие с "
        + ("11 января 2027" if new else "28 декабря 2026")
        + " г.",
        "Таблица 5 · строка 1": "Особые условия",
    }
    for i, v in enumerate(
        [
            "Раздел",
            "Тарифы",
            "База",
            "Остаток",
            "60 дней | с 61-го дня",
            header + " | ",
        ],
        1,
    ):
        rows[psb.TABLE + str(i)] = v
    for i in range(4):
        cells = ["Диапазон " + str(i), "1% годовых", f"{i + 2},2% годовых"]
        if new:
            cells.append(f"{i + 4}% годовых")
        cells.append("проценты не начисляются" if i in (0, 3) else "2% годовых")
        rows[psb.TABLE + str(7 + i)] = " | ".join(cells)
    rows[psb.TABLE + "11"] = "Отдельные условия по ВЭД"
    return rows


def fake_digest(blocks):
    masked = blocks.copy()
    for i in range(7, 11):
        key = psb.TABLE + str(i)
        row = blocks[key].split(" | ")
        masked[key] = row[0] + " | #" * (len(row) - 1)
    return hashlib.sha256(
        json.dumps(masked, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


@pytest.fixture
def state(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    (tmp_path / "files").mkdir()
    docs = []
    pages = {}
    check = dict(date=NOW.isoformat(), captureId="sweep", files=[], attempts=[])
    for i, url in enumerate(DOCUMENTS):
        content = sheet(i)
        digest = hashlib.sha256(json.dumps(content).encode()).hexdigest()
        pages[digest] = content
        edition = psb.EDITIONS[url]
        assert fake_digest(content) != edition.layout
        monkeypatch.setitem(
            psb.EDITIONS, url, psb.Edition(edition.effective, fake_digest(content))
        )
        docs.append(
            dict(
                id="id" + str(i),
                bank="psb",
                url=url,
                kind="docx",
                hash=digest,
                capture={
                    "revision": identity("revision.v1", "psb", url, "", "", digest)
                },
                date=NOW.isoformat(),
                active=True,
                profile={},
                ocr={},
            )
        )
        blob = json.dumps(content).encode()
        (tmp_path / "files" / (digest + ".docx")).write_bytes(blob)
        psb.fingerprints.describe(
            docs[-1], psb.fingerprints.manifest(tmp_path, docs[-1], content, blob)
        )
        check["attempts"].append(dict(url=url, state="ok", channel="tariffs"))
        check["files"].append(
            dict(
                url=url,
                id="sweep",
                revision=identity("revision.v1", "psb", url, "", "", digest),
                parent=psb.ROOT + "?tab=dokumenty",
            )
        )
    monkeypatch.setattr(store, "pages", lambda d: pages[d["hash"]])
    return dict(checks={"psb": check}, docs=docs)


def inspect(s, now=NOW):
    pool = placement_data.prepare(s, banks=["psb"], product="savings")
    return placement_notices.notice(
        "psb", "savings", pool.files, now, check=s["checks"]["psb"]
    )


def test_base_only_with_date_specific_evidence(state):
    n = inspect(state)
    assert len(n["proof"]) == 24
    first, second = n["balanceSheets"]
    assert first["effective"] == "2026-12-28" and second["effective"] == "2027-01-11"
    assert first["rows"][1] == dict(band="Диапазон 1", first=["1", "3.2"], later="2")
    assert second["rows"][1]["first"] == ["1", "3.2", "5"]
    assert len({v["hash"] for v in n["proof"]}) == 2
    for proof in n["proof"]:
        assert store.pages(proof)[proof["loc"]] == proof["quote"]
    assert first["rows"][-1]["later"] is None
    assert "income" not in n and "rank" not in n


@pytest.mark.parametrize(
    ("amount", "band"),
    [
        (9999, 0),
        ("10000.01", 1),
        (1300000, 1),
        ("1499999.99", 1),
        (1500001, 2),
        (10000001, 3),
    ],
)
def test_current_new_account_uses_last_opening_column_only(state, amount, band):
    query = placements.Comparison(
        scenario=savings.Scenario(
            product="savings", start=NOW.date(), amount=amount, days=80
        ),
        banks=["psb"],
    )
    data = placements.comparison(state, query, NOW)
    assert data["rows"] == [] and data["compared"] == 0 and data["groups"] == []
    assert data["notices"][0]["balanceSelection"] == dict(
        row=band, opening=f"{band + 2}.2", later="2" if band in (1, 2) else None
    )


@pytest.mark.parametrize("amount", [10000, 1500000, 10000000])
def test_no_guess_at_boundaries_or_on_promo(state, amount):
    sheet = inspect(state)["balanceSheets"][0]
    assert (
        "границе"
        in psb.select(sheet, SimpleNamespace(amount=amount, promo=False))["note"]
    )
    assert (
        "акция" in psb.select(sheet, SimpleNamespace(amount=100000, promo=True))["note"]
    )


def test_switch_by_effective_date_and_never_revert_to_expired_sheet(state):
    check = state["checks"]["psb"]
    then = datetime(2027, 1, 11, 0, 0, tzinfo=store.TZ)
    before = then - timedelta(minutes=1)
    check["date"] = before.isoformat()
    assert len(inspect(state, before)["balanceSheets"]) == 2
    (current,) = inspect(state, then)["balanceSheets"]
    assert current["effective"] == "2027-01-11"
    assert (
        psb.select(current, SimpleNamespace(amount=90000, promo=False))["opening"]
        == "5"
    )
    check["files"][1]["parseFailure"] = "unreadable"
    assert inspect(state, then) is None
    assert len(inspect(state, before)["balanceSheets"]) == 1


@pytest.mark.parametrize(
    "case",
    [
        "active",
        "hash",
        "parent",
        "capture",
        "parse",
        "missing",
        "retail",
        "blocked",
        "row",
        "date",
        "unknown",
        "duplicate",
        "scoped",
        "attempt",
        "ocr",
        "web",
        "deferred",
        "changed_note",
        "clipped",
    ],
)
def test_no_stale_ambiguous_or_unverified_conditions(state, case):
    doc = state["docs"][0]
    table = store.pages(doc)
    check = state["checks"]["psb"]
    first = check["files"][0]
    visit = check["attempts"][0]
    if case == "active":
        doc["active"] = False
    elif case == "hash":
        first["revision"] = "0" * 64
    elif case == "parent":
        first["parent"] = psb.ROOT + "?retail"
    elif case == "capture":
        first["id"] = "other"
    elif case == "parse":
        first["parseFailure"] = "unreadable"
    elif case == "missing":
        check.pop("captureId")
    elif case == "retail":
        table["Абзац 11"] = "Для физлиц"
    elif case == "blocked":
        visit["state"] = "error"
    elif case == "row":
        table[psb.TABLE + "7"] += " | 9% годовых"
    elif case == "date":
        table["Абзац 27"] = "Тарифы вводятся в действие с 1 декабря 2026 г."
    elif case == "unknown":
        table[psb.TABLE + "8"] = table[psb.TABLE + "8"].replace("3,2%", "от 5%")
    elif case == "duplicate":
        state["docs"].append(doc.copy())
    elif case == "scoped":
        doc["profile"] = {"region": "Москва"}
    elif case == "attempt":
        visit["at"] = (NOW - timedelta(days=2)).isoformat()
    elif case == "ocr":
        doc["ocr"] = {"something": {"status": "read"}}
    elif case == "web":
        doc["url"] = psb.ROOT
    elif case == "deferred":
        visit["state"] = "deferred"
    elif case == "changed_note":
        table["Примечание"] = "Дополнительное ограничение"
    elif case == "clipped":
        doc["clipped"] = True
    assert inspect(state) is None


def test_dynamic_apr_only_for_the_same_checked_layout(state):
    blocks = sheet(False)
    key = psb.TABLE + "8"
    blocks[key] = blocks[key].replace("3,2% годовых", "7,75% годовых")
    assert psb.parse(blocks, psb.EDITIONS[OLD])["rows"][1]["first"] == ["1", "7.75"]
    blocks[psb.TABLE + "6"] = blocks[psb.TABLE + "6"].replace("до 28", "с 28")
    with pytest.raises(ValueError):
        psb.parse(blocks, psb.EDITIONS[OLD])


@pytest.mark.parametrize(
    "failure", ["text", "source", "key", "file", "capture", "rejected"]
)
def test_edition_needs_both_verified_original_and_its_text_layer(state, failure):
    doc = state["docs"][0]
    path = store.ROOT / "files" / (doc["hash"] + ".docx")
    if failure == "text":
        key = psb.TABLE + "8"
        store.pages(doc)[key] = store.pages(doc)[key].replace("3,2%", "7,75%")
    elif failure == "source":
        path.write_bytes(b"replacement")
    elif failure == "key":
        doc["textKey"] = "wrong"
    elif failure == "file":
        path.rename(path.with_suffix(".hidden"))
    elif failure == "capture":
        doc["capture"]["revision"] = "x" * 64
    elif failure == "rejected":
        doc["rows"] = [{"status": "rejected"}]
    assert inspect(state) is None
