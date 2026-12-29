import pytest

from app import store


@pytest.fixture(autouse=True)
def isolation(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    for k in [
        "DATABASE_URL",
        "POLZA_API_KEY",
        "POLZA_AI_API_KEY",
        "AGENT_MODEL",
        "CF_ACCOUNT_ID",
        "RADAR_LOCAL_DB",
        "RADAR_VAULT_KEY",
        "RADAR_AGENT_URL",
        "RADAR_AGENT_TOKEN",
        "RADAR_OTLP_ENDPOINT",
        "POLZA_DAILY_LIMIT",
    ]:
        monkeypatch.delenv(k, raising=False)
