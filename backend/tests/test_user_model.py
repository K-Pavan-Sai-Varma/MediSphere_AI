"""Isolated tests for the User model's columns and constraints."""

from app.db.base import Base
from app.models import User


def test_user_is_registered_with_shared_base() -> None:
    assert User.metadata is Base.metadata
    assert User.__tablename__ == "users"


def test_user_has_required_unique_identity_and_password_hash_columns() -> None:
    columns = User.__table__.c

    assert columns.id.primary_key is True
    assert columns.username.nullable is False
    assert columns.username.unique is True
    assert columns.email.nullable is False
    assert columns.email.unique is True
    assert columns.hashed_password.nullable is False
    assert "password" not in columns


def test_user_has_optional_profile_and_timestamp_defaults() -> None:
    columns = User.__table__.c

    assert columns.full_name.nullable is True
    assert columns.is_active.nullable is False
    assert columns.is_active.default.arg is True
    assert columns.is_active.server_default is not None
    assert columns.created_at.type.timezone is True
    assert columns.created_at.server_default is not None
    assert columns.updated_at.type.timezone is True
    assert columns.updated_at.server_default is not None
    assert columns.updated_at.onupdate is not None
