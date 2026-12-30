"""Use a synthetic layout in CI. The test deployment checks the full original."""

from copy import deepcopy

import pytest

from app import (
    change_notes,
    exchange,
    reading,
    recheck,
    regions,
    store,
    terms,
    verification,
)
from app import city_packages as city


@pytest.fixture
def book(monkeypatch):
    pages = {
        city.page(1): (
            "Учебный пример\nТАРИФНАЯ КНИГА\nдля юридических лиц\n"
            "и индивидуальных предпринимателей\nАО «Райффайзенбанк»\n"
            "Договоры\nВступает в силу 01 ноября 2026 г."
        )
    }
    for part, first in ((1, 5), (2, 9)):
        root = f"1.{part}."
        cities = (
            "Москва, города, относящиеся к Московской области (Видное, Видное), Санкт-Петербург, а также Клиентов"
            if part == 1
            else "Казань, Омск, заключивших Договор"
        )
        fees = (
            "7 600 руб. 2 800 руб. 0 руб."
            if part == 1
            else "5 200 руб. 1 600 руб. 0 руб."
        )
        rules = {
            i: ["Строка " + str(n) for n in range(50)] for i in range(first, first + 4)
        }
        rules[first][0:5] = [
            f"I.{part}. Обслуживание в городах: {cities} с 6 апреля 2022 г.",
            "№",
            "Пакет",
            city.HEADER,
            root + "1. " + city.TITLE + " " + fees,
        ]
        if part == 1:
            rules[first + 1][10] = "310 платежей 65 платежей Не применимо"
            rules[first + 1][16] = "26 руб. 0 руб."
        else:
            rules[first][39] = "330 платежей 130 платежей Без лимита"
            rules[first + 1][4] = "26 руб. 50 руб. 0 руб."
        for i, lines in rules.items():
            pages[city.page(i)] = "\n".join(lines)
    monkeypatch.setattr(city, "FROZEN", city.template(pages))
    return pages


def read(book, **changes):
    state = store.defaults({})
    rows = reading.enrich("raif", book, [], profile=changes.get("profile"))
    doc = dict(
        id="book",
        bank="raif",
        kind="pdf",
        title="Пример",
        plan="",
        hash="a" * 64,
        start="2026-11-01",
        date="2026-10-20",
        active=True,
        url="https://www.raiffeisen.ru/static/common/business/tariff_book.pdf",
        capture=dict(id="proof"),
        rows=rows,
        profile={},
    )
    doc.update(changes)
    state["docs"].append(doc)
    store.prepare_rows(state, doc, rows)
    return state, doc


def test_clauses_are_scoped_to_each_city_and_basis(book):
    s, d = read(book)
    assert verification.approve_verified(s, d, book) == 25
    assert not s["history"]
    rates = terms.projection(s, "2026-11-01")
    assert len(rates) == 25
    assert set(x["region"] for x in rates) == {
        "Москва",
        "Видное",
        "Санкт-Петербург",
        "Казань",
        "Омск",
    }
    assert not terms.projection(s, "2026-10-31")
    assert len(regions.zones(rates)) == 9
    data = {(r["region"], r["service"], r["plan"]): r for r in rates}
    for name, fee, limit, price in [("Видное", 2800, 65, 26), ("Омск", 1600, 130, 50)]:
        r = data[name, "monthly", "Оптимум"]
        assert r["amount"] == fee and "regional_section" in r["proof"]["checked"]
        assert r["footnotes"][0]["quote"] in book[r["footnotes"][0]["loc"]]
        assert not terms.comparable(r, r)
        p = data[name, "payment", "Оптимум"]
        assert p["amount"] == price and p["limit"] == limit
        assert p["supplements"][0]["quote"] in book[p["supplements"][0]["loc"]]
        assert not terms.charge_for(p, 500)
        assert exchange.conditions(p)["limit"] == limit
        assert exchange.conditions(p)["supplements"][0] == p["supplements"][0]
        assert data[name, "monthly", "Суперноль"]["amount"] == 0
        assert (name, "payment", "Суперноль") not in data
        assert (
            "полный месяц"
            in change_notes.implication(dict(r, before=100))[0].casefold()
        )
    assert verification.approve_verified(s, d, book) == 0


def test_price_change_supported_but_a_note_or_scope_change_is_not(book):
    book[city.page(5)] = book[city.page(5)].replace("2 800 руб.", "3 800 руб.")
    s, d = read(book, profile={"region": "Видное"})
    assert verification.approve_verified(s, d, book) == 5
    assert any(r["amount"] == 3800 and r["approved"] for r in d["rows"])
    assert not list(city.packages(book, {"region": "Архангельск"}))
    moved = dict(book)
    moved[city.page(9)] = moved[city.page(9)].replace(
        city.HEADER, "«ОПТИМУМ» «МАКСИМУМ» «СУПЕРНОЛЬ»"
    )
    assert not list(city.packages(moved))
    for n in (1, 5, 7, 9, 11, 12):
        altered = dict(book)
        altered[city.page(n)] += "\nНовые условия"
        assert not list(city.packages(altered))


@pytest.mark.parametrize(
    "changes",
    [
        {"ocr": {"Стр. 7": {"status": "read"}}},
        {"kind": "txt"},
        {"bank": "wb"},
        {"capture": None},
        {"url": "https://example.org/book.pdf"},
        {"start": "2026-11-25"},
        {"end": "2026-12-31"},
        {"profile": {"segment": "ИП"}},
        {"profile": {"region": "Россия"}},
    ],
)
def test_origin_date_and_unlisted_profiles_fail_closed(book, changes):
    s, d = read(book, **changes)
    assert verification.approve_verified(s, d, book) == 0


@pytest.mark.parametrize(
    "key,value",
    [
        ("region", "Казань"),
        ("amount", 2800),
        ("plan", "Оптимум"),
        ("method", "vision"),
        ("service", "opening"),
        ("exception", ""),
        ("limit", 1),
        ("variant", "Стандарт"),
        ("supplements", ["оценка"]),
        ("footnotes", []),
        ("packagePrice", {}),
    ],
)
def test_never_certify_moved_amount_or_injected_condition(book, key, value):
    s, d = read(book)
    selected = d["rows"][0]
    selected[key] = value
    assert verification.approve_verified(s, d, book, [selected]) == 0
    assert not selected["approved"]


def test_city_expansion_respects_previous_rejection(book):
    s, d = read(book)
    old = deepcopy(d["rows"][0])
    old.update(
        plan="Максимум · Москва",
        status="rejected",
        region="",
        quote=old["quote"] + "\nпрежний разбор",
    )
    d["rows"] = [old]
    fresh = list(city.packages(book))
    selected = recheck.merge(s, d, fresh)
    assert old in d["rows"] and not old["approved"]
    assert not any(r["loc"] == "Стр. 5" and r["plan"] == "Максимум" for r in selected)
    assert any(r["loc"] == "Стр. 9" and r["plan"] == "Максимум" for r in selected)
