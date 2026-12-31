"""Synthetic bank layouts for strict, file-only candidate replays."""

import json
from copy import deepcopy
from datetime import date
from decimal import Decimal

import pytest
from test_balance_closure import doc as doc
from test_balance_closure import handbooks as handbooks
from test_edition_placements import original, primary
from test_editions import observation
from test_psb_balance import state as state

from app import account_editions, delo_balance, fingerprints, psb_balance, store
from qa import candidate, editions, quality


def capture(bank, folder, monkeypatch, kind, *, scans=None):
    rows = []
    for m in account_editions.PAIRS[bank]:
        if bank == "psb":
            number = list(account_editions.PAIRS[bank]).index(m)
            from test_psb_balance import sheet

            raw = json.dumps(sheet(number)).encode()
        else:
            key = delo_balance.JANUARY if rows else delo_balance.ANNOUNCED
            raw = (store.ROOT / "files" / (key + ".pdf")).read_bytes()
        rows.append(original(folder, "document", m, raw))
    monkeypatch.setattr(
        editions,
        "document",
        lambda raw: editions.Pages(kind, json.loads(raw), scans or {}),
    )
    return rows


def replay(folder, bank, head, *rest, product="savings"):
    return candidate.infer(
        observation(primary(head, *rest), bank, product), folder
    ).facts


def test_psb_two_tables_identified_by_actual_source_row_and_cohort(
    state, tmp_path, monkeypatch
):
    old, new = capture("psb", tmp_path, monkeypatch, "docx")
    original_root = store.ROOT
    monkeypatch.setattr(store, "ROOT", tmp_path / "never-create")
    files = set(tmp_path.iterdir())
    a = replay(tmp_path, "psb", old, new)
    b = replay(tmp_path, "psb", new, old)
    assert not store.ROOT.exists() and set(tmp_path.iterdir()) == files
    assert (original_root / "files").exists()
    assert a == replay(tmp_path, "psb", old) and b == replay(tmp_path, "psb", new)
    assert len(a) == 10 and len(b) == 14
    assert all(
        f.unit == "% годовых" and not f.auto and f.number > 0 and f.end is None
        for f in a + b
    )
    assert all(
        f.start == date(2026, 12, 28) and f.anchor.startswith(old.digest[:12])
        for f in a
    )
    assert all(
        f.start == date(2027, 1, 11) and f.anchor.startswith(new.digest[:12]) for f in b
    )
    assert len({f.mapping() for f in a + b}) == 24
    spot = [f for f in b if f.anchor.endswith("строка 8")]
    assert [f.number for f in spot] == [1, Decimal("3.2"), 5, 2]
    assert "открытого с 11.01.2027" in spot[2].condition
    assert "с 61-го дня" in spot[-1].condition and "Диапазон 1" in spot[-1].condition
    assert all(
        "с 61-го дня" not in f.condition for f in b if f.anchor.endswith("строка 7")
    )
    pair = quality.Observation(
        bank="psb",
        product="savings",
        kind="pair",
        id="test",
        materials=[primary(old), primary(new)],
    )
    assert not candidate.infer(pair, tmp_path).changes


def test_delo_single_primary_only_and_no_silent_completion_from_local_storage(
    handbooks, tmp_path, monkeypatch
):
    old, new = capture("delo", tmp_path, monkeypatch, "pdf")
    monkeypatch.setattr(store, "ROOT", tmp_path / "never-create")
    a = replay(tmp_path, "delo", old)
    assert a == replay(tmp_path, "delo", old, new)
    assert not replay(tmp_path, "delo", new)
    b = replay(tmp_path, "delo", new, old)
    assert not replay(tmp_path, "delo", new)
    assert len(a) == len(b) == 12 and not store.ROOT.exists()
    assert all(
        f.start is None
        and f.end == date(2026, 12, 31)
        and f.anchor == old.digest[:12] + " · Стр. 271"
        for f in a
    )
    assert all(
        f.start == date(2027, 1, 1)
        and f.end is None
        and f.anchor == new.digest[:12] + " · Стр. 272"
        for f in b
    )
    assert not any(f.auto for f in a + b)
    assert [f.number for f in b if "ДелоПро" in f.plan] == [
        0,
        Decimal("4.2"),
        7,
        Decimal("9.5"),
    ]
    assert all("09.03.2026" in f.condition for f in b)
    assert sum(f.number == 0 for f in b) == 3
    assert all("Свыше 50 млн ₽" in f.condition for f in b if f.number >= 9)
    assert len({f.mapping() for f in a + b}) == 24


@pytest.mark.parametrize("bank,kind", [("psb", "docx"), ("delo", "pdf")])
@pytest.mark.parametrize(
    "fault",
    [
        "swap",
        "wrong_url",
        "wrong_product",
        "stale_address",
        "wrong_format",
        "invalid_ocr",
        "loss",
        "index",
        "wrong_id",
        "changed",
        "duplicate",
    ],
)
def test_absent_evidence_is_not_a_prediction(
    bank, kind, fault, tmp_path, monkeypatch, request
):
    request.getfixturevalue("state" if bank == "psb" else "handbooks")
    old, new = capture(bank, tmp_path, monkeypatch, kind)
    if fault == "swap":
        new = new.model_copy(update=dict(digest=old.digest))
        assert not replay(tmp_path, bank, new)
        return
    if fault == "wrong_url":
        new = new.model_copy(update=dict(url="https://example.invalid/a.pdf"))
    if fault == "wrong_product":
        assert not replay(tmp_path, bank, new, old, product="tax")
        return
    if fault == "stale_address":
        new = new.model_copy(update=dict(url=new.url + "?v=2"))
    if fault == "wrong_format":
        monkeypatch.setattr(
            editions,
            "document",
            lambda raw: editions.Pages("xlsx", json.loads(raw), {}),
        )
    if fault == "invalid_ocr":
        monkeypatch.setattr(
            editions,
            "document",
            lambda raw: editions.Pages(
                kind, json.loads(raw), {"Стр. 1": {"status": "read"}}
            ),
        )
    if fault == "loss":
        (tmp_path / old.digest).unlink()
    if fault == "index":
        monkeypatch.setattr(fingerprints, "matches_manifest", lambda *_: False)
    if fault == "wrong_id":
        prepare = editions.placement_input

        def another(*args):
            m = prepare(*args)
            m.item["id"] = "a" * 64
            return m

        monkeypatch.setattr(editions, "placement_input", another)
    if fault == "changed":
        (tmp_path / new.digest).write_bytes(b"changed")
    if fault == "duplicate":
        with pytest.raises(ValueError):
            primary(new, old, deepcopy(old))
        return
    if fault in ("loss", "changed"):
        with pytest.raises(editions.MissingInput):
            replay(tmp_path, bank, new, old)
        return
    assert not replay(tmp_path, bank, new, old)


def test_no_loan_of_psb_cashflow_metadata_or_other_input_between_cases(
    state, monkeypatch, tmp_path
):
    old, new = capture("psb", tmp_path, monkeypatch, "docx")
    path = tmp_path / new.digest
    raw = json.loads(path.read_bytes())
    raw["Абзац 27"] = "Тарифы вводятся в действие с 11 февраля 2027 г."
    wrong = original(tmp_path, "document", new.url, json.dumps(raw).encode())
    assert not replay(tmp_path, "psb", wrong, old)
    raw["Абзац 27"] = "Тарифы вводятся в действие с 11 января 2027 г."
    raw[psb_balance.TABLE + "9"] = raw[psb_balance.TABLE + "9"].replace(
        "годовых", "месячных"
    )
    wrong = original(tmp_path, "document", new.url, json.dumps(raw).encode())
    assert not replay(tmp_path, "psb", wrong, old)
    assert len(replay(tmp_path, "psb", new, old)) == 14
