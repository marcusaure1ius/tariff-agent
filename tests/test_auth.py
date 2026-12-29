import bcrypt
import pytest
from fastapi.testclient import TestClient

from app import auth, main


@pytest.fixture
def client(monkeypatch):
    hashed = bcrypt.hashpw(b"test-pass", bcrypt.gensalt(rounds=4))
    monkeypatch.setenv("RADAR_HASH", hashed.decode())
    monkeypatch.setenv("RADAR_HOST", "testserver")
    monkeypatch.setattr(auth, "_sessions", {})
    monkeypatch.setattr(auth, "_attempts", auth.deque())
    with TestClient(
        main.app, base_url="https://testserver", headers={"X-Tariff": "local"}
    ) as session:
        yield session


def signin(client, password="test-pass", username="radar"):
    return client.post("/api/login", json=dict(username=username, password=password))


def test_anonymous_cannot_read_or_modify(client):
    for path in (
        "/api/state",
        "/api/health",
        "/api/file/123",
        "/api/text/123",
        "/api/overview",
        "/docs",
        "/openapi.json",
        "/assets/app.js",
    ):
        r = client.get(path, headers={"Authorization": "Basic abc"})
        assert r.status_code == 401
        assert "www-authenticate" not in r.headers
        assert "no-store" in r.headers["cache-control"]
    assert client.post("/api/run/all").status_code == 401
    assert client.post("/api/login", headers={"X-Tariff": ""}).status_code == 403
    assert signin(client, username="admin").status_code == 401
    assert signin(client, password="test-pass" + "a" * 75).status_code == 401


def test_login_logout_revoke(client):
    response = signin(client)
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert all(
        flag in cookie for flag in ("secure", "httponly", "samesite=strict", "path=/")
    )
    token = response.cookies[auth.COOKIE]
    assert client.get("/api/health").status_code == 200
    assert client.post("/api/logout").status_code == 200
    assert (
        client.get(
            "/api/health", headers={"Cookie": auth.COOKIE + "=" + token}
        ).status_code
        == 401
    )


def test_expires(client):
    token = signin(client).cookies[auth.COOKIE]
    auth._sessions[token] = 0
    assert client.get("/api/health").status_code == 401


def test_rate_limit(client):
    for _ in range(8):
        r = signin(client, "wrong-password")
        assert r.status_code == 401 and "wrong-password" not in r.text
    assert signin(client, "wrong-password").status_code == 429


def test_fail_closed(client, monkeypatch):
    monkeypatch.delenv("RADAR_HASH")
    assert signin(client).status_code == 401
    assert client.get("/api/overview").status_code == 401
