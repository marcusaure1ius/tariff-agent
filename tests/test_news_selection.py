"""Explicit filters copied from the archive take precedence over inferred intent."""

import pytest
from pydantic import ValidationError
from test_assignments import at, drain
from test_assignments import users as users
from test_news_watch import page

from app import (
    assignments,
    identity,
    news_archive,
    news_watch,
    research,
    research_plan,
    research_tools,
    snapshots,
    task_runner,
)
from app.task_spec import Task

NOW = at("2026-12-31 09:00")


def make(**edits):
    defaults = dict(
        title="Market Watch · Сбер и депозиты",
        goal="Следи за темой «Сбер и депозиты»",
        banks=[],
        products=[],
        newsFilter=dict(phrase="Сбер и депозиты", topic="main"),
        sources=["news"],
        steps=1,
        when=dict(kind="event", interval=60),
        condition=dict(kind="news"),
    )
    return Task(**(defaults | edits))


def find(spec, rows, profile=None):
    req = next(spec.requests(NOW))
    durable = research_plan.Request.model_validate_json(req.model_dump_json())
    state = research_plan.prepare(durable, profile)
    wire = research_plan.read_request(durable, state, "news")
    stored = research_tools.Read.model_validate_json(wire.model_dump_json())
    return research_tools.market_report(stored, dict(news=rows, sources=[]))


@pytest.mark.parametrize(
    "topic",
    [
        "main",
        "all",
        "tariff",
        "product",
        "market",
        "review",
        "ignore",
        "innovation",
        "partnership",
        "promo",
    ],
)
def test_subscription_matches_archive_including_editorial_mentions_and_events(topic):
    rows = [
        page(i, title="Все про СБЕР и депозиты", bank=b, topic=t, event=e)
        for i, (b, t, e) in enumerate(
            [
                ("sber", "tariff", ""),
                ("tbank", "product", "innovation"),
                ("vtb", "market", "partnership"),
                ("alfa", "review", "promo"),
                ("", "ignore", ""),
            ]
        )
    ]
    rows.append(page(10, title="Изменения в тарифах"))
    selected = make(newsFilter={"phrase": "Сбер и депозиты", "topic": topic})
    expected = news_archive.select(rows, size=12, topic=topic, q="Сбер и депозиты")
    actual = find(selected, rows)
    assert actual["count"] == expected["total"] > 0
    assert [r["url"] for r in actual["items"]] == [n["url"] for n in expected["items"]]
    assert all(r["matchedField"] == "title" for r in actual["items"])


@pytest.mark.parametrize("field", ["title", "source", "meaning", "summary"])
def test_phrase_and_explicit_products_match_on_any_publication_date(field):
    phrase = "Факт о РАСЧЁТНОМ   счете"
    criteria = dict(phrase=phrase, topic="all")
    row = page(
        1,
        **{field: "Факт о расчетном счёте"},
        bank="vtb",
        directions=["overnight"],
        undated=True,
    )
    assert find(make(newsFilter=criteria, banks=["sber"]), [row])["count"] == 0
    assert find(make(newsFilter=criteria, products=["savings"]), [row])["count"] == 0
    spec = make(newsFilter=criteria, products=["overnight"], banks=["vtb"])
    req = next(spec.requests(NOW))
    assert req.scenario is None
    (item,) = find(spec, [row])["items"]
    assert (
        item["date"] == "" and item["matchedField"] == field and item["kind"] == "news"
    )


def test_explicit_news_only_never_enters_the_tariff_or_site_planner():
    task = make(goal="Сравни пакет РКО в Райффайзенбанке по сайту. Хочу депозит.")
    req = next(task.requests(NOW))
    state = research_plan.prepare(req, None)
    assert (
        state["plan"] == ["news"]
        and state["product"] == ""
        and not state["packageLookup"]
    )
    assert find(task, [page(9, title="Сбер и депозиты", bank="vtb")])["count"] == 1
    manual = make(products=["tax"], newsFilter=dict(topic="promo"))
    req = next(manual.requests(NOW))
    assert req.product == "tax" and not req.scenario


def test_selected_news_does_not_affect_other_tools():
    task = make(sources=["news", "coverage"], steps=2, query="Статус")
    req = next(task.requests(NOW))
    state = research_plan.prepare(req, None)
    assert set(state["plan"]) == {"news", "coverage"}
    ordinary = research_plan.read_request(req, state, "coverage")
    assert "newsFilter" not in ordinary.model_dump() and ordinary.query == "Статус"
    news = research_plan.read_request(req, state, "news")
    assert news.newsFilter.phrase == "Сбер и депозиты"
    assert find(task, [page(1, title=news.newsFilter.phrase)])["count"] == 1
    old = make(newsFilter=None)
    assert "newsFilter" not in old.model_dump()
    assert "newsFilter" not in next(old.requests(NOW)).model_dump()


@pytest.mark.parametrize(
    "selection",
    [
        {"topic": "unknown"},
        {"topic": "tariff", "product": "rko"},
        {"phrase": "\x00"},
        {"phrase": "—"},
        {"phrase": "a\nb"},
        {"phrase": "а" * 161},
        {"phrase": ["слово"]},
        {"start": "2026-12-15"},
    ],
)
def test_invalid_or_expiring_filters_are_not_silently_ignored(selection):
    with pytest.raises(ValidationError):
        make(newsFilter=selection)


def test_selection_needs_a_news_step_and_is_not_an_exchange_filter():
    assert news_watch.Selection(phrase="  проба  ").phrase == "проба"
    with pytest.raises(ValidationError):
        make(sources=["coverage"], condition=None)
    with pytest.raises(ValidationError):
        research_plan.Request(
            question="Лента", newsFilter={}, independent=True, readers=["coverage"]
        )
    with pytest.raises(ValidationError):
        research_plan.Request(
            question="Лента",
            newsFilter={},
            independent=True,
            readers=["news"],
            published=dict(news={}),
            product="rko",
        )


@pytest.mark.parametrize("team", [None, "rko"])
def test_draft_does_not_arm_a_task_then_alerts_once_on_correct_selection(
    users, monkeypatch, team
):
    articles = [
        page(
            20,
            title="Сбер и депозиты",
            bank="alfa",
            event="partnership",
            topic="market",
        )
    ]
    monkeypatch.setattr(
        snapshots,
        "news_projection",
        lambda f, *args: f({"sources": [], "news": articles}),
    )
    now = NOW
    monkeypatch.setattr(identity, "now", lambda: now)
    spec = make(newsFilter=dict(phrase="Сбер и депозиты", topic="partnership"))
    command = assignments.Save(
        action="draft", task=spec, team=team, requestId="local-news-draft"
    )
    created = assignments.update(command)
    key = created["id"]
    assert assignments.update(command)["id"] == key and created["next"] is None
    assert not task_runner.dispatch() and not research.recent()["items"]
    assert created["task"]["newsFilter"] == spec.newsFilter.model_dump()
    assignments.update(
        assignments.Save(id=key, version=1, action="confirm", team=team, task=spec)
    )

    def cycle(hit):
        nonlocal now
        now = assignments.get(key)["next"]
        assert task_runner.dispatch()
        drain()
        result = assignments.get(key)["history"][0]
        assert result["alert"] == hit and result["status"] == "done"
        return research.details(result["studies"][0]["study"])

    assert cycle(False)["outputs"][0]["count"] == 1
    articles.extend(
        [
            page(21, event="innovation", title="Сбер и депозиты"),
            page(22, title="Иная тема", event="partnership"),
        ]
    )
    assert cycle(False)["outputs"][0]["count"] == 1
    articles.append(
        page(
            23,
            title="Сбер и депозиты",
            event="partnership",
            bank="vtb",
            date="2026-12-10",
        )
    )
    report = cycle(True)
    assert report["outputs"][0]["items"][0]["url"] == articles[-1]["url"]
    assert "newsDelta" not in report["outputs"][0]
    cycle(False)
    spec.newsFilter.topic = "innovation"
    assignments.update(
        assignments.Save(id=key, version=2, action="confirm", team=team, task=spec)
    )
    assert cycle(False)["outputs"][0]["items"][0]["url"] == articles[1]["url"]
