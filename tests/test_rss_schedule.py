"""Short RSS reads use spare worker time. They are never a tariff or billing job."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app import (
    briefing,
    cadence,
    collect,
    crawl,
    extraction,
    feed,
    jobs,
    main,
    market,
    process_capture,
    publications,
    rss_schedule,
    store,
)
from app.sources import FEEDS


def at(hour, minute=0, day=29):
    return datetime(2026, 12, day, hour, minute, tzinfo=store.TZ)


def arrange(monkeypatch, minutes=60):
    monkeypatch.setenv("RADAR_SCHEDULER", "on")
    monkeypatch.delenv("RADAR_COLLECTOR", raising=False)
    monkeypatch.setattr(store, "now", lambda: at(2).isoformat())
    with store.LOCK:
        state = store.load()
        state["schedule"].update(days=[1], rssMinutes=minutes)
        store.commit(state)


def avoid(*args, **kwargs):
    pytest.fail(
        "A lightweight RSS read must not fetch a bank, call a model, process tariffs or publish a digest"
    )


def mock_listings(monkeypatch):
    def fetch(url, domains):
        assert url in FEEDS.values()
        link = "https://" + domains[0] + "/press/qa"
        return (
            "<rss><channel><item><title>Переводы для бизнеса "
            + domains[0]
            + "</title><link>"
            + link
            + "</link></item></channel></rss>"
        ).encode(), url

    monkeypatch.setattr(collect, "fetch", fetch)
    for module, method in (
        (collect, "classify"),
        (feed, "enrich"),
        (crawl, "collect"),
        (extraction, "process"),
        (briefing, "prioritize"),
        (publications, "fill_missing"),
        (market, "publish"),
    ):
        monkeypatch.setattr(module, method, avoid)


def test_tick_is_atomic_and_new_read_does_not_touch_banks_or_cost(monkeypatch):
    arrange(monkeypatch)
    mock_listings(monkeypatch)
    with ThreadPoolExecutor(4) as runners:
        list(runners.map(jobs.tick, [at(2)] * 4))
    (job,) = store.load()["jobs"]
    assert job["rssMinutes"] == 60 and not job["scheduled"]
    assert set(job["keys"]) == set(FEEDS)
    jobs.execute(job["id"])
    state = store.load()
    assert (
        not state["digests"] and not state["schedule"]["last"] and not state["history"]
    )
    assert len(state["news"]) == 3
    assert all(r["model"] == "Правила" for r in state["news"])
    finished = state["jobs"][0]
    assert (
        finished["cost"] == 0
        and finished["status"] == "done"
        and len(finished["done"]) == 3
    )
    visual = cadence.timeline(state, at(2, 5))
    assert len(visual["slots"]) == 3 and not visual["runs"] and not visual["queued"]
    summary = visual["rss"]
    assert summary["last"]["new"] == 3 and summary["last"]["checked"] == 3
    assert summary["next"] == at(3).isoformat(timespec="minutes")
    jobs.tick(at(2, 59))
    assert len(store.load()["jobs"]) == 1
    jobs.tick(at(4, 59))
    second, previous = store.load()["jobs"]
    assert second["created"] == at(4, 59).isoformat() and previous == finished
    assert second["status"] == "queued"
    monkeypatch.setattr(store, "now", lambda: at(4, 59).isoformat())
    jobs.execute(second["id"])
    summary = cadence.timeline(store.load(), at(5))["rss"]
    assert summary["last"]["new"] == 0 and summary["last"]["checked"] == 3
    assert len(store.load()["news"]) == 3


def test_full_run_and_running_work_take_precedence_and_no_replay(monkeypatch):
    arrange(monkeypatch, 30)
    jobs.tick(at(6))
    (full,) = store.load()["jobs"]
    assert full["target"] == "all" and full["scheduled"] == "2026-12-29T06:00"
    jobs.update(full["id"], status="running", started=at(6, 1).isoformat())
    for m in [15, 30, 45]:
        jobs.tick(at(7, m))
    assert len(store.load()["jobs"]) == 1
    jobs.update(
        full["id"], status="done", finished=at(7, 55).isoformat(), done=full["keys"]
    )
    jobs.tick(at(8, 24))
    assert len(store.load()["jobs"]) == 1
    jobs.tick(at(8, 25))
    rss, old = store.load()["jobs"]
    assert rss["rssMinutes"] == 30 and old["id"] == full["id"]
    with patch.object(market, "publish", wraps=market.publish) as publish:
        jobs.tick(at(9))
    publish.assert_called_once_with(
        at(9), partial=False, cutoff="09:00", outstanding=[]
    )
    state = store.load()
    assert state["schedule"]["last"] == full["scheduled"]
    assert len(state["jobs"]) == 2 and not state["digests"][0]["outstanding"]
    # The fixture has no bank files. The digest still discloses those gaps.
    assert state["digests"][0]["partial"] and state["digests"][0]["missing"]
    # An underway quick check must not be mistaken for a manual news request.
    manual = jobs.enqueue("news")
    assert manual != rss["id"] and jobs.enqueue("news") == manual


@pytest.mark.parametrize("flag", ["days", "interval", "env"])
def test_recheck_pause_before_pending_read_or_restart(monkeypatch, flag):
    arrange(monkeypatch)
    jobs.tick(at(2))
    (first,) = store.load()["jobs"]
    if flag == "env":
        monkeypatch.setenv("RADAR_SCHEDULER", "off")
    else:
        with store.LOCK:
            state = store.load()
            state["schedule"].update(
                {"days": []} if flag == "days" else {"rssMinutes": 0}
            )
            store.commit(state)
    monkeypatch.setattr(collect, "fetch", avoid)
    jobs.execute(first["id"])
    jobs.tick(at(4))
    (row,) = store.load()["jobs"]
    assert row["status"] == "cancelled" and not row["done"]
    assert not store.load()["checks"]


def test_rss_only_external_capture_keeps_resume_and_missing_signals(monkeypatch):
    arrange(monkeypatch)
    mock_listings(monkeypatch)
    monkeypatch.setenv("RADAR_COLLECTOR", "external")
    jobs.tick(at(2))
    (job,) = store.load()["jobs"]
    jobs.update(
        job["id"],
        status="running",
        done=[job["keys"][0]],
        results={job["keys"][0]: dict(rssWindow=dict(new=4, changed=2, dated=1))},
    )
    calls = []

    def external(jid, key, *, rss_only):
        assert key in FEEDS and jid == job["id"] and rss_only
        calls.append(key)
        result = {
            "captureId": jobs.identity("capture.v1", jid, key),
            "count": 0,
            "failed": [],
            "logs": [[FEEDS[key], "RSS"]],
            "rssWindow": dict(
                new=0, dated=1, changed=0, noOverlap=key == job["keys"][-1]
            ),
        }
        market.save_check(key, result)
        return 0

    monkeypatch.setattr(process_capture, "run", external)
    jobs.execute(job["id"])
    assert sorted(calls) == sorted(job["keys"][1:])
    state = store.load()
    assert state["jobs"][0]["status"] == "partial" and not state["jobs"][0]["errors"]
    assert rss_schedule.summary(state["jobs"][0]) == dict(
        checked=3, total=3, new=4, changed=2, dated=3, gaps=1
    )
    assert not state["digests"]


def test_missing_rss_does_not_fall_back_to_scraping_a_bank(monkeypatch):
    arrange(monkeypatch)
    monkeypatch.setattr(crawl, "collect", avoid)
    monkeypatch.setattr(process_capture.db, "dedicated", avoid)
    with pytest.raises(ValueError, match="нет в реестре"):
        process_capture.run("id", "alfa", rss_only=True)


def test_api_disabled_by_default_preserves_old_clients_and_moscow_days(monkeypatch):
    monkeypatch.setenv("RADAR_SCHEDULER", "on")
    with TestClient(main.app, headers={"X-Tariff": "local"}) as client:

        def send(**fields):
            return client.post(
                "/api/schedule",
                json={"days": [1], "times": ["06:00", "12:00"], **fields},
            )

        assert send().json()["rssMinutes"] == 0
        for invalid in (-1, 1, 15, 900, "30", None):
            assert send(rssMinutes=invalid).status_code == 422
        for allowed in (30, 60, 120):
            assert send(rssMinutes=allowed).status_code == 200
            assert send().json()["rssMinutes"] == allowed
        jobs.tick(at(3, day=30))
        assert not store.load()["jobs"]
        next_day = cadence.timeline(store.load(), at(3, day=30))["rss"]["next"]
        assert datetime.fromisoformat(next_day) == at(0) + timedelta(days=7)
        assert send(days=[], rssMinutes=60).status_code == 200
        assert cadence.timeline(store.load(), at(2))["rss"]["next"] is None
        assert send(rssMinutes=0).status_code == 200
        assert not cadence.timeline(store.load(), at(2))["rss"]
