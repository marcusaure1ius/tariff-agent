from fastapi.testclient import TestClient

from app import agent_service, main


def test_agent_private_rpc(monkeypatch):
    monkeypatch.setenv("RADAR_AGENT_TOKEN", "test-internal")
    api = TestClient(agent_service.app)
    data = {"quote": "Ведение счёта 150 рублей"}
    assert api.post("/internal/v1/suggest", json=data).status_code == 401
    assert api.get("/openapi.json").status_code == 404
    authorized = {"Authorization": "Bearer test-internal"}
    res = api.post("/internal/v1/suggest", json=data, headers=authorized)
    assert res.status_code == 200 and res.json()["service"] == "monthly"
    answer = api.post(
        "/internal/v1/ask", json={"text": "Какие есть новости?"}, headers=authorized
    )
    assert answer.status_code == 200 and answer.json()["text"]


def test_boundary_build_info_and_no_implicit_fallback(monkeypatch):
    monkeypatch.setenv("RADAR_ENV", "test")
    monkeypatch.setenv("RADAR_VERSION", "0.5.0")
    monkeypatch.setenv("RADAR_BUILD", "123456789012abcdef")
    monkeypatch.setenv("RADAR_AGENT_URL", "http://radar-test-agent")
    monkeypatch.delenv("RADAR_AGENT_TOKEN", raising=False)
    client = TestClient(main.app)
    res = client.get("/api/build")
    assert res.json() == dict(test=True, version="0.5.0", commit="123456789012")
    res = client.post(
        "/api/ask", headers={"X-Tariff": "local"}, json={"text": "Тарифы"}
    )
    assert res.status_code == 503
    assert client.get("/api/health").status_code == 200
    monkeypatch.delenv("RADAR_ENV")
    assert client.get("/api/build").json() == {"test": False}
