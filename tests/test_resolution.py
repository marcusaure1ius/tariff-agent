"""An announcement, a verified web table and two books must never yield three prices."""

from datetime import date
from itertools import permutations

import pytest

from app import main, market, resolution, store

ROOT = "https://alfabank.ru/sme/tariffs/"
OFFERS = {
    "old": ("2027-01-01", "2", "book.pdf"),
    "page": ("2027-01-10", "1,5", "price#table-1"),
    "future": ("2027-01-20", "1,5", "future.pdf"),
}


def confirm(name, *, record=None, region="Москва", plan="Старт", end="", segment="ИП"):
    day, value, path = record or OFFERS[name]
    txt = f"Тарифный пакет «{plan}»\nДействует с {day}\nПереводы физическим лицам {value} %"
    where = "Стр. 1" if path.endswith(".pdf") else "Таблица 2"
    result = store.ingest(
        "alfa",
        ROOT + path,
        txt.encode() + path.encode(),
        "Тарифы",
        text={where: txt},
        profile=dict(region=region, segment=segment, end=end),
    )
    if result != "Без изменений":
        d = store.load()["docs"][0]
        [row] = d["rows"]
        if not row["approved"]:
            store.approve(d["id"], row["id"], {})
    return result


@pytest.mark.parametrize("order", list(permutations(OFFERS)))
def test_late_arrivals_and_duplicates_always_have_one_transition(order):
    for name in order:
        confirm(name)
    for name in reversed(order):
        assert confirm(name) == "Без изменений"
    state = store.load()
    [a] = main.tariffs(as_of=date(2027, 1, 19))
    assert (a["sourceType"], a["amount"]) == ("book", 2)
    [other] = a["alternatives"]
    assert other["source"] == ROOT + "price#table-1" and "1,5 %" in other["quote"]
    assert other["doc"] != a["doc"] and a["selectionReason"]
    [b] = main.compare(
        main.Compare(as_of=date(2027, 1, 20), region="Москва", plan="Старт")
    )
    assert (b["amount"], b["source"], b["delta"]) == (1.5, ROOT + "future.pdf", 0)
    assert not b.get("alternatives")
    [event] = main.history(state)
    assert (event["before"], event["amount"], event["start"]) == (2, 1.5, "2027-01-20")
    assert event["beforeQuote"] == a["quote"] and event["previous"] == a["doc"]
    assert event["doc"] == b["doc"] and event["eventKey"]
    assert main.tariffs(as_of=date(2026, 12, 31)) == []


def test_equal_authority_conflict_stays_out_of_prices_even_if_a_page_exists():
    confirm("old")
    confirm("page")
    confirm("other", record=("2027-01-01", "1,75", "other.pdf"))
    state = store.load()
    missing, questions = resolution.view(state, "2027-01-19")
    assert not missing and not state["history"]
    [question] = questions
    assert len(question["options"]) == 2 and all(
        x["quote"] for x in question["options"]
    )
    assert not main.tariffs(as_of=date(2027, 1, 19))
    assert not main.compare(main.Compare(as_of=date(2027, 1, 19)))
    confirm("future")
    [row], resolved = resolution.view(store.load(), "2027-01-20")
    assert not resolved and row["amount"] == 1.5


def test_fresh_page_cannot_displace_unreachable_book_but_can_follow_expiry():
    confirm("old", end="2027-01-17")
    confirm("page")
    market.save_check(
        "alfa",
        dict(
            count=0,
            failed=[ROOT + "book.pdf"],
            logs=[[ROOT + "book.pdf", "Ошибка соединения"]],
            date="2027-01-13T12:00:00+03:00",
        ),
    )
    [old] = main.tariffs(as_of=date(2027, 1, 17))
    assert old["amount"] == 2 and old["warning"]["status"] == "error"
    [page] = main.tariffs(as_of=date(2027, 1, 18))
    assert page["amount"] == 1.5 and page["sourceType"] == "page"
    assert store.load()["history"][0]["start"] == "2027-01-18"


def test_different_scopes_never_override_another_offer():
    confirm("old")
    confirm("page", plan="Максимум")
    confirm("page", region="Казань")
    confirm("page", segment="ЮЛ")
    rows = main.tariffs(as_of=date(2027, 1, 19))
    assert len(rows) == 4 and not any("alternatives" in row for row in rows)
    assert not store.load()["history"]


def test_press_never_supplies_a_rate_even_with_manual_approval():
    with pytest.raises(ValueError, match="Новость"):
        confirm("other", record=("2027-01-01", "1,75", "news/notice.pdf"))
    assert not store.active_rows(store.load(), "2027-01-15")


@pytest.mark.parametrize(
    "day,amount,charge", [("2027-01-19", 2, "200.00"), ("2027-01-20", 1.5, "150.00")]
)
def test_api_calculation_and_agent_use_the_same_dated_rate(day, amount, charge):
    from app import assistant, terms

    for name in OFFERS:
        confirm(name)
    [row] = main.compare(main.Compare(as_of=day, service="person", volume=10000))
    assert row["chargeRUB"] == charge
    [reply] = assistant.fallback(
        "Комиссия за перевод физическому лицу на " + day, store.load()
    )["rows"]
    assert row["id"] == reply["id"] and reply["amount"] == amount
    assert terms.charge_for(dict(row, limit=50000), 10000) is None
    assert terms.charge_for(dict(row, period="месяц"), 10000) is None
    assert (
        terms.charge_for(dict(row, exception="Только первые два месяца"), 10000) is None
    )
