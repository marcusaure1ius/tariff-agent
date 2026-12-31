"""The single-product assistant never substitutes a default income or a fund transfer."""

from datetime import timedelta

import pytest
from test_bspb_deposits import state as state
from test_deposit_answers import local as local
from test_placement_data import NOW, page, snapshot_for_notices
from test_tochka_grid import source_text

from app import agent_service, main, overnight_answers, research_plan, store
from app import balance_answers as balance
from app import research_tools as tools

PRIME = "Какой минимум для овернайта Сбера без подписки?"
AUTO = "Какие условия у Точки по автоовернайту?"
BSPB = "Когда БСПБ вернёт деньги по автоовернайту в выходной?"


def reply(s, q, at=NOW):
    return balance.answer(s, *tools.balance_target(q), q, at)


@pytest.mark.parametrize(
    "question,bank",
    [
        (PRIME, "sber"),
        ("Овернайт СберБизнеса на 4 дня", "sber"),
        (AUTO, "tochka"),
        ("Можно ли разместить в Точке на овернайт вручную 100 тыс. ₽?", "tochka"),
        (BSPB, "bspb"),
        ("Банк «Санкт-Петербург», как устроен авто-овернайт?", "bspb"),
    ],
)
def test_direct(question, bank):
    req = research_plan.Request(question=question)
    assert tools.balance_target(question) == (bank, "overnight")
    assert not tools.deposit_bank(question)
    assert tools.product_for(question) == "overnight"
    assert research_plan.prepare(req, None)["plan"] == ["placement", "coverage"]


@pytest.mark.parametrize(
    "question",
    [
        "Новости про автоовернайт Точки",
        "Что изменилось в условиях овернайта Сбера?",
        "Мониторь ставку овернайта БСПБ",
        "Покажи овернайт в Точке и Сбере",
        "Сравни овернайт Точки с рынком",
        "Сопоставь овернайт у Сбера",
        "Ставки овернайта по рынку и в Сбере",
        "Сколько стоит овернайт в Т-Банке?",
        "Покажи фрагмент договора по овернайту БСПБ",
        "Какие источники описывают овернайт Сбера?",
        "Запланируй каждый день овернайт Точки",
        "Переведи на овернайт Точки 1 млн ₽",
        "Овернайт Сбера и накопительный счёт",
        "Срочный депозит или овернайт Точки?",
        "Овернайт у Точки https://example.invalid/",
    ],
)
def test_other_questions_keep_their_own_route(question):
    assert not tools.balance_target(question)


@pytest.mark.parametrize(
    "inputs,details",
    [
        ("499 999,99 ₽", "меньше обоих"),
        ("500 000 ₽", "только для платной"),
        ("9,99 млн", "только для платной"),
        ("10 млн руб.", "точно на границе"),
        ("10 000 000,01 руб.", "выше обоих"),
        ("600 тыс. ₽ на 7 дней", "за пределы"),
    ],
)
def test_sber_does_not_promise_access(inputs, details):
    text, refs = reply(snapshot_for_notices(), f"Сбер, овернайт на {inputs}")
    assert details in text and "годовых" not in text and "12,49" not in text
    assert (
        len(refs) == 1
        and "Прайм" in refs[0]["excerpt"]
        and "овернайта" in refs[0]["title"]
    )
    assert "копил" not in str(refs).lower() and "МСК" in text


@pytest.mark.parametrize(
    "tail",
    [
        "вчера",
        "на 25.02.2027",
        "для физлиц",
        "в долларах",
        "200 usd",
        "на 2 или 3 дня",
        "на 6 млн или 7 млн",
        "по 10%",
        "на -20 млн",
        "0 руб.",
        "на 2-3 дня",
        "за 0 дней",
        "в следующем месяце",
        "на 2 000 000",
        "около 1 млн",
    ],
)
def test_current_ruble_limit_rejects_other_inputs(tail):
    text, refs = reply(snapshot_for_notices(), PRIME + " " + tail)
    assert not refs and "500 тыс." not in text


def test_coexistence_does_not_invalidate_other_banks():
    s = snapshot_for_notices()
    item = next(i for i in s["official_pages"] if i["bank"] == "tochka")
    s["official_pages"].append(dict(item, id=store.uid()))
    assert reply(s, PRIME)[1] and not reply(s, AUTO)[1]


@pytest.mark.parametrize(
    "problem", ["stale", "deferred", "future", "missing", "duplicate", "receipt"]
)
def test_missing_or_ambiguous_evidence(problem):
    s = snapshot_for_notices()
    pg = next(p for p in s["official_pages"] if p["bank"] == "sber")
    check = s["checks"]["sber"]
    if problem == "deferred":
        check["attempts"][0]["deferredAt"] = NOW.isoformat()
    if problem == "missing":
        pg["hash"] = "4" * 64
    if problem == "duplicate":
        s["official_pages"].append(dict(pg, id=store.uid()))
    if problem == "receipt":
        check.update(captureId="later", pageIds=[], date=NOW.isoformat())
    dt = {"future": -1, "stale": 1440}.get(problem, 0)
    text, refs = reply(s, PRIME, NOW + timedelta(minutes=dt))
    assert not refs and "500 тыс." not in text


def test_single_unconfirmed_offer_is_not_enough(monkeypatch):
    s = snapshot_for_notices()
    assert not reply(s, AUTO)[1]
    page(s, source_text(monkeypatch), bank="tochka")
    text, refs = reply(s, AUTO)
    assert not refs and "%" not in text and "правил" in text


def test_disagreement_does_not_select_a_rate(monkeypatch):
    s = snapshot_for_notices()
    page(s, source_text(monkeypatch, "8.25"), bank="tochka")
    text, refs = reply(s, AUTO)
    assert len(refs) == 2 and "%" not in text and "разные ставки" in text


@pytest.mark.parametrize(
    "query,clause",
    [
        (BSPB, "следующий рабочий день"),
        ("Как БСПБ округляет сумму овернайта?", "кратного 100 000 ₽"),
        ("Как рассчитывается ставка по автоовернайту БСПБ?", "отрицательна"),
        ("Когда начинается автоовернайт БСПБ по заявлению?", "15:00 МСК"),
        ("Кому доступен овернайт БСПБ?", "овердрафтов"),
    ],
)
def test_distinct_bspb_clauses(state, query, clause):
    text, refs = reply(state, query)
    assert (
        len(refs) == 2
        and clause in text
        and "18:00 МСК" in text
        and "14:00 МСК" in text
    )
    assert "приложение 9" in refs[1]["title"] and "Стр. 21" in refs[1]["loc"]


def test_do_not_apply_agreement_to_manual_product(state):
    assert not reply(state, "Овернайт вручную в БСПБ?")[1]


def test_chat_matches_research_without_yield(local):
    local(snapshot_for_notices())
    web = main.ask(main.Query(text=PRIME))
    agent = agent_service.ask(agent_service.Question(text=PRIME))
    assert web == agent and web["balanceLookup"] == "overnight"
    report = tools.execute(tools.Read(tool="placement", question=PRIME))
    [item] = report["items"]
    assert report["summary"] == web["text"].removesuffix(" [1]")
    assert (
        not report["measurements"] and report["compared"] == 0 and not report["example"]
    )
    assert (
        not item["comparable"]
        and item["income"] is item["rate"] is item["rank"] is None
    )


@pytest.mark.parametrize(
    "settings",
    [
        dict(banks=["tochka"]),
        dict(independent=True),
        dict(market=True),
        dict(area="Москва"),
        dict(segment="ИП"),
        dict(query="пункт"),
        dict(
            scenario=dict(product="overnight", amount=5000, start="2026-12-30", days=1)
        ),
    ],
)
def test_editor_settings_take_precedence(settings):
    req = tools.Read(tool="placement", question=PRIME, **settings)
    assert not tools.balance_report(req, snapshot_for_notices(), "overnight", ["sber"])


@pytest.mark.parametrize(
    "query", ["Автоовернайт Сбера", "Вручную или автоматически на овернайт в Точке?"]
)
def test_do_not_conflate_modes(query):
    text, refs = reply(snapshot_for_notices(), query)
    assert not refs and "%" not in text and "500 тыс." not in text


def test_unverified_availability():
    text, refs = reply(store.defaults({}), PRIME)
    assert not refs and text == overnight_answers.UNVERIFIED
