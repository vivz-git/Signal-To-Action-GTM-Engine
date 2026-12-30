"""Health endpoint tests."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_health_liveness(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "signalpilot-backend"
    assert payload["ai_provider"] == "mock"
    assert "X-Request-ID" in response.headers


def test_health_db_readiness(client: TestClient) -> None:
    response = client.get("/health/db")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "connected"}
