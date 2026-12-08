"""Synchronous database operations for User records."""

from collections.abc import Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import User


UserUpdateData = Mapping[str, str | bool | None]
_UPDATABLE_FIELDS = frozenset({"username", "email", "full_name", "is_active"})


def create_user(
    db: Session,
    *,
    username: str,
    email: str,
    hashed_password: str,
    full_name: str | None = None,
    is_active: bool = True,
) -> User:
    """Add a user with an already-hashed password to the current transaction."""

    user = User(
        username=username,
        email=email,
        hashed_password=hashed_password,
        full_name=full_name,
        is_active=is_active,
    )
    db.add(user)
    db.flush()
    return user


def get_user_by_id(db: Session, user_id: int) -> User | None:
    """Return a user by primary key, or None when no user exists."""

    return db.get(User, user_id)


def get_user_by_username(db: Session, username: str) -> User | None:
    """Return a user by username, or None when no user exists."""

    statement = select(User).where(User.username == username)
    return db.scalar(statement)


def get_user_by_email(db: Session, email: str) -> User | None:
    """Return a user by email, or None when no user exists."""

    statement = select(User).where(User.email == email)
    return db.scalar(statement)


def update_user(
    db: Session,
    user_id: int,
    updates: UserUpdateData,
) -> User | None:
    """Update permitted profile fields, returning None if the user is absent.

    Accepted keys are username, email, full_name, and is_active. Passing
    ``full_name=None`` explicitly clears the optional name.
    """

    unsupported_fields = set(updates) - _UPDATABLE_FIELDS
    if unsupported_fields:
        fields = ", ".join(sorted(unsupported_fields))
        raise ValueError(f"Unsupported user update field(s): {fields}")

    user = db.get(User, user_id)
    if user is None:
        return None

    for field, value in updates.items():
        setattr(user, field, value)

    if updates:
        db.flush()
    return user


def delete_user(db: Session, user_id: int) -> User | None:
    """Mark a user for deletion, returning None if no user exists."""

    user = db.get(User, user_id)
    if user is None:
        return None

    db.delete(user)
    db.flush()
    return user
