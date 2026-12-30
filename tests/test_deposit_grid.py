"""A complete rate card can be inspected without implying current income."""

from datetime import datetime, timedelta
from decimal import Decimal as D

import pytest
from test_placement_data import NOW, page, source

from app import deposit_grid as grid
from app import placement_data, placement_notices, placements, store
from app.savings import Scenario
from app.source_map import PLACEMENTS

CATALOG = """айДепозит
Онлайн депозит без пополнения и изъятия
Сумма
от 100 000 ₽
Срок
от 1 до 180 дней
Ставка
до 9,70% годовых"""
PROMO = """Свои в прибыли
Специальная ставка для новых клиентов УБРиР
Сумма
от 1 млн ₽
Срок
от 1 до 30 дней
Ставка
12,65% годовых"""
DETAIL = """«айДепозит» с открытием онлайн
от 100 000 ₽
от 1 до 180 дней
до 9,70% годовых
Условия депозита
Оформление
в интернет-банке
Пополнение
не предусмотрено
Изъятие
не предусмотрено
Выплата процентов
ежемесячно Доступно для юридических лиц
или в конце срока
Ставка по депозиту
Рассчитывается исходя из срока и суммы размещения
Срок депозита 100-500 тыс. ₽ 500 тыс. - 1 млн ₽ 1-10 млн ₽ 10-30 млн ₽ от 30 млн ₽
1-3 дня 8,00% 8,10% 8,20% 8,30% 8,40%
4-7 дней 9,00% 9,10% 9,20% 9,30% 9,70%
8-180 дней 8,50% 8,60% 8,70% 8,80% 8,90%
Ваши деньги застрахованы государством"""
BOOK = """не имеющее(-ий) открытый расчетный счет в Банке по состоянию на 30.11.2026.
открывших расчетный счет в Банке в период с 01.12.2026 по 30.12.2026 (включительно).
срок депозита – от 1 до 30 дней;
▪ валюта депозита – российский рубль;
▪ ставка – 12,65% годовых;
▪ минимальная сумма размещения – 1 000 000 рублей;
с даты поступления Акционного предложения – путем самостоятельного оформления заявки
Период проведения Акции: с 01.12.2026 по 15.01.2027 (включительно).
Акция не распространяется на Клиентов, в отношении которых введена любая из процедур, применяемых в деле о банкротстве."""


def material(url, body, now=NOW):
    kind = "book" if url == grid.PROMOTION else "page"
    at = now.isoformat()
    item = dict(
        id=store.uid(),
        date=at,
        url=url,
        hash=grid.PROMO_HASH if kind == "book" else "f" * 64,
        active=True,
    )
    m = placement_data.Material(
        "ubrr", ("deposit",), kind, item, dict(state="ok", url=url, at=at)
    )
    m.__dict__["blocks"] = {"Стр. 1" if kind == "book" else grid.SITE: body}
    return m


def dataset(now=NOW):
    return [
        material(PLACEMENTS["ubrr"]["deposit"], PROMO + "\n" + CATALOG, now),
        material(grid.DETAIL, DETAIL, now),
        material(grid.PROMOTION, BOOK, now),
    ]


def notice(files, now=NOW):
    return placement_notices.notice("ubrr", "deposit", files, now)


def test_catalogue_alone_supplies_no_rate_or_history_or_fabricated_promotion():
    s = store.defaults({})
    s["checks"]["ubrr"] = dict(attempts=[source("ubrr")])
    page(s, CATALOG, bank="ubrr")
    q = placements.Comparison(
        scenario=Scenario(product="deposit", start=NOW.date(), amount=1000000, days=3),
        banks=["ubrr"],
    )
    result = placements.comparison(s, q, NOW)
    assert not result["rows"] and not result["groups"] and not result["compared"]
    [x] = result["notices"]
    assert x["bank"] == "ubrr" and "До 9,70%" in x["summary"]
    assert not {"income", "rate", "rank", "grid", "campaign", "selection"}.intersection(
        x
    )
    assert len(x["proof"]) == 1 and x["proof"][0]["quote"] == CATALOG


@pytest.mark.parametrize(
    "amount,days,expected",
    [
        (100000, 1, "8.00"),
        ("499999.99", 3, "8.00"),
        ("500000.01", 4, "9.10"),
        (2400000, 7, "9.20"),
        (15000000, 8, "8.80"),
        (31000000, 180, "8.90"),
    ],
)
def test_exact_amount_and_term_index_only_in_the_full_table(amount, days, expected):
    n = notice(dataset())
    s = Scenario(product="deposit", start=NOW.date(), amount=amount, days=days)
    x = placements.public_terms("ubrr", "УБРиР", n, s)
    assert x["selection"]["annual"] == D(expected)
    assert "selection" not in n and "income" not in x and "rank" not in x
    assert len(x["grid"]["headers"]) == 5 and len(x["grid"]["rows"]) == 3
    assert all(p["quote"] in DETAIL for p in x["proof"][1:3])


@pytest.mark.parametrize("boundary", grid.BOUNDS[1:])
def test_intersecting_amount_bounds_show_both_neighbours_without_choosing_one(boundary):
    g = notice(dataset())["grid"]
    result = grid.selection(g, D(boundary), 4)
    i = grid.BOUNDS.index(boundary)
    assert result["row"] == 1 and result["adjacent"] == [i - 1, i]
    assert "границе" in result["note"] and "annual" not in result
    assert set(grid.selection(g, 99000, 15)) == {"note"}
    assert set(grid.selection(g, 120000, 181)) == {"note"}


@pytest.mark.parametrize(
    "before,after",
    [
        ("100-500", "100-600"),
        ("1-3 дня", "1-4 дня"),
        ("4-7 дней", "5-7 дней"),
        ("8-180 дней", "8-179 дней"),
        ("9,70%", "10,00%"),
        ("9,70%", "0%"),
        ("9,20% ", ""),
        ("9,20%", "9,20%*"),
        ("8,30%", "8,30% 8,30%"),
        ("9,10%", "0,00%"),
        ("Изъятие", "Досрочное снятие"),
        ("Ваши деньги", "[…]"),
        ("1-3 дня", "[…]\n1-3 дня"),
    ],
)
def test_bad_grid_keeps_catalogue_but_drops_its_numbers(before, after):
    main, detail, book = dataset()
    detail.__dict__["blocks"][grid.SITE] = DETAIL.replace(before, after, 1)
    x = notice([main, detail, book])
    assert "grid" not in x and "campaign" in x
    assert not any(p["url"] == grid.DETAIL for p in x["proof"])


@pytest.mark.parametrize(
    "issue",
    [
        "old",
        "duplicate",
        "redirect",
        "different",
        "region",
        "foreign",
        "future",
        "deferred",
    ],
)
def test_only_the_correct_detail_page_can_supply_the_grid(issue):
    files = dataset()
    detail = files[1]
    if issue == "old":
        detail.item["last"] = (NOW - timedelta(days=2)).isoformat()
    elif issue == "duplicate":
        files.append(dataset()[1])
    elif issue == "redirect":
        detail.item.update(source=detail.url, url=detail.url + "-retail")
    elif issue == "different":
        detail.attempt["url"] = detail.url + "?other"
    elif issue == "region":
        detail.item["region"] = "Казань"
    elif issue == "foreign":
        detail.bank = "alfa"
    elif issue == "future":
        detail.attempt["at"] = (NOW + timedelta(minutes=10)).isoformat()
    else:
        detail.attempt["deferredAt"] = NOW.isoformat()
    assert "grid" not in notice(files)


@pytest.mark.parametrize(
    "day,word",
    [
        ("2026-11-30", ""),
        ("2026-12-01", "можно"),
        ("2026-12-30", "можно"),
        ("2026-12-31", "завершён"),
        ("2027-01-15", "завершён"),
        ("2027-01-16", ""),
    ],
)
def test_cutoffs_for_new_participants_and_for_placement_are_distinct(day, word):
    now = datetime.fromisoformat(day).replace(tzinfo=store.TZ)
    x = notice(dataset(now), now)
    if word:
        assert word in x["campaign"] and "15 января" in x["campaign"]
        assert all(
            p["hash"] == grid.PROMO_HASH for p in x["proof"] if p["kind"] == "book"
        )
    else:
        assert "campaign" not in x
        assert all(p["kind"] == "page" for p in x["proof"])


def test_never_carry_promotion_forward_without_readable_matching_document():
    for what in ("missing", "signature", "new-price", "different-date", "ocr"):
        files = dataset()
        main, _, book = files
        if what == "missing":
            files.pop()
        elif what == "signature":
            book.item["hash"] = "a" * 64
        elif what == "new-price":
            main.blocks[grid.SITE] = main.blocks[grid.SITE].replace("12,65", "13,00")
        elif what == "different-date":
            book.blocks["Стр. 1"] = BOOK.replace("30.12", "31.12")
        else:
            book.item["ocr"] = True
        assert "campaign" not in notice(files)


@pytest.mark.parametrize("state", ["deferred", "error", "parse_error"])
def test_unavailable_annex_removes_only_that_annex_and_never_confirms_the_product(
    state,
):
    s = store.defaults({})
    s["checks"]["ubrr"] = dict(
        attempts=[
            source("ubrr"),
            dict(source("ubrr"), url=grid.PROMOTION, kind="file", state=state),
        ]
    )
    page(s, PROMO + "\n" + CATALOG, bank="ubrr")
    item = next(
        row
        for row in placement_data.coverage(s, at=NOW)["items"]
        if (row["bank"], row["product"]) == ("ubrr", "deposit")
    )
    assert item["status"] in {"partial", "waiting"}
    assert not item["comparable"] and not item["complete"] and not item["terms"]
    assert (
        item["notice"]
        and "campaign" not in item["notice"]
        and "grid" not in item["notice"]
    )
    assert len(item["notice"]["proof"]) == 1
    s["checks"]["ubrr"]["attempts"][0]["state"] = "error"
    item = next(
        row
        for row in placement_data.coverage(s, at=NOW)["items"]
        if (row["bank"], row["product"]) == ("ubrr", "deposit")
    )
    assert not item["notice"]
