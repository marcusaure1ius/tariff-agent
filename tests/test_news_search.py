"""Find a known article even when current filters would hide it."""

from datetime import date

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from test_news_archive import article

from app import exchange, main, store
from app import news_archive as archive

DAY = date(2026, 12, 15)
KEY = "Изменения в тарифах"


def publication(n, **extra):
    return article(
        n, **(dict(bank="sber", title=KEY, source="Сбер", date=DAY.isoformat()) | extra)
    )


def record(rows):
    with store.LOCK:
        s = store.load("news")
        s["news"] = rows
        store.commit(s)


def test_hidden_reasons_partition_exact_matches_before_pagination():
    rows = [publication(i) for i in range(81)] + [
        publication(81, bank="vtb", directions=["tax"], undated=True, topic="ignore"),
        publication(82, directions=["savings"], undated=True),
        publication(83, topic="ignore"),
        publication(84, undated=True),
        publication(85, date="2026-12-15T22:00:00+00:00"),
        publication(86, date="not a date"),
        publication(87, date="2026-12-14T21:00:00+00:00"),
        publication(88, title="Другой текст"),
    ]
    options = dict(
        size=40,
        q="  «ИЗМЕНЕНИЯ   В тарифах» ",
        bank="sber",
        product="rko",
        topic="main",
        start=DAY,
        end=DAY,
    )
    items = []
    after = ""
    while True:
        response = archive.select(iter(rows), context={}, after=after, **options)
        assert len(response["items"]) <= 40 and response["total"] == 82
        assert response["search"] == dict(
            beforeFilters=88,
            excluded=dict(bank=1, product=1, topic=1, undated=2, period=1),
        )
        items.extend(response["items"])
        after = response["more"]
        if not after:
            break
    assert len({r["id"] for r in items}) == 82
    assert items[-1]["id"] == "87" and all(n["matchedField"] == "title" for n in items)
    assert not any("matchedField" in item for item in rows)
    unfiltered = archive.select(iter(rows), q=KEY, size=100, topic="all")
    assert unfiltered["total"] == len(unfiltered["items"]) == 88
    assert not unfiltered["search"]["excluded"]


@pytest.mark.parametrize(
    ("field", "input_text", "text"),
    [
        ("source", "бизнес  новости", "Бизнес-новости"),
        ("title", "  Т-БАНК", "Т‑Банк изменил условия"),
        ("summary", "перевод с расчетного счета", "Перевод с расчётного счёта  "),
        ("meaning", "взнос за обслуживание", "Отменён взнос за обслуживание"),
        ("title", "СЧЁТ", "СЧЕТ"),
        ("summary", "1,5 %", "Комиссия 1,5\u00a0%"),
        ("summary", "[*]", "Сноска [*]"),
        ("title", "a+b", "A+B"),
        ("summary", "%", "Комиссия 15%"),
    ],
)
def test_literal_phrases_in_the_supported_fields(field, input_text, text):
    rows = [publication(1, **{field: text}), publication(2)]
    output = archive.select(rows, size=12, q=input_text)
    assert output["total"] == 1 and output["items"][0]["matchedField"] == field
    assert archive.select(rows, size=12, q=input_text, bank="other")["items"] == []


@pytest.mark.parametrize(
    "term",
    [".*", "(", "source", "реквизиты «карты»", "—", '"', "не встречалось", "1,5"],
)
def test_no_regex_and_empty_punctuation_does_not_select_everything(term):
    response = archive.select([publication(5, summary="15%")], size=2, q=term)
    assert not response["items"] and response["search"] == dict(
        beforeFilters=0, excluded={}
    )


def test_existing_contracts_are_preserved_without_a_query():
    row = publication(1)
    assert (
        archive.select([row], size=2)
        == archive.select([row], q="  ", size=2)
        == dict(items=[row], total=1, more=None, reset=False)
    )
    assert archive.matches(row, "main", {}, "rko", DAY, DAY)
    assert not archive.matches(row, "main", {"vtb"}, "rko", None, None)
    assert not archive.matches(row, "innovation", {}, "rko", None, None)
    assert archive.matches(
        row | dict(event="innovation"), "innovation", {}, "any", None, None
    )
    assert "q" not in exchange.FeedQuery().model_dump()


def test_web_and_data_api_search_before_the_first_result_without_changing_sources():
    rows = [publication(i, title="Особые условия") for i in range(125)] + [
        publication(149),
        publication(150, title="Другое", meaning=KEY),
        publication(151, title="Событие", summary=KEY, directions=["deposit"]),
    ]
    record(rows)
    response = main.news(q=KEY, product="rko", size=1, topic="main")
    assert response["total"] == 2 and response["search"] == dict(
        beforeFilters=3, excluded={"product": 1}
    )
    assert response["more"] and response["items"][0]["matchedField"] == "title"
    second = main.news(q=KEY, product="rko", size=1, after=response["more"])
    assert not second["more"] and second["items"][0]["matchedField"] == "meaning"
    result = exchange.stories(exchange.FeedQuery(q=KEY, limit=1, product="rko"))
    assert (
        result.total == 2
        and result.next_offset == 1
        and result.items[0].status == "signal"
    )
    assert exchange.stories(exchange.FeedQuery(q="—")).items == []
    assert not any("matchedField" in n for n in store.load("news")["news"])


def test_search_is_bounded_and_does_not_silently_change_story_or_legacy_views():
    with pytest.raises(ValidationError):
        exchange.FeedQuery(q="а" * 161)
    for args in ({}, {"story": "1", "size": 40}):
        with pytest.raises(HTTPException) as err:
            main.news(q=KEY, **args)
        assert err.value.status_code == 422


def test_moscow_date_boundary_has_the_same_meaning_for_web_and_data_api():
    data = [
        publication(1, date="2026-12-14T21:00:00Z"),
        publication(2, date="2026-12-15T21:00:00Z"),
        publication(3, undated=True),
        publication(4, duplicate=True),
    ]
    record(data)
    result = exchange.stories(exchange.FeedQuery(q=KEY, start=DAY, end=DAY))
    assert [r.id for r in result.items] == ["1"]
    page = main.news(q=KEY, start=DAY, end=DAY, size=10)
    assert [n["id"] for n in page["items"]] == ["1"]
    assert page["search"]["excluded"] == {"undated": 1, "period": 1}
