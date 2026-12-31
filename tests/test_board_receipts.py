"""A comparison on the local board is never release evidence."""

import json

import pytest

from planning import board
from qa import receipts, release

ACTIVE = "c" * 40
STAGE = "a" * 40


@pytest.fixture
def sample(tmp_path, monkeypatch):
    base = tmp_path.resolve()
    reports = base / ".local" / "reports"
    monkeypatch.setattr(receipts, "ROOT", base)
    monkeypatch.setattr(board, "CACHE", base / "board-cache.json")
    monkeypatch.setattr(board, "render", lambda: None)
    board.write(
        board.CACHE,
        dict(
            deployment=dict(
                commit=STAGE[:12], at="2026-12-30T22:00:00Z", version="1.0.0-dev"
            )
        ),
    )
    current = reports / ACTIVE / "checks"
    deployed = reports / STAGE / "checks"
    for directory, which, revision, status in (
        (current, "unit", ACTIVE, "pass"),
        (deployed, "unit", STAGE, "fail"),
        (deployed, "integration", STAGE, "skip"),
        (deployed, "db_restore", STAGE, "pass"),
        (deployed, "runtime_load", ACTIVE, "pass"),
        (deployed, "unexpected", STAGE, "pass"),
    ):
        directory.mkdir(exist_ok=True, parents=True)
        (directory / (which + ".json")).write_text(
            json.dumps(
                dict(
                    name=which,
                    revision=revision,
                    checks=[dict(outcome=status, detail="private-note")],
                )
            )
        )
    return current, deployed


def project(current):
    receipts.publish(current, ACTIVE)
    return board.read(board.CACHE)["technical"]


def test_verified_load_details_only_describe_the_deployed_build(sample, monkeypatch):
    from qa import runtime_load

    current, deployed = sample
    path = deployed / "runtime_load.json"
    raw = json.loads(path.read_text())
    raw.update(revision=STAGE, checks=[dict(outcome="fail", detail="private-note")])
    path.write_text(json.dumps(raw))
    counts = dict(total=183, read=124, errors=59)

    def verified(folder, revision):
        assert folder == deployed and revision == STAGE
        return counts

    monkeypatch.setattr(runtime_load, "local_panel", verified)
    snapshot = project(current)
    assert snapshot["installed"]["sweep"] == counts
    assert snapshot["installed"]["statuses"]["runtime_load"] == "fail"
    assert "sweep" not in snapshot
    assert snapshot["statuses"]["runtime_load"] == "missing"
    assert not (current / "runtime_load.json").exists()
    assert "private-note" not in json.dumps(snapshot)
    monkeypatch.setattr(runtime_load, "local_panel", lambda *_: None)
    assert "sweep" not in project(current)["installed"]


def test_local_comparison_keeps_revisions_and_denominators_separate(sample):
    current, deployed = sample
    before = release.checks(current)
    state = project(current)
    stage = state["installed"]
    assert set(stage) == {"revision", "statuses"} and stage["revision"] == STAGE
    assert state["revision"] == ACTIVE
    assert stage["statuses"].keys() == state["statuses"].keys()
    assert len(stage["statuses"]) == 29
    assert state["statuses"]["unit"] == "pass" and stage["statuses"]["unit"] == "fail"
    assert (
        state["statuses"]["db_restore"] == "missing"
        and stage["statuses"]["db_restore"] == "pass"
    )
    assert stage["statuses"]["integration"] == "skip"
    assert (
        state["statuses"]["runtime_load"]
        == stage["statuses"]["runtime_load"]
        == "missing"
    )
    assert (
        "private-note" not in board.CACHE.read_text()
        and "unexpected" not in board.CACHE.read_text()
    )
    assert before == release.checks(current)
    assert receipts.summary(current, ACTIVE)["passed"] == 1
    assert len(list(deployed.glob("*.json"))) == 5


@pytest.mark.parametrize(
    "commit",
    [None, True, "", "*", ACTIVE[:12], "../reports", STAGE, STAGE[0] * 11, "f" * 12],
)
def test_no_guess_when_deployment_unknown_or_same(sample, commit):
    current, _ = sample
    board.write(board.CACHE, {"deployment": {"commit": commit}})
    assert "installed" not in project(current)


@pytest.mark.parametrize(
    "problem", ["ambiguous", "stale", "invalid", "symlink", "moved"]
)
def test_stale_or_unsafe_archive_cannot_retain_a_previous_score(sample, problem):
    current, deployed = sample
    assert "installed" in project(current)
    if problem == "ambiguous":
        (current.parent.parent / (STAGE[:12] + "f" * 28)).mkdir()
    elif problem == "stale":
        for path in deployed.glob("*.json"):
            path.write_text(path.read_text().replace(STAGE, ACTIVE))
    elif problem == "invalid":
        (deployed / "db_restore.json").write_text("not a report")
    elif problem == "symlink":
        original = deployed.with_name("old")
        deployed.rename(original)
        deployed.symlink_to(original, target_is_directory=True)
    else:
        current = current.rename(current.with_name("other"))
    data = project(current)
    assert data["statuses"]["unit"] == "pass" and "installed" not in data
