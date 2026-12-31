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


@pytest.fixture
def hosted(tmp_path, monkeypatch):
    import copy

    from qa import ci_browser as ci

    run = github()
    run["attempt"] = 2
    checkout = "1" * 40
    tree = "2" * 40
    revision = "3" * 40
    job = run["jobs"][0]
    job["databaseId"] = 711
    job["steps"].insert(
        0,
        dict(
            name="Run actions/checkout@" + "e" * 40,
            status="completed",
            conclusion="success",
        ),
    )
    for i, s in enumerate(job["steps"]):
        s.update(
            number=i + 1,
            startedAt="2026-12-31T12:00:00Z",
            completedAt="2026-12-31T12:00:40Z",
        )
    payload = dict(
        run=run,
        checkout=dict(
            sha=checkout, tree={"sha": tree}, parents=[{"sha": revision}, {"sha": REV}]
        ),
        events=[],
        calls=[],
    )

    def emit(step, value, t="12:00:02.7777777", name=ci.JOB):
        return "\t".join([name, step, f"\ufeff2026-12-31T{t}Z {value}"])

    payload["events"].extend(
        (
            emit(job["steps"][0]["name"], checkout),
            emit(ci.E2E, ci.START),
            emit(ci.E2E, "Temporary browser server PRIVATE_MUST_NOT_LEAK"),
        )
    )
    payload["events"].extend(
        emit(ci.E2E, f"RADAR_PROOF {tool} {direction} {amount}")
        for tool, products in r.TARGETS.items()
        for direction, amount in products.items()
    )

    def launch(args):
        previous = args in payload["calls"]
        payload["calls"].append(args)
        if args == ["gh", "run", "view", "117", "--repo", r.REPO, "--json", ci.FIELDS]:
            record = copy.deepcopy(run)
            if previous and payload.get("retry"):
                record["attempt"] += 1
            return json.dumps(record).encode()
        if args == ["gh", "run", "view", "--repo", r.REPO, "--job", "711", "--log"]:
            return "\r\n".join(payload["events"]).encode()
        if args == ["gh", "api", f"repos/{r.REPO}/git/commits/{checkout}"]:
            return json.dumps(payload["checkout"]).encode()
        raise AssertionError(args)

    def git(*args):
        assert args == ("rev-parse", REV + "^{tree}")
        return tree

    monkeypatch.setattr(r, "ROOT", tmp_path)
    monkeypatch.setattr(release, "git", git)
    monkeypatch.setattr(r, "launch", launch)
    monkeypatch.setattr(r, "clean_revision", lambda: REV)
    payload["folder"] = tmp_path / ".local" / "reports" / REV / "checks"
    return payload


def test_hosted_browser_requires_all_ten_real_results_without_saving_log(hosted):
    from qa import ci_browser as ci

    folder = hosted["folder"]
    assert r.collect(ci.MODE, 117)
    outputs = release.checks(folder)
    assert set(outputs) == r.BROWSER | {"github_actions"}
    assert all(row["outcome"] == "pass" for row in outputs.values())
    assert "runtime_load" in r.summary(folder, REV)["blockers"]
    assert not any(
        "PRIVATE_MUST_NOT_LEAK" in path.read_text() for path in folder.glob("*.json")
    )
    assert ci.panel(folder, REV, r.status_map(folder, REV)) == dict(
        mode="ci-browser", attempt=2, run=117, job=711
    )
    assert not ci.panel(folder, "9" * 40, r.status_map(folder, REV))
    assert r.collect(ci.MODE, 117)


@pytest.mark.parametrize(
    "error",
    [
        "wrong_parent",
        "other_tree",
        "wrong_checkout",
        "not_merge",
        "job_restarted",
        "step_order",
        "checkout_failed",
        "skip",
        "timestamp",
        "duplicated",
        "missing",
        "misattributed",
        "before_runner",
        "invalid_value",
        "bad_attempt",
        "bad_job",
        "repeated_checkout",
        "repeated_command",
        "another_job",
    ],
)
def test_hosted_browser_cannot_mix_runs_steps_revisions_or_logs(hosted, error):
    from qa import ci_browser as ci

    run = hosted["run"]
    commit = hosted["checkout"]
    job = run["jobs"][0]
    steps = job["steps"]
    events = hosted["events"]
    if error == "wrong_parent":
        commit["parents"].reverse()
    if error == "other_tree":
        commit["tree"]["sha"] = "4" * 40
    if error == "wrong_checkout":
        commit["sha"] = "5" * 40
    if error == "not_merge":
        run["event"] = "push"
    if error == "job_restarted":
        hosted["retry"] = True
    if error == "step_order":
        steps[-1]["number"] = 1
    if error == "checkout_failed":
        steps[0]["conclusion"] = "failure"
    if error == "skip":
        steps[-1]["conclusion"] = "skipped"
    if error == "timestamp":
        events[-1] = events[-1].replace("12:00", "13:00")
    if error == "duplicated":
        events.append(events[-1])
    if error == "missing":
        events.pop()
    if error == "misattributed":
        events[-1] = events[-1].replace(ci.E2E, "Lint and test")
    if error == "before_runner":
        events.insert(1, events.pop())
    if error == "invalid_value":
        events[-1] += " ₽"
    if error == "bad_attempt":
        run["attempt"] = True
    if error == "bad_job":
        job["databaseId"] = "711 --log"
    if error == "repeated_checkout":
        events.insert(1, events[0])
    if error == "repeated_command":
        events.append(events[1])
    if error == "another_job":
        events[-1] = events[-1].replace(ci.JOB, "Other")
    with pytest.raises(ValueError):
        r.collect(ci.MODE, 117)
    assert r.summary(hosted["folder"], REV)["passed"] == 0


def test_wrong_ci_amount_blocks_only_its_own_result(hosted):
    hosted["events"][-1] = hosted["events"][-1].replace("6000,00", "7000,00")
    assert not r.collect("ci-browser", 117)
    checks = release.checks(hosted["folder"])
    assert {k for k, v in checks.items() if v["outcome"] == "fail"} == {
        "tax.browser_use"
    }
    assert len(checks) == 11


@pytest.mark.parametrize(
    "key",
    ["mode", "run", "job", "attempt", "checkout", "tree", "sha256", "log", "revision"],
)
def test_invalid_provenance_invalidates_every_imported_browser_result(hosted, key):
    assert r.collect("ci-browser", 117)
    path = hosted["folder"] / "tax.playwright.json"
    entry = json.loads(path.read_bytes())
    if key == "revision":
        entry[key] = "9" * 40
    else:
        entry["origin"][key] = None
    path.write_text(json.dumps(entry))
    reports = release.checks(hosted["folder"])
    assert all(reports[n]["outcome"] == "fail" for n in r.BROWSER)


@pytest.mark.parametrize("origin", ["browser", {"mode": "browser"}])
def test_preserve_local_failure_before_attempting_ci(hosted, origin):
    folder = hosted["folder"]
    r.write_reports(folder, REV, {"rko.playwright": [r.result("x", "fail")]}, origin)
    before = release.checks(folder)
    with pytest.raises(ValueError, match="сохранён"):
        r.collect("ci-browser", 117)
    assert not hosted["calls"] and release.checks(folder) == before
