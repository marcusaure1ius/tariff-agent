"""Published rows for business deposits do not determine the client's income."""

from datetime import timedelta

import pytest
from test_deposit_answers import local as local
from test_deposit_grid import CATALOG, DETAIL, PROMO, dataset
from test_placement_data import NOW, page, source

from app import agent_service, main, placements, research_plan, store
from app import deposit_answers as answers
from app import deposit_grid as grid
from app import research_tools as tools
from app.savings import Scenario

ASK = "Какая ставка по «айДепозиту» УБРиР на 750 тыс. ₽ на 30 дней?"
CAMPAIGN = "Какие условия у акции УБРиР «Свои в прибыли»?"


@pytest.fixture
def state():
    data = store.defaults({})
    data["checks"]["ubrr"] = dict(
        attempts=[source("ubrr"), dict(source("ubrr"), url=grid.DETAIL)]
    )
    page(data, PROMO + "\n" + CATALOG, bank="ubrr")
    detail = page(data, DETAIL, bank="ubrr")
    detail["source"] = detail["url"] = grid.DETAIL
    return data


@pytest.mark.parametrize(
    "amount,days,value",
    [
        ("100 тысяч рублей", 1, "8,00"),
        ("499 999,99 ₽", 2, "8,00"),
        ("500 000,01 ₽", 2, "8,10"),
        ("750 тыс. ₽", 30, "8,60"),
        ("0,75 млн", 30, "8,60"),
        ("1.2 млн руб.", 4, "9,20"),
        ("1 000 000,01 ₽", 4, "9,20"),
        ("7 миллионов рублей", 8, "8,70"),
        ("11 млн", 180, "8,80"),
        ("65 000 000 RUB", 12, "8,90"),
        ("2 млрд руб", 1, "8,40"),
    ],
)
def test_lookup_one_and_only_one_cell(state, amount, days, value):
    q = f"Айдепозит в УБРиР на {days} дн. для {amount}"
    assert tools.deposit_bank(q) == "ubrr"
    text, ref = answers.answer(state, "ubrr", q, NOW)
    assert ref and ref["url"] == grid.DETAIL and ref["date"] == NOW.date().isoformat()
    assert ref["page"] == state["official_pages"][1]["id"]
    assert text.count("%") == 1 and value + "% годовых" in text
    assert "Доход и дату возврата" in text and "МСК" in text and "акци" not in text


@pytest.mark.parametrize(
    "boundary,expected",
    [
        ("500 000 ₽", ["9,00", "9,10"]),
        ("1 миллион руб.", ["9,10", "9,20"]),
        ("10 млн", ["9,20", "9,30"]),
        ("30 млн", ["9,30", "9,70"]),
    ],
)
def test_two_values_on_touching_bounds_are_never_averaged_or_selected(
    state, boundary, expected
):
    q = f"УБРиР, ай-Депозит на 4 дня сумма {boundary}"
    text, ref = answers.answer(state, "ubrr", q, NOW)
    assert ref and "границе" in text and text.count("%") == 2
    assert all(x + "% годовых" in text for x in expected)


@pytest.mark.parametrize(
    "tail",
    [
        "на 30 дней",
        "на 30 дней на 99 999,99 ₽",
        "на 500 тысяч",
        "на 181 день на 2 млн",
        "на срок от 14 дней 1 млн",
        "на 1 млн или 2 млн на 30 дней",
        "2 млн на 15 и 30 дней",
        "около 500 тыс. на 15 дней",
        "на 19 дней 5 тыс. CHF",
        "на 20 дней 700 тыс долларов",
        "на 20 дней 700 тыс. франков",
        "на 20 дней 500 тыс. ¥",
        "на 20 дней под 4% на 500 тыс.",
        "на 20 дней на минус 1 млн",
        "на 30 дней на -1 млн",
        "на 30 дней 1 млн за прошлый месяц",
        "на 25 дней на 2 млн для физлица",
        "на 25 дней на 2 млн для розничного клиента",
        "2 млн 25 дней плюс новые условия",
        "на 25 дней на 2 млн с пополнением",
        "2 млн ставка с досрочным изъятием на 25 дней",
        "2 млн 25 дней и «другой»",
        "на 2 млн на 10 дней и сутки",
        "на 2 млн на 10 дней, сколько получу",
        "на 10 дней на 2 млн с акцией",
        "на 2 млн на 10 дней по условиям «Свои в прибыли»",
        "1 млн на сутки и на 20 дней",
        "на 12 месяцев, 2 млн",
        "на 2 млн на 12 дней 04.05.2026",
        "на 2 млн на 10 дней в январе",
        "на 2 млн на 10 дней завтра",
    ],
)
def test_no_quote_for_missing_ambiguous_or_unsupported_scenarios(state, tail):
    text, ref = answers.answer(state, "ubrr", "УБРиР, айДепозит " + tail, NOW)
    assert text and "%" not in text and "9,70" not in text
    if ref:
        assert "за пределы" in text


def test_only_the_named_product_and_the_original_table(state):
    for q in (
        "Ставка по депозиту УБРиР на 1 млн на 3 дня",
        "УБРиР, ставка по вкладу «Другой» на 1 млн 3 дня",
    ):
        text, ref = answers.answer(state, "ubrr", q, NOW)
        assert ref is None and "Уточните" in text and "%" not in text
    assert (
        tools.deposit_bank("Ставка по айдепозиту в UBRR на 100 тыс. на сутки") == "ubrr"
    )
    text, ref = answers.answer(
        state, "ubrr", "Ставка по айдепозиту в UBRR на 100 тыс. на сутки", NOW
    )
    assert "8,00%" in text and "1 день" in text and ref


@pytest.mark.parametrize(
    "q",
    [
        "УБРиР и Точка, ставка по айдепозиту на 2 млн на 20 дней",
        "В новостях УБРиР есть акция «Свои в прибыли»?",
        "Опубликовал ли УБРиР ставки по айдепозиту?",
        "Отслеживай ставки по айдепозиту УБРиР",
        "Какие изменения по «айДепозиту» на сайте УБРиР?",
        "Ставка овернайт и айдепозит УБРиР",
        "Какая ставка по айдепозиту без банка?",
        "Тарифный сборник УБРиР по айдепозиту",
    ],
)
def test_an_alert_news_or_more_than_one_bank_does_not_route_to_this_lookup(q):
    assert not tools.deposit_bank(q)


@pytest.mark.parametrize(
    "missing", ["catalog", "detail", "both", "late", "duplicate", "foreign"]
)
def test_conflicting_or_stale_proof_does_not_disclose_numbers(state, missing):
    visits = state["checks"]["ubrr"]["attempts"]
    if missing in ("catalog", "both"):
        visits[0]["state"] = "error"
    if missing in ("detail", "both"):
        visits[1]["state"] = "error"
    if missing == "foreign":
        state["official_pages"][1]["url"] = grid.DETAIL + "?wrong"
    if missing == "duplicate":
        state["official_pages"].append(dict(state["official_pages"][1], id=store.uid()))
    at = NOW + timedelta(days=1) if missing == "late" else NOW
    text, ref = answers.answer(state, "ubrr", ASK, at)
    assert not ref and "%" not in text and "8,60" not in text
    if missing == "detail":
        assert "Максимальная" in text


def test_validated_campaign_never_borrows_an_ordinary_rate(state, monkeypatch):
    assert tools.deposit_bank(CAMPAIGN) == "ubrr"
    text, ref = answers.answer(state, "ubrr", CAMPAIGN, NOW)
    assert not ref and "%" not in text

    def limited(data, bank, at):
        assert bank == "ubrr" and data is state
        return dict(notice=grid.notice(*dataset(at), at))

    monkeypatch.setattr(answers, "in_scope", limited)
    for day, cutoff in ((NOW, "можно"), (NOW + timedelta(days=2), "завершён")):
        text, ref = answers.answer(state, "ubrr", CAMPAIGN, day)
        assert (
            ref
            and ref["url"] == grid.PROMOTION
            and ref["loc"] == "Стр. 1"
            and "page" not in ref
        )
        assert (
            cutoff in text
            and "15 января" in text
            and "12,65%" in text
            and text.count("%") == 1
        )
    for q, day in (
        (CAMPAIGN, NOW + timedelta(days=18)),
        (CAMPAIGN + " на 1 млн на 3 дня", NOW),
        (CAMPAIGN + " для физлиц", NOW),
    ):
        text, ref = answers.answer(state, "ubrr", q, day)
        assert not ref and "%" not in text


def test_ask_and_background_cite_the_detail_without_position_or_income(state, local):
    local(state)
    result = main.ask(main.Query(text=ASK))
    assert (
        result["depositBank"] == "ubrr"
        and result["depositLookup"]
        and "8,60%" in result["text"]
        and "[1]" in result["text"]
    )
    assert result == agent_service.ask(agent_service.Question(text=ASK))
    plan = research_plan.prepare(research_plan.Request(question=ASK), None)
    assert plan["plan"] == ["placement", "coverage"]
    answer = tools.execute(tools.Read(tool="placement", question=ASK))
    assert (
        answer["depositLookup"] == "ubrr"
        and not answer["measurements"]
        and not answer["compared"]
    )
    [item] = answer["items"]
    assert item["url"] == grid.DETAIL and "8,60%" in item["text"]
    assert not item["comparable"] and all(
        item[k] is None for k in ("rate", "income", "rank")
    )
    report = research_plan.report([dict(answer, tool="placement")])
    assert report["sources"] == 1 and "ставку" in report["action"]


@pytest.mark.parametrize("change", ["normal", "early", "promo"])
def test_requested_scenario_beats_free_text_and_ignores_the_headline_maximum(
    state, local, change
):
    local(state)
    sc = Scenario(
        product="deposit",
        amount=2100000,
        days=5,
        start=NOW.date(),
        promo=change == "promo",
        early=NOW.date() + timedelta(days=1) if change == "early" else None,
    )
    q = placements.Comparison(scenario=sc, banks=["ubrr"])
    comparison = placements.comparison(state, q, NOW)
    [notice] = comparison["notices"]
    request = tools.Read(
        tool="placement", question=ASK, product="deposit", banks=["ubrr"], scenario=sc
    )
    answer = tools.execute(request)
    assert (
        not answer["compared"] and not answer["measurements"] and not comparison["rows"]
    )
    [item] = answer["items"]
    assert item["url"] == grid.DETAIL and "9,70%" not in item["text"]
    if change == "normal":
        assert "9,20%" in item["text"] and "8,60%" not in item["text"]
        assert notice["selection"]["column"] == 2
    else:
        assert "%" not in item["text"] and "annual" not in notice["selection"]
