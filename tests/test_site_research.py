"""A one-off research question about a price is not a scheduled change notification."""

from datetime import datetime, timedelta

import pytest
from test_research import account as account
from test_research import run
from test_site_answers import ASK, NOW
from test_site_answers import source as source
from test_site_fees import synthetic as synthetic

from app import (
    research,
    site_answers,
    store,
)
from app import research_plan as plan
from app import research_tools as tools
from app.research_plan import Request
from app.task_spec import Task


@pytest.fixture
def copies(source, monkeypatch, account):
    data, visit, body = source

    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return (NOW + timedelta(minutes=10)).astimezone(tz)

    monkeypatch.setattr(tools, "datetime", Fixed)
    return data, visit, body


def test_consistent_scope_across_chat_and_research(copies):
    state, visit, body = copies
    with store.LOCK:
        store.commit(
            {k: state[k] for k in ("official_pages", "checks", "notifications")}
        )
    chat = tools.package_answer(ASK)
    [ref] = chat["refs"]
    report = run(question=ASK, requestId="public-observation")
    assert report["done"] == 2 and not report["spent"] and report["local"]
    assert [s["tool"] for s in report["steps"]] == ["sites", "coverage"]
    assert report["steps"][0]["name"] == "Условия РКО на сайте"
    first = report["outputs"][0]
    assert first["packageLookup"] and not first["gaps"]
    assert first["siteProduct"] == "rko" and first["count"] == 1
    [row] = first["items"]
    assert row["page"] == ref["page"]
    assert row["packagePlan"] == ref["plan"] == "Развитие"
    assert row["firstLine"] == 3 and row["lineCount"] == 2
    assert row["text"] in chat["text"] and row["title"] in chat["text"]
    assert row["kind"] == "site" and row["url"] == ref["url"]
    assert row["observedAt"] == int(NOW.timestamp())
    assert "откройте пакет" in report["report"]["action"].lower()
    assert report["report"]["highlights"][0] == {"step": 1, "item": 0}
    new_id = visit(NOW + timedelta(minutes=2), body.replace("30 ₽", "99 ₽"))
    with store.LOCK:
        store.commit(
            {k: state[k] for k in ("official_pages", "checks", "notifications")}
        )
    [new] = run(question=ASK)["outputs"][0]["items"]
    assert new["page"] == new_id and "99 ₽" in new["text"]
    assert research.details(report["id"])["outputs"][0] == first
    # The task is a separate event query, never a subscription to the price count.
    task = Task.model_validate(chat["watch"])
    assert task.query == "Развитие · Платежи ИП и юрлицам"
    event = tools.execute(
        tools.Read(
            tool="sites",
            question=ASK,
            independent=True,
            banks=task.banks,
            product="rko",
            query=task.query,
        )
    )
    assert not event.get("packageLookup")
    [change] = event["items"]
    assert (
        change["page"] == new_id
        and "30 ₽" in change["text"]
        and "99 ₽" in change["text"]
    )


def test_user_banks_apply_without_silently_overriding_named_request(copies):
    state, _, _ = copies
    chosen = tools.Read(
        tool="sites",
        question="Какой тариф РКО на сайте банка по пакету Развитие?",
        banks=["tochka"],
    )
    output = tools.package_report(chosen, state)
    assert output["count"] == 1
    for banks in [["tbank"], ["tochka", "tbank"]]:
        invalid = chosen.model_copy(update=dict(banks=banks, question=ASK))
        output = tools.package_report(invalid, state)
        assert (
            output["gaps"]
            and not output["items"]
            and "Проверьте банк" in output["summary"]
        )


def test_missing_copy_does_not_attach_unrelated_tariffs_or_news(copies):
    state, _, _ = copies
    state["checks"]["tochka"]["attempts"][0]["state"] = "error"
    with store.LOCK:
        store.commit(
            {k: state[k] for k in ("official_pages", "checks", "notifications")}
        )
    report = run(question=ASK)
    summary = report["outputs"][0]
    assert summary["packageLookup"] and summary["gaps"] and not summary["count"]
    assert "не смог загрузить" in report["report"]["title"]
    assert "30 ₽" not in str(report["outputs"])
    assert all(o["tool"] in {"coverage", "sites"} for o in report["outputs"])


@pytest.mark.parametrize(
    "values",
    [
        dict(query="Развитие"),
        dict(area="Москва"),
        dict(segment="ИП"),
        dict(market=True),
        dict(product="deposit"),
        dict(independent=True),
        dict(group="Выбор"),
    ],
)
def test_saved_filters_cannot_switch_to_unfiltered_archive(values):
    read = tools.Read(tool="sites", question=ASK, **values)
    assert not tools.package_request(read, read.product)


def test_model_can_select_the_correct_function_without_receiving_a_price(copies):
    request = Request(question=ASK, model=True)
    state = plan.prepare(request, dict(model="example", revision="test"))
    call = plan.instruction(request, state)
    assert call["tools"][0]["function"]["name"] == "sites"
    assert call["tools"][0]["function"]["description"] == "Условия РКО на сайте"
    result = tools.package_report(plan.read_request(request, state, "sites"), copies[0])
    assert result["count"] == 1
    state["steps"].append(
        plan.compact(
            1, "sites", result, dict(started=1, attempts=1, call="public-read"), 2
        )
    )
    resume = plan.instruction(request, state)
    assert "30 ₽" not in str(resume) and "17 платежей" not in str(resume)
    assert result["items"][0]["page"] not in str(resume)
    assert [tool["function"]["name"] for tool in resume["tools"]] == ["coverage"]
    assert plan.title("sites", {}) == tools.TOOLS["sites"]
    assert plan.title("rates", state) == tools.TOOLS["rates"]


def test_edited_draft_never_counts_individual_observations_as_changes(copies):
    state, _, _ = copies
    from app import snapshots

    with store.LOCK:
        store.commit(
            {k: state[k] for k in ("official_pages", "checks", "notifications")}
        )
    chat = tools.package_answer(ASK)
    task = Task.model_validate(dict(chat["watch"], goal=ASK))
    [req] = list(task.requests(NOW.timestamp()))
    report = plan.prepare(req, None)
    assert req.independent and not report["packageLookup"]
    read = plan.read_request(req, report, "sites")
    result = tools.execute(read)
    assert result["count"] == 0 and not result.get("packageLookup")
    assert snapshots.read("official_pages")["official_pages"]


def test_history_stays_separate_and_explicit_readers_win():
    current = Request(question=ASK, readers=["rates"])
    assert plan.prepare(current, None)["plan"] == ["rates"]
    assert not tools.package_request(
        Request(question="Что поменялось на сайте Точки по платежам?"), "rko"
    )
    for bank, name_map in site_answers.PROFILES.items():
        from app import site_packages

        [panel] = [p for (k, _), p in site_packages.PANELS.items() if k == bank]
        assert set(name_map) == {name for name, *_ in panel.cells}
