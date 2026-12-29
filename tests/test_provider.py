import json
import socket

import pytest

from app import agent_service, public_http
from app import model_gateway as gateway
from app.public_http import RemoteFailure


@pytest.mark.parametrize(
    "url",
    [
        "http://models.example.org",
        "https://user:pw@models.example.org",
        "https://example.org/#key",
        "https://example.org/v1?key=bad",
        "https://example.org/v1/../test",
        "https://internal.local",
        "https://localhost",
        "https://example.org/%2fsecret",
        "https://example.org:0",
        "https://bad.org\n/abc",
    ],
)
def test_provider_path_rejects_credentials_and_ambiguous_destinations(url):
    with pytest.raises(RemoteFailure, match="address"):
        public_http.safe_url(url)


@pytest.mark.parametrize(
    "blocked",
    [
        "127.0.0.1",
        "192.168.1.4",
        "::1",
        "::ffff:127.0.0.1",
        "169.254.169.254",
        "0.0.0.0",
        "224.0.0.1",
        "64:ff9b::c0a8:1",
    ],
)
def test_mixed_address_sets_are_rejected_before_sending(monkeypatch, blocked):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **k: [(0, 0, 0, "", (v, 443)) for v in ["8.8.8.8", blocked]],
    )
    with pytest.raises(RemoteFailure, match="address"):
        public_http.resolve("test.example.org", 443)


def test_diagnostic_does_not_accept_a_forged_tool_or_unrelated_marker():
    def send(payload):
        if "tools" in payload:
            text = payload["messages"][0]["content"]
            code = text.split("code ")[-1].split(".")[0]
            return gateway.Answer(
                message=dict(
                    tool_calls=[
                        dict(
                            type="function",
                            id="one",
                            function=dict(
                                name="check_signal",
                                arguments=json.dumps(dict(code=code)),
                            ),
                        )
                    ]
                )
            )
        return gateway.Answer(message=dict(content='{"result":"ok","marker":"wrong"}'))

    with pytest.raises(RemoteFailure, match="structure"):
        gateway.probe(send)
    with pytest.raises(RemoteFailure, match="tool"):
        gateway.checked_call(
            dict(
                tool_calls=[
                    dict(
                        type="function",
                        id="one",
                        function=dict(name="other", arguments="{}"),
                    )
                ]
            ),
            {"check_signal"},
        )
    with pytest.raises(RemoteFailure, match="tool"):
        gateway.checked_call(
            dict(
                tool_calls=[
                    dict(
                        type="function",
                        id="one",
                        function=dict(name="tool", arguments='{"a":5,"a":4}'),
                    )
                ]
            ),
            {"tool"},
        )


def test_internal_model_calls_require_auth_and_never_return_provider_errors(
    monkeypatch,
):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("RADAR_AGENT_TOKEN", "temporary-token")

    def fail(*args):
        raise RemoteFailure("key")

    monkeypatch.setattr(gateway, "post_json", fail)
    request = dict(
        connection=dict(
            endpoint="https://models.example.com/v1", model="local", key="fake-only"
        ),
        payload={},
    )
    client = TestClient(agent_service.app)
    assert client.post("/internal/v1/model", json=request).status_code == 401
    error = client.post(
        "/internal/v1/model",
        headers={"authorization": "Bearer temporary-token"},
        json=request,
    )
    assert error.json() == {"error": "key"}


def test_internal_invalid_request_cannot_echo_a_key(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("RADAR_AGENT_TOKEN", "fixture-internal")
    client = TestClient(agent_service.app)
    r = client.post(
        "/internal/v1/model",
        headers={"authorization": "Bearer fixture-internal"},
        json={"connection": {"key": "only-a-test", "endpoint": "not valid"}},
    )
    assert r.status_code == 422 and "only-a-test" not in r.text


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (301, "network"),
        (302, "network"),
        (401, "key"),
        (429, "quota"),
        (403, "key"),
        (422, "capabilities"),
        (404, "missing"),
    ],
)
def test_rejected_provider_does_not_leak_its_body_or_follow_redirects(
    monkeypatch, status, code
):
    calls = []

    class Fake:
        def __init__(self, *a, **kwargs):
            self.status = status

        def request(self, method, path, data, headers):
            calls.append((method, path))

        def getresponse(self):
            return self

        def read(self, *args):
            raise AssertionError("Response body should not be requested")

        def close(self):
            pass

    monkeypatch.setattr(public_http, "DirectHTTPS", Fake)
    with pytest.raises(RemoteFailure, match=code):
        public_http.post_json(
            "https://mock.example.org/chat/completions",
            "demo-credential",
            {"model": "test"},
        )
    assert calls == [("POST", "/chat/completions")]
