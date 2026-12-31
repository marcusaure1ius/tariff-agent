"""A closed plan is context, not an offer to open an account."""

from copy import deepcopy

import pytest

from app import main, store
from app import reference_fees as fees
from app.capture_contract import identity

DAY = "2026-12-30"
STAMP = DAY + "T08:35:00+03:00"
BANK = "sovcom"


def layout():
    pages = {f"Стр. {i}": "Общие положения" for i in range(1, 60)}
    first = ["Пункт"] * 18
    first[0] = "Дата ввода в действие: 13.04.2026"
    first[8] = "План нельзя подключить с 03.02.2025 г."
    first[12] = (
        "2.1. Абонентская плата за ведение счетов Клиента составляет 12 456 рублей в год. Оплата производится на"
    )
    pages["Стр. 1"] = "\n".join(first)
    pages["Стр. 4"] = "Строка\n" * 23 + "12 456 рублей ежегодно"
    return pages


@pytest.fixture
def published(monkeypatch):
    pages = layout()
    monkeypatch.setattr(fees, "CLOSED_LAYOUT", fees.annual_layout(pages)[0])
    monkeypatch.setattr(store, "now", lambda: STAMP)
    monkeypatch.setattr(store, "pages", lambda _: pages)
    state = store.defaults({})
    link = fees.CLOSED_LINK
    key = "e" * 64
    rev = identity("revision.v1", BANK, link, "", "", key)
    cap = "c" * 64
    state["checks"][BANK] = dict(
        captureId=cap,
        date=STAMP,
        attempts=[dict(url=link, state="ok", channel="tariffs", region="", segment="")],
        files=[dict(url=link, id=cap, revision=rev, parent="")],
    )
    state["docs"] = [
        dict(
            url=link,
            bank=BANK,
            id="book1",
            hash=key,
            active=True,
            kind="pdf",
            capture=dict(revision=rev),
            rows=[],
            date=STAMP,
        )
    ]
    monkeypatch.setattr(main.snapshots, "read", lambda *_args, **_kw: state)
    return state, pages


def view(**opts):
    return main.compare(main.Compare(detail=True, **opts))


def test_closed_plan_uses_two_equal_annual_amounts_and_cannot_enter_comparison(
    published,
):
    state, pages = published
    before = deepcopy(state)
    result = view(region="Москва", segment="ИП")
    (fee,) = result["references"][BANK]["monthly"]
    assert not result["rows"] and not fee["comparable"] and not fee["start"]
    assert fee["closedSince"] == "2025-02-03" and fee["publishedStart"] == "2026-04-13"
    assert fee["kind"] == "closed" and fee["amount"] == 12456 and fee["unit"] == "₽/год"
    assert fee["loc"] == "Стр. 4" and fee["allowance"]["loc"] == "Стр. 1"
    assert "ежегодно" in fee["quote"] and "в год" in fee["allowance"]["quote"]
    assert "03.02.2025" in fee["exclusions"]["quote"]
    assert main.compare(main.Compare()) == []
    assert view(service="payment")["references"] == {}
    assert view(as_of="2026-12-29")["references"] == {}
    assert state == before
    for n in (1, 4):
        k = f"Стр. {n}"
        pages[k] = pages[k].replace("12 456", "19 900")
        out = view()
        assert out["rows"] == []
        if n == 1:
            assert BANK not in out["references"]
        else:
            assert out["references"][BANK]["monthly"][0]["amount"] == 19900


@pytest.mark.parametrize(
    "reason",
    [
        "first",
        "table",
        "caption",
        "deleted",
        "mixed",
        "unit",
        "period",
        "date",
        "other",
        "failed",
        "stamp",
        "parent",
        "attempt",
        "bad",
        "unknown",
        "outside",
    ],
)
def test_wrong_period_or_ineligible_source_suppresses_reference(published, reason):
    state, pages = published
    doc = state["docs"][0]
    check = state["checks"][BANK]
    if reason == "first":
        del pages["Стр. 1"]
    if reason == "table":
        del pages["Стр. 4"]
    if reason == "caption":
        pages["Стр. 1"] = pages["Стр. 1"].replace("нельзя", "можно")
    if reason == "deleted":
        del pages["Стр. 59"]
    if reason == "mixed":
        pages["Стр. 59"] += "\nСрок изменён"
    if reason == "unit":
        pages["Стр. 4"] = pages["Стр. 4"].replace("ежегодно", "ежемесячно")
    if reason == "period":
        pages["Стр. 1"] = pages["Стр. 1"].replace("в год", "в месяц")
    if reason == "date":
        pages["Стр. 1"] = pages["Стр. 1"].replace("13.04.2026", "01.01.2027")
    if reason == "other":
        doc["bank"] = "fora"
    if reason == "failed":
        check["attempts"][0]["state"] = "error"
    if reason == "stamp":
        check["date"] = "2026-12-29T10:00:00+03:00"
    if reason == "parent":
        check["files"][0]["parent"] = "other"
    if reason == "attempt":
        check["files"][0]["id"] = "e" * 64
    if reason == "bad":
        doc["hash"] = "a" * 64
    if reason == "unknown":
        doc["start"] = "2026-12-30"
    if reason == "outside":
        doc["region"] = "Москва"
    assert BANK not in view()["references"]
