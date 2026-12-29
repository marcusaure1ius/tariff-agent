"""MCP protocol, identity and revocation checks with no network providers."""

import io
import json

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app import agent_service, connectors, identity, identity_db, research
from app import mcp_reader as mcp
from app.public_http import RemoteFailure
from app.research_plan import Request

KEY = identity.uid()
BASE = {
    "endpoint": "https://example.org/mcp",
    "target": "radar://analyst/summary",
    "key": KEY,
    "kind": "resource",
}
QUOTE = "Публичный тестовый пример, доступный команде"


class Response(io.BytesIO):
    def __init__(self, status, body=b"", **headers):
        super().__init__(body)
        self.status = status
        self.headers = headers

    def getheader(self, key, default=""):
        return self.headers.get(key, default)


@pytest.fixture
def remote(monkeypatch):
    calls = []

    def reply(req):
        if req["method"] == "initialize":
            return {
                "protocolVersion": mcp.VERSIONS[0],
                "capabilities": {"resources": {}, "tools": {}},
                "serverInfo": {"name": "test", "version": "1.0"},
            }
        if req["method"] == "resources/read":
            return {
                "contents": [
                    {"uri": "mcp://other/foo", "text": "Чужая подборка"},
                    {"uri": BASE["target"], "text": QUOTE},
                ]
            }
        if req["method"] == "tools/list":
            return {
                "tools": [
                    {
                        "name": "read_terms",
                        "annotations": {"readOnlyHint": True},
                        "inputSchema": {"type": "object"},
                    }
                ]
            }
        if req["method"] == "tools/call":
            return {"structuredContent": {"result": QUOTE}}
        raise AssertionError(req["method"])

    class Server:
        def __init__(self, hostname, port, **kwargs):
            assert (hostname, port) == ("example.org", 443)

        def request(self, method, path, data, headers):
            assert method == "POST" and path == "/mcp"
            assert set(headers["Accept"].split(", ")) == {
                "application/json",
                "text/event-stream",
            }
            assert headers["Authorization"] == "Bearer " + KEY
            self.req = json.loads(data)
            calls.append(self.req)
            if self.req["method"] != "initialize":
                assert headers["MCP-Protocol-Version"] == mcp.VERSIONS[0]
                assert headers["MCP-Session-Id"] == "test-session"
            else:
                assert "MCP-Session-Id" not in headers

        def getresponse(self):
            if self.req["method"] == "notifications/initialized":
                assert "id" not in self.req
                return Response(202)
            rpc = {"jsonrpc": "2.0", "id": self.req["id"], "result": reply(self.req)}
            raw = json.dumps(rpc).encode()
            if self.req["method"] == "initialize":
                return Response(
                    200,
                    raw,
                    **{
                        "Content-Type": "application/json",
                        "MCP-Session-Id": "test-session",
                    },
                )
            frames = (
                b':keepalive\n\ndata: {"jsonrpc":"2.0","method":"notifications/progress"}\n\nevent: message\ndata: '
                + raw
                + b"\n\n"
            )
            return Response(
                200, frames, **{"Content-Type": "text/event-stream; charset=utf-8"}
            )

        def close(self):
            pass

    monkeypatch.setattr(mcp, "DirectHTTPS", Server)
    return calls


@pytest.fixture
def team(monkeypatch):
    monkeypatch.setenv("RADAR_ACCESS", "personal")
    monkeypatch.setenv("RADAR_VAULT_KEY", Fernet.generate_key().decode())
    identity_db.initialize()
    with identity_db.connect(write=True) as c:
        admin = identity.account(c, "admin", "Администратор", "unused", admin=True)
        member = identity.account(c, "member", "Участник", "unused")
        other = identity.account(c, "other", "Другой", "unused")
        c.run(
            "INSERT INTO membership(team,account,role) VALUES('rko',?,'observer')",
            (member,),
        )
        admin, member, other = [identity.lookup(c, k) for k in (admin, member, other)]
    token = identity.current.set(admin)
    options = connectors.configure(
        connectors.Add(action="add", team="rko", name="Сводка", link=BASE)
    )
    assert KEY not in str(options) and "example.org" not in str(options)
    with identity_db.connect() as c:
        row = c.one("SELECT * FROM agent_links")
        assert KEY not in str(row)
    identity.current.set(member)
    yield admin, member, other, options[0]["id"]
    identity.current.reset(token)


def revoke(admin, member, key):
    identity.current.set(admin)
    assert not connectors.configure(connectors.Remove(action="revoke", id=key))
    with identity_db.connect() as c:
        assert (
            c.one("SELECT secret FROM agent_links WHERE id=?", (key,))["secret"] == ""
        )
    identity.current.set(member)


def test_real_protocol_with_json_initialization_and_sse_read(remote):
    assert mcp.fetch(mcp.Link(**BASE)) == [QUOTE]
    assert [q["method"] for q in remote] == [
        "initialize",
        "notifications/initialized",
        "resources/read",
    ]
    assert remote[-1]["params"] == {"uri": BASE["target"]}


def test_tool_is_named_explicitly_and_arguments_are_immutable(remote):
    link = mcp.Link(
        **{
            **BASE,
            "kind": "tool",
            "target": "read_terms",
            "arguments": {"bank": "sber"},
        }
    )
    assert json.loads(mcp.fetch(link)[0]) == {"result": QUOTE}
    assert [q["method"] for q in remote][-2:] == ["tools/list", "tools/call"]
    assert remote[-1]["params"] == {"name": "read_terms", "arguments": {"bank": "sber"}}
    with pytest.raises(RemoteFailure, match="tool"):
        mcp.fetch(link.model_copy(update={"target": "admin_delete"}))
    assert remote[-1]["method"] == "tools/list"


def test_server_messages_and_ids_are_not_instructions_or_results():
    for reply in [
        b'data: {"jsonrpc":"2.0","id":"forged","result":{}}\n\n',
        b'data: {"jsonrpc":"2.0","id":"r1","method":"sampling/createMessage","result":{}}\n\n',
    ]:
        with pytest.raises(RemoteFailure):
            mcp.events(io.BytesIO(reply), "r1", float("inf"))


@pytest.mark.parametrize(
    "target",
    [
        "file:///etc/test",
        "http://localhost",
        "https://a:b@example.org/foo",
        "javascript:alert()",
    ],
)
def test_resource_selectors_are_restricted(target):
    with pytest.raises(ValueError):
        mcp.Link(**{**BASE, "target": target})


def test_protected_rpc_does_not_return_credentials(monkeypatch, remote):
    monkeypatch.setenv("RADAR_AGENT_TOKEN", "local-test")
    with TestClient(agent_service.app) as c:
        path = "/internal/v1/connector"
        assert c.post(path, json=BASE).status_code == 401
        c.headers["Authorization"] = "Bearer local-test"
        r = c.post(path, json=BASE)
        assert r.json()["items"] == [QUOTE]
        assert KEY not in r.text
        bad = c.post(path, json={**BASE, "target": "file:///none"})
        assert bad.status_code == 422 and KEY not in bad.text
        monkeypatch.setattr(mcp.Channel, "extract", lambda self: [KEY])
        assert c.post(path, json=BASE).json() == {"error": "format"}


def test_other_team_cannot_open_or_revoke_link(team):
    _, _, other, key = team
    identity.current.set(other)
    assert research.recent()["connectors"] == []
    with pytest.raises(identity.AccessError):
        connectors.configure(connectors.Remove(action="revoke", id=key))
    with pytest.raises(identity.AccessError):
        research.create(Request(question="Чужой источник", connector=key))


def test_old_report_and_following_run_cannot_reuse_revoked_data(team, remote):
    admin, member, _, key = team
    req = Request(question="Сверить со сводкой", connector=key, steps=1)
    study = research.create(req)["id"]
    assert research.once()
    report = research.details(study)
    assert QUOTE in str(report) and KEY not in str(report)
    assert report["report"]["sources"] == 1
    queued = research.create(req)["id"]
    stop = research.create(req.model_copy(update={"requireConnector": True}))["id"]
    revoke(admin, member, key)
    while research.once():
        pass
    assert len(remote) == 3 and QUOTE not in str(research.details(study))
    assert research.details(study)["report"]["sources"] == 0
    assert (
        research.details(queued)["status"] == "done"
        and "отозван" in research.details(queued)["note"]
    )
    assert (
        research.details(stop)["status"] == "failed"
        and not research.details(stop)["steps"]
    )


def test_loss_of_team_role_also_hides_saved_data(team, remote):
    _, member, _, key = team
    item = research.create(Request(question="Сверить сводку", connector=key, steps=1))
    assert research.once() and QUOTE in str(research.details(item["id"]))
    with identity_db.connect(write=True) as c:
        c.run("DELETE FROM membership WHERE account=?", (member.id,))
    assert not research.recent()["connectors"] and QUOTE not in str(
        research.details(item["id"])
    )


def test_late_revocation_cannot_persist_connector_result(team, remote):
    admin, member, _, key = team
    study = research.create(Request(question="Сверить сводку", connector=key, steps=1))[
        "id"
    ]
    ident, lease, req, _ = research.claim()
    value = research.external(ident, lease, req)
    assert QUOTE in str(value)
    revoke(admin, member, key)
    research.complete(ident, lease, req, value)
    with identity_db.connect() as c:
        assert QUOTE not in str(research.outputs(c, study))
