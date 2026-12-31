"""Two verifiable handbook editions, without an assumed client or an earned yield."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest
from test_account_editions import FIRST, PRE, START, delo_state, visit
from test_balance_closure import doc as doc
from test_balance_closure import handbooks as handbooks
from test_psb_balance import state as state

from app import account_change as changes
from app import account_editions as ed
from app import agent_service, main, research_plan
from app import research_tools as tools

PSB = "Что изменится по накопительному счёту ПСБ с 11 января"
DELO = "Изменятся ли ставки по накопительному счёту Делобанка с 01.01.2027"
AT = " при остатке 1 млн ₽?"
ASK = PSB + AT


def supply(state, when=PRE, bank="psb"):
    state["checks"][bank] = visit(state, when, bank)
    return state


@pytest.mark.parametrize(
    "q",
    [
        PSB,
        ASK,
        "Как с 11.01 ПСБ поменяет условия по счёту «Деньги в деле»?",
        "Сравни две редакции по накопительному счету Промсвязьбанка",
        "Что изменится в январе у ПСБ по «Деньги в деле»?",
        "Условия ПСБ по «Деньги в деле» с 2027-01-11",
        "Как меняется ставка по накопительному счёту ПСБ с 11 января 2027 года?",
        "Новая редакция по накопительному счёту ПСБ",
        "Что изменилось у ПСБ в «Деньги в деле» с 11 января?",
    ],
)
def test_detects_only_explicit_comparison_or_transition(state, q):
    assert tools.edition_bank(q) == "psb"
    assert tools.product_for(q) == "savings"
    text, refs = changes.answer(supply(state), "psb", q, PRE)
    assert len(refs) == 2 and "11.01.2027" in text


@pytest.mark.parametrize(
    "q",
    [
        "Какова текущая ставка ПСБ по «Деньги в деле»?",
        "Условия накопительного счета ПСБ при 1 млн ₽",
        "Условия накопительного счёта Делобанка",
        "Что изменилось по начислению на счёт УБРиР?",
        "Как поменялись ставки ПСБ по депозиту с 11 января?",
        "Что изменится в РКО Делобанка по ДелоПро?",
        "Обновления по ДелоПро с января",
        "Какие изменения у ПСБ?",
        "Изменилась ли ставка по накопительному счёту?",
        *[
            PSB + " " + part
            for part in (
                "и в Сбере",
                "и у Делобанка",
                "новости",
                "в MarketWatch",
                "на сайте",
                "по овернайту",
                "и по кредиту",
                "и налоговой копилке",
                "вклад",
                "и почему не загрузился файл",
                "за последний год",
                "https://example.invalid",
                "в пресс-релизе",
            )
        ],
    ],
)
def test_no_stealing_news_sources_product_or_current_lookups(q):
    assert not tools.edition_bank(q)


def test_both_editions_have_actual_fragments_and_three_cohorts(state):
    snapshot = deepcopy(supply(state))
    text, refs = changes.answer(state, "psb", ASK, PRE)
    assert state == snapshot
    assert "Банк опубликовал будущие условия" in text
    assert "До этой даты новые ставки не применяются" in text
    assert "остатка 1 000 000 ₽" in text and "3,2% → 5%" in text
    assert "28.12.2026 по 10.01.2027 — 3,2% (без изменений)" in text
    assert "открыты до 28.12.2026 — 1% (без изменений)" in text
    assert "С 61-го дня · все даты открытия — 2% (без изменений)" in text
    assert [r["url"] for r in refs] == list(ed.PAIRS["psb"])
    assert [r["n"] for r in refs] == [1, 2] and "[1] → [2]" in text
    assert all(len(r["fragments"]) >= 10 for r in refs)
    assert all("Таблица 4 · строка 8" in r["loc"] for r in refs)
    assert all(r["date"] == "2027-01-10" for r in refs)
    assert "Предыдущая" in refs[0]["title"] and "11.01.2027" in refs[1]["title"]


def test_summary_without_balance_does_not_pick_a_million(state):
    text, refs = changes.answer(supply(state), "psb", PSB, PRE)
    assert len(refs) == 2 and "в 4 из 4 диапазонов" in text
    assert text.count("все ставки совпали") == 3 and "%" not in text
    assert "Укажите точный остаток" in text


def test_cutover_requires_trigger_day_receipts_even_if_documents_unchanged(state):
    supply(state)
    stamps = (PRE.astimezone(UTC), START.astimezone(UTC))
    assert changes.answer(state, "psb", ASK, stamps[0])[1]
    assert changes.answer(state, "psb", ASK, stamps[1]) == (changes.MISSING, [])
    text, refs = changes.answer(supply(state, START), "psb", ASK, stamps[1])
    assert "после перехода" in text and "будущие" not in text
    assert "11.01.2027 в 00:00 МСК" in text and len(refs) == 2
    assert changes.answer(state, "psb", ASK, START + timedelta(days=1)) == (
        changes.MISSING,
        [],
    )


@pytest.mark.parametrize(
    "wrong",
    [
        "12 января",
        "1 января",
        "11 января 2026 года",
        "11 января 2028",
        "11.01.2026",
        "12.01.2027",
        "11.02.2027",
        "2028-01-11",
        "января 2024",
        "11 января до 13 января",
        "завтра",
        "11 декабря",
        "вчера",
        "11.01.27",
        "11 января 2027 и февраля",
    ],
)
def test_wrong_or_compound_dates_have_no_rates(state, wrong):
    text, refs = changes.answer(
        supply(state), "psb", ASK.replace("11 января", wrong), PRE
    )
    assert not refs and "%" not in text


@pytest.mark.parametrize(
    "tail",
    [
        "для физлиц",
        "в евро",
        "для граждан",
        "B2C",
        "по акции",
        "с надбавкой",
        "при среднем остатке 1 млн ₽",
        "за месяц",
        "в долларах",
        "для 0 ₽",
        "для 11 000 и 30 000 ₽",
        "для 2 млн ₽ и 3 млн ₽",
        "для -100 ₽",
        "при остатке около 20 000 ₽",
        "при 21%",
        "при 50 тыс. рублей и на 3 дня",
        "при открытии 11 января",
        "при остатке 15 000,555 ₽",
    ],
)
def test_does_not_answer_a_different_question(state, tail):
    text, refs = changes.answer(supply(state), "psb", PSB + " " + tail, PRE)
    assert not refs and "%" not in text


@pytest.mark.parametrize("amount", ["10 000 ₽", "1,5 млн", "10 млн ₽"])
def test_open_boundaries_remain_uncertain(state, amount):
    text, refs = changes.answer(supply(state), "psb", PSB + " " + amount, PRE)
    assert "граница" in text and not refs and "%" not in text


@pytest.mark.parametrize(
    "error",
    [
        "first",
        "second",
        "attempt",
        "date",
        "mismatch",
        "region",
        "duplicate",
        "id",
        "checksum",
        "missing",
        "rejected",
        "partial",
        "future",
    ],
)
def test_missing_or_corrupt_pair_cannot_be_completed_from_notification(state, error):
    supply(state)
    c = state["checks"]["psb"]
    state["notifications"] = [ed.event("psb", c, [], lambda: state["docs"])]
    assert state["notifications"][0]
    if error == "first":
        c["files"].pop(0)
    if error == "second":
        c["files"].pop()
    if error == "attempt":
        c["attempts"][1]["state"] = "error"
    if error == "date":
        c["date"] = "bad"
    if error == "mismatch":
        c["key"] = "delo"
    if error == "region":
        c["attempts"][0]["region"] = "Омск"
    if error == "duplicate":
        state["docs"].append(deepcopy(state["docs"][0]))
    if error == "id":
        c["files"][0]["id"] = "wrong"
    if error == "checksum":
        state["docs"][1]["hash"] = "a" * 64
    if error == "missing":
        state["docs"].clear()
    if error == "rejected":
        state["docs"][1]["rows"] = [dict(status="rejected")]
    if error == "partial":
        c["files"][1]["parseFailure"] = "failed"
    if error == "future":
        c["date"] = START.isoformat()
    assert changes.answer(state, "psb", ASK, PRE) == (changes.MISSING, [])


def test_delo_matches_only_requested_package(monkeypatch, handbooks):
    s = supply(delo_state(monkeypatch, handbooks), FIRST, "delo")
    q = DELO + " по пакету «ДелоПро»" + AT
    text, refs = changes.answer(s, "delo", q, FIRST)
    assert tools.edition_bank(q) == "delo"
    assert "ДелоПро — 4% → 4,2%" in text and "ДелоЛайт" not in text
    assert "09.03.2026" in text and "01.01.2027" in text
    assert [r["url"] for r in refs] == list(ed.PAIRS["delo"])
    assert "Стр. 271" in refs[0]["loc"] and "Стр. 272" in refs[1]["loc"]
    full, refs = changes.answer(s, "delo", DELO + AT, FIRST)
    assert "ДелоЛайт — 3% → 3,5%" in full and "ДелоУльтра — 5% (без изменений)" in full
    assert len(refs) == 2
    for scope in (
        "ДелоПро+",
        "ДелоЛайт и ДелоПро",
        "ДелоБазовый",
        "Бизнес",
        "ДелоПро Плюс",
    ):
        assert changes.answer(s, "delo", q.replace("ДелоПро", scope), FIRST) == (
            changes.PACKAGE,
            [],
        )
    assert "граница" in changes.answer(s, "delo", DELO + " 50 млн ₽", FIRST)[0]


def test_agent_web_and_research_use_the_same_pair(monkeypatch, state):
    supply(state)

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return PRE.astimezone(tz)

    monkeypatch.setattr(tools, "datetime", Clock)
    monkeypatch.setattr(tools.snapshots, "read", lambda *a, **kw: state)
    monkeypatch.delenv("RADAR_AGENT_URL", raising=False)
    monkeypatch.setattr(
        main.model_settings, "active", lambda: pytest.fail("unnecessary model")
    )
    reply = main.ask(main.Query(text=ASK))
    assert reply["editionComparison"] and len(reply["refs"]) == 2
    assert (
        agent_service.lookup(agent_service.Routed(text=ASK, intent={"section": "news"}))
        == reply
    )
    req = research_plan.Request(question=ASK)
    plan = research_plan.prepare(req, None)
    assert plan["plan"] == ["placement", "coverage"]
    out = tools.execute(tools.Read(tool="placement", question=ASK))
    assert out["editionComparison"] == "psb"
    assert out["summary"] == reply["text"]
    assert out["compared"] == 0 and out["measurements"] == {} and out["count"] == 2
    assert all(
        not i["comparable"] and i["rate"] is None and i["rank"] is None
        for i in out["items"]
    )
    report = research_plan.report([dict(out, tool="placement")])
    assert "обоим сборникам" in report["action"] and report["sources"] == 2


@pytest.mark.parametrize(
    "settings",
    [
        dict(banks=["sber"]),
        dict(banks=["psb", "delo"]),
        dict(area="Омск"),
        dict(market=True),
        dict(query="ставка"),
        dict(independent=True),
        dict(segment="ИП"),
    ],
)
def test_explicit_editor_preferences_take_priority(settings):
    req = tools.Read(tool="placement", question=ASK, **settings)
    assert not tools.edition_request(req, "savings")
    assert not tools.edition_request(req, "deposit")
