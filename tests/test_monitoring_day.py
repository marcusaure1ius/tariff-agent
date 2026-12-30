import pytest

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
    assert data["scheduledSummary"]["needsCheck"] is None
    state["digests"] = [
        dict(
            day="2026-12-29",
            cutoff="09:00",
            created="2026-12-29T09:00:17+03:00",
            partial=True,
            outstanding=[],
            missing=["A", "B"],
        )
    ]
    summary = qa.report(state, "2026-12-29")["scheduledSummary"]
    assert summary["needsCheck"] == 2 and summary["outstanding"] == 0
    assert data["modelCost"] == "0.3" and data["seconds"] == 5400
    for job in state["jobs"]:
        job["scheduled"] = job["started"][:16]
    assert qa.report(state, "2026-12-29")["scheduledSlotsMet"]
    for j in state["jobs"]:
        j["scheduleAtCreation"] = dict(state["schedule"])
    state["schedule"].update(times=["13:00"], days=[])
    measured = qa.report(state, "2026-12-29")
    assert measured["scheduleSource"] == "atCreation" and measured["scheduledSlotsMet"]
    state["jobs"][1]["scheduleAtCreation"]["times"] = ["13:00"]
    ambiguous = qa.report(state, "2026-12-29")
    assert ambiguous["scheduleSource"] == "mixed"
    assert not ambiguous["scheduledSlotsMet"] and ambiguous["scenario"] is None
    state["jobs"][1]["scheduleAtCreation"] = state["jobs"][0]["scheduleAtCreation"]
    state["jobs"][0]["results"] = {}
    data = qa.report(state, "2026-12-29")
    assert not data["scheduledSlotsMet"] and data["scenario"] is None
    assert data["runs"][0]["unlinked"] == ["a"]


def test_old_days_cannot_be_scored_using_a_later_address_book(monkeypatch):
    monkeypatch.setattr(qa, "registry", lambda _: ["a"])
    monkeypatch.setattr(qa, "feeds", lambda _: [])
    state = store.defaults({})
    first = dict(url="https://a.test/terms", kind="terms")
    when = "2026-12-29T06:00:00+03:00"
    job = dict(
        target="all", keys=["a"], done=["a"], status="done", started=when, finished=when
    )
    record = dict(date=when, key="a", attempts=[dict(url=first["url"], state="ok")])
    state.update(jobs=[job], check_history=[record])
    unknown = qa.report(state, "2026-12-29")
    assert (
        unknown["runs"][0]["registered"] is None
        and not unknown["allAddressesAttempted"]
    )
    one = [dict(build="a1", profiles={"a": [first]})]
    restored = qa.report(state, "2026-12-29", one)
    assert restored["allAddressesAttempted"] and restored["runs"][0]["reconstructed"]
    assert restored["runs"][0]["build"] == "a1"
    with pytest.raises(ValueError):
        qa.report(state, "2026-12-29", one * 2)
    record["roster"] = qa.roster.measure([first], record)
    assert qa.report(state, "2026-12-29")["allAddressesAttempted"]
    one[0]["profiles"]["a"].append(dict(url="https://a.test/deposit", kind="page"))
    with pytest.raises(ValueError):
        qa.report(state, "2026-12-29", one)
