"""CORS policy tests for configured and local development frontend origins."""

from fastapi.testclient import TestClient
from pydantic import SecretStr
import pytest

from app.core.config import Settings
from app.main import create_app


def make_client(
    *, environment: str = "development", configured_frontend_origin: bool = True
) -> TestClient:
    settings_values = {
        "app_environment": environment,
    }
    if environment == "development":
        settings_values["frontend_origin"] = "http://localhost:8000"
    if environment == "production":
        settings_values.update(
            {
                "database_url": (
                    "postgresql+psycopg://demo:placeholder@db.example.test/app"
                    "?sslmode=require"
                ),
                "jwt_secret": SecretStr("production-test-only-secret-more-than-32-bytes"),
            }
        )
        if configured_frontend_origin:
            settings_values["frontend_origin"] = "https://frontend.example.test"
    app = create_app(Settings(_env_file=None, **settings_values))
    return TestClient(app)


def test_development_preflight_allows_both_local_frontend_origins() -> None:
    client = make_client()

    for origin in ("http://localhost:8000", "http://127.0.0.1:8000"):
        response = client.options(
            "/api/v1/users",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )

        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin
        assert "POST" in response.headers["access-control-allow-methods"]
        allowed_headers = response.headers["access-control-allow-headers"].lower()
        assert "authorization" in allowed_headers
        assert "content-type" in allowed_headers
        assert "access-control-allow-credentials" not in response.headers


@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
def test_preflight_allows_conversation_write_methods(method: str) -> None:
    response = make_client().options(
        "/api/v1/conversations/1",
        headers={
            "Origin": "http://localhost:8000",
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:8000"
    assert method in response.headers["access-control-allow-methods"]
    allowed_headers = response.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed_headers
    assert "content-type" in allowed_headers


def test_development_cors_rejects_unlisted_origins() -> None:
    response = make_client().options(
        "/api/v1/users",
        headers={
            "Origin": "https://unlisted.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_non_development_cors_uses_only_the_configured_origin() -> None:
    client = make_client(environment="production")

    configured = client.options(
        "/api/v1/users",
        headers={
            "Origin": "https://frontend.example.test",
            "Access-Control-Request-Method": "POST",
        },
    )
    local_alias = client.options(
        "/api/v1/users",
        headers={
            "Origin": "http://127.0.0.1:8000",
            "Access-Control-Request-Method": "POST",
        },
    )

    assert configured.status_code == 200
    assert local_alias.status_code == 400


def test_production_same_origin_app_does_not_enable_cors_by_default() -> None:
    response = make_client(
        environment="production", configured_frontend_origin=False
    ).options(
        "/api/v1/users",
        headers={
            "Origin": "https://unrelated.example",
            "Access-Control-Request-Method": "POST",
        },
    )

    assert response.status_code == 405
    assert "access-control-allow-origin" not in response.headers
