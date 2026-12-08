"""Regression coverage for production settings, headers, and request limits."""

from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
import pytest
from sqlalchemy.orm import Session

from app.api import conversations as conversation_routes
from app.api import routes as api_routes
from app.core.config import Settings
from app.core.conversation_lock import ConversationBusyError, ConversationLockRegistry
from app.db import session as database_session
from app.db.session import get_db
from app.main import create_app
from app.models import User
from app.repositories.conversation_repository import create_conversation


def _production_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "app_environment": "production",
        "database_url": (
            "postgresql+psycopg://sample:placeholder@db.example.test/medisphere"
            "?sslmode=require"
        ),
        "jwt_secret": SecretStr("unit-test-signing-key-that-is-longer-than-32-bytes"),
    }
    values.update(overrides)
    return Settings(**values)


def test_production_settings_require_database_ssl_and_jwt_but_not_cors_origin() -> None:
    _production_settings()
    assert _production_settings().frontend_origin is None
    assert _production_settings().cors_allowed_origins == []
    invalid_overrides = [
        {"database_url": None},
        {"database_url": "postgresql+psycopg://sample:placeholder@db.test/app"},
        {"jwt_secret": SecretStr("short")},
        {"frontend_origin": "http://frontend.example.test"},
    ]

    for overrides in invalid_overrides:
        with pytest.raises(ValidationError):
            _production_settings(**overrides)


def test_validation_errors_do_not_echo_database_credentials() -> None:
    private_marker = "test-only-db-password-marker"
    with pytest.raises(ValidationError) as error:
        _production_settings(
            database_url=f"postgresql+psycopg://user:{private_marker}@db.test/app"
        )
    assert private_marker not in str(error.value)


def test_standard_neon_postgres_url_uses_psycopg3_without_connecting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = type(
        "StubSettings",
        (),
        {"database_url": "postgresql://sample:placeholder@db.example.test/app?sslmode=require"},
    )()
    monkeypatch.setattr(database_session, "get_settings", lambda: settings)
    database_session.get_session_factory.cache_clear()
    database_session.get_engine.cache_clear()
    engine = database_session.get_engine()
    try:
        assert engine.url.drivername == "postgresql+psycopg"
        assert engine.url.query["sslmode"] == "require"
    finally:
        engine.dispose()
        database_session.get_session_factory.cache_clear()
        database_session.get_engine.cache_clear()


def test_api_responses_include_security_headers_and_keep_swagger_working() -> None:
    client = TestClient(create_app(Settings(_env_file=None)))

    health = client.get("/api/v1/health")
    docs = client.get("/docs")

    assert health.status_code == 200
    assert health.headers["x-content-type-options"] == "nosniff"
    assert health.headers["x-frame-options"] == "DENY"
    assert health.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert health.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
    assert "frame-ancestors 'none'" in health.headers["content-security-policy"]
    assert docs.status_code == 200


def test_frontend_pages_and_public_assets_are_served_with_security_headers() -> None:
    client = TestClient(create_app(Settings(_env_file=None)))

    for page in ("/", "/auth.html", "/chat.html"):
        response = client.get(page)
        assert response.status_code == 200
        assert "text/html" in response.headers["content-type"]
        assert "default-src 'self'" in response.headers["content-security-policy"]
        assert response.headers["x-frame-options"] == "DENY"

    for asset in (
        "/css/style.css",
        "/js/api.js",
        "/vendor/marked-18.4.0.umd.js",
        "/favicon.svg",
    ):
        assert client.get(asset).status_code == 200


def test_production_frontend_uses_same_origin_csp_and_transport_headers() -> None:
    client = TestClient(create_app(_production_settings()))
    response = client.get("/")

    assert response.status_code == 200
    assert "connect-src 'self'" in response.headers["content-security-policy"]
    assert response.headers["strict-transport-security"] == "max-age=31536000"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert response.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"


def test_frontend_server_does_not_expose_backend_or_private_paths() -> None:
    client = TestClient(create_app(Settings(_env_file=None)))

    for path in (
        "/.env",
        "/.git/config",
        "/backend/.env",
        "/backend/app/main.py",
        "/backend/alembic.ini",
        "/alembic.ini",
        "/backend/tests/test_health.py",
        "/tests/test_health.py",
        "/scripts/build-config.mjs",
        "/vercel.mjs",
        "/requirements.txt",
    ):
        assert client.get(path).status_code == 404


def test_login_rate_limit_ignores_forwarded_headers(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application = create_app(
        Settings(_env_file=None, login_rate_limit_max=1)
    )
    application.dependency_overrides[get_db] = lambda: db_session
    monkeypatch.setattr(api_routes, "get_user_by_username", lambda *_args: None)
    monkeypatch.setattr(api_routes, "get_user_by_email", lambda *_args: None)
    monkeypatch.setattr(api_routes, "verify_password", lambda *_args: False)

    with TestClient(application) as client:
        first = client.post(
            "/api/v1/auth/login",
            data={"username": "one", "password": "sample-only"},
            headers={"X-Forwarded-For": "198.51.100.10"},
        )
        second = client.post(
            "/api/v1/auth/login",
            data={"username": "two", "password": "sample-only"},
            headers={"X-Forwarded-For": "203.0.113.55"},
        )

    assert first.status_code == 401
    assert second.status_code == 429
    assert second.headers["retry-after"]
    assert "198.51.100.10" not in second.text


def test_registration_rate_limit_blocks_repeated_creates(db_session: Session) -> None:
    application = create_app(
        Settings(_env_file=None, registration_rate_limit_max=1)
    )
    application.dependency_overrides[get_db] = lambda: db_session
    payload = {
        "username": "rate-limit-user",
        "email": "rate-limit@example.com",
        "password": "safe-test-password-only",
    }

    with TestClient(application) as client:
        first = client.post("/api/v1/users", json=payload)
        second = client.post("/api/v1/users", json=payload)

    assert first.status_code == 201
    assert second.status_code == 429
    assert "safe-test-password-only" not in second.text


def test_ai_rate_limit_blocks_repeated_message_submissions(
    db_session: Session,
    repository_users: tuple[User, User],
) -> None:
    owner, _other = repository_users
    conversation = create_conversation(db_session, user_id=owner.id)
    db_session.commit()
    application = create_app(
        Settings(_env_file=None, ai_message_rate_limit_max=1)
    )
    application.dependency_overrides[get_db] = lambda: db_session
    application.dependency_overrides[
        conversation_routes.get_current_authenticated_user
    ] = lambda: owner
    application.dependency_overrides[
        conversation_routes.get_groq_ai_service
    ] = lambda: _FakeGenerator()

    with TestClient(application) as client:
        first = client.post(
            f"/api/v1/conversations/{conversation.id}/messages",
            json={"content": "Synthetic test question"},
        )
        second = client.post(
            f"/api/v1/conversations/{conversation.id}/messages",
            json={"content": "Synthetic test question"},
        )

    assert first.status_code == 201
    assert second.status_code == 429


class _FakeGenerator:
    def generate_response(self, *_args: object) -> str:
        return "Synthetic general information for a test."


def test_conversation_lock_rejects_overlapping_work_and_releases() -> None:
    registry = ConversationLockRegistry()

    with registry.hold(9):
        with pytest.raises(ConversationBusyError):
            with registry.hold(9):
                raise AssertionError("busy work must not start")

    with registry.hold(9):
        pass
