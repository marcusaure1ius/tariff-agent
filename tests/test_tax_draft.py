"""Spoken or typed instructions produce drafts and never infer a tax rate."""

from datetime import datetime
from decimal import Decimal

import pytest
from test_assignments import users as users
from test_balance_answers import local as local

from app import assignments, identity, regions, research_tools, sources, tax_draft
from app.task_spec import interpret

AT = int(datetime.fromisoformat("2026-12-30T18:10:00+03:00").timestamp())
INTRO = "Каждое утро в 08:30 рассчитай налоговую копилку Т-Банка. "
SIMPLE = "Рассчитай налоговую копилку Банка «Санкт-Петербург». "


def test_movement_offsets_are_separate_from_term_and_running_time():
    t = interpret(
        INTRO
        + "Выручка 120 000,25 ₽, через 3 дня расход 90 000 ₽. Доля 6%. Срок 45 дней.",
        AT,
    )
    assert t.products == ["tax"] and t.banks == ["tbank"]
    assert t.terms.days == 45 and t.terms.amount == 0
    assert t.terms.share == 6
    assert t.when.clock == "08:30" and t.when.kind == "weekly"
    start = t.when.next(AT, first=True)
    req = next(t.requests(start))
    assert req.readers == ["placement"]
    assert str(req.scenario.start) == "2026-12-31"
    assert [(str(x.day), x.kind, x.amount) for x in req.scenario.flows] == [
        ("2026-12-31", "sales", Decimal("120000.25")),
        ("2027-01-03", "expense", 90000),
    ]


@pytest.mark.parametrize(
    "text,banks",
    [
        ("Банк «Санкт-Петербург»", ["bspb"]),
        ("в Банке Санкт-Петербург", ["bspb"]),
        ("Банка Санкт Петербург", ["bspb"]),
        ("Банку «Санкт-Петербург»", ["bspb"]),
        ("Банком «Санкт-Петербург»", ["bspb"]),
        ("БСПБ", ["bspb"]),
        ("Сбера", ["sber"]),
        ("Т-Банка", ["tbank"]),
        ("Райффайзенбанка", ["raif"]),
        ("Точки", ["tochka"]),
    ],
)
def test_bank_name_and_opening_balance_are_not_filters_for_a_city_or_rko(text, banks):
    t = interpret(
        "Проверяй по будням в 9 утра налоговую копилку "
        + text
        + ", на расчётном счёте 3 тыс. руб., выручка 0,5 млн ₽. Отчисления 6,25%.",
        AT,
    )
    assert t.banks == banks and not t.area and t.products == ["tax"]
    assert t.when.days == [0, 1, 2, 3, 4] and t.when.clock == "09:00"
    assert t.terms.amount == 3000 and t.terms.share == Decimal("6.25")
    assert t.terms.tax_flows[0].amount == 500000


@pytest.mark.parametrize(
    "name,bank,city",
    [
        ("Т-Банк Санкт-Петербург", "tbank", "Санкт-Петербург"),
        ("Т Банк Санкт-Петербург", "tbank", "Санкт-Петербург"),
        ("ВТБ в Санкт-Петербурге", "vtb", "Санкт-Петербург"),
        ("Банк «Санкт-Петербург» в Казани", "bspb", "Казань"),
        ("Райффайзенбанк Санкт-Петербург", "raif", "Санкт-Петербург"),
        ("БСПБ в Санкт-Петербурге", "bspb", "Санкт-Петербург"),
        ("Сбербанк Санкт-Петербург", "sber", "Санкт-Петербург"),
    ],
)
def test_city_separate_from_name(name, bank, city):
    assert research_tools.banks_for(name, sources.BANKS) == [bank]
    assert regions.question_areas(name, {"docs": []}) == {city}


@pytest.mark.parametrize(
    "label,kind",
    [
        ("оплата от клиента", "sales"),
        ("выручка", "sales"),
        ("поступления от покупателей", "sales"),
        ("собственные средства", "own"),
        ("возврат от поставщика", "refund"),
        ("наличные", "cash"),
        ("кредит", "credit"),
        ("списание", "expense"),
        ("возврат из резерва", "release"),
    ],
)
def test_labelled_cash_movements_keep_their_types(label, kind):
    t = interpret(
        INTRO
        + f"Начальный остаток 500 000 рублей, выручка 700 тыс. ₽, через 2 дня {label} 20 000 ₽. Доля 10%.",
        AT,
    )
    assert [(x.offset, x.kind, x.amount) for x in t.terms.tax_flows] == [
        (0, "sales", 700000),
        (2, kind, 20000),
    ]
    assert t.terms.amount == 500000 and t.terms.days == 30


@pytest.mark.parametrize(
    "query",
    [
        "Сколько отложить с выручки 100 тыс. ₽ при доле 6%?",
        "Отложи 6% с выручки 100000 ₽",
        "Выручка 100 000 ₽, отчисления 6%.",
        "Доля 6% от выручки 100 тыс. рублей",
    ],
)
def test_one_receipt_is_not_also_the_opening_balance(query):
    t = interpret(SIMPLE + query, AT)
    assert t.terms.amount == 0 and t.banks == ["bspb"]
    assert len(t.terms.tax_flows) == 1 and t.terms.tax_flows[0].amount == 100000
    assert t.terms.share == 6


@pytest.mark.parametrize(
    "bad",
    [
        "Выручка 2 млн ₽",
        "Выручка 23456",
        "Выручка 5000 руб. ежедневно. Доля 6%",
        "Выручка 50 ₽ в неделю, доля 10%.",
        "Выручка 50 ₽ либо выручка 75 ₽, доля 10%.",
        "Выручка 1 млн ₽, ставка 7%.",
        "Выручка 200 ₽, доля 100,01%",
        "Выручка 200 ₽, доля 0%",
        "Выручка 10 000 ₽ и 20 000 ₽. Доля 6%.",
        "Выручка 10 000 ₽ или выручка 20 000 ₽. Доля 6%.",
        "Выручка 12 ₽, доля 6% или 7%",
        "Выручка 1 млн ₽, отложи 6% годовых",
        "Выручка 20 тыс. ₽, расход завтра 10 тыс. ₽. Доля 6%.",
        "Выручка 1 млн ₽ через 3 дня, доля 6%.",
        "Выручка 100 ₽, через 31 день расход 10 ₽. Доля 6%",
        "Выручка -100 ₽. Доля 9%.",
        "Выручка от 200 до 300 тыс. ₽, доля 6%.",
        "Выручка 100 долларов, доля 2%.",
        "Выручка 5 млн ₽, через 2 дня расход 2. Доля 6%",
        "Выручка 2 тыс. ₽, сколько налогов при УСН, доля 6%?",
        "Остаток 100 ₽, выручка 5 000 ₽, остаток 600 ₽. Доля 6%.",
        "Выручка 500 рублей, через 1 день остаток 700 ₽. Доля 8%.",
        "Выручка около 200 ₽. Доля 7%",
        "Выручка 1 12 ₽. Доля 8%",
        "Выручка 1 млн ₽. Доля 6%. Сравни с депозитом",
        "Выручка 10 тыс. ₽ в день. Доля 5%",
        "Выручка 100 ₽. Доля 8%. Расход 10 ₽ на следующий день",
        "Выручка 2 млн ₽, доля 6%, не учитывай расход 300 ₽",
        "Выручка 12,345 ₽. Доля 6%",
        "Выручка 100 000 ₽ и расход 200 тыс. ₽ через неделю, доля 6%",
        "Выручка 100 000 ₽ каждый день, доля 6%",
    ],
)
def test_ambiguous_instructions_never_become_automatic_flows(bad):
    with pytest.raises(ValueError):
        interpret(SIMPLE + bad, AT)


def test_safe_api_help_without_repeating_the_input():
    with pytest.raises(identity.AccessError) as exc:
        assignments.draft(assignments.Prompt(text=INTRO + "Выручка 76543 ₽."))
    assert "долю отчислений" in str(exc.value) and "76543" not in str(exc.value)


def test_plain_informational_tasks_still_work():
    t = interpret(
        "Каждое утро смотри новости о налоговой копилке и выручке клиентов.", AT
    )
    assert not t.terms.tax_flows and t.when.kind == "weekly"
    assert tax_draft.parse("налоговая копилка банка") is None


@pytest.mark.parametrize("team", [None, "rko"])
def test_no_execution_until_confirmation_and_scope_survives_recovery(
    team, users, local, monkeypatch
):
    from test_assignments import drain
    from test_balance_answers import LOCAL_CLOCK, state

    from app import identity_db, research, task_runner

    example = state(when=LOCAL_CLOCK)
    local(example)
    placement_only = assignments.snapshots.read

    def with_registry(*keys, **opts):
        if keys == ("sources",):
            return {"sources": example["sources"]}
        return placement_only(*keys, **opts)

    monkeypatch.setattr(assignments.snapshots, "read", with_registry)
    target = LOCAL_CLOCK.replace(hour=8, minute=30, second=0, microsecond=0)
    epoch = int(target.timestamp()) - 900
    monkeypatch.setattr(identity, "now", lambda: epoch)
    rule = assignments.draft(
        assignments.Prompt(
            text=INTRO + "Выручка 120 000,25 ₽, через 3 дня расход 90 000 ₽. Доля 6%."
        )
    )
    saved = assignments.update(assignments.Save(action="draft", team=team, task=rule))
    assert not task_runner.dispatch() and not saved["next"]
    identifier = saved["id"]
    row = assignments.update(
        assignments.Save(
            action="confirm", id=identifier, version=1, team=team, task=rule
        )
    )
    assert row["next"] == epoch + 900
    epoch += 900
    assert task_runner.dispatch()
    identity_db.initialize()
    assert not task_runner.dispatch()
    drain()
    result = assignments.get(identifier)
    [run] = result["history"]
    assert run["status"] == "done" and result["next"] == epoch + 86400
    [step] = run["studies"]
    study = research.details(step["study"])
    [out] = study["outputs"]
    assert out["tool"] == "placement" and not out["compared"]
    assert out["scenario"]["start"] == target.date().isoformat()
    assert out["scenario"]["amount"] == "0" and len(out["scenario"]["flows"]) == 2
    assert "22 800,23 ₽" in out["items"][0]["text"]
    assert "7 200,02 ₽" in out["items"][0]["text"]
    assert not task_runner.dispatch()
    identity.current.set(users["lead"])
    if team:
        assert research.details(step["study"])["author"] == "editor"
    else:
        with pytest.raises(identity.AccessError):
            research.details(step["study"])
    identity.current.set(users["other"])
    with pytest.raises(identity.AccessError):
        assignments.get(identifier)
    with pytest.raises(identity.AccessError):
        research.details(step["study"])
