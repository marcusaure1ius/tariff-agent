"""Answer RKO site questions from the latest intact public section only."""

import hashlib
from copy import deepcopy
from datetime import datetime, timedelta

import pytest
from test_site_fees import synthetic as synthetic

from app import (
    agent_service,
    main,
    model_settings,
    official_pages,
    page_alerts,
    research_tools,
    site_answers,
    site_history,
    snapshots,
    sources,
    store,
)

NOW = datetime.fromisoformat("2026-12-31T11:30:00+03:00")
ASK = "Сколько стоит платёж на сайте Точки по пакету «Развитие»?"


@pytest.fixture
def source(synthetic, monkeypatch):
    from dataclasses import replace

    from app import site_packages

    url, text = synthetic
    key = "tochka", url
    panel = site_packages.PANELS[key]
    monkeypatch.setitem(
        site_packages.PANELS,
        key,
        replace(panel, cells=(("Развитие", *panel.cells[0][1:]),)),
    )
    data = store.defaults({})

    def visit(day, body=text):
        at = day.isoformat()
        html = (
            "<main><h1>Тарифы для бизнеса</h1>"
            + "".join("<p>" + s + "</p>" for s in body.splitlines())
            + "</main>"
        )
        profile = official_pages.sample(html, dict(kind="page", url=url), url)
        checked = store.uid()
        pages = official_pages.merge(data, "tochka", [profile], at, checked)
        report = dict(
            date=at,
            captureId=checked,
            pageIds=pages,
            attempts=[dict(url=url, kind="page", state="ok")],
        )
        data["checks"]["tochka"] = report
        data.setdefault("notifications", []).extend(page_alerts.revisions(data, report))
        return pages[0]

    visit(NOW)
    return data, visit, text


def answer(data, question=ASK, at=NOW):
    select = research_tools.banks_for
    return site_answers.answer(
        data, question, select(question, sources.BANKS), select, at
    )


@pytest.mark.parametrize(
    "question",
    [
        ASK,
        "Какие комиссии на странице Райффайзенбанка в пакете «Оптимум»?",
        "РКО на сайте Т-Банка",
        "Что стоит снятие наличных на сайте Т‑Банка?",
        "Сколько бесплатных платежей на сайте Точки по пакету Развитие?",
    ],
)
def test_current_site_question(question):
    assert research_tools.wants_packages(question)
    assert not research_tools.wants_sites(question)


@pytest.mark.parametrize(
    "question",
    [
        "Как изменились тарифы на сайте Т-Банка?",
        "Что произошло на сайте Точки с РКО после обновления?",
        "Какие новости РКО на сайте Райффайзенбанка?",
        "Условия вклада на сайте Точки",
        "РКО по сборнику и на сайте Т-Банка",
        "Сколько стоит платёж в Т-Банке?",
        "Следи за тарифом на сайте Точки",
        "Сайт Точки по РКО не загрузился",
        "Открой сайт https://example.org/rko и найди тариф",
        "Какой тариф на сайте Точки для депозитов?",
    ],
)
def test_never_intercept_other_tools(question):
    assert not research_tools.wants_packages(question)


def test_baseline_can_be_quoted_and_followed_without_a_previous_version(source):
    data, visit, body = source
    result = answer(data)
    [ref] = result["refs"]
    assert ref["plan"] == "Развитие" and ref["page"] == data["official_pages"][0]["id"]
    assert "30 ₽ за каждый" in result["text"] and "17 платежей" in result["text"]
    assert "строки 3–4" in result["text"] and "11:30" in result["text"]
    assert "сборник" in result["text"] and not data["notifications"]
    task = result["watch"]
    assert task["sources"] == ["sites"] and task["banks"] == ["tochka"]
    assert (
        task["products"] == ["rko"]
        and task["query"] == "Развитие · Платежи ИП и юрлицам"
    )
    later = NOW + timedelta(hours=1)
    new_id = visit(later, body.replace("30 ₽", "45 ₽"))
    [change] = site_history.site_changes(data, query=task["query"], product="rko")[
        "siteChanges"
    ]
    assert change["page"] == new_id
    now = answer(data, at=later)
    assert "45 ₽" in now["text"] and "30 ₽" not in now["text"]
    assert ref["page"] != now["refs"][0]["page"]


def test_exact_time_limit_and_recency(source):
    data, _, _ = source
    assert answer(data, at=NOW + timedelta(days=1, seconds=-1))["refs"]
    for delta in [timedelta(days=1), timedelta(seconds=-1)]:
        failed = answer(data, at=NOW + delta)
        assert (
            not failed["refs"]
            and not failed.get("watch")
            and ("суток" in failed["text"] or "часы" in failed["text"])
        )


@pytest.mark.parametrize(
    "failure",
    [
        "other-url",
        "attempt",
        "unavailable",
        "missing-id",
        "repeated",
        "mismatch",
        "title",
        "hash",
        "receipt",
        "deferred",
        "region",
        "segment",
        "unchecked",
    ],
)
def test_holes_never_quote_the_old_price(source, failure):
    data, _, _ = source
    page = data["official_pages"][0]
    check = data["checks"]["tochka"]
    if failure == "other-url":
        page["url"] += "archive/"
    if failure == "attempt":
        check["attempts"][0]["state"] = "error"
    if failure == "unavailable":
        data["official_pages"].clear()
    if failure == "missing-id":
        check["pageIds"] = []
    if failure == "repeated":
        data["official_pages"].append(deepcopy(page))
    if failure == "mismatch":
        check["captureId"] = store.uid()
    if failure == "title":
        page["title"] = "Для физических лиц"
    if failure == "hash":
        page["hash"] = hashlib.sha256(b"bad").hexdigest()
    if failure == "receipt":
        page.pop("siteReceipt")
    if failure == "deferred":
        check["attempts"][0]["deferredAt"] = check["date"]
    if failure == "region":
        page["region"] = "Москва"
    if failure == "segment":
        page["segment"] = "ИП"
    if failure == "unchecked":
        check["attempts"].clear()
    result = answer(data)
    assert (
        not result["refs"] and "30 ₽" not in result["text"] and not result.get("watch")
    )


@pytest.mark.parametrize(
    "question",
    [
        "Тариф РКО на сайте Точки по пакету «Другое»?",
        "Тариф РКО на сайте Точки по пакету Неправильный?",
        "Сколько стоит снятие на сайте Точки по пакету «Развитие»?",
        "Платежи на сайте Точки вчера",
        "Сколько стоит платёж на сайте Точки на 01.01.2027?",
        "Какие условия РКО на сайте Точки в Москве?",
        "РКО для ИП на сайте Точки",
        "Какие условия РКО на сайте Точки и на сайте Райффайзенбанка?",
        "РКО на сайте банка?",
        "Какие условия РКО на сайте ВТБ?",
        "Посчитай комиссию на сайте Точки за платёж",
        "Какой тариф на сайте Точки выгоднее?",
        "Комиссия за перевод на сайте Точки",
        "Стоимость платежа на сайте Точки на 500 ₽",
    ],
)
def test_do_not_expand_or_compute_without_evidence(source, question):
    result = answer(source[0], question)
    assert (
        not result["refs"] and "30 ₽" not in result["text"] and not result.get("watch")
    )


@pytest.mark.parametrize(
    "status,part",
    [
        ("error", "не смог загрузить"),
        ("parse_error", "не смог разобрать"),
        ("deferred", "отложил проверку"),
        ("ok", "нет однозначного подтверждения"),
        ("empty", "Нет записи"),
        ("twice", "несколько результатов"),
    ],
)
def test_distinguish_last_seen_from_failed_visit(source, status, part):
    data, _, _ = source
    report = data["checks"]["tochka"]
    later = NOW + timedelta(hours=2)
    report.update(captureId=store.uid(), pageIds=[], date=later.isoformat())
    attempt = report["attempts"][0]
    attempt.update(state=status, reason="служебный текст")
    if status == "twice":
        report["attempts"].append(attempt)
    if status == "empty":
        report["attempts"] = []
    result = answer(data, at=later)
    assert part in result["text"] and not result["refs"] and not result.get("watch")
    assert "13:30" in result["text"] and "11:30" in result["text"]
    assert "служебный" not in result["text"] and "30 ₽" not in result["text"]
    data["official_pages"] = []
    assert "11:30" not in answer(data, at=later)["text"]


@pytest.mark.parametrize(
    "service",
    [
        "платежи в бюджет",
        "внутренние платежи",
        "платёж в валюте",
        "переводы в зарплатном проекте",
        "платежи по номеру счёта",
        "снятие наличных в банкомате",
        "перевод самозанятому",
    ],
)
def test_do_not_replace_a_specific_service_with_general_fee(source, service):
    result = answer(
        source[0], f"Сколько стоят {service} по пакету «Развитие» на сайте Точки?"
    )
    assert (
        not result["refs"] and "30 ₽" not in result["text"] and not result.get("watch")
    )


def test_local_ask_and_routed_lookup_need_no_model(source, monkeypatch):
    data, _, _ = source

    def read(*keys):
        assert set(keys) == {"sources", "checks", "official_pages"}
        return data

    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz)

    monkeypatch.setattr(research_tools, "datetime", Fixed)
    monkeypatch.setattr(snapshots, "read", read)
    monkeypatch.setattr(model_settings, "active", lambda: pytest.fail("model route"))
    monkeypatch.delenv("RADAR_AGENT_URL", raising=False)
    q = main.Query(text=ASK)
    assert (
        main.ask(q) == agent_service.ask(q) == agent_service.lookup(q) == answer(data)
    )
