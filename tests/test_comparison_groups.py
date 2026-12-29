import pytest
from fastapi.testclient import TestClient
from test_assignments import users as users  # shared isolated workspaces
from test_bundles import examples

from app import assignments, identity, identity_db, main, store
from app import comparison_groups as groups
from app.task_spec import Task


def test_group_ownership_revision_and_frozen_task(users):
    personal = groups.update(groups.Change(name="Три участника", banks=["sber", "vtb"]))
    key = personal["id"]
    scope = groups.listing(team="")
    now = scope["groups"][-1]
    assert now["banks"] == ["alfa", "sber", "vtb"]
    assert assignments.directory(team="")["groups"] == scope["groups"]
    task = Task(
        title="Месячный отчёт", goal="Сравни", group=now["name"], banks=now["banks"]
    )
    saved = assignments.update(assignments.Save(action="draft", task=task))
    edited = groups.Change(id=key, version=1, name=now["name"], banks=["tbank"])
    changed = groups.update(edited)
    assert changed["version"] == 2
    assert assignments.get(saved["id"])["task"]["banks"] == now["banks"]
    with pytest.raises(identity.AccessError) as conflict:
        groups.update(edited)
    assert conflict.value.status == 409
    with pytest.raises(identity.AccessError):
        groups.update(groups.Change(name="ТРИ УЧАСТНИКА", banks=["sber"]))
    identity.current.set(users["admin"])
    assert all(x["id"] != key for x in groups.listing(team="")["groups"])
    with pytest.raises(identity.AccessError) as err:
        groups.update(groups.Change(id=key, version=2, action="archive"))
    assert err.value.status == 404


def test_personal_and_team_membership_differ_even_with_same_name(users):
    personal = groups.update(groups.Change(name="Мои банки", banks=["tbank"]))
    item = groups.update(groups.Change(team="rko", name="Мои банки", banks=["sber"]))
    assert personal["id"] != item["id"]
    row = groups.listing(team="rko")["groups"][-1]
    cmd = groups.Change(team="rko", id=row["id"], version=1, action="archive")
    identity.current.set(users["observer"])
    assert not groups.listing(team="rko")["canEdit"]
    with pytest.raises(identity.AccessError):
        groups.update(cmd)
    identity.current.set(users["other"])
    with pytest.raises(identity.AccessError):
        groups.listing(team="rko")
    identity.current.set(users["lead"])
    with identity_db.connect(write=True) as c:
        c.run("DELETE FROM membership WHERE account=?", (users["editor"].id,))
    assert row["id"] in {x["id"] for x in groups.listing(team="rko")["groups"]}
    assert row["id"] not in {x["id"] for x in groups.update(cmd)["groups"]}
    identity.current.set(users["editor"])
    with pytest.raises(identity.AccessError):
        groups.listing(team="rko")


def test_index_api_reads_exact_calculation_dates_without_creating_an_observation():
    with TestClient(main.app, headers={"X-Tariff": "local"}) as c:
        with store.LOCK:
            s = store.load()
            s.update(examples())
            store.commit(s)
        catalogue = c.get("/api/indices").json()
        assert catalogue["days"] == ["2027-01-31"] and len(catalogue["presets"]) == 12
        q = dict(
            start="2027-01-31",
            end="2027-01-31",
            profile="ip2",
            terms=dict(customer="new", region="Казань"),
            banks=["alfa", "sber", "tbank", "raif"],
        )
        response = c.post("/api/indices", json=q)
        assert response.status_code == 200
        data = response.json()
        assert set(data["selected"]["values"]) == {"alfa", "tbank"}
        assert data["selected"]["values"]["alfa"]["index"] == "100.00"
        assert data["detail"]["quotes"]["alfa"]["evidence"][0]["locs"]
        q.update(end="2027-02-02")
        assert not c.post("/api/indices", json=q).json()["selected"]["values"]
        assert c.get("/api/indices").json()["days"] == ["2027-01-31"]
