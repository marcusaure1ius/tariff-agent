"""Published criteria in chat and research must never become priced offers."""

from datetime import datetime, timedelta

import pytest
from test_placement_data import NOW, page, snapshot_for_notices
from test_raif_deposits import directory as directory
from test_raif_deposits import state as state
from test_tochka_grid import source_text

from app import agent_service, main, placements, raif_deposits, research_plan
from app import deposit_answers as answers
from app import research_tools as tools
from app import tochka_grid as grid
from app.raif_register import TIMES
from app.savings import Scenario

QUERY = "Какая ставка у Точки по «Универсальному+» на 30 дней?"
DESK = "До скольки принимают заявки на депозит Райффайзенбанка в Иркутске?"
GRID = [
    dict(
        cities=[
            "Иркутск",
            "Миасс",
            "Томск",
            "Омск",
            "Анапа",
            "Санкт-Петербург",
            "Орел",
            "Череповец",
            "Железногорск",
        ],
        paper="15:30",
        digital="20:20",
    ),
    dict(
        cities=["Москва", "Калининград", "Нижний Новгород", "Ростов-на-Дону"],
        paper="10:30",
        digital="18:10",
    ),
]


@pytest.fixture
def table(monkeypatch):
    s = snapshot_for_notices()
    page(s, source_text(monkeypatch), bank="tochka")
    return s


@pytest.fixture
def office(monkeypatch, state):
    monkeypatch.setattr(raif_deposits, "clock_table", lambda _: GRID)
    return state


@pytest.fixture
def local(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz) if tz else NOW

    monkeypatch.setattr(tools, "datetime", Clock)
    monkeypatch.setattr(placements, "datetime", Clock)

    def reject(*args, **kwargs):
        pytest.fail("A direct question cannot require a remote model or dashboard")

    monkeypatch.setattr(main.model_settings, "active", reject)
    monkeypatch.setattr(main.snapshots, "dashboard", reject)
    monkeypatch.setattr(main.assistant, "ask", reject)
    monkeypatch.delenv("RADAR_AGENT_URL", raising=False)

    def setup(data):
        def read(*args, **kwargs):
            assert args == tools.PLACEMENT_KEYS and not set(args) & {
                "accounts",
                "preferences",
                "notifications",
            }
            return data

        monkeypatch.setattr(tools.snapshots, "read", read)

    return setup


@pytest.mark.parametrize(
    "city,word,paper,app",
    [
        ("Миассе", "Миасс", "15:30", "20:20"),
        ("Омск", "Омск", "15:30", "20:20"),
        ("Томск", "Томск", "15:30", "20:20"),
        ("Москве", "Москва", "10:30", "18:10"),
        ("Анапе", "Анапа", "15:30", "20:20"),
        ("Орле", "Орел", "15:30", "20:20"),
        ("Орёл", "Орел", "15:30", "20:20"),
        ("Калининграде", "Калининград", "10:30", "18:10"),
        ("Череповце", "Череповец", "15:30", "20:20"),
        ("Нижнем Новгороде", "Нижний Новгород", "10:30", "18:10"),
        ("Ростове-на-Дону", "Ростов-на-Дону", "10:30", "18:10"),
        ("Санкт Петербурге", "Санкт-Петербург", "15:30", "20:20"),
        ("СПб", "Санкт-Петербург", "15:30", "20:20"),
        ("Железногорске", "Железногорск", "15:30", "20:20"),
    ],
)
def test_city_must_be_in_verified_annex_and_use_its_own_two_columns(
    office, city, word, paper, app
):
    q = DESK.replace("Иркутске", city)
    text, ref = answers.answer(office, "raif", q, NOW)
    assert ref and ref["url"] == TIMES and ref["loc"] == "Стр. 1"
    assert ref["bank"] == "raif" and "page" not in ref
    assert (
        word in text
        and "на бумаге до " + paper in text.lower()
        and "Банк-Клиент до " + app in text
    )
    assert "по местному времени" in text and "МСК" in text and "%" not in text


@pytest.mark.parametrize(
    "case",
    [
        "в Кызыле",
        "в Московской области",
        "в Москве и Иркутске",
        "в городе",
        "завтра в Иркутске",
        "в 14:00 по Москве",
    ],
)
def test_not_a_calendar_or_a_regional_tariff(office, case):
    text, _ = answers.answer(office, "raif", DESK.replace("в Иркутске", case), NOW)
    assert not any(g[k] in text for g in GRID for k in ("paper", "digital"))
    assert "текущ" in text or "город" in text or "регион" in text


def test_missing_table_or_failed_request_yields_no_clock_even_with_valid_conditions(
    office,
):
    for item in office["checks"]["raif"]["attempts"]:
        if item["url"] == TIMES:
            item["state"] = "error"
    text, ref = answers.answer(office, "raif", DESK, NOW)
    assert ref is None and "не удалось сверить" in text and "20:20" not in text
    text, ref = answers.answer(office, "raif", DESK, NOW + timedelta(days=1))
    assert ref is None and "20:20" not in text


@pytest.mark.parametrize(
    "days,index",
    [
        (1, 0),
        (2, 1),
        (13, 1),
        (14, 2),
        (44, 2),
        (45, 3),
        (89, 3),
        (90, 4),
        (179, 4),
        (180, 5),
        (365, 5),
    ],
)
def test_tochka_intervals_in_both_products(table, days, index):
    q = f"Ставки по вкладам Точки на {days} дн."
    text, ref = answers.answer(table, "tochka", q, NOW)
    assert ref and ref["url"] == grid.URL and ref["date"] == NOW.date().isoformat()
    assert ref["page"] in {p["id"] for p in table["official_pages"]}
    assert f"12,0{index + 1}%" in text and text.count("%") == (2 if index else 1)
    if index:
        assert f"11,0{index}%" in text
    else:
        assert "ставка не указана" in text
    assert "в заявке" in text and "дохода" in text and ".." not in text


@pytest.mark.parametrize(
    "question,value,other",
    [
        (QUERY, "11,02%", "12,03%"),
        ("Точка Универсальный+ 30 дней", "11,02%", "12,03%"),
        ("Точка, ставка по Универсальному Плюс на 30 дней", "11,02%", "12,03%"),
        (
            "Точка, процент по вкладу «Универсальный» на сутки",
            "12,01%",
            "ставка не указана",
        ),
        ("Универсальный+ на один день у Точки", "ставка не указана", "12,01%"),
        ("Универсальный+ на 2 дня на 100 000 ₽ в Точке", "11,01%", "12,02%"),
        ("Универсальный на 2 дня на 0,1 млн рублей в Точке", "12,02%", "11,01%"),
        ("Универсальный на 2 дня 1 млрд руб. в Точке", "12,02%", "11,01%"),
        (
            "Точка — депозит «Универсальный» на 365 суток 100 тыс. руб.",
            "12,06%",
            "11,05%",
        ),
    ],
)
def test_plan_amount_and_term_must_refer_to_one_row(table, question, value, other):
    assert tools.deposit_bank(question) == "tochka"
    text, ref = answers.answer(table, "tochka", question, NOW)
    assert value in text and other not in text and ref


@pytest.mark.parametrize(
    "tail",
    [
        "на 30 дней 99 999,99 ₽",
        "на 30 дней 1 000 000 000,01 ₽",
        "на 30 дней -500 000 ₽",
        "на 30 дней 1,1 млрд руб.",
        "на 30 дней 9 тыс.",
        "на 0 дней",
        "на 366 дней",
        "на 14–30 дней",
        "на 1 день и на 7 дней",
        "на 1 месяц",
        "на 30 дней от 200 тыс. до 500 тыс.",
        "на 14 дней 500000 USD",
        "на 30 дней по акции",
        "на 30 дней с досрочным изъятием",
        "на 30 дней для нерезидента",
        "на 30 дней сколько получу",
        "на 30 дней до 01.02.2027",
        "на 30 дней в январе",
        "на 30 дней вчера",
        "«Другой» на 30 дней",
        "на 30 дней 5%",
        "на месяц и 30 дней",
        "на 30 дней минус 2 млн",
        "на 30 дней пять тысяч рублей",
        "на 30 дней для физического лица",
        "на 30 дней 700 тыс. GBP",
    ],
)
def test_no_ordinary_rate_for_ambiguous_or_non_standard_scenario(table, tail):
    q = "Какая ставка по депозиту в Точке " + tail
    text, _ = answers.answer(table, "tochka", q, NOW)
    assert text and "%" not in text


@pytest.mark.parametrize(
    "q",
    [
        "Что изменилось на сайте Точки по депозитам на 30 дней?",
        "Какая ставка у Точки и Сбера по вкладам?",
        "Как изменились ставки по вкладам Точки?",
        "Что в новостях Точки про ставки по депозитам?",
        "Кто опубликовал ставки Точки по вкладу?",
        "Овернайт и депозит Точки, какая ставка?",
        "Почему не загрузились ставки по депозитам Точки?",
        "Отслеживай ставки Точки по депозиту",
        "Добавь https://example.invalid/deposit ставка депозита Точки",
        "Когда подать заявку на РКО в Райфе?",
        "Какая ставка на 30 дней?",
        "Точка, какие ставки по вкладам в договоре?",
        "Какие ставки Точки по вкладам в тарифном сборнике?",
        "До скольки принимают депозит в Сбере?",
    ],
)
def test_no_claim_on_other_product_changes_news_or_multiple_banks(q):
    assert not tools.deposit_bank(q)


def test_fail_closed_without_a_publication_or_after_reloading_clipped_copy(table):
    text, ref = answers.answer(table, "tochka", QUERY, NOW + timedelta(days=2))
    assert ref is None and "%" not in text
    for p in table["official_pages"]:
        p["clipped"] = True
    text, ref = answers.answer(table, "tochka", QUERY, NOW)
    assert ref is None and "%" not in text


@pytest.mark.parametrize(
    "source,q,bank,match",
    [("office", DESK, "raif", "20:20"), ("table", QUERY, "tochka", "11,02%")],
)
def test_direct_question_remote_agent_and_research_share_proof(
    local, request, monkeypatch, source, q, bank, match
):
    local(request.getfixturevalue(source))
    answer = main.ask(main.Query(text=q))
    assert match in answer["text"] and "[1]" in answer["text"]
    assert (
        answer["depositLookup"]
        and answer["depositBank"] == bank
        and not answer.get("watch")
    )
    assert "model" not in answer
    profile = research_plan.prepare(research_plan.Request(question=q), None)
    assert profile["product"] == "deposit" and profile["plan"] == [
        "placement",
        "coverage",
    ]
    result = tools.execute(tools.Read(tool="placement", question=q))
    [item] = result["items"]
    assert item["url"] == answer["refs"][0]["url"] and match in item["text"]
    assert item["kind"] == "estimate" and not item["comparable"]
    assert all(item[k] is None for k in ("rate", "income", "rank"))
    assert (
        not result["measurements"]
        and not result["compared"]
        and "scenario" not in result
    )
    assert not result["example"]
    report = research_plan.report([dict(result, tool="placement")])
    assert ("городу" if bank == "raif" else "ставку") in report["action"] and report[
        "sources"
    ] == 1
    monkeypatch.setenv("RADAR_AGENT_URL", "http://example.invalid")

    def rpc(method, payload):
        assert method == "ask"
        return agent_service.ask(payload)

    monkeypatch.setattr(agent_service, "call", rpc)
    assert main.ask(main.Query(text=q)) == answer


def test_explicit_scenario_wins_over_embedded_question_and_does_not_invent_a_quote(
    local, table
):
    local(table)
    request = tools.Read(
        tool="placement",
        question=QUERY,
        banks=["tochka"],
        product="deposit",
        scenario=Scenario(product="deposit", amount=500000, start=NOW.date(), days=45),
    )
    result = tools.execute(request)
    [row] = result["items"]
    assert "11,03%" in row["text"] and "11,02%" not in row["text"]
    assert not row["comparable"] and not result["measurements"]
    assert not result["example"] and result["scenario"]["days"] == 45
