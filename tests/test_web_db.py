"""Bound database usage, mask driver messages, and release failed transactions."""

from contextlib import contextmanager

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout

from app import db, identity, main


def test_pool_only_applies_to_postgres_workers(monkeypatch):
    with db.web_connections() as pool:
        assert pool is None
    monkeypatch.setenv("DATABASE_URL", "postgresql://invalid.invalid/unused")
    for limit in ("0", "-2", "1", "17", "3.5", "many"):
        monkeypatch.setenv("RADAR_DB_POOL_SIZE", limit)
        with pytest.raises(ValueError):
            with db.web_connections():
                pytest.fail("Unbounded process")


def test_failed_lock_acquisition_returns_the_connection(monkeypatch):
    deliveries = []

    class Conn:
        def execute(self, statement):
            assert "pg_advisory" in statement
            if len(deliveries) == 1:
                raise psycopg.OperationalError("network")

    @contextmanager
    def borrow():
        deliveries.append("enter")
        try:
            yield Conn()
        finally:
            deliveries.append("return")

    monkeypatch.setattr(db, "connect", borrow)
    monkeypatch.setenv("DATABASE_URL", "postgresql://invalid.invalid/unused")
    lock = db.Transaction()
    with pytest.raises(psycopg.OperationalError), lock:
        pytest.fail("Fault ignored")
    assert deliveries == ["enter", "return"]
    with lock, lock:
        assert deliveries == ["enter", "return", "enter"]
    assert deliveries == ["enter", "return"] * 2


@pytest.mark.parametrize("during_auth", [True, False])
def test_pressure_returns_retryable_reply_without_credentials(monkeypatch, during_auth):
    def full(*args, **kwargs):
        raise PoolTimeout("postgresql://secret:private@internal:1234/example")

    with TestClient(main.app) as c:
        if during_auth:
            monkeypatch.setattr(identity, "enabled", lambda: True)
            monkeypatch.setattr(identity, "verify_session", full)
        else:
            monkeypatch.setattr(main.store.LOCK, "read", full)
        response = c.get("/api/health")
        assert response.status_code == 503
        assert "повторите" in response.json()["detail"].lower()
        assert "private@" not in response.text and "internal" not in response.text
        assert "no-store" in response.headers["cache-control"]
        assert response.headers["retry-after"] == "3"
