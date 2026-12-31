import copy

import pytest

from planning import board, sync


class Fake:
    def __init__(self):
        self.issues = []
        self.labels = []
        self.fault = False
        self.sent = []

    def fetch(self, branch):
        return dict(
            issues=copy.deepcopy(self.issues),
            labels=self.labels,
            pulls=[
                dict(title="[PM-002] Sync", body=None, head={"sha": "abc"}, number=2)
            ],
            commits=[dict(sha="abc", commit={"message": "PM-002 link"})],
            runs=[
                dict(
                    id=55,
                    pull_requests=[dict(number=2)],
                    name="Basic",
                    head_sha="abc",
                    head_branch=branch,
                    conclusion="failure",
                )
            ],
            releases=[dict(tag_name="v0.5.0", draft=False)],
            tags=[
                dict(name="v0.6.0", commit={"sha": "a" * 40}),
                dict(name="bad", commit={"sha": "x"}),
            ],
        )

    def request(self, path, payload=None, method="POST"):
        if payload is not None:
            self.sent.append(path)
        if path == "/labels":
            self.labels.append(payload)
            return
        if path == "/issues":
            item = dict(
                payload,
                number=len(self.issues) + 1,
                state="open",
                updated_at="yesterday",
            )
            item["labels"] = [dict(name=n) for n in payload["labels"]]
            self.issues.append(item)
            if self.fault:
                self.fault = False
                raise TimeoutError()
            return item
        item = self.issues[int(path.split("/")[-1]) - 1]
        if method == "PATCH":
            item["labels"] = [dict(name=n) for n in payload["labels"]]
            item["state"] = payload["state"]
        return item


def setup_plan():
    plan = board.read()
    plan["tasks"] = [
        dict(
            board.validate(plan)["PM-002"],
            status="doing",
            requires=[],
            blocker="",
            evidence="",
        )
    ]
    return plan


def test_offline_retry_no_duplicates_and_no_double_write():
    gh = Fake()
    p = setup_plan()
    gh.fault = True
    with pytest.raises(TimeoutError):
        sync.synchronize(gh, p, {}, "branch", True)
    cache = sync.synchronize(gh, p, {}, "branch", True)
    assert len(gh.issues) == 1
    assert cache["tasks"]["PM-002"] == dict(
        issue=1, base="doing", remote="doing", prs=[2], commits=["abc"], runs=[55]
    )
    assert cache["runs"][0]["result"] == "failure"
    assert cache["releases"] == [{"tag": "v0.5.0"}]
    assert cache["tags"] == [dict(tag="v0.6.0", rev="a" * 40)]
    gh.sent = []
    cache["deployment"] = dict(commit="a" * 12, version="1.0.0-dev")
    synced = sync.synchronize(gh, p, cache, "branch", True)
    assert synced["deployment"] == cache["deployment"]
    assert not gh.sent
    gh.issues.append(dict(gh.issues[0], number=2))
    both = sync.synchronize(gh, p, cache, "branch", True)
    assert "#1, #2" in both["tasks"]["PM-002"]["conflict"]
    assert not gh.sent


def test_sync_conflict_and_manual_changes():
    gh = Fake()
    p = setup_plan()
    old = sync.synchronize(gh, p, {}, "main", True)
    gh.issues[0]["labels"] = [dict(name="radar:review"), dict(name="user")]
    board.update(p, "PM-002", "ready", "local change")
    conflict = sync.synchronize(gh, p, old, "main", True)
    assert "ready" in conflict["tasks"]["PM-002"]["conflict"]
    assert "review" in conflict["tasks"]["PM-002"]["conflict"]
    assert p["tasks"][0]["status"] == "ready"
    board.update(p, "PM-002", "doing", "back to base")
    sync.synchronize(gh, p, old, "main", False)
    assert p["tasks"][0]["status"] == "doing"
    pulled = sync.synchronize(gh, p, old, "main", True)
    assert p["tasks"][0]["status"] == "review"
    gh.issues[0]["state"] = "closed"
    blocked = sync.synchronize(gh, p, pulled, "main", True)
    assert "conflict" in blocked["tasks"]["PM-002"]
    assert p["tasks"][0]["status"] == "review"
    board.update(p, "PM-002", "done", "tested")
    done = sync.synchronize(gh, p, blocked, "main", True)
    assert done["tasks"]["PM-002"]["remote"] == "done"
    assert gh.issues[0]["labels"] == [dict(name="user"), dict(name="radar:done")]


def test_remote_may_not_remove_a_blocker_or_evidence():
    gh = Fake()
    p = setup_plan()
    board.update(p, "PM-002", "review", "waiting", "Needs evidence")
    old = sync.synchronize(gh, p, {}, "main", True)
    gh.issues[0]["labels"] = [dict(name="radar:doing")]
    conflict = sync.synchronize(gh, p, old, "main", True)
    assert "conflict" in conflict["tasks"]["PM-002"]
    assert p["tasks"][0]["blocker"]


def test_public_mirror_only_accepts_the_original_owner_and_repository(monkeypatch):
    client = sync.Github()
    repo = {
        "id": sync.PROJECT_ID,
        "full_name": sync.PROJECT,
        "owner": {"id": sync.OWNER_ID},
        "has_issues": True,
        "permissions": {"push": True},
        "visibility": "public",
        "private": False,
    }
    items = [
        dict(
            number=n,
            user={"id": uid},
            title="[PM-002] Sync",
            body="<!-- radar-task:PM-002 -->",
        )
        for n, uid in enumerate([sync.OWNER_ID, 99], 1)
    ]
    refs = [{"id": sync.PROJECT_ID}, {"id": 29}, None]
    raw = {
        "": repo,
        "/issues": items,
        "/pulls": [{"head": {"repo": r}, "user": repo["owner"]} for r in refs],
        "/actions/runs": {"workflow_runs": [{"head_repository": r} for r in refs]},
    }
    monkeypatch.setattr(
        client, "request", lambda path, **opts: raw.get(path.split("?")[0], [])
    )
    result = client.fetch("infra/board-ci")
    assert result["visibility"] == "public"
    assert result["issues"] == items[:1]
    assert len(result["runs"]) == len(result["pulls"]) == 1
    for change in [{"owner": {"id": 99}}, {"permissions": {"push": False}}, {"id": 42}]:
        raw[""] = dict(repo, **change)
        with pytest.raises(sync.SyncError):
            client.fetch("main")


def test_sync_keeps_local_receipts_out_of_github():
    gh = Fake()
    snapshot = {"revision": "2" * 40, "statuses": {"unit": "pass"}}
    trial = {"build": "abcdef123456"}
    space = {"availableMiB": 8521489}
    reviews = {"forms": 4, "cards": 3973, "byType": {"first": 3973}}
    cache = sync.synchronize(
        gh,
        setup_plan(),
        {
            "technical": snapshot,
            "monitoring": trial,
            "reviews": reviews,
            "stageSpace": space,
        },
        "branch",
        True,
    )
    assert cache["stageSpace"] == space and "8521489" not in str(gh.issues)
    assert cache["reviews"] == reviews and "3973" not in str(gh.issues)
    assert cache["monitoring"] == trial and trial["build"] not in str(gh.issues)
    assert cache["technical"] == snapshot
    assert snapshot["revision"] not in str(gh.issues)
