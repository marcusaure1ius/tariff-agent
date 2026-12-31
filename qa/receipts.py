"""Produce revision-specific evidence from completed test processes. Never deploy."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree

from qa import ci_browser, quality, release

ROOT = release.ROOT
# The complete test run is required. These independently named cases also
# document the risk that blocks release if a regression disappears or is skipped.
REQUIRED = {
    "integration": (
        "test_access_api.test_cutover_closes_old_entry_and_isolates_unowned_records",
        "test_agent.test_full_flow",
        "test_regions.test_only_kazan_changes_on_15th_for_api_calculation_and_agent",
    ),
    "regression": (
        "test_review_replay.test_reconstruct_matrix_uses_archive_times_and_the_prior_version",
        "test_scenarios.test_profile_projection_does_not_replace_postgres_index_collections",
        "test_capture.test_reference_archive_retries_preserve_the_gap_and_the_anchors",
        "test_news_pool.test_blind_review_escalates_failed_sample_without_unlocking_release",
        "test_resolution.test_late_arrivals_and_duplicates_always_have_one_transition",
        "test_fora_prices.test_price_and_stamp_never_become_effective_quotes",
        "test_annual_reference.test_closed_plan_uses_two_equal_annual_amounts_and_cannot_enter_comparison",
        "test_bspb_rules.test_rate_and_transfer_dates_do_not_overwrite_each_other",
        "test_monitoring_panel.test_only_publish_aggregates_and_keep_unreported_slots_empty",
        "test_placement_data.test_postponing_a_document_does_not_replace_last_attempt_or_resolve_error",
        "test_page_context.test_deposit_receipt_follows_the_new_extent_only",
        "test_page_archive.test_restored_site_keeps_one_file_per_text_and_each_return_to_an_older_rate",
    ),
    "rko.calculations": (
        "test_scenarios.test_thresholds",
        "test_vtb_packages.test_index_enforces_full_month_and_two_separate_registration_groups",
        "test_vtb_packages.test_all_portraits_keep_uncertain_person_transfers_out_of_the_rank",
        "test_indices.test_single_competitor_is_not_presented_as_market_or_history_on_base_day",
        "test_scenarios.test_every_proposed_change_matches_repricing",
        "test_scenarios.test_wb_limits_are_independent",
        "test_scenarios.test_raif_book_example_and_sber_limits",
    ),
    "agent": (
        "test_agent_service.test_agent_private_rpc",
        "test_agent.test_block_fake_evidence",
        "test_agent.test_strands_typed_output",
        "test_connectors.test_old_report_and_following_run_cannot_reuse_revoked_data",
    ),
    "early_effect": (
        "test_resolution.test_api_calculation_and_agent_use_the_same_dated_rate",
        "test_regions.test_only_kazan_changes_on_15th_for_api_calculation_and_agent",
    ),
    "news_as_rate": (
        "test_market_watch.test_announced_commission_does_not_change_verified_ranking_history_or_monthly_cost",
    ),
    "wrong_unit": (
        "test_verification.test_cannot_substitute_number_or_unit_or_trust_a_model_flag",
    ),
    "wrong_product": (
        "test_placements.test_reject_cross_product_calculations",
        "test_placements.test_hypothesis_never_claims_provenance_and_filter_does_not_silently_change",
    ),
    "wrong_region": (
        "test_vtb_packages.test_registration_catalogue_selects_exactly_one_zone_in_matrix_and_index",
        "test_assignments.test_personal_index_job_does_not_silently_replace_two_regions_or_the_customer",
        "test_regions.test_missing_local_exception_blocks_country_fallback_and_old_price_has_warning",
        "test_placement_data.test_placement_attempt_scope_includes_region_segment_and_bank",
    ),
    "revoked_access": (
        "test_assignments.test_revoked_connector_skipped_or_stopped_before_scheduled_call",
        "test_connectors.test_old_report_and_following_run_cannot_reuse_revoked_data",
        "test_auth.test_login_logout_revoke",
    ),
}
PYTHON = {*REQUIRED, "unit"}
TARGETS = {
    "playwright": dict(
        rko="791",
        savings="700,00",
        deposit="490,00",
        overnight="70,00",
        tax="120000,00",
    ),
    "browser_use": dict(
        rko="791", savings="700,00", deposit="700,00", overnight="70,00", tax="6000,00"
    ),
}
BROWSER = {f"{p}.{runner}" for runner in TARGETS for p in quality.PRODUCTS}
CI_STEPS = (
    "Lint and test",
    "PostgreSQL smoke tests",
    "Build both web entry points",
    "Check release board on desktop and mobile",
    "Run Playwright and Browser Use end to end",
)
REPO = "marcusaure1ius/tariff-agent"


def result(case, outcome="pass"):
    return {"case": case, "outcome": outcome}


def pytest_reports(xml):
    suites = ElementTree.fromstring(xml)
    if suites.tag != "testsuites" or not suites.findall("testsuite"):
        raise ValueError("Отсутствуют результаты pytest")
    groups = defaultdict(list)
    for case in suites.iter("testcase"):
        name = case.attrib["classname"].split(".")[-1] + "." + case.attrib["name"]
        base = name.split("[", 1)[0]
        # Parameter values can contain paths or test data. Keep the case and
        # its ordinal, not the arguments, command output or failure traceback.
        status = (
            "fail"
            if case.find("failure") is not None or case.find("error") is not None
            else "skip"
            if case.find("skipped") is not None
            else "pass"
        )
        groups[base].append(result(f"{base} · {len(groups[base]) + 1}", status))
    all_tests = [one for group in groups.values() for one in group]
    n = sum(int(x.attrib["tests"]) for x in suites.findall("testsuite"))
    if not n or n != len(all_tests):
        raise ValueError("Число результатов отличается от заявленного")
    output = {"unit": all_tests}
    for key, expected in REQUIRED.items():
        output[key] = [
            row
            for test in expected
            for row in (groups.get(test) or [result(test, "fail")])
        ]
    return output


def browser_reports(log):
    report = {}
    for line in log.splitlines():
        if not line.startswith("RADAR_PROOF "):
            continue
        _, runner, product, value = line.split()
        name = f"{product}.{runner}"
        if name in report or name not in BROWSER:
            raise ValueError("Повторный или неизвестный браузерный сценарий")
        expected = TARGETS[runner][product]
        field = (
            "ставка из сборника"
            if product == "rko"
            else "переведено в резерв"
            if product == "tax"
            else "доход"
        )
        report[name] = [
            result(f"{field} · {value} ₽", "pass" if value == expected else "fail")
        ]
    if set(report) != BROWSER:
        raise ValueError("Отсутствуют браузерные проверки направлений")
    return report


def github_reports(run, revision, number):
    url = f"https://github.com/{REPO}/actions/runs/{number}"
    if (
        run["url"] != url
        or run["databaseId"] != number
        or run["workflowName"] != "Radar CI"
        or run["headSha"] != revision
        or run["status"] != "completed"
        or run["conclusion"] != "success"
        or run["event"] not in {"push", "pull_request", "workflow_dispatch"}
        or not run["jobs"]
        or any(
            j["status"] != "completed" or j["conclusion"] != "success"
            for j in run["jobs"]
        )
    ):
        raise ValueError("Нужен успешно завершённый Radar CI для этой сборки")
    (job,) = [
        j for j in run["jobs"] if j["name"] == "Python, web, database and browser"
    ]
    checks = []
    for name in CI_STEPS:
        (step,) = [s for s in job["steps"] if s["name"] == name]
        if step["status"] != "completed" or step["conclusion"] != "success":
            raise ValueError("Не выполнена проверка " + name)
        checks.append(result(name))
    return {"github_actions": checks}


def clean_revision():
    rev = release.git("rev-parse", "HEAD")
    if not re.fullmatch("[a-f0-9]{40}", rev) or release.git(
        "status", "--porcelain", "--untracked-files=normal"
    ):
        raise ValueError("Нужен чистый рабочий каталог проверяемой сборки")
    return rev


def write_reports(base, revision, reports, origin):
    # Replace previous results atomically one suite at a time. The caller
    # first records fail for every target so an interrupted run cannot pass.
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    if base.is_symlink():
        raise ValueError("Недопустимый каталог отчётов")
    for name, checks in sorted(reports.items()):
        if name not in quality.SUITES | quality.CRITICAL or not checks:
            raise ValueError("Пустой или неизвестный набор проверок")
        data = dict(
            name=name,
            revision=revision,
            checks=checks,
            origin=origin,
            at=datetime.now(UTC).isoformat(timespec="seconds"),
        )
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf8", dir=base, delete=False
        ) as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        Path(f.name).replace(base / (name + ".json"))
    if (
        ROOT == release.ROOT
        and base == ROOT / ".local" / "reports" / revision / "checks"
    ):
        publish(base, revision)


def launch(args):
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "PYTHONOPTIMIZE": "",
        "PYTEST_ADDOPTS": "",
    }
    for k in list(env):
        if k.startswith(("AGENT_", "POLZA_", "RADAR_")) or k in {
            "TARIFF_DATA",
            "DATABASE_URL",
            "TEST_DATABASE_URL",
            "PYTEST_CURRENT_TEST",
        }:
            del env[k]
    return subprocess.run(
        args, cwd=ROOT, env=env, capture_output=True, check=True, timeout=600
    ).stdout


def collect(mode, run_id=None):
    revision = clean_revision()
    folder = ROOT / ".local" / "reports" / revision / "checks"
    names = {
        "python": PYTHON,
        "browser": BROWSER,
        "actions": {"github_actions"},
        ci_browser.MODE: BROWSER | {"github_actions"},
    }[mode]
    if mode in ("actions", ci_browser.MODE) and not ci_browser.number(run_id):
        raise ValueError("Для GitHub укажите номер запуска --run")
    if mode == ci_browser.MODE:
        ci_browser.can_import(folder, BROWSER)
    write_reports(
        folder,
        revision,
        {k: [result("Проверка не завершена", "fail")] for k in names},
        mode,
    )
    if mode == "python":
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "results.xml"
            launch(
                [sys.executable, "-m", "pytest", "-q", "tests", "--junitxml", str(path)]
            )
            raw = path.read_bytes()
            reports = pytest_reports(raw)
    elif mode == "browser":
        launch(["npm", "run", "build"])
        raw = launch([sys.executable, "scripts/e2e.py"])
        reports = browser_reports(raw.decode())
    elif mode == ci_browser.MODE:
        reports, origin = ci_browser.fetch(revision, run_id)
    else:
        raw = launch(
            [
                "gh",
                "run",
                "view",
                str(run_id),
                "--repo",
                REPO,
                "--json",
                "url,databaseId,workflowName,headSha,status,conclusion,event,jobs",
            ]
        )
        reports = github_reports(
            json.loads(raw, object_pairs_hook=quality.unique), revision, run_id
        )
    if set(reports) != names or clean_revision() != revision:
        raise ValueError("Состав проверок или сборка изменились")
    if mode != ci_browser.MODE:
        origin = {"mode": mode, "sha256": hashlib.sha256(raw).hexdigest()}
    if run_id and mode == "actions":
        origin["run"] = run_id
    write_reports(folder, revision, reports, origin)
    checks = release.checks(folder)
    for name in sorted(names):
        print(name, len(reports[name]), checks[name]["outcome"])
    return all(checks[name]["outcome"] == "pass" for name in names)


def summary(folder, revision):
    checks = release.checks(folder)
    expected = quality.SUITES | quality.CRITICAL
    passed = {
        name
        for name, c in checks.items()
        if c["revision"] == revision and c["outcome"] == "pass"
    }
    blocked = sorted((expected | set(checks)) - passed)
    return dict(
        revision=revision,
        passed=len(passed & expected),
        required=len(expected),
        blockers=blocked,
    )


def status_map(folder, revision):
    verified = release.checks(folder)
    return {
        key: event["outcome"]
        if (event := verified.get(key)) and event["revision"] == revision
        else "missing"
        for key in sorted(quality.SUITES | quality.CRITICAL)
    }


def deployed_status(prefix, revision, folder):
    """Optional local comparison only. Never copy evidence across builds."""
    reports = ROOT / ".local" / "reports"
    if (
        not isinstance(prefix, str)
        or not re.fullmatch(r"[a-f0-9]{12}", prefix)
        or revision.startswith(prefix)
        or folder != reports / revision / "checks"
    ):
        return None
    try:
        if reports.resolve() != reports.absolute():
            return None
        candidates = [
            p
            for p in reports.glob(prefix + "*")
            if re.fullmatch(r"[0-9a-f]{40}", p.name)
        ]
        if len(candidates) != 1:
            return None
        stage = candidates[0]
        checks = stage / "checks"
        if checks.resolve() != checks.absolute() or not checks.is_dir():
            return None
        if any(f.is_symlink() or not f.is_file() for f in checks.glob("*.json")):
            return None
        statuses = status_map(checks, stage.name)
        if all(s == "missing" for s in statuses.values()):
            return None
        result = dict(revision=stage.name, statuses=statuses)
        if statuses["runtime_load"] in ("pass", "fail"):
            from qa.runtime_load import local_panel

            # Keep the incident with its actual installation. The branch gets
            # no credit for this run. local_panel verifies the report hashes.
            if details := local_panel(checks, stage.name):
                result["sweep"] = details
        return result
    except (
        ValueError,
        RuntimeError,
        OSError,
        AttributeError,
        TypeError,
        KeyError,
        IndexError,
    ):
        # A damaged historical report cannot alter an independent run.
        return None


def publish(folder, revision):
    """Project only known statuses and verified aggregate statistics to the board."""
    from planning import board
    from qa import readiness

    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("Нужен идентификатор сборки")
    statuses = status_map(folder, revision)
    snapshot = dict(
        revision=revision,
        at=board.now(),
        statuses=statuses,
        quality=readiness.panel(folder.parent, revision),
    )
    if browser := ci_browser.panel(folder, revision, statuses):
        snapshot["browser"] = browser
    if statuses["runtime_load"] in ("pass", "fail"):
        from qa.runtime_load import local_panel

        if details := local_panel(folder, revision):
            snapshot["sweep"] = details
    elif statuses["runtime_load"] == "missing":
        from qa.runtime_load import local_progress

        if pending := local_progress(folder, revision):
            snapshot["sweepProgress"] = pending
    cached = board.read(board.CACHE) if board.CACHE.exists() else {}
    installed = cached.get("deployment")
    if isinstance(installed, dict):
        stage = deployed_status(installed.get("commit"), revision, folder)
        if stage:
            snapshot["installed"] = stage
    board.technical_state(snapshot)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "mode", choices=["python", "browser", "actions", ci_browser.MODE, "summary"]
    )
    parser.add_argument("--run", type=int)
    args = parser.parse_args()
    if args.mode == "summary":
        revision = clean_revision()
        folder = ROOT / ".local" / "reports" / revision / "checks"
        data = summary(folder, revision)
        publish(folder, revision)
        print(json.dumps(data, ensure_ascii=False, indent=2))
        print(
            "Сводка технических проверок. Отдельно требуются независимая оценка и решение владельца."
        )
        return int(bool(data["blockers"]))
    return int(not collect(args.mode, args.run))


if __name__ == "__main__":
    raise SystemExit(main())
