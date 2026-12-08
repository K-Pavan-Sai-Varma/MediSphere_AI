"""Registration API tests using an isolated mocked SQLAlchemy session."""

from collections.abc import Generator
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api import routes as api_routes
from app.core.security import hash_password
from app.db.session import get_db
from app.main import app
from app.models import User


@pytest.fixture
def registration_client() -> Generator[tuple[TestClient, Mock], None, None]:
    db = Mock(spec=Session)
    db.scalar.return_value = None
    app.dependency_overrides[get_db] = lambda: db

    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            yield client, db
    finally:
        app.dependency_overrides.pop(get_db, None)


def _registration_payload(**overrides: str) -> dict[str, str]:
    payload = {
        "username": "sample-user",
        "email": "sample@example.com",
        "password": "test-only-password-123",
        "full_name": "Sample User",
    }
    payload.update(overrides)
    return payload


def test_registration_creates_user_and_returns_safe_fields(
    registration_client: tuple[TestClient, Mock],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, db = registration_client
    raw_password = "test-only-password-123"
    hash_mock = Mock(return_value="argon2-hash-for-test")
    monkeypatch.setattr(api_routes, "hash_password", hash_mock)

    timestamp = datetime.now(timezone.utc)

    def refresh_user(user: User) -> None:
        user.id = 42
        user.created_at = timestamp
        user.updated_at = timestamp

    db.refresh.side_effect = refresh_user

    response = client.post("/api/v1/users", json=_registration_payload())

    assert response.status_code == 201
    assert set(response.json()) == {
        "id",
        "username",
        "email",
        "full_name",
        "is_active",
        "created_at",
        "updated_at",
    }
    assert "hashed_password" not in response.json()
    assert "password" not in response.json()
    assert raw_password not in response.text
    hash_mock.assert_called_once_with(raw_password)

    persisted_user = db.add.call_args.args[0]
    assert persisted_user.hashed_password == "argon2-hash-for-test"
    assert persisted_user.hashed_password != raw_password
    db.commit.assert_called_once_with()
    db.rollback.assert_not_called()


def test_invalid_registration_is_rejected_without_echoing_password(
    registration_client: tuple[TestClient, Mock],
) -> None:
    client, db = registration_client
    raw_password = "short-secret"

    response = client.post(
        "/api/v1/users",
        json=_registration_payload(password=raw_password, email="not-an-email"),
    )

    assert response.status_code == 422
    assert raw_password not in response.text
    db.commit.assert_not_called()
    db.add.assert_not_called()


@pytest.mark.parametrize("duplicate_field", ["username", "email"])
def test_existing_username_or_email_returns_conflict(
    registration_client: tuple[TestClient, Mock],
    monkeypatch: pytest.MonkeyPatch,
    duplicate_field: str,
) -> None:
    client, db = registration_client
    existing_user = User(
        id=7,
        username="sample-user",
        email="sample@example.com",
        hashed_password="existing-hash",
    )
    monkeypatch.setattr(
        api_routes,
        "get_user_by_username",
        lambda _db, _username: existing_user if duplicate_field == "username" else None,
    )
    monkeypatch.setattr(
        api_routes,
        "get_user_by_email",
        lambda _db, _email: existing_user if duplicate_field == "email" else None,
    )
    hash_mock = Mock(return_value="unused-hash")
    monkeypatch.setattr(api_routes, "hash_password", hash_mock)

    response = client.post("/api/v1/users", json=_registration_payload())

    assert response.status_code == 409
    assert response.json() == {
        "detail": "A user with that username or email already exists."
    }
    hash_mock.assert_not_called()
    db.rollback.assert_called_once_with()
    db.commit.assert_not_called()


def test_unique_constraint_race_returns_conflict_and_rolls_back(
    registration_client: tuple[TestClient, Mock],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, db = registration_client
    unique_violation = IntegrityError(
        "insert statement",
        {},
        SimpleNamespace(diag=SimpleNamespace(sqlstate="23505")),
    )
    monkeypatch.setattr(api_routes, "hash_password", lambda _password: "hash")
    monkeypatch.setattr(api_routes, "create_user", Mock(side_effect=unique_violation))

    response = client.post("/api/v1/users", json=_registration_payload())

    assert response.status_code == 409
    assert "insert statement" not in response.text
    assert "hash" not in response.text
    db.rollback.assert_called_once_with()
    db.commit.assert_not_called()


def test_unexpected_failure_rolls_back_without_exposing_error(
    registration_client: tuple[TestClient, Mock],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, db = registration_client
    monkeypatch.setattr(api_routes, "hash_password", lambda _password: "hash")
    monkeypatch.setattr(
        api_routes,
        "create_user",
        lambda *_args, **_kwargs: User(
            id=42,
            username="sample-user",
            email="sample@example.com",
            hashed_password="hash",
        ),
    )
    db.commit.side_effect = RuntimeError("internal database detail")

    response = client.post("/api/v1/users", json=_registration_payload())

    assert response.status_code == 500
    assert "internal database detail" not in response.text
    db.rollback.assert_called_once_with()


def test_password_hashing_uses_argon2_without_returning_plaintext() -> None:
    password = "test-only-password-123"

    password_hash = hash_password(password)

    assert password_hash.startswith("$argon2id$")
    assert password not in password_hash
