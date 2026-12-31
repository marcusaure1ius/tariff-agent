"""Attribute the actual end-to-end results of a successful Radar CI to one tree.

Only read public run metadata and the matching job log. Do not save the log,
run a browser, use application credentials or infer prices from a green job.
"""

import hashlib
import json
import re
from datetime import datetime, timedelta

from qa import quality, release

MODE = "ci-browser"
JOB = "Python, web, database and browser"
CHECKOUT = re.compile(r"Run actions/checkout@[a-f0-9]{40}")
HEX = re.compile(r"[a-f0-9]{40}")
DIGEST = re.compile(r"[a-f0-9]{64}")
STAMP = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z) (.*)")
VALUE = re.compile(
    r"RADAR_PROOF (?:browser_use|playwright) [a-z]+ [0-9]+(?:,[0-9]{2})?"
)
START = "##[group]Run PYTHONPATH=. .venv/bin/python scripts/e2e.py"
E2E = "Run Playwright and Browser Use end to end"
FIELDS = "url,databaseId,workflowName,headSha,status,conclusion,event,jobs,attempt"


def number(value):
    return type(value) is int and 0 < value <= 2**53 - 1


def one(values):
    selected = list(values)
    if len(selected) != 1:
        raise ValueError(
            "Не удалось однозначно выбрать задание GitHub или шаг проверки"
        )
    return selected[0]


def step(job, match):
    item = one(s for s in job["steps"] if match(s["name"]))
    if item["status"] != "completed" or item["conclusion"] != "success":
        raise ValueError("Шаг GitHub Actions не пройден")
    return item


def parse_job(job, raw):
    checkout = step(job, CHECKOUT.fullmatch)
    end = step(job, lambda name: name == E2E)
    if checkout["number"] >= end["number"]:
        raise ValueError("Порядок проверки изменён")
    tested = []
    receipts = []
    started = False
    for line in raw.decode("utf-8").splitlines():
        fields = line.split("\t", 2)
        if len(fields) != 3 or fields[0] != JOB:
            continue
        _, label, content = fields
        if label not in (checkout["name"], E2E):
            continue
        stamp = STAMP.fullmatch(content.removeprefix("\ufeff"))
        if not stamp:
            if "RADAR_PROOF" in content:
                raise ValueError("В результате нет времени GitHub")
            continue
        at, message = stamp.groups()
        if label == E2E:
            if message == START and not started:
                started = True
            elif message.startswith("RADAR_PROOF"):
                if not started or not VALUE.fullmatch(message):
                    raise ValueError("Некорректный результат браузерного сценария")
                receipts.append(message)
            elif message == START:
                raise ValueError("Повтор запуска браузерных сценариев")
            else:
                continue
            record = end
        elif HEX.fullmatch(message):
            tested.append(message)
            record = checkout
        else:
            continue
        # GH's step endpoints truncate fractions while log entries keep them.
        first = datetime.fromisoformat(record["startedAt"])
        last = datetime.fromisoformat(record["completedAt"])
        if not (first <= datetime.fromisoformat(at) < last + timedelta(seconds=1)):
            raise ValueError("Результат за пределами своего шага GitHub")
    return one(tested), "\n".join(receipts)


def check_tree(commit, revision, tested, tree, event):
    if (
        not HEX.fullmatch(tree)
        or not HEX.fullmatch(tested)
        or not HEX.fullmatch(revision)
    ):
        raise ValueError("Нет точной версии файлов")
    parents = [p["sha"] for p in commit["parents"]]
    if (
        commit["sha"] != tested
        or commit["tree"]["sha"] != tree
        or tested != revision
        and (event != "pull_request" or len(parents) != 2 or parents[1] != revision)
    ):
        raise ValueError(
            "Содержимое или версия проверенных файлов отличается от рабочей ветки"
        )


def fetch(revision, run_id):
    from qa import receipts

    repo = receipts.REPO
    meta = ["gh", "run", "view", str(run_id), "--repo", repo, "--json", FIELDS]
    raw = receipts.launch(meta)
    run = json.loads(raw, object_pairs_hook=quality.unique)
    reports = receipts.github_reports(run, revision, run_id)
    job = one(j for j in run["jobs"] if j["name"] == JOB)
    job_id = job["databaseId"]
    if not number(job_id) or not number(run["attempt"]):
        raise ValueError("Нужны номер попытки и идентификатор задания GitHub")
    log = receipts.launch(
        ["gh", "run", "view", "--repo", repo, "--job", str(job_id), "--log"]
    )
    tested, proofs = parse_job(job, log)
    tree = release.git("rev-parse", revision + "^{tree}")
    checked = json.loads(
        receipts.launch(["gh", "api", f"repos/{repo}/git/commits/{tested}"]),
        object_pairs_hook=quality.unique,
    )
    check_tree(checked, revision, tested, tree, run["event"])
    reports.update(receipts.browser_reports(proofs))
    if json.loads(receipts.launch(meta), object_pairs_hook=quality.unique) != run:
        raise ValueError("Попытка или результаты GitHub изменились при чтении")
    origin = dict(
        mode=MODE,
        run=run_id,
        job=job_id,
        attempt=run["attempt"],
        checkout=tested,
        tree=tree,
        sha256=hashlib.sha256(raw).hexdigest(),
        log=hashlib.sha256(log).hexdigest(),
    )
    return reports, origin


def can_import(folder, names):
    # A hosted job is separate from a local rerun, including a failed rerun.
    if folder.is_symlink() or folder.resolve() != folder.absolute():
        raise ValueError("Недопустимый каталог отчётов")
    for name in names:
        path = folder / (name + ".json")
        if path.is_symlink():
            raise ValueError("Недопустимая ссылка на отчёт")
        if not path.exists():
            continue
        if path.stat().st_size > 25_000_000:
            raise ValueError("Слишком большой отчёт")
        origin = json.loads(path.read_bytes(), object_pairs_hook=quality.unique).get(
            "origin"
        )
        if origin == MODE or (isinstance(origin, dict) and origin.get("mode") == MODE):
            continue
        raise ValueError(
            "Уже есть отдельная браузерная проверка этой сборки. Её результат сохранён"
        )


def attributed(origin):
    return (
        isinstance(origin, dict)
        and origin.get("mode") == MODE
        and all(number(origin.get(k)) for k in ("run", "job", "attempt"))
        and all(
            isinstance(origin.get(k), str) and pattern.fullmatch(origin[k])
            for keys, pattern in (
                (("tree", "checkout"), HEX),
                (("sha256", "log"), DIGEST),
            )
            for k in keys
        )
    )


def validate_bundle(imported, output):
    """An interrupted write or mixed attempts must never form a green suite."""
    from qa import receipts

    browser = receipts.BROWSER & set(imported)
    if not browser:
        return
    ref = imported.get("github_actions")
    keys = receipts.BROWSER | {"github_actions"}
    if (
        set(imported) != keys
        or not attributed(ref)
        or not all(
            imported[name] == ref
            and output[name]["revision"] == output["github_actions"]["revision"]
            for name in keys
        )
    ):
        for name in receipts.BROWSER.intersection(output):
            output[name]["outcome"] = "fail"


def panel(folder, revision, statuses):
    from qa import receipts

    if any(statuses.get(k) not in ("pass", "fail") for k in receipts.BROWSER):
        return None
    origins = []
    for name in sorted(receipts.BROWSER):
        data = json.loads(
            (folder / (name + ".json")).read_bytes(), object_pairs_hook=quality.unique
        )
        if data["revision"] != revision or not isinstance(data.get("origin"), dict):
            return None
        origins.append(data["origin"])
    first = origins[0]
    if any(row != first for row in origins):
        return None
    if attributed(first) and statuses.get("github_actions") == "pass":
        proof = json.loads(
            (folder / "github_actions.json").read_bytes(),
            object_pairs_hook=quality.unique,
        )
        if proof.get("origin") != first or proof["revision"] != revision:
            return None
        return {k: first[k] for k in ("mode", "run", "job", "attempt")}
    if first.get("mode") == "browser":
        return {"mode": "browser"}
