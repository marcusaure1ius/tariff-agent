"""Mirror the owner's project via GitHub CLI. Keep local evidence and blockers local."""

import argparse
import copy
import fcntl
import json
import re
import subprocess
import sys
import time
from urllib.parse import quote

from planning import board

PROJECT = "marcusaure1ius/tariff-agent"
PROJECT_ID = 1516728337
OWNER_ID = 9198373
COLORS = dict(
    todo="cfd8e4", ready="b1e2fd", doing="277aec", review="f5b952", done="22be84"
)
REF = re.compile(r"\b[A-Z]+-\d{3,}\b")
MARK = re.compile(r"<!-- radar-task:([A-Z]+-\d{3,}) -->")


class SyncError(Exception):
    pass


class Github:
    def request(self, path, payload=None, method="POST", pages=False):
        command = ["gh", "api", "--hostname", "github.com", "repos/" + PROJECT + path]
        if pages:
            command.extend(["--paginate", "--slurp"])
        body = None
        if payload is not None:
            command.extend(["--method", method, "--input", "-"])
            body = json.dumps(payload)
            time.sleep(1.05)
        proc = subprocess.run(
            command, input=body, text=True, capture_output=True, timeout=60
        )
        if proc.returncode:
            reason = re.search(r"HTTP \d{3}", proc.stderr)
            raise SyncError(
                path
                + " · "
                + (reason.group() if reason else "проверьте сеть и вход в gh")
            )
        result = json.loads(proc.stdout)
        return [row for page in result for row in page] if pages else result

    def fetch(self, branch):
        repo = self.request("")
        if (
            repo["full_name"] != PROJECT
            or repo.get("id") != PROJECT_ID
            or repo.get("owner", {}).get("id") != OWNER_ID
            or not repo.get("permissions", {}).get("push")
            or not repo.get("has_issues")
        ):
            raise SyncError(
                "Проверьте репозиторий, владельца, право записи и доступ к Issues."
            )
        # Public visitors can open an issue with a matching title or hidden
        # marker and can name a fork branch like ours. Never bind those to tasks.
        return dict(
            visibility=repo["visibility"],
            issues=[
                i
                for i in self.request("/issues?state=all&per_page=100", pages=True)
                if "pull_request" not in i
                and (i.get("user") or {}).get("id") == OWNER_ID
            ],
            labels=self.request("/labels?per_page=100", pages=True),
            pulls=[
                pr
                for pr in self.request("/pulls?state=all&per_page=100", pages=True)
                if (pr["head"].get("repo") or {}).get("id") == PROJECT_ID
                and (pr.get("user") or {}).get("id") == OWNER_ID
            ],
            commits=self.request("/commits?per_page=100&sha=" + quote(branch, safe="")),
            runs=[
                run
                for run in self.request("/actions/runs?per_page=100")["workflow_runs"]
                if (run.get("head_repository") or {}).get("id") == PROJECT_ID
            ],
            releases=self.request("/releases?per_page=100", pages=True),
            tags=self.request("/tags?per_page=100", pages=True),
        )


def issue_payload(t):
    key = t["id"]
    return {
        "title": f"[{key}] {t['title']}",
        "body": "\n\n".join(
            [
                f"<!-- radar-task:{key} -->",
                f"**{t['version']} · {t['priority']}**",
                "Зависимости — " + (", ".join(t["requires"]) or "нет"),
                "### Приёмка\n" + "\n".join("- " + s for s in t["criteria"]),
                "Статус синхронизируется с локальной доской через метки radar. Закрытие требует подтверждения приёмки на доске.",
            ]
        ),
        "labels": ["radar:" + t["status"]],
    }


def index_issues(issues, known):
    index = {}
    for i in issues:
        marker = MARK.search(i.get("body") or "")
        title = re.match(r"^\[([A-Z]+-\d{3,})\]", i["title"])
        for key in {
            v
            for v in (marker and marker[1], title and title[1], known.get(i["number"]))
            if v
        }:
            index.setdefault(key, []).append(i)
    return index


def issue_state(i):
    names = [
        label["name"][6:] for label in i["labels"] if label["name"].startswith("radar:")
    ]
    if len(names) != 1 or names[0] not in board.STATES:
        return "invalid"
    if i["state"] == "closed":
        return "done"
    return names[0]


def resolve(base, local, remote):
    if remote not in board.STATES:
        return "conflict"
    if local == remote:
        return "same"
    if remote == base:
        return "push"
    if local == base and remote != "done" and local != "done":
        return "pull"
    return "conflict"


def reconcile(client, plan, key, old, issues, ref, apply):
    task = board.validate(plan)[key]
    status = task["status"]
    if len(issues) > 1:
        ref["conflict"] = "Несколько Issue для одного ID. " + ", ".join(
            "#" + str(x["number"]) for x in issues
        )
        return
    if not issues:
        if old.get("issue"):
            ref.update(
                issue=old["issue"],
                conflict="Связанная карточка пропала из списка GitHub. Повторное создание остановлено.",
            )
            return
        if not apply:
            return
        issue = client.request("/issues", issue_payload(task))
        print(key, "#" + str(issue["number"]), flush=True)
    else:
        issue = issues[0]
    remote = issue_state(issue)
    ref.update(issue=issue["number"], base=old.get("base"), remote=remote)
    action = resolve(ref["base"], status, remote)
    if action == "pull" and apply:
        # Only the board owner can remove a blocker, provide evidence, or finish a card.
        if task.get("blocker"):
            action = "conflict"
        else:
            candidate = copy.deepcopy(plan)
            try:
                board.update(
                    candidate, key, remote, "Статус из GitHub #" + str(issue["number"])
                )
                if board.validate(candidate)[key]["status"] != remote:
                    raise ValueError("Критерии зависимостей не выполнены")
            except ValueError:
                action = "conflict"
            else:
                plan.update(candidate)
                status = remote
                action = "same"
    if action == "conflict":
        ref["conflict"] = (
            f"Локально — {status}, в GitHub — {remote}. Сохранены обе версии. Сверьте статус, зависимости и подтверждение приёмки."
        )
        return
    closed = status == "done"
    change_state = closed != (issue["state"] == "closed")
    if apply and (
        action == "push"
        or change_state
        or ("radar:" + status) not in [label["name"] for label in issue["labels"]]
    ):
        endpoint = "/issues/" + str(issue["number"])
        current = client.request(endpoint)
        if (
            current["updated_at"] != issue["updated_at"]
            or current["labels"] != issue["labels"]
            or current["state"] != issue["state"]
        ):
            ref["conflict"] = (
                "Issue изменился во время синхронизации, повторите сверку."
            )
            return
        labels = [
            label["name"]
            for label in current["labels"]
            if not label["name"].startswith("radar:")
        ]
        changed = client.request(
            endpoint,
            {
                "labels": [*labels, "radar:" + status],
                "state": "closed" if closed else "open",
            },
            "PATCH",
        )
        if issue_state(changed) != status:
            raise SyncError("Статус не подтверждён для " + key)
        action = "same"
    if action == "same":
        ref["remote"] = ref["base"] = status


def link_facts(cache, raw):
    tasks = cache["tasks"]
    revs = {}
    pr_ids = {}

    def link(keys, field, value):
        for k in keys:
            if k in tasks:
                ids = tasks[k].setdefault(field, [])
                if value not in ids:
                    ids.append(value)

    for c in raw["commits"]:
        keys = set(REF.findall(c["commit"]["message"]))
        revs[c["sha"]] = keys
        link(keys, "commits", c["sha"])
    for pr in raw["pulls"]:
        keys = set(REF.findall(pr["title"] + "\n" + (pr["body"] or ""))) | revs.get(
            pr["head"]["sha"], set()
        )
        pr_ids[pr["number"]] = keys
        link(keys, "prs", pr["number"])
        revs.setdefault(pr["head"]["sha"], set()).update(keys)
    cache["runs"] = []
    for run in raw["runs"]:
        keys = set(revs.get(run["head_sha"], set()))
        for pr in run["pull_requests"] or []:
            keys.update(pr_ids.get(pr["number"], ()))
        link(keys, "runs", run["id"])
        cache["runs"].append(
            dict(
                run=run["id"],
                name=run["name"],
                summary=run["head_branch"] or run["event"],
                result=run["conclusion"] or run["status"],
                rev=run["head_sha"],
            )
        )
    cache["releases"] = [
        {"tag": r["tag_name"]} for r in raw["releases"] if not r["draft"]
    ]
    # A code reference is not an approval or a production deployment.
    cache["tags"] = [
        dict(tag=t["name"], rev=t["commit"]["sha"])
        for t in raw.get("tags", [])
        if re.fullmatch(r"v?[0-9]+[.][0-9]+[.][0-9]+", t["name"])
        and re.fullmatch(r"[0-9a-f]{40}", t["commit"]["sha"])
    ]


def synchronize(client, plan, previous, branch, apply=False):
    if plan["repo"] != PROJECT:
        raise SyncError("Неизвестный проект")
    rows = board.validate(plan)
    raw = client.fetch(branch)
    linked = previous.get("tasks", {})
    known = {ref["issue"]: key for key, ref in linked.items() if ref.get("issue")}
    index = index_issues(raw["issues"], known)
    if apply:
        existing = {label["name"] for label in raw["labels"]}
        for name, color in COLORS.items():
            if "radar:" + name not in existing:
                client.request("/labels", {"name": "radar:" + name, "color": color})
    cache = {"tasks": {}, "visibility": raw.get("visibility")}
    for key in rows:
        old = linked.get(key, {})
        ref = {
            k: old[k] for k in ("base", "issue", "commits", "prs", "runs") if k in old
        }
        cache["tasks"][key] = ref
        reconcile(client, plan, key, old, index.get(key, []), ref, apply)
    link_facts(cache, raw)
    for name in ("technical", "monitoring", "deployment", "reviews"):
        if name in previous:
            cache[name] = previous[name]
    cache["asOf"] = board.now()
    return cache


def main():
    arg = argparse.ArgumentParser()
    arg.add_argument(
        "--apply",
        action="store_true",
        help="Создать недостающие задачи и обменяться статусами",
    )
    arg.add_argument("--branch", default="main")
    args = arg.parse_args()
    board.CACHE.parent.mkdir(parents=True, exist_ok=True)
    with board.CACHE.with_suffix(".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        previous = board.read(board.CACHE) if board.CACHE.exists() else {}
        original = board.read()
        plan = copy.deepcopy(original)
        try:
            cache = synchronize(Github(), plan, previous, args.branch, args.apply)
            if original != plan:
                if original != board.read():
                    raise SyncError(
                        "План изменился во время синхронизации. Повторите сверку."
                    )
                board.validate(plan)
                board.write(board.DATA, plan)
        except (
            SyncError,
            OSError,
            subprocess.TimeoutExpired,
            ValueError,
            KeyError,
        ) as exc:
            print("Оставлен последний снимок.", str(exc), file=sys.stderr)
            board.write(board.CACHE, dict(previous, offline=True))
            board.render()
            return 1
        board.write(board.CACHE, cache)
        board.render()
        print(
            "Issue",
            sum("issue" in r for r in cache["tasks"].values()),
            "· расхождений",
            sum("conflict" in r for r in cache["tasks"].values()),
            "· проверок",
            len(cache["runs"]),
        )
        return 0


if __name__ == "__main__":
    sys.exit(main())
