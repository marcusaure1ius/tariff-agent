"""A missing or stale step must not inherit a pass from an older run."""

import json

import pytest

from qa import quality, release
from qa import receipts as r

REV = "e" * 40


def xml(*, absent=False, skip=False):
    ids = sorted(set(t for tests in r.REQUIRED.values() for t in tests))
    extra = "test_savings.test_valid[redacted]"
    if absent:
        ids.remove(r.REQUIRED["wrong_unit"][0])
    rows = []
    for test in ids + [extra]:
        mod, name = test.split(".")
        tag = "<skipped/>" if skip and test == r.REQUIRED["early_effect"][0] else ""
        rows.append(f'<testcase classname="tests.{mod}" name="{name}">{tag}</testcase>')
    return f'<testsuites><testsuite tests="{len(rows)}">{"".join(rows)}</testsuite></testsuites>'.encode()


def test_grouped_outcomes_include_every_required_risk_and_redact_parameters(tmp_path):
    report = r.pytest_reports(xml())
    assert set(report) == r.PYTHON
    assert quality.CRITICAL <= set(report)
    assert "redacted" not in json.dumps(report)
    assert not r.BROWSER.intersection(r.PYTHON)
    assert (
        r.PYTHON
        | r.BROWSER
        | {"collector_rollback", "db_restore", "github_actions", "runtime_load"}
        | {p + ".calculations" for p in quality.PRODUCTS}
    ) == quality.SUITES | quality.CRITICAL
    r.write_reports(tmp_path, REV, report, "python")
    assert all(v["outcome"] == "pass" for v in release.checks(tmp_path).values())
    assert r.summary(tmp_path, REV)["passed"] == len(r.PYTHON)
    assert r.summary(tmp_path, "1" * 40)["passed"] == 0


def test_removed_test_and_skip_cannot_pass(tmp_path):
    good = r.pytest_reports(xml())
    r.write_reports(tmp_path, REV, good, "old")
    r.write_reports(tmp_path, REV, r.pytest_reports(xml(absent=True, skip=True)), "new")
    actual = release.checks(tmp_path)
    assert actual["wrong_unit"]["outcome"] == "fail"
    assert actual["early_effect"]["outcome"] == "skip"
    assert actual["unit"]["outcome"] == "skip"
    with pytest.raises(ValueError):
        r.pytest_reports(b"<testsuites/>")
    with pytest.raises(ValueError):
        r.pytest_reports(xml().replace(b'tests="', b'tests="9'))


def test_browser_requires_both_engines_one_result_per_product_and_exact_sum():
    log = "\n".join(
        f"RADAR_PROOF {tool} {p} {v}"
        for tool, counts in r.TARGETS.items()
        for p, v in counts.items()
    )
    reports = r.browser_reports(log)
    assert set(reports) == r.BROWSER and len(reports) == 10
    assert all(items[0]["outcome"] == "pass" for items in reports.values())
    for invalid in [
        log.split("\n", 1)[1],
        log + "\n" + log.splitlines()[0],
        log.replace(" tax ", " unknown "),
    ]:
        with pytest.raises(ValueError):
            r.browser_reports(invalid)
    changed = r.browser_reports(log.replace("490,00", "1490,00"))
    assert changed["deposit.playwright"][0]["outcome"] == "fail"


def github():
    job = dict(
        name="Python, web, database and browser",
        status="completed",
        conclusion="success",
        steps=[
            dict(name=n, status="completed", conclusion="success") for n in r.CI_STEPS
        ],
    )
    return dict(
        databaseId=117,
        workflowName="Radar CI",
        headSha=REV,
        status="completed",
        conclusion="success",
        event="pull_request",
        jobs=[job],
        url=f"https://github.com/{r.REPO}/actions/runs/117",
    )


@pytest.mark.parametrize(
    "issue",
    [
        "unrelated",
        "revision",
        "workflow",
        "trigger",
        "skipped",
        "failure",
        "absent",
        "replaced",
        "repeated",
        "unfinished",
    ],
)
def test_actions_is_scoped_to_original_run_and_each_named_step(issue):
    run = github()
    assert len(r.github_reports(run, REV, 117)["github_actions"]) == len(r.CI_STEPS)
    steps = run["jobs"][0]["steps"]
    if issue == "unrelated":
        run["url"] = "https://github.com/example/another/actions/runs/117"
    elif issue == "revision":
        run["headSha"] = "d" * 40
    elif issue == "workflow":
        run["workflowName"] = "Build"
    elif issue == "trigger":
        run["event"] = "schedule"
    elif issue == "skipped":
        steps[-1]["conclusion"] = "skipped"
    elif issue == "failure":
        run["jobs"][0]["conclusion"] = "failure"
    elif issue == "absent":
        steps.pop()
    elif issue == "replaced":
        run["databaseId"] = 109
    elif issue == "repeated":
        steps.append(steps[0])
    elif issue == "unfinished":
        run["status"] = "queued"
    with pytest.raises(ValueError):
        r.github_reports(run, REV, 117)


def test_interrupted_process_marks_all_its_reports_incomplete(tmp_path, monkeypatch):
    monkeypatch.setattr(r, "ROOT", tmp_path)
    monkeypatch.setattr(r, "clean_revision", lambda: REV)
    folder = tmp_path / ".local" / "reports" / REV / "checks"
    r.write_reports(folder, REV, r.pytest_reports(xml()), "earlier")

    def stop(_):
        raise RuntimeError("stopped")

    monkeypatch.setattr(r, "launch", stop)
    with pytest.raises(RuntimeError):
        r.collect("python")
    assert {v["outcome"] for v in release.checks(folder).values()} == {"fail"}


def test_changed_build_invalidates_measurements(tmp_path, monkeypatch):
    monkeypatch.setattr(r, "ROOT", tmp_path)
    rev = iter([REV, "c" * 40])
    monkeypatch.setattr(r, "clean_revision", lambda: next(rev))
    monkeypatch.setattr(r, "launch", lambda _: json.dumps(github()).encode())
    with pytest.raises(ValueError):
        r.collect("actions", 117)
    folder = tmp_path / ".local" / "reports" / REV / "checks"
    assert release.checks(folder)["github_actions"]["outcome"] == "fail"


def test_board_projects_only_known_statuses_for_current_commit(tmp_path, monkeypatch):
    from planning import board

    cache = tmp_path / "board.json"
    board.write(cache, {"tasks": {"QA-005": {"issue": 37}}})
    rendered = []
    monkeypatch.setattr(board, "CACHE", cache)
    monkeypatch.setattr(board, "render", lambda: rendered.append(board.read(cache)))
    folder = tmp_path / "checks"
    r.write_reports(
        folder, REV, r.pytest_reports(xml(absent=True, skip=True)), "sensitive-source"
    )
    r.publish(folder, REV)
    first = rendered[-1]
    assert first["tasks"] == {"QA-005": {"issue": 37}}
    snapshot = first["technical"]
    assert set(snapshot) == {"revision", "at", "statuses", "quality"}
    assert snapshot["quality"]["coverage"] == {"state": "absent"}
    assert set(snapshot["quality"]["limits"]) == set(quality.LIMITS)
    assert snapshot["revision"] == REV
    statuses = snapshot["statuses"]
    assert set(statuses) == quality.SUITES | quality.CRITICAL
    assert len(statuses) == 29
    assert set(statuses.values()) == {"skip", "pass", "fail", "missing"}
    assert statuses["wrong_unit"] == "fail"
    assert statuses["early_effect"] == "skip"
    assert statuses["db_restore"] == "missing"
    assert "sensitive-source" not in cache.read_text()
    r.publish(folder, "1" * 40)
    assert set(rendered[-1]["technical"]["statuses"].values()) == {"missing"}
    with pytest.raises(ValueError):
        r.publish(folder, REV[:12])
    assert len(rendered) == 2
