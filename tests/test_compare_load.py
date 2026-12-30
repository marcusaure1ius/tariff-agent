import pytest

from qa.compare_load import ACTIONS, compare


def session(active):
    items = {
        key: dict(name=key, start=i / 100, seconds=1 + i + int(active))
        for i, key in enumerate(ACTIONS)
    }
    items["activity"]["collecting"] = active
    items["data"].update(denied=[401, 403], verified=1)
    items["matrix"].update(verified=1)
    items["voice"].update(matched=4, total=5, missing=["private"])
    items["indices"].update(quotes=2)
    for key in ("rates", "news"):
        items[key].update(steps=1, tokens=0, result_count=1)
    hour = 6 if active else 5
    return dict(
        build="a" * 12,
        active=active,
        same_run=active,
        results=list(items.values()),
        elapsed=8 + int(active),
        started=f"2026-12-30T0{hour}:00:00+03:00",
        ended=f"2026-12-30T0{hour}:00:10+03:00",
    )


def test_load_timings_keep_speech_failures_without_exposing_phrases():
    a, b = session(False), session(True)
    b["results"][0]["matched"] = 3
    r = compare(a, b)
    assert r["elapsed"]["delta"] == r["seconds"]["voice"]["delta"] == 1
    assert r["matches"]["delta"] == -1 and "private" not in str(r)


@pytest.mark.parametrize(
    "broken",
    [
        "build",
        "run",
        "missing",
        "overflow",
        "overlap",
        "cost",
        "access",
        "status",
        "date",
        "duration",
        "boolean",
    ],
)
def test_reject_load_comparison_without_matching_evidence(broken):
    a, b = session(False), session(True)
    if broken == "build":
        b["build"] = "d" * 12
    if broken == "run":
        b["same_run"] = False
    if broken == "missing":
        b["results"].pop()
    if broken == "overflow":
        b["results"][1]["seconds"] = 10
    if broken == "overlap":
        b["results"][1]["start"] = 4
    if broken == "cost":
        b["results"][1]["tokens"] = 3
    if broken == "access":
        b["results"][3]["denied"] = [401]
    if broken == "status":
        b["results"][-1]["collecting"] = False
    if broken == "duration":
        b["elapsed"] = 12
    if broken == "boolean":
        b["results"][0]["seconds"] = True
    if broken == "date":
        b["started"] = a["started"]
    with pytest.raises(ValueError):
        compare(a, b)
