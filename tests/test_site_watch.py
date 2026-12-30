"""Personal and shared tasks should only react to the requested public site edits."""

from datetime import datetime

import pytest
from test_assignments import at, drain
from test_assignments import users as users
from test_page_alerts import RKO, SBER, save
from test_site_history import entry
from test_site_packages import BEFORE, PANEL, SWAP

from app import assignments as tasks
from app import (
    identity,
    inbox,
    research,
    research_plan,
    research_tools,
    site_history,
    site_packages,
    store,
    task_runner,
    task_signals,
)
from app.task_spec import Condition, interpret

START = at("2027-01-06 09:00")
PROMPT = "Сообщи мне, если на сайте Т‑Банка изменятся цены РКО"


def request(**params):
    return research_tools.Read(tool="sites", question=PROMPT, **params)


def test_only_site_intent_explicitly_limits_the_monitor():
    task = interpret(PROMPT, START)
    assert (
        task.sources == ["sites"]
        and task.banks == ["tbank"]
        and task.products == ["rko"]
    )
    assert task.when.kind == "event" and task.condition.kind == "changed"
    [req] = task.requests(START)
    assert research_plan.prepare(req, None)["plan"] == ["sites"]
    interactive = research_plan.Request(
        question="Что изменилось на сайте Точки по овернайту?"
    )
    assert research_plan.prepare(interactive, None)["plan"][0] == "sites"
    assert "sites" not in research_tools.plan("Расскажи про изменения РКО")
    quoted = interpret(
        "Следи за изменениями на сайте Райффайзенбанка в пакете «Оптимум»", START
    )
    assert quoted.banks == ["raif"] and quoted.query == "Оптимум"
    for goal, kind in [
        ("Следи за новостями на сайте Сбера", "news"),
        ("Следи за изменениями в сборнике на сайте Сбера", "changed"),
        (
            "Уведоми, если на сайте Сбера ставка по депозиту опустится ниже 10%",
            "rate_below",
        ),
        ("Следи за ставкой на странице https://example.org/price", "page_rate"),
    ]:
        other = interpret(goal, START)
        assert other.condition.kind == kind and "sites" not in other.sources


def test_filters_precede_display_limit_and_dont_expose_personal_data():
    match = dict(entry(2), body="Комиссия за ведение счёта")
    state = dict(
        notifications=[
            *[entry(i) for i in range(20, 200)],
            dict(match, scope="team", body="Секретная фраза"),
            match,
            match,
            dict(match, id="invalid"),
            dict(entry(3), url=RKO + "?user=4"),
            dict(entry(4), region=None, body=match["body"]),
            dict(entry(5), segment="", body=match["body"]),
            dict(entry(6), region="Москва", body=match["body"]),
        ]
    )
    params = dict(area="Омск", segment="ИП", query="ВЕДЕНИЕ  СЧЕТА")
    report = research_tools.site_report(request(**params), state)
    assert report["count"] == 1 and report["siteProduct"] == "rko"
    [result] = report["items"]
    assert result["scope"] == "Омск · ИП"
    assert result["page"] == match["event"] and result["url"] == RKO
    assert result["kind"] == "site" and result["date"] == "2026-12-14"
    assert not {
        "rate",
        "income",
        "readAt",
        "internal",
        "comparable",
        "approved",
    }.intersection(result)
    for extra in (
        dict(product="deposit"),
        dict(banks=["sber"]),
        dict(segment="ЮЛ"),
        dict(area="Тула"),
        dict(query="секретная"),
    ):
        none = research_tools.site_report(request(**{**params, **extra}), state)
        assert none["count"] == 0 and not none["items"]
    assert "нет подходящих" in research_plan.report([dict(none, tool="sites")])["title"]


def test_shared_placement_url_and_capture_freshness_remain_separate():
    store.initialize()
    save(1, "10")
    save(2, "11")
    report = research_tools.execute(request(banks=["sber"], product="deposit"))
    assert report["count"] == 1 and report["items"][0]["url"] == SBER
    for other in ("overnight", "savings", "tax", "rko"):
        assert not research_tools.execute(request(banks=["sber"], product=other))[
            "items"
        ]
    data = store.load()
    seen = int(datetime.fromisoformat(data["checks"]["sber"]["date"]).timestamp())

    def fresh(stamp):
        return site_history.freshness(data, ["sber"], "deposit", "", "", stamp)["fresh"]

    assert fresh(seen) == 1 and fresh(seen - 1) == fresh(seen + 86400) == 0
    data["checks"]["sber"]["attempts"][0]["state"] = "error"
    assert fresh(seen) == 0
    assert site_history.site_changes(data)["siteTotal"] == 1


def test_first_observation_burst_late_arrival_and_empty_retry():
    condition = Condition()
    stream = []

    def check(old):
        step = research_tools.site_report(request(), dict(notifications=stream))
        assert len(step["items"]) <= 12
        return task_signals.evaluate(condition, old, [dict(step, tool="sites")])

    stamp, alert, note, _ = check(None)
    assert not alert and "Первое наблюдение" in note
    stream.extend(entry(i) for i in range(15, 49))
    stamp, alert, note, _ = check(stamp)
    assert alert and "· 34." in note
    assert not check(stamp)[1]
    stream.extend([entry(3), entry(3)])
    stamp, alert, note, _ = check(stamp)
    assert alert and "· 1." in note
    assert not check(stamp)[1]
    assert not check(None)[1]


@pytest.mark.parametrize("team", [None, "rko"])
def test_queue_filters_second_package_and_returns_specific_observation(
    users, monkeypatch, team
):
    store.initialize()
    monkeypatch.setitem(site_packages.PANELS, ("tbank", RKO), PANEL)
    clock = START
    monkeypatch.setattr(identity, "now", lambda: clock)

    def capture(day, text):
        save(day, "</p><p>".join(text.splitlines()), link=RKO, title="Пакеты РКО")

    # The desired package is second, and the history is nonempty at activation.
    capture(1, BEFORE)
    capture(2, SWAP)
    rule = interpret(
        "Следи за изменениями РКО в пакете «Стандарт» на сайте Т‑Банка", clock
    )
    key = tasks.update(tasks.Save(action="confirm", task=rule, team=team))["id"]
    first_only = SWAP.replace("Старт\n29 ₽", "Старт\n19 ₽")
    for day, text in enumerate([SWAP, first_only, BEFORE, BEFORE, SWAP, BEFORE], 3):
        capture(day, text)
        save(day, str(7 + day))
        assert task_runner.dispatch()
        drain()
        clock += 3600
    runs = tasks.get(key)["history"][::-1]
    assert [r["alert"] for r in runs] == [False, False, True, False, True, True]
    assert "Стандарт" in runs[2]["message"] and "49 ₽ → 29 ₽" in runs[2]["message"]
    assert "Старт" not in runs[2]["message"]
    report = research.details(runs[2]["studies"][0]["study"])
    [step] = report["outputs"]
    assert step["tool"] == "sites" and step["count"] == 2
    newest = step["items"][0]
    assert newest["title"] == "РКО · Стандарт · Платёж" and newest["url"] == RKO
    assert newest["page"] in {x["page"] for x in inbox.common()}
    assert "две версии" in report["report"]["action"]

    def alerts():
        return [x for x in inbox.view()["items"] if x["kind"] == "task"]

    assert len(alerts()) == 3 and all(x["task"] == key for x in alerts())
    identity.current.set(users["observer"])
    assert len(alerts()) == (3 if team else 0)
    identity.current.set(users["other"])
    assert not alerts()
    with pytest.raises(identity.AccessError):
        research.details(runs[2]["studies"][0]["study"])
