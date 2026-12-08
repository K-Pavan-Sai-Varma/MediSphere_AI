"""Smoke tests for the initial API endpoints."""

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_health_returns_expected_fields() -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "application": app.title,
    }


def test_root_serves_the_landing_page() -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "MediSphere AI" in response.text
