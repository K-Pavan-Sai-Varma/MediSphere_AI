"""Synchronous database operations for conversation records."""

from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Conversation


MAX_PAGE_SIZE = 100


def _validate_pagination(*, offset: int, limit: int) -> None:
    if offset < 0:
        raise ValueError("offset must be zero or greater")
    if not 1 <= limit <= MAX_PAGE_SIZE:
        raise ValueError(f"limit must be between 1 and {MAX_PAGE_SIZE}")


def create_conversation(
    db: Session,
    *,
    user_id: int,
    title: str | None = None,
) -> Conversation:
    """Add a conversation for a user to the current transaction."""

    conversation = Conversation(user_id=user_id, title=title)
    db.add(conversation)
    db.flush()
    return conversation


def get_conversation_by_id(
    db: Session,
    conversation_id: int,
    user_id: int,
) -> Conversation | None:
    """Return a conversation only when it belongs to the specified user."""

    statement = select(Conversation).where(
        Conversation.id == conversation_id,
        Conversation.user_id == user_id,
    )
    return db.scalar(statement)


def list_conversations(
    db: Session,
    user_id: int,
    *,
    limit: int = 50,
    offset: int = 0,
) -> list[Conversation]:
    """List a user's conversations, newest updated first, with bounded paging."""

    _validate_pagination(offset=offset, limit=limit)
    statement = (
        select(Conversation)
        .where(Conversation.user_id == user_id)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all())


def update_conversation_title(
    db: Session,
    conversation_id: int,
    user_id: int,
    title: str | None,
) -> Conversation | None:
    """Update an owned conversation's title, or return None if unavailable."""

    conversation = get_conversation_by_id(db, conversation_id, user_id)
    if conversation is None:
        return None

    conversation.title = title
    conversation.updated_at = datetime.now(timezone.utc)
    db.flush()
    return conversation


def set_conversation_title_if_missing(
    db: Session,
    conversation_id: int,
    user_id: int,
    title: str,
) -> Conversation | None:
    """Set an initial title once, without replacing a concurrently set title."""

    statement = (
        update(Conversation)
        .where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
            Conversation.title.is_(None),
        )
        .values(title=title, updated_at=datetime.now(timezone.utc))
        .execution_options(synchronize_session="fetch")
    )
    db.execute(statement)
    db.flush()
    return get_conversation_by_id(db, conversation_id, user_id)


def delete_conversation(
    db: Session,
    conversation_id: int,
    user_id: int,
) -> Conversation | None:
    """Delete an owned conversation and its messages, or return None."""

    conversation = get_conversation_by_id(db, conversation_id, user_id)
    if conversation is None:
        return None

    db.delete(conversation)
    db.flush()
    return conversation
