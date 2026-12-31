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


@pytest.mark.parametrize(
    "path,kind,allow",
    [
        ("/assets/controls-deaBEg_-.js", "text/javascript", True),
        ("/assets/ui-cdZ_x0_w.js", "application/javascript", True),
        ("/login/assets/index-N-aR_C04.css", "text/css", True),
        ("/assets/hello.js", "text/javascript", False),
        ("/assets/ui-12345678.js", "application/json", False),
        ("/assets/index-12345678.js.html", "text/javascript", False),
        ("/assets/ui-12345678.js", "text/css", False),
        ("/api/file/index-12345678.js", "text/javascript", False),
        ("/assets/sub/index-12345678.js", "text/javascript", False),
        ("/login/", "text/html", False),
        ("/", "text/html", False),
    ],
)
def test_private_bundle_cache(path, kind, allow):
    for method, status, cookie in (
        ("GET", 200, False),
        ("HEAD", 200, False),
        ("POST", 200, False),
        ("GET", 200, True),
        ("GET", 401, False),
        ("GET", 404, False),
        ("GET", 206, False),
    ):
        response = main.Response(
            status_code=status, media_type=kind, headers={"Vary": "Accept-Encoding"}
        )
        if cookie:
            response.set_cookie("session", "changed")
        main.browser_cache(response, method, path)
        eligible = allow and method != "POST" and status == 200 and not cookie
        if eligible:
            assert (
                response.headers["cache-control"] == "private, max-age=86400, immutable"
            )
            assert response.headers["vary"] == "Accept-Encoding, Cookie"
        else:
            assert response.headers["cache-control"] == "private, no-store"
            assert response.headers["vary"] == "Accept-Encoding"
