from app import cadence, store
from qa import monitoring_day as qa


def run(hour, spend, seconds, reads, scheduled=None):
    begin = f"2026-12-29T{hour}:00:00+03:00"
    end = f"2026-12-29T{hour}:45:00+03:00"
    job = dict(
        target="all",
        started=begin,
        finished=end,
        scheduled=scheduled,
        keys=["a", "b", "rss"],
        done=["a", "b", "rss"],
        cost=spend,
        status="partial",
    )
    checks = [
        dict(
            key=k,
            date=begin,
            count=1,
            failed=[],
            freshness=dict(
                tariffs=dict(status="partial" if k in reads else "failed"),
                news=dict(status="checked"),
            ),
        )
        for k in job["keys"]
    ]
    result = qa.summarize_run(job, checks, ["a", "b"], ["rss"])
    result["seconds"] = seconds
    result.update(observed=reads)
    return result


def test_model_estimates_elapsed_between_same_bank_checks_and_never_claims_failed_reads():
    runs = [
        run("06", 0, 2600, {"a": 1200, "b": 2300}),
        run("12", 0, 2700, {"a": 2200}),
        run("18", 0, 3050, {"a": 700, "b": 300}),
    ]
    replay = qa.model_day(runs, "2026-12-29", cadence.DEFAULT)
    assert replay["simulation"] and replay["consistentBanks"] == 1
    assert replay["daytimeSeconds"] == [6 * 3600 + 1000, 6 * 3600 - 1500]
    assert replay["overnightSeconds"] == 12 * 3600 + 500
    assert replay["firstReady"] == "2026-12-29T06:43:20+03:00"
    assert (
        runs[1]["counters"]["tariffs.failed"] == 1
        and runs[1]["counters"]["feeds.read"] == 1
    )
    assert not qa.model_day(runs[:2], "2026-12-29", cadence.DEFAULT)
    runs[2]["covered"] = False
    assert not qa.model_day(runs, "2026-12-29", cadence.DEFAULT)


def test_modeled_schedule_handles_queue_buildup_and_unavailable_banks():
    runs = [run("06", 0, 25200, {}), run("12", 0, 25000, {}), run("18", 0, 50000, {})]
    r = qa.model_day(runs, "2026-12-29", cadence.DEFAULT)
    assert r["queueSeconds"] == [0, 3600, 7000]
    assert r["overflowSeconds"] == 13800
    assert r["overnightSeconds"] is None


def test_a_manual_run_is_not_a_scheduled_day_or_a_cutoff(monkeypatch):
    monkeypatch.setattr(qa, "registry", lambda s: ["a"])
    monkeypatch.setattr(qa, "feeds", lambda s: [])
    state = store.defaults({})
    for hour in ("06", "12", "18"):
        begin = f"2026-12-29T{hour}:00:00+03:00"
        job = dict(
            started=begin,
            finished=f"2026-12-29T{hour}:30:00+03:00",
            scheduled=None,
            target="all",
            status="done",
            keys=["a"],
            done=["a"],
            cost=0.1,
            results={"a": {"captureId": hour}},
        )
        state["jobs"].append(job)
        state["check_history"].append(
            dict(
                captureId=hour,
                key="a",
                date=begin,
                freshness=dict(tariffs=dict(status="checked")),
            )
        )
    state["check_history"].append(
        dict(state["check_history"][0], captureId="different")
    )
    data = qa.report(state, "2026-12-29")
    assert not data["scheduledSlotsMet"]
    assert data["scenario"]["simulation"]
    assert data["scheduledSummary"]["created"] is None
    assert data["modelCost"] == "0.3" and data["seconds"] == 5400
    for job in state["jobs"]:
        job["scheduled"] = job["started"][:16]
    assert qa.report(state, "2026-12-29")["scheduledSlotsMet"]
    state["jobs"][0]["results"] = {}
    data = qa.report(state, "2026-12-29")
    assert not data["scheduledSlotsMet"] and data["scenario"] is None
    assert data["runs"][0]["unlinked"] == ["a"]
