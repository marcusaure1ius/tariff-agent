"""Ground website questions in the same filtered archive as personal tasks."""

from datetime import datetime

import pytest
from test_assignments import users as users
from test_page_alerts import SBER, save
from test_site_history import entry

from app import (
    agent_service,
    assignments,
    identity,
    main,
    model_settings,
    research_tools,
    site_query,
    snapshots,
    store,
    task_runner,
)

NOW = datetime.fromisoformat("2026-12-29T22:12:00+00:00")
QUESTION = "Что изменилось на сайте Сбера по депозитам?"


@pytest.fixture(autouse=True)
def as_of(monkeypatch):
    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz)

    monkeypatch.setattr(research_tools, "datetime", Fixed)


@pytest.mark.parametrize(
    "text,first,end",
    [
        ("сегодня", "2026-12-30", "2026-12-31"),
        ("вчера", "2026-12-29", "2026-12-30"),
        ("позавчера", "2026-12-28", "2026-12-29"),
        ("за неделю", "2026-12-24", "2026-12-31"),
        ("за последние 3 дня", "2026-12-28", "2026-12-31"),
        ("с 12 декабря 2026", "2026-12-12", "2026-12-31"),
        ("на 12.12.2026", "2026-12-12", "2026-12-13"),
        ("с 10.12.2026 по 15.12.2026", "2026-12-10", "2026-12-16"),
        ("2026-12-10 — 2026-12-14", "2026-12-10", "2026-12-15"),
        ("01.12.2026–02.12.2026", "2026-12-01", "2026-12-03"),
    ],
)
def test_period_is_moscow_calendar_with_inclusive_last_day(text, first, end):
    start, stop, copy = site_query.interval(QUESTION + " " + text, NOW)
    assert start == int(datetime.fromisoformat(first + "T00:00:00+03:00").timestamp())
    assert stop == int(datetime.fromisoformat(end + "T00:00:00+03:00").timestamp())
    assert "Москве" in copy


def test_full_day_is_rolling_and_an_edition_name_is_not_a_date():
    start, stop, _ = site_query.interval("за последние сутки", NOW)
    assert start == int(NOW.timestamp()) - 86400 and stop == int(NOW.timestamp()) + 1
    assert site_query.interval("пакет «Декабрь 2026»", NOW) == (None, None, "")


@pytest.mark.parametrize(
    "text",
    [
        "вчера и сегодня",
        "с 03.12.2026 по 01.12.2026",
        "01.13.2026",
        "2026-12-32",
        "за 0 дней",
        "за 4000 дней",
        "на 31 декабря 2026",
        "до 10.11.2026",
        "за прошлый квартал",
        "в декабре",
        "с 28.12.2026 до 06.01.2027",
        "с 15 декабря",
    ],
)
def test_unsupported_or_impossible_date_is_not_the_entire_archive(text):
    with pytest.raises(site_query.Clarify):
        site_query.interval(text, NOW)


def test_only_the_requested_days_enter_chat_even_outside_top_100(monkeypatch):
    records = [dict(entry(i), date="2026-12-05T18:00:00+03:00") for i in range(150)]
    for i, at in enumerate(
        (
            "2026-12-03T20:59:59Z",
            "2026-12-03T21:00:00Z",
            "2026-12-04T20:59:59Z",
            "2026-12-04T21:00:00Z",
        )
    ):
        records.append(
            dict(entry(200 + i), date=at, title="Пакет · Лёгкий", body=f"0 ₽ → {i} ₽")
        )

    def read(*keys):
        assert keys == research_tools.SITE_COLLECTIONS
        return dict(notifications=records)

    monkeypatch.setattr(snapshots, "read", read)
    answer = research_tools.site_answer(
        "Что изменилось 4 декабря 2026 на сайте Т‑Банка в Омске для ИП по «Легкий»?"
    )
    assert [r["page"] for r in answer["refs"]] == [
        entry(202)["event"],
        entry(201)["event"],
    ]
    assert (
        "04.12.2026 в 23:59" in answer["text"]
        and "04.12.2026 в 00:00" in answer["text"]
    )
    assert "Омск · ИП" in answer["text"]
    assert "0 ₽ → 0 ₽" not in answer["text"] and "0 ₽ → 3 ₽" not in answer["text"]


@pytest.mark.parametrize(
    "text,part",
    [
        ("Что изменилось на сайте Чужого банка?", "Укажите название"),
        ("Что изменилось на сайте Сбера по депозитам и овернайту?", "один продукт"),
        ("Что изменилось на сайте Сбера в Омске и Казани?", "регион"),
        ("Что изменилось на сайте Сбера у ИП и ЮЛ?", "сегмент"),
        ("Что изменилось на сайте Сбера по «Альпам» и «Кавказу»?", "фразу"),
        ("Что изменилось на сайте Т-Банка 31.02.2026?", "дату"),
    ],
)
def test_clarify_without_irrelevant_evidence_or_a_watch(monkeypatch, text, part):
    monkeypatch.setattr(snapshots, "read", lambda *_: dict(notifications=[entry(9)]))
    result = research_tools.site_answer(text)
    assert part in result["text"] and not result["refs"] and not result["watch"]


def test_local_or_agent_rpc_works_without_a_provider_or_full_dashboard(monkeypatch):
    store.initialize()
    save(1, "8")
    save(2, "9")

    def forbidden(*a, **kw):
        pytest.fail(
            "No need to fetch tariff data, consult the provider or call an external model"
        )

    monkeypatch.setattr(model_settings, "active", forbidden)
    monkeypatch.setattr(snapshots, "dashboard", forbidden)
    answer = main.ask(main.Query(text=QUESTION))
    [ref] = answer["refs"]
    assert (
        ref["url"] == SBER
        and ref["n"] == 1
        and ref["page"] == store.load()["official_pages"][0]["id"]
    )
    assert "до 8% → до 9% годовых" in answer["text"] and "[1]" in answer["text"]
    assert (
        "Дату вступления" in answer["text"]
        and "rows" not in answer
        and "news" not in answer
    )
    assert answer["watch"]["banks"] == ["sber"] and answer["watch"]["products"] == [
        "deposit"
    ]
    monkeypatch.setenv("RADAR_AGENT_URL", "http://example.invalid")

    def local_rpc(method, payload):
        assert method == "ask"
        return agent_service.ask(payload)

    monkeypatch.setattr(agent_service, "call", local_rpc)
    assert main.ask(main.Query(text=QUESTION)) == answer
    for q in (
        "Почему не обновился сайт банка?",
        "Следи за новостями на сайте Сбера",
        "Как изменился сборник РКО на сайте ВТБ?",
        "Что поменялось на странице https://example.org/",
    ):
        assert not research_tools.wants_sites(q)


def test_answer_cannot_start_a_task_and_saving_does_not_retain_old_period(users):
    store.initialize()
    save(1, "8")
    save(2, "9")
    result = research_tools.site_answer(
        "Что изменилось на сайте Сбера по депозитам за 02.12.2026 по «плавающей»?"
    )
    assert not assignments.directory(team="")["items"]
    spec = assignments.Save(
        action="draft", requestId="widget-test", task=result["watch"]
    )
    assert "02.12" not in spec.task.goal and "02.12" not in spec.task.title
    assert spec.task.query == "плавающей"
    assert not any(
        [
            spec.team,
            spec.task.connector,
            spec.task.model,
            spec.task.browser,
            spec.task.page,
            spec.task.skill,
        ]
    )
    row = assignments.update(spec)
    assert assignments.update(spec)["id"] == row["id"]
    assert row["status"] == "draft" and not row["next"] and not row["history"]
    assert not task_runner.dispatch()
    plan = next(spec.task.requests(int(NOW.timestamp())))
    assert (
        plan.readers == ["sites"]
        and plan.product == "deposit"
        and plan.banks == ["sber"]
    )
    identity.current.set(users["admin"])
    with pytest.raises(identity.AccessError):
        assignments.get(row["id"])
