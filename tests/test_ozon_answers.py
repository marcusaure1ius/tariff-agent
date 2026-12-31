"""One local read answers both channels. Only the business book provides a quote."""

import pytest
from test_deposit_answers import local as local
from test_ozon_terms import grid as grid
from test_ozon_terms import material
from test_placement_data import NOW

from app import agent_service, main, ozon_terms, store
from app import research_tools as tools
from app.source_map import OZON_BOOK

DEPOSIT = "Какая ставка по депозиту Ozon Банка на 181 день?"
ACCOUNT = "Ставка по накопительному счёту для бизнеса в Озон Банке?"
CLOSE = "Какая ставка при досрочном закрытии депозита в Озон Банке?"


@pytest.fixture
def fixture(local, monkeypatch, grid):
    book = material(grid)
    key = "b" * 64
    stamp = NOW.isoformat()
    doc = dict(
        bank="ozon",
        kind="pdf",
        id="a" * 32,
        hash=key,
        active=True,
        url=OZON_BOOK,
        date=stamp,
        rows=[],
    )
    check = dict(
        key="ozon",
        date=stamp,
        attempts=[
            dict(url=OZON_BOOK, kind="file", channel="tariffs", state="ok", at=stamp)
        ],
    )
    state = store.defaults(dict(docs=[doc], checks={"ozon": check}))
    monkeypatch.setattr(store, "pages", lambda d: book.blocks)
    monkeypatch.setattr(ozon_terms, "original", lambda *a: b"validated")
    local(state)
    return state


@pytest.mark.parametrize(
    "q,snippet,product,first",
    [
        (DEPOSIT, "10,70% годовых", "deposit", 15),
        (
            "Какая ставка по депозиту Озон Банка на 30 дней с опцией досрочного закрытия?",
            "3,70% годовых",
            "deposit",
            15,
        ),
        ("Минимальная сумма депозита Ozon для ИП", "1 000 ₽", "deposit", 15),
        (CLOSE, "0,02%", "deposit", 15),
        (ACCOUNT, "4,3% годовых", "savings", 14),
    ],
)
def test_no_model_direct_and_agent_and_study(fixture, q, snippet, product, first):
    answer = main.ask(main.Query(text=q))
    assert "model" not in answer and not answer.get("watch")
    assert snippet in answer["text"] and "[1]" in answer["text"]
    [source] = answer["refs"]
    assert source["url"] == OZON_BOOK and source["file"] == "a" * 32
    assert source["fragments"][0]["loc"] == f"Стр. {first}"
    assert "87 %" not in str(source)
    remote = agent_service.ask(agent_service.Question(text=q))
    assert remote["text"] == answer["text"]
    assert tools.product_for(q) == product
    report = tools.execute(tools.Read(tool="placement", question=q))
    assert report["compared"] == 0 and not report["measurements"]
    [item] = report["items"]
    assert item["url"] == OZON_BOOK and snippet in item["text"]
    assert (
        item["comparable"] is False
        and item["rate"] is item["income"] is item["rank"] is None
    )


@pytest.mark.parametrize(
    "days,match",
    [
        (3, "4,70"),
        (30, "4,70"),
        (31, "5,70"),
        (180, "9,70"),
        (181, "10,70"),
        (364, "15,70"),
    ],
)
def test_exact_terms(fixture, days, match):
    q = f"Ставка по депозиту Озон Банка на {days} дней, сумма 1000 рублей?"
    response = main.ask(main.Query(text=q))
    assert f"закрытия · {match}%" in response["text"]
    assert "опцией" in response["text"] and "0,02%" not in response["text"]


@pytest.mark.parametrize(
    "suffix",
    [
        "от 10 до 30 дней",
        "30–60 дней",
        "два года",
        "30 дней или 60 дней",
        "30 дней и 750 тыс. или 2 млн ₽",
        "31 день в евро",
        "180 дней в долларах",
        "1 месяц",
        "31 день для физического лица",
        "10 дней по акции",
        "30 дней с капитализацией",
        "50 дней в мае",
        "90 дней на сумму от 2000 ₽",
        "31 день за 50%",
        "15 лет",
        "310 дней для нерезидента",
        "следующую неделю",
        "3.5 дней",
    ],
)
def test_ambiguous_and_special_terms_ineligible(fixture, suffix):
    q = "Ставка по депозиту Ozon на " + suffix
    answer = main.ask(main.Query(text=q))
    assert (
        "4,70%" not in answer["text"]
        and "годовых" not in answer["text"]
        and not answer["refs"]
    )


@pytest.mark.parametrize(
    "q",
    [
        "Уведомляй об изменении ставки по депозиту Ozon на 30 дней",
        "Какие новости по ставкам депозитов Озон Банка?",
        "Сравни ставки по депозиту Ozon и Сбера",
        "История ставок по депозитам Ozon",
        "Опубликованы ли ставки депозитов Озон Банка?",
        "Ставка по овернайту и депозиту Ozon на 3 дня",
    ],
)
def test_not_a_single_term_question(q):
    assert not tools.deposit_bank(q)


@pytest.mark.parametrize(
    "suffix",
    [
        "по акции",
        "доход от поступлений",
        "для частных лиц",
        "для B2C",
        "в долларах",
        "в прошлом месяце",
        "доход за месяц",
    ],
)
def test_savings_scope(fixture, suffix):
    result = main.ask(main.Query(text=ACCOUNT + " " + suffix))
    assert not result.get("refs") and "%" not in result["text"]


def test_missing_after_retry_and_ambiguous_revisions(fixture):
    check = fixture["checks"]["ozon"]
    check["attempts"][0]["state"] = "error"
    for q in (ACCOUNT, DEPOSIT):
        answer = main.ask(main.Query(text=q))
        assert not answer["refs"] and "%" not in answer["text"]
    check["attempts"][0]["state"] = "ok"
    fixture["docs"].append(dict(fixture["docs"][0], id="d" * 32))
    for q in (ACCOUNT, DEPOSIT):
        answer = main.ask(main.Query(text=q))
        assert not answer["refs"] and "%" not in answer["text"]
