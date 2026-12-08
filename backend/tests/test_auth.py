"""OAuth2 login and bearer authentication tests with a mocked session."""

from collections.abc import Generator
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import jwt
import pytest
from fastapi.testclient import TestClient
from httpx import Response
from pydantic import SecretStr
from sqlalchemy.orm import Session

from app.api import routes as api_routes
from app.core import security
from app.core.security import hash_password
from app.db.session import get_db
from app.main import app
from app.models import User


TEST_SECRET = "unit-test-signing-secret-with-at-least-32-bytes"
TEST_PASSWORD = "test-only-password-123"


@pytest.fixture
def auth_settings(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    settings = SimpleNamespace(
        jwt_secret=SecretStr(TEST_SECRET),
        jwt_algorithm="HS256",
        access_token_expire_minutes=30,
    )
    monkeypatch.setattr(security, "get_settings", lambda: settings)
    return settings


@pytest.fixture
def auth_client() -> Generator[tuple[TestClient, Mock], None, None]:
    db = Mock(spec=Session)
    db.scalar.return_value = None
    app.dependency_overrides[get_db] = lambda: db

    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            yield client, db
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture
def active_user() -> User:
    now = datetime.now(timezone.utc)
    return User(
        id=23,
        username="sample-user",
        email="sample@example.com",
        hashed_password=hash_password(TEST_PASSWORD),
        full_name="Sample User",
        is_active=True,
        created_at=now,
        updated_at=now,
    )


def _assert_bearer_unauthorized(response: Response) -> None:
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_login_accepts_email_and_returns_signed_bearer_token(
    auth_client: tuple[TestClient, Mock],
    auth_settings: SimpleNamespace,
    active_user: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _db = auth_client
    monkeypatch.setattr(api_routes, "get_user_by_username", lambda _db, _name: None)
    monkeypatch.setattr(api_routes, "get_user_by_email", lambda _db, _email: active_user)

    response = client.post(
        "/api/v1/auth/login",
        data={"username": active_user.email, "password": TEST_PASSWORD},
    )

    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"
    assert set(response.json()) == {"access_token", "token_type"}
    assert active_user.hashed_password not in response.text
    assert TEST_PASSWORD not in response.text

    claims = jwt.decode(
        response.json()["access_token"],
        auth_settings.jwt_secret.get_secret_value(),
        algorithms=[auth_settings.jwt_algorithm],
        options={"require": ["sub", "iat", "exp"]},
    )
    assert claims["sub"] == str(active_user.id)
    assert set(claims) == {"sub", "iat", "exp"}


@pytest.mark.parametrize("account_exists", [True, False])
def test_invalid_login_credentials_are_generic(
    auth_client: tuple[TestClient, Mock],
    account_exists: bool,
    active_user: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _db = auth_client
    monkeypatch.setattr(
        api_routes,
        "get_user_by_username",
        lambda _db, _name: active_user if account_exists else None,
    )
    monkeypatch.setattr(api_routes, "get_user_by_email", lambda _db, _email: None)

    response = client.post(
        "/api/v1/auth/login",
        data={"username": "sample-user", "password": "incorrect-password"},
    )

    _assert_bearer_unauthorized(response)
    assert response.json() == {"detail": "Could not validate credentials."}


def test_inactive_user_cannot_login(
    auth_client: tuple[TestClient, Mock],
    active_user: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _db = auth_client
    active_user.is_active = False
    monkeypatch.setattr(api_routes, "get_user_by_username", lambda _db, _name: active_user)

    response = client.post(
        "/api/v1/auth/login",
        data={"username": active_user.username, "password": TEST_PASSWORD},
    )

    _assert_bearer_unauthorized(response)


def test_valid_bearer_token_resolves_current_user_and_safe_profile(
    auth_client: tuple[TestClient, Mock],
    auth_settings: SimpleNamespace,
    active_user: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _db = auth_client
    monkeypatch.setattr(api_routes, "get_user_by_id", lambda _db, user_id: active_user)
    token = security.create_access_token(str(active_user.id))

    response = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json()["id"] == active_user.id
    assert set(response.json()) == {
        "id",
        "username",
        "email",
        "full_name",
        "is_active",
        "created_at",
        "updated_at",
    }
    assert active_user.hashed_password not in response.text
    assert TEST_PASSWORD not in response.text
    assert auth_settings.jwt_algorithm == "HS256"


@pytest.mark.parametrize("authorization", [None, "Basic dXNlcjpwYXNz", "Bearer malformed"])
def test_missing_or_malformed_bearer_credentials_are_rejected(
    auth_client: tuple[TestClient, Mock],
    auth_settings: SimpleNamespace,
    authorization: str | None,
) -> None:
    client, _db = auth_client
    headers = {"Authorization": authorization} if authorization else None

    response = client.get("/api/v1/users/me", headers=headers)

    _assert_bearer_unauthorized(response)


@pytest.mark.parametrize("token_kind", ["expired", "missing_claim", "wrong_signature"])
def test_expired_incomplete_or_wrongly_signed_tokens_are_rejected(
    auth_client: tuple[TestClient, Mock],
    auth_settings: SimpleNamespace,
    token_kind: str,
) -> None:
    client, _db = auth_client
    now = int(datetime.now(timezone.utc).timestamp())
    claims = {"sub": "23", "iat": now - 60, "exp": now - 30}
    signing_secret = auth_settings.jwt_secret.get_secret_value()
    if token_kind == "missing_claim":
        claims.pop("iat")
        claims["exp"] = now + 300
    elif token_kind == "wrong_signature":
        claims["iat"] = now
        claims["exp"] = now + 300
        signing_secret = "different-test-signing-secret-with-32-bytes"
    token = jwt.encode(
        claims,
        signing_secret,
        algorithm=auth_settings.jwt_algorithm,
    )

    response = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    _assert_bearer_unauthorized(response)


@pytest.mark.parametrize("user_state", ["inactive", "deleted"])
def test_valid_token_rejects_inactive_or_deleted_user(
    auth_client: tuple[TestClient, Mock],
    auth_settings: SimpleNamespace,
    active_user: User,
    monkeypatch: pytest.MonkeyPatch,
    user_state: str,
) -> None:
    client, _db = auth_client
    active_user.is_active = user_state != "inactive"
    resolved_user = active_user if user_state != "deleted" else None
    monkeypatch.setattr(api_routes, "get_user_by_id", lambda _db, _user_id: resolved_user)
    token = security.create_access_token(str(active_user.id))

    response = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    _assert_bearer_unauthorized(response)
