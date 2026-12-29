"""Workspace ownership and least privilege for interactive and deferred research."""

import pytest
from cryptography.fernet import Fernet

from app import connectors, identity, identity_db, research
from app import workspaces as spaces
from app.research_plan import Request


@pytest.fixture
def people(monkeypatch):
    monkeypatch.setenv("RADAR_ACCESS", "personal")
    monkeypatch.setenv("RADAR_VAULT_KEY", Fernet.generate_key().decode())
    identity_db.initialize()
    with identity_db.connect(write=True) as c:
        people = {}
        for role in ["admin", "lead", "editor", "observer", "other"]:
            uid = identity.account(
                c, role, "Пользователь " + role, "unused", admin=role == "admin"
            )
            if role != "admin":
                team = "savings" if role == "other" else "rko"
                c.run(
                    "INSERT INTO membership(team,account,role) VALUES(?,?,?)",
                    (team, uid, "editor" if role == "other" else role),
                )
            people[role] = identity.lookup(c, uid)
    ctx = identity.current.set(people["editor"])
    yield people
    identity.current.reset(ctx)


def finish():
    for _ in range(40):
        if not research.once():
            break


def test_team_remains_owner_after_author_changes_teams_and_is_disabled(people):
    question = Request(question="Данные по банку Точка", requestId="task-abc", steps=2)
    team = research.create(question, team="rko")
    assert team["id"] == research.create(question, team="rko")["id"]
    private = research.create(question)
    assert private["id"] != team["id"]
    assert len(research.recent()["items"]) == len(research.recent("rko")["items"]) == 1
    identity.current.set(people["admin"])
    with pytest.raises(identity.AccessError):
        research.details(private["id"])
    uid = people["editor"].id
    identity.membership("rko", uid, None)
    identity.membership("savings", uid, "editor")
    identity.current.set(people["editor"])
    with pytest.raises(identity.AccessError):
        research.recent("rko", "Точка")
    with pytest.raises(identity.AccessError):
        research.details(team["id"])
    assert not research.recent("savings")["items"]
    identity.current.set(people["admin"])
    identity.set_active(uid, False)
    finish()
    identity.current.set(people["lead"])
    assert len(research.recent("rko", "ТОЧКА")["items"]) == 1
    assert not research.recent("rko", "несуществующий")["items"]
    item = research.details(team["id"])
    assert item["author"] == people["editor"].name and item["status"] == "done"
    assert item["team"] == "rko" and len(item["steps"]) == 2


def test_observer_reads_only_and_editor_cannot_change_team_policy(people):
    study = research.create(Request(question="Проверить источники"), team="rko")
    key = study["id"]
    policy = spaces.Policy(team="rko", browser=False, model=False, revision="")
    for member in ("observer", "editor", "lead", "other"):
        identity.current.set(people[member])
        with pytest.raises(identity.AccessError):
            spaces.policy(policy)
    identity.current.set(people["other"])
    with pytest.raises(identity.AccessError):
        research.details(key)
    identity.current.set(people["observer"])
    assert not research.details(key)["canEdit"]
    assert not research.recent("rko")["canEdit"]
    with pytest.raises(identity.AccessError):
        research.create(Request(question="Задание"), team="rko")
    with pytest.raises(identity.AccessError):
        research.change(key, resume=False)
    assert research.create(Request(question="Личный поиск"))["team"] is None
    identity.current.set(people["lead"])
    assert research.change(key, resume=False)["status"] == "cancelled"


def test_report_reveals_only_selected_publication_to_current_members(people):
    study = research.create(
        Request(question="Закрытый запрос про Сбер", steps=2, requestId="private-key")
    )
    extra = research.create(Request(question="Ещё один личный запрос"))
    item = spaces.Publication(run=study["id"], team="rko", title="Утренний отчёт")
    with pytest.raises(identity.AccessError):
        spaces.publish(item)
    finish()
    share = spaces.publish(item)
    assert spaces.publish(item) == share
    assert research.details(study["id"])["shares"][0]["id"] == share["id"]
    identity.current.set(people["observer"])
    assert not research.recent()["items"]
    assert len(research.recent("rko", "утренний")["publications"]) == 1
    assert not research.recent("rko", "закрытый")["publications"]
    result = spaces.report(share["id"])
    assert result["title"] == item.title and not result["canWithdraw"]
    for hidden in (
        study["id"],
        extra["id"],
        "Закрытый",
        "private-key",
        "parameters",
        "steps",
        "Другое",
    ):
        assert hidden not in str(result)
    with pytest.raises(identity.AccessError):
        research.details(study["id"])
    with pytest.raises(identity.AccessError):
        spaces.withdraw(spaces.Removal(id=share["id"]))
    identity.current.set(people["other"])
    with pytest.raises(identity.AccessError):
        spaces.report(share["id"])
    identity.current.set(people["lead"])
    identity.membership("rko", people["observer"].id, None)
    identity.current.set(people["observer"])
    with pytest.raises(identity.AccessError):
        spaces.report(share["id"])
    identity.current.set(people["editor"])
    spaces.withdraw(spaces.Removal(id=share["id"]))
    assert not research.recent("rko")["publications"]
    assert research.details(study["id"])["status"] == "done"
    with pytest.raises(identity.AccessError):
        spaces.report(share["id"])


def test_team_tool_revocation_stops_an_already_claimed_step(people, monkeypatch):
    monkeypatch.setenv("RADAR_BROWSER_ENABLED", "1")
    req = Request(question="Найти файл", steps=1, browser=True, banks=["alfa"])
    study = research.create(req, team="rko")
    job = research.claim()
    identity.current.set(people["admin"])
    policy = spaces.Policy(team="rko", browser=False, model=False, revision="")
    spaces.policy(policy)
    with pytest.raises(identity.AccessError):
        spaces.policy(policy)
    research.complete(*job[:3], dict(count=1, summary="Поздний ответ", items=[]))
    result = research.details(study["id"])
    assert result["status"] == "cancelled" and not result["outputs"]
    assert not research.recent("rko")["browser"]
    assert research.recent("savings")["browser"]
    with pytest.raises(identity.AccessError):
        research.create(req, team="rko")


def test_team_mcp_loss_hides_publication_and_evidence_but_does_not_leak_other_links(
    people, monkeypatch
):
    identity.current.set(people["admin"])
    added = connectors.configure(
        connectors.Add(
            action="add",
            team="rko",
            name="Данные команды",
            link=dict(
                endpoint="https://example.org/mcp",
                kind="resource",
                target="radar://test/a",
            ),
        )
    )
    key = research.recent("rko")["connectors"][0]["id"]
    assert not research.recent("savings")["connectors"] and added
    monkeypatch.setattr(connectors, "via_agent", lambda link: ["Закрытый фрагмент"])
    req = Request(question="Посмотри источник", steps=1, connector=key)
    with pytest.raises(identity.AccessError):
        research.create(req, team="savings")
    identity.current.set(people["editor"])
    private = research.create(req)
    team = research.create(req, team="rko")
    finish()
    assert "Закрытый фрагмент" in str(research.details(team["id"]))
    item = spaces.publish(
        spaces.Publication(run=private["id"], team="rko", title="Сводка")
    )
    assert "Закрытый фрагмент" in str(spaces.report(item["id"]))
    identity.current.set(people["admin"])
    connectors.configure(connectors.Remove(action="revoke", id=key))
    identity.current.set(people["lead"])
    assert "Закрытый фрагмент" not in str(research.details(team["id"]))
    assert not research.recent("rko")["publications"]
    with pytest.raises(identity.AccessError):
        spaces.report(item["id"])
