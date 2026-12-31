"""Verify queue work without calling a model or copying user documents."""

import pytest

from app import extraction, extraction_stats, polza, store


def scenario(monkeypatch, n=1):
    monkeypatch.setattr(extraction.config, "key", lambda: "mock")
    monkeypatch.setenv("EXTRACT_WORKERS", "2")
    store.initialize()
    with store.LOCK:
        state = store.load()
        state["docs"] = [dict(id="d", bank="alfa", active=True, rows=[], queued=True)]
        state["queue"] = [
            dict(doc="d", image=False, index=i, loc="slot") for i in range(n)
        ]
        store.commit(state)
    monkeypatch.setattr(
        extraction,
        "chunks",
        lambda d: [({"slot": "item" + str(i)}, False) for i in range(n)],
    )
    return extraction_stats.Pass(n)


def run(report, limit=None, day=None):
    n = extraction.process(limit, report=report, day=day)
    data = report.summary(store.load("queue")["queue"], limit)
    assert (
        n
        == data["handled"]
        == sum(
            data[k]
            for k in [
                "completed",
                "deferred",
                "retries",
                "divided",
                "obsolete",
                "incomplete",
            ]
        )
    )
    return data


def test_no_work_or_lane_disabled(monkeypatch):
    report = scenario(monkeypatch)
    monkeypatch.setattr(extraction.config, "key", lambda: None)
    assert run(report)["reason"] == "disabled"
    assert run(report, 0)["reason"] == "off"
    assert extraction_stats.Pass(0, stop="disabled").summary([], 0)["reason"] == "empty"


@pytest.mark.parametrize("blocked", ["day", "budget"])
def test_stop_on_worker_budget_without_mislabeling_an_error(monkeypatch, blocked):
    report = scenario(monkeypatch)

    def denied(*args):
        raise polza.BudgetError("do not send this value to the dashboard")

    monkeypatch.setattr(extraction, "run", denied)
    data = run(report, day="2024-10-01" if blocked == "day" else None)
    assert data["reason"] == blocked and not data["handled"]
    assert data["before"] == data["after"] == 1
    assert "dashboard" not in str(data)


def test_batch_and_complete_are_separate(monkeypatch):
    report = scenario(monkeypatch, 4)
    monkeypatch.setattr(extraction, "run", lambda *a: ([], 0, False))
    step = run(report, 3)
    assert step["reason"] == "batch" and step["completed"] == 3
    assert step["after"] == 1 and not step["added"] and not step["approved"]
    last = run(extraction_stats.Pass(1))
    assert (
        last["reason"] == "finished" and last["completed"] == 1 and last["after"] == 0
    )


def test_failures_are_attempts_not_completed_tasks(monkeypatch):
    report = scenario(monkeypatch, 3)

    def partial(d, part, image):
        if part["slot"] == "item1":
            raise RuntimeError("private")
        return ([], int(part["slot"] == "item2"), False)

    monkeypatch.setattr(extraction, "run", partial)
    step = run(report)
    assert (
        step["reason"] == "errors"
        and step["completed"] == 1
        and step["incomplete"] == 1
    )
    assert (
        step["retries"] == 2
        and step["held"] == step["deferred"] == 1
        and step["handled"] == 5
    )
    assert step["after"] == 1 and "private" not in str(step)


def test_split_not_counted_as_complete_or_new_prices(monkeypatch):
    report = scenario(monkeypatch)
    monkeypatch.setattr(extraction, "chunks", lambda d: [({"slot": "a" * 690}, False)])
    monkeypatch.setattr(
        extraction, "run", lambda d, part, img: ([], 0, len(part["slot"]) > 510)
    )
    data = run(report)
    assert data["divided"] == 1 and data["completed"] == 2 and data["after"] == 0
    assert data["handled"] == 3 and data["reason"] == "finished"


def test_distinguish_proposals_and_confirmations(monkeypatch):
    report = scenario(monkeypatch)
    report.record(
        current=True,
        divided=False,
        error=False,
        attempts=0,
        incomplete=False,
        added=[{}, {"approved": True}, {"approved": False}],
    )
    summary = report.summary([], 1)
    assert summary["added"] == 3 and summary["approved"] == 1


@pytest.mark.parametrize(
    "variant", ["no_provider", "zero", "cutoff", "done", "incomplete", "restart"]
)
def test_completed_crawl_reports_an_independent_extraction_state(monkeypatch, variant):
    from app import cadence, jobs

    scenario(monkeypatch)
    reports = []
    monkeypatch.setattr(jobs.market, "publish", lambda *a, **opts: reports.append(opts))
    monkeypatch.setenv("MODEL_BATCH", "0" if variant == "zero" else "24")

    def run_example(*args):
        if variant == "cutoff":
            raise polza.BudgetError("private diagnostic")
        return [], int(variant == "incomplete"), False

    monkeypatch.setattr(extraction, "run", run_example)
    if variant == "no_provider":
        monkeypatch.setattr(extraction.config, "key", lambda: None)
    jid = jobs.enqueue("all")
    job = store.load("jobs")["jobs"][0]
    jobs.update(
        jid, done=job["keys"], datesChecked=True, classified=True, prioritized=True
    )
    jobs.execute(jid)
    state = store.load("jobs", "schedule")
    item = state["jobs"][0]
    summary = item["extractionSummary"]
    reason = {
        "no_provider": "disabled",
        "zero": "off",
        "cutoff": "budget",
        "done": "finished",
        "incomplete": "incomplete",
        "restart": "finished",
    }[variant]
    assert summary["reason"] == reason
    assert summary["before"] == 1
    assert summary["after"] == int(variant not in {"done", "restart", "incomplete"})
    assert summary["handled"] == int(variant in {"done", "restart", "incomplete"})
    assert summary["completed"] == int(variant in {"done", "restart"})
    assert item["partial"] == (variant not in {"done", "restart"})
    assert reports == [{"partial": item["partial"]}]
    assert cadence.timeline(state)["runs"][0]["extractionSummary"] == summary
    assert "private" not in str(summary)
    if variant == "restart":
        monkeypatch.setattr(
            extraction, "process", lambda *a, **k: pytest.fail("duplicate pass")
        )
        jobs.execute(jid)
        assert store.load("jobs")["jobs"][0]["extractionSummary"] == summary


def test_deactivated_edition_during_read_does_not_create_retries(monkeypatch):
    report = scenario(monkeypatch)

    def interrupted(*args):
        with store.LOCK:
            s = store.load("docs")
            s["docs"][0]["active"] = False
            store.commit(s)
        raise TimeoutError("private")

    monkeypatch.setattr(extraction, "run", interrupted)
    summary = run(report)
    assert summary["obsolete"] == summary["handled"] == 1
    assert not summary["retries"] and not summary["after"]


def test_cached_price_rejected_by_current_checks_is_incomplete(monkeypatch):
    report = scenario(monkeypatch)
    monkeypatch.setattr(
        extraction, "run", lambda *args: ([{"quote": "нет цифр"}], 0, False)
    )
    monkeypatch.setattr(extraction.terms, "verified_numbers", lambda *a: False)
    summary = run(report)
    assert (
        summary["reason"] == "incomplete"
        and summary["completed"] == summary["added"] == 0
    )
    assert store.load("docs")["docs"][0]["incomplete"] == ["slot"]


def test_later_news_check_does_not_hide_last_pass(monkeypatch):
    from app import jobs, main

    store.initialize()
    old, new = (
        extraction_stats.Pass(0).summary([], 1),
        extraction_stats.Pass(1).summary([], 1),
    )
    old.update(at="2027-01-04T08:00:00+03:00")
    new.update(at="2027-01-04T09:37:20+03:00")
    for item in [new, old, None]:
        jid = jobs.enqueue("extract" if item else "news")
        jobs.update(jid, status="done", finished=store.now(), extractionSummary=item)
    for compact in (True, False):
        state = main.state(compact=compact)
        assert state["job"]["target"] == "news"
        assert state["lastExtraction"] == new
