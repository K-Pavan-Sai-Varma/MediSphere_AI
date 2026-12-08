"""Synchronous database operations for persisted chat messages."""

from datetime import datetime, timezone
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Conversation, Message
from app.repositories.conversation_repository import (
    _validate_pagination,
    get_conversation_by_id,
)


MessageRole = Literal["user", "assistant"]
DEFAULT_RECENT_MESSAGE_COUNT = 20


def create_message(
    db: Session,
    *,
    conversation_id: int,
    user_id: int,
    role: MessageRole,
    content: str,
) -> Message | None:
    """Add a message only to an owned conversation in the current transaction."""

    if role not in ("user", "assistant"):
        raise ValueError("role must be 'user' or 'assistant'")

    conversation = get_conversation_by_id(db, conversation_id, user_id)
    if conversation is None:
        return None

    conversation.updated_at = datetime.now(timezone.utc)
    message = Message(
        conversation=conversation,
        role=role,
        content=content,
    )
    db.add(message)
    db.flush()
    return message


def list_messages(
    db: Session,
    *,
    conversation_id: int,
    user_id: int,
    limit: int = 50,
    offset: int = 0,
) -> list[Message] | None:
    """List owned conversation messages chronologically with bounded paging.

    Returns None for a missing or unowned conversation, and an empty list for
    an owned conversation that has no messages.
    """

    _validate_pagination(offset=offset, limit=limit)
    if get_conversation_by_id(db, conversation_id, user_id) is None:
        return None

    statement = (
        select(Message)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .where(
            Message.conversation_id == conversation_id,
            Conversation.user_id == user_id,
        )
        .order_by(Message.created_at.asc(), Message.id.asc())
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all())


def get_recent_messages(
    db: Session,
    *,
    conversation_id: int,
    user_id: int,
    limit: int = DEFAULT_RECENT_MESSAGE_COUNT,
) -> list[Message] | None:
    """Return the bounded recent history chronologically for LLM context."""

    _validate_pagination(offset=0, limit=limit)
    if get_conversation_by_id(db, conversation_id, user_id) is None:
        return None

    statement = (
        select(Message)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .where(
            Message.conversation_id == conversation_id,
            Conversation.user_id == user_id,
        )
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(limit)
    )
    newest_first = list(db.scalars(statement).all())
    return list(reversed(newest_first))
