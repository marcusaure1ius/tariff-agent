"""A release published last week can enter today's feed below the preview cap."""

import json

import pytest
from pydantic import ValidationError
from test_assignments import at, drain
from test_assignments import users as users
from test_news_archive import article

from app import assignments as tasks
from app import (
    identity,
    identity_db,
    news_watch,
    research,
    research_tools,
    snapshots,
    task_runner,
    task_signals,
)
from app.task_spec import Condition, Task

ALERT = Condition(kind="news")
DAY = "2026-12-30"


def page(n, **kwargs):
    return article(
        n,
        **(
            {"bank": "sber", "date": DAY, "title": f"Тарифы для бизнеса, раздел {n}"}
            | kwargs
        ),
    )


def report(rows, old=None, **kwargs):
    spec = {
        "question": "Новости банков",
        "tool": "news",
        "independent": True,
        "market": True,
        "newsWatch": dict(known=(old or {}).get("newsSeen")),
    } | kwargs
    req = research_tools.Read.model_validate_json(json.dumps(spec))
    result = research_tools.market_report(req, {"news": rows, "sources": []})
    return dict(result, tool="news")


def observe(rows, old=None, **kwargs):
    data = report(rows, old, **kwargs)
    return task_signals.evaluate(ALERT, old, [data])


def test_missed_backdated_item_is_first_even_if_other_stories_fill_the_report():
    rows = [page(i) for i in range(25)]
    late = page(99, date="2026-12-15", title="Изменения в тарифах для бизнеса")
    assert late["url"] not in [
        r["url"] for r in report(rows + [late], newsWatch=None)["items"]
    ]
    before, hit, text, gap = observe(rows)
    assert not hit and not gap and "25" in text
    assert len(before["newsSeen"]) == 25
    delta = report(rows + [late], before)
    assert len(delta["items"]) == 12 and delta["count"] == 26
    assert (
        delta["items"][0]["url"] == late["url"] and delta["items"][0]["newPublication"]
    )
    assert not any(x["newPublication"] for x in delta["items"][1:])
    assert "_newsKey" not in str(delta)
    after, hit, text, gap = task_signals.evaluate(ALERT, before, [delta])
    assert hit and not gap and "публикаций · 1" in text
    assert len(after["newsSeen"]) == 26
    assert not observe(list(reversed(rows + [late])), after)[1]
    assert not observe(rows, after)[1]
    assert not observe([late], after)[1]


@pytest.mark.parametrize("size", [0, 1, 11, 12, 13, 601, 2400])
def test_every_known_link_is_preserved_independently_of_preview_and_general_cursor(
    size,
):
    rows = [page(i) for i in range(size)]
    old, hit, _, gap = observe(rows)
    assert not hit and not gap and len(old["newsSeen"]) == size
    unchanged = observe(list(reversed(rows)), old)
    assert unchanged == (old, False, "Новых совпадений нет.", False)
    burst = [page(-i - 1, date="2026-11-30") for i in range(19)] + rows
    result = report(burst, old)
    assert result["newPublications"] == 19
    assert len(result["items"]) == 12 and all(
        i["newPublication"] for i in result["items"]
    )
    stamp, hit, text, gap = task_signals.evaluate(ALERT, old, [result])
    assert len(stamp["newsSeen"]) == size + 19 and hit and not gap and "· 19" in text
    assert not observe(burst, stamp)[1]


@pytest.mark.parametrize(
    "suffix", ["/", "?utm_campaign=ad", "?UTM_MEDIUM=news", "#intro"]
)
def test_utm_fragments_date_enrichment_and_duplicate_items_do_not_repeat_alerts(suffix):
    row = page(1, undated=True)
    old = observe([row])[0]
    archive = [page(2, url=row["url"] + suffix), page(3, duplicate=True)]
    updates = report(archive, old)
    assert updates["count"] == 1 and not updates["items"][0]["newPublication"]
    assert not task_signals.evaluate(ALERT, old, [updates])[1]
    assert observe([page(4, url=row["url"] + "?doc=2025")], old)[1]


def test_identical_story_in_two_products_counts_once_without_duplicating_other_alerts():
    initial = observe([])[0]
    for c in (ALERT, Condition(kind="changed")):
        bank = page(1, directions=["tax", "rko"])
        steps = [report([bank], initial, product=product) for product in ["tax", "rko"]]
        active, hit, note, gap = task_signals.evaluate(c, initial, steps)
        assert hit and "· 1" in note and not gap
        assert len(active["newsSeen"]) == 1
    price = dict(
        tool="rates",
        items=[
            dict(
                bank="sber",
                title="Платёж",
                url="https://news.example.org/transfer",
                text="15",
            )
        ],
    )
    first, hit, _, gap = task_signals.evaluate(c, None, [price, report([page(1)])])
    assert not hit and not gap
    second, hit, note, gap = task_signals.evaluate(
        c, first, [price, report([page(1)], first)]
    )
    assert not hit and not gap and second == first
    price["items"][0]["text"] = "20"
    third, hit, note, gap = task_signals.evaluate(
        c, second, [price, report([page(1), page(2)], second)]
    )
    assert hit and not gap and "· 2" in note and len(third["newsSeen"]) == 2
    assert task_signals.evaluate(c, third, [price])[0]["newsSeen"] == third["newsSeen"]


def test_updated_rss_entry_is_new_once_and_correcting_its_clock_is_silent():
    row = page(1, rss=True, source="news-channel", summary="Начальные условия")
    old = observe([row])[0]
    updated = row | dict(rssEdit={"number": 1}, summary="Условия изменились")
    stamp, hit, _, gap = observe([updated], old)
    assert hit and not gap
    assert not observe([updated | dict(date="2026-12-29")], stamp)[1]
    assert observe([updated | dict(rssEdit={"number": 2})], stamp)[1]


def test_market_watch_scope_is_applied_before_saving_the_baseline():
    spec = dict(
        newsWatch={"bank": "sber"}, product="rko", banks=["sber", "vtb"], query="тарифы"
    )
    rows = [
        page(1),
        page(2, bank="vtb"),
        page(3, bank="alfa"),
        page(4, directions=["tax"]),
        page(5, title="Планы на выходные"),
        page(6, url="javascript:bad"),
        page(7, duplicate=True),
    ]
    data = report(rows, **spec)
    assert (
        len(data["newsDelta"]["added"]) == 1
        and data["items"][0]["url"] == rows[0]["url"]
    )
    assert "newsDelta" not in report(rows, newsWatch=None)
    plain = research_tools.Read(question="Новости банков", tool="news")
    assert "newsWatch" not in plain.model_dump(mode="json")


def test_first_cycle_after_upgrade_bootstraps_instead_of_alerting_for_old_items():
    prior = {"seen": ["a" * 64], "current": {}}
    stamp, hit, note, gap = observe([page(i) for i in range(36)], prior)
    assert not hit and not gap and "полная выборка" in note
    assert len(stamp["newsSeen"]) == 36
    assert observe([page(99)], stamp)[1]


@pytest.mark.parametrize(
    "damaged",
    [
        None,
        {},
        {"initial": True, "added": []},
        {"initial": False, "added": ["bad"]},
        {"initial": 0, "added": []},
        {"initial": False, "added": {}},
        {"initial": False, "added": [], "extra": 0},
    ],
)
def test_broken_or_legacy_worker_preserves_cursor(damaged):
    prior = observe([page(1)])[0]
    data = report([page(2)], prior)
    if damaged is None:
        data.pop("newsDelta")
    else:
        data["newsDelta"] = damaged
    stamp, hit, _, gap = task_signals.evaluate(ALERT, prior, [data])
    assert gap and not hit and stamp == prior


def test_no_silent_loss_or_mass_alert_if_capacity_is_exceeded(monkeypatch):
    monkeypatch.setattr(news_watch, "LIMIT", 3)
    old = observe([page(1), page(2)])[0]
    overflow = report([page(3), page(4)], old)
    assert (
        overflow["gaps"] and "Сузьте" in overflow["summary"] and not overflow["items"]
    )
    for steps in ([overflow], [report([page(3)], old), report([page(4)], old)]):
        stamp, hit, _, gap = task_signals.evaluate(ALERT, old, steps)
        assert gap and not hit and stamp == old


@pytest.mark.parametrize(
    "wrong", [["x"], ["a" * 63], ["F" * 64], [1], ["0" * 65], ["b" * 64] * 32001]
)
def test_internal_wire_format_does_not_accept_free_text(wrong):
    with pytest.raises(ValidationError):
        news_watch.Cursor(known=wrong)


@pytest.mark.parametrize("team", [None, "rko"])
@pytest.mark.parametrize("kind", ["changed", "news"])
def test_task_worker_discovers_a_late_article_and_hides_cross_run_state(
    users, monkeypatch, team, kind
):
    stamp = at("2027-01-04 08:00")
    monkeypatch.setattr(identity, "now", lambda: stamp)
    rows = [page(i) for i in range(25)]
    monkeypatch.setattr(
        snapshots, "news_projection", lambda f, *keys: f({"news": rows, "sources": []})
    )
    wire = []

    def isolated(request):
        wire.append(request.newsWatch)
        return research_tools.execute(
            research_tools.Read.model_validate_json(request.model_dump_json())
        )

    monkeypatch.setattr(research, "read", isolated)
    spec = Task(
        title="Новые публикации",
        goal="Новости бизнеса",
        sources=["news"],
        products=["rko"],
        banks=["sber"],
        when={"kind": "weekly"},
        condition=dict(kind=kind),
        steps=1,
    )
    key = tasks.update(tasks.Save(team=team, action="confirm", task=spec))["id"]

    def run():
        nonlocal stamp
        stamp = tasks.get(key)["next"]
        assert task_runner.dispatch()
        drain()
        run = tasks.get(key)["history"][0]
        study = run["studies"][0]["study"]
        report = research.details(study)
        assert (
            "newsDelta" not in str(report)
            and "newsWatch" not in str(report)
            and "newsSeen" not in str(report)
        )
        assert run["status"] == "done" and not report["partial"]
        return run, report

    initial, report1 = run()
    assert not initial["alert"] and wire[-1].known is None
    rows.append(page(99, title="Изменения в тарифах для бизнеса", date="2026-12-15"))
    alert, report2 = run()
    assert alert["alert"] and "· 1" in alert["message"]
    assert len(wire[-1].known) == 25
    assert report2["outputs"][0]["items"][0]["url"] == rows[-1]["url"]
    assert report2["report"]["highlights"][0] == {"step": 1, "item": 0}
    assert "newsDelta" not in json.dumps(tasks.get(key))
    assert not run()[0]["alert"]
    with identity_db.connect() as c:
        stored = c.one("SELECT baseline FROM assignments WHERE id=?", (key,))
        assert len(json.loads(stored["baseline"])["newsSeen"]) == 26
        history = c.one(
            "SELECT observation FROM assignment_runs WHERE id=?", (alert["id"],)
        )
        value = json.loads(history["observation"])
        assert value["newsTotal"] == 26 and "newsSeen" not in value
    identity.current.set(users["other"])
    with pytest.raises(identity.AccessError):
        research.details(report1["id"])
    with pytest.raises(identity.AccessError):
        tasks.get(key)
    identity.current.set(users["editor"])
    edited = spec.model_copy(update={"title": "Утренние новости"})
    tasks.update(
        tasks.Save(id=key, team=team, task=edited, version=1, action="confirm")
    )
    assert not run()[0]["alert"]
    assert len(wire[-1].known) == 26
    changed = spec.model_copy(update={"query": "новое условие"})
    tasks.update(
        tasks.Save(id=key, team=team, task=changed, version=2, action="confirm")
    )
    assert not run()[0]["alert"] and wire[-1].known is None
    rows.append(page(199, title="Новое условие обслуживания для бизнеса"))
    assert run()[0]["alert"] and wire[-1].known == []


def test_regular_research_uses_date_order_and_no_assignment_state(users, monkeypatch):
    rows = [page(i) for i in range(25)]
    monkeypatch.setattr(
        snapshots, "news_projection", lambda f, *keys: f({"news": rows, "sources": []})
    )
    spec = Task(
        title="Сводка", goal="Новости", sources=["news"], banks=["sber"], steps=1
    )
    req = next(spec.requests(at("2027-01-04 09:30")))
    plain = research.create(req)
    drain()
    report = research.details(plain["id"])
    step = report["outputs"][0]
    assert step["count"] == 25 and len(step["items"]) == 12
    assert "newsDelta" not in step and "newPublication" not in step["items"][0]


def test_broken_news_does_not_swallow_a_confirmed_price_change():
    c = Condition(kind="changed")
    price = {
        "tool": "rates",
        "items": [
            {
                "bank": "sber",
                "url": "https://example.org/p",
                "title": "Оплата",
                "text": "15",
            }
        ],
    }
    old = task_signals.evaluate(c, None, [price, report([page(1)])])[0]
    previous = old["newsSeen"]
    bad = report([page(2)], old)
    bad["newsDelta"]["added"] = []
    changed = price["items"][0]
    changed["text"] = "18"
    stamp, alert, note, gap = task_signals.evaluate(c, old, [bad, price])
    assert alert and gap and "· 1" in note and "Проверьте охват" in note
    assert stamp["newsSeen"] == previous
    assert not task_signals.evaluate(c, stamp, [bad, price])[1]
    assert task_signals.evaluate(c, stamp, [report([page(2)], stamp), price])[1]


def test_known_hash_cannot_be_accepted_as_a_new_publication():
    old = observe([page(1)])[0]
    data = report([page(2)], old)
    data["newsDelta"]["added"] = old["newsSeen"]
    stamp, hit, _, gap = task_signals.evaluate(ALERT, old, [data])
    assert gap and not hit and stamp == old
