"""Unit tests for user repository operations without a database connection."""

from collections.abc import Callable
from unittest.mock import Mock

import pytest
from sqlalchemy import Select
from sqlalchemy.orm import Session

from app.models import User
from app.repositories.user_repository import (
    create_user,
    delete_user,
    get_user_by_email,
    get_user_by_id,
    get_user_by_username,
    update_user,
)


def test_create_user_accepts_only_hashed_password_and_flushes() -> None:
    db = Mock(spec=Session)

    user = create_user(
        db,
        username="sample-user",
        email="sample@example.test",
        hashed_password="already-hashed-value",
        full_name="Sample User",
    )

    assert isinstance(user, User)
    assert user.username == "sample-user"
    assert user.email == "sample@example.test"
    assert user.hashed_password == "already-hashed-value"
    assert user.full_name == "Sample User"
    assert user.is_active is True
    db.add.assert_called_once_with(user)
    db.flush.assert_called_once_with()
    db.commit.assert_not_called()
    db.close.assert_not_called()


def test_create_user_propagates_flush_errors() -> None:
    db = Mock(spec=Session)
    db.flush.side_effect = RuntimeError("database constraint failure")

    with pytest.raises(RuntimeError, match="database constraint failure"):
        create_user(
            db,
            username="sample-user",
            email="sample@example.test",
            hashed_password="already-hashed-value",
        )

    db.commit.assert_not_called()


def test_get_user_by_id_returns_session_result_or_none() -> None:
    db = Mock(spec=Session)
    user = User(
        id=17,
        username="sample-user",
        email="sample@example.test",
        hashed_password="hash",
    )
    db.get.return_value = user

    assert get_user_by_id(db, 17) is user
    db.get.assert_called_once_with(User, 17)

    db.get.return_value = None
    assert get_user_by_id(db, 18) is None


@pytest.mark.parametrize(
    ("lookup", "field", "value"),
    [
        (get_user_by_username, "username", "sample-user"),
        (get_user_by_email, "email", "sample@example.test"),
    ],
)
def test_identity_lookups_use_select_and_return_none_when_missing(
    lookup: Callable[[Session, str], User | None],
    field: str,
    value: str,
) -> None:
    db = Mock(spec=Session)
    user = User(
        id=17,
        username="sample-user",
        email="sample@example.test",
        hashed_password="hash",
    )
    db.scalar.return_value = user

    assert lookup(db, value) is user

    statement = db.scalar.call_args.args[0]
    assert isinstance(statement, Select)
    assert statement.column_descriptions[0]["entity"] is User
    assert statement.compile().params == {field + "_1": value}

    db.scalar.return_value = None
    assert lookup(db, value) is None


def test_update_user_changes_only_allowed_fields_and_flushes() -> None:
    db = Mock(spec=Session)
    user = User(
        id=17,
        username="old-name",
        email="old@example.test",
        hashed_password="hash",
    )
    db.get.return_value = user

    result = update_user(db, 17, {"username": "new-name", "full_name": None})

    assert result is user
    assert user.username == "new-name"
    assert user.full_name is None
    assert user.hashed_password == "hash"
    db.flush.assert_called_once_with()
    db.commit.assert_not_called()


@pytest.mark.parametrize(
    "field",
    ["id", "hashed_password", "created_at", "updated_at", "unexpected_field"],
)
def test_update_user_rejects_non_updatable_fields(field: str) -> None:
    db = Mock(spec=Session)

    with pytest.raises(ValueError, match=field):
        update_user(db, 17, {field: "replacement"})

    db.get.assert_not_called()


def test_update_user_returns_none_for_missing_user() -> None:
    db = Mock(spec=Session)
    db.get.return_value = None

    assert update_user(db, 17, {"is_active": False}) is None
    db.flush.assert_not_called()


def test_delete_user_returns_deleted_user_or_none() -> None:
    db = Mock(spec=Session)
    user = User(
        id=17,
        username="sample-user",
        email="sample@example.test",
        hashed_password="hash",
    )
    db.get.return_value = user

    assert delete_user(db, 17) is user
    db.delete.assert_called_once_with(user)
    db.flush.assert_called_once_with()
    db.commit.assert_not_called()

    db.get.return_value = None
    assert delete_user(db, 18) is None
    db.delete.assert_called_once_with(user)
