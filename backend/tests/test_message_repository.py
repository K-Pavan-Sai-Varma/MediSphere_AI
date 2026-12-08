"""Isolated tests for message repository ownership, ordering, and paging."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Conversation, Message, User
from app.repositories.conversation_repository import create_conversation
from app.repositories.message_repository import (
    create_message,
    get_recent_messages,
    list_messages,
)


@pytest.mark.parametrize("role", ["user", "assistant"])
def test_create_message_supports_each_role_and_updates_conversation_timestamp(
    db_session: Session,
    repository_users: tuple[User, User],
    role: str,
) -> None:
    owner, _ = repository_users
    conversation = create_conversation(db_session, user_id=owner.id)
    previous_time = datetime(2000, 1, 1, tzinfo=timezone.utc)
    conversation.updated_at = previous_time
    db_session.flush()

    message = create_message(
        db_session,
        conversation_id=conversation.id,
        user_id=owner.id,
        role=role,
        content="A chat message",
    )

    assert message is not None
    assert message.role == role
    assert message.conversation_id == conversation.id
    assert conversation.updated_at > previous_time
    assert db_session.in_transaction()


def test_create_message_rejects_unsupported_role(
    db_session: Session,
    repository_users: tuple[User, User],
) -> None:
    owner, _ = repository_users
    conversation = create_conversation(db_session, user_id=owner.id)

    with pytest.raises(ValueError, match="role must be"):
        create_message(
            db_session,
            conversation_id=conversation.id,
            user_id=owner.id,
            role="system",
            content="Unsupported",
        )

    assert db_session.scalar(select(Message.id)) is None


def test_list_messages_is_chronological_with_id_tie_breaker_and_pagination(
    db_session: Session,
    repository_users: tuple[User, User],
) -> None:
    owner, _ = repository_users
    conversation = create_conversation(db_session, user_id=owner.id)
    base_time = datetime(2026, 3, 1, tzinfo=timezone.utc)
    messages = [
        create_message(
            db_session,
            conversation_id=conversation.id,
            user_id=owner.id,
            role="user" if index % 2 == 0 else "assistant",
            content=f"Message {index}",
        )
        for index in range(4)
    ]
    assert all(message is not None for message in messages)
    concrete_messages = [message for message in messages if message is not None]
    concrete_messages[0].created_at = base_time + timedelta(seconds=1)
    concrete_messages[1].created_at = base_time
    concrete_messages[2].created_at = base_time
    concrete_messages[3].created_at = base_time + timedelta(seconds=2)
    db_session.flush()

    all_messages = list_messages(
        db_session,
        conversation_id=conversation.id,
        user_id=owner.id,
    )
    page = list_messages(
        db_session,
        conversation_id=conversation.id,
        user_id=owner.id,
        limit=2,
        offset=1,
    )

    assert all_messages is not None
    assert [message.id for message in all_messages] == [
        concrete_messages[1].id,
        concrete_messages[2].id,
        concrete_messages[0].id,
        concrete_messages[3].id,
    ]
    assert page is not None
    assert [message.id for message in page] == [
        concrete_messages[2].id,
        concrete_messages[0].id,
    ]


def test_recent_messages_are_bounded_and_returned_chronologically(
    db_session: Session,
    repository_users: tuple[User, User],
) -> None:
    owner, _ = repository_users
    conversation = create_conversation(db_session, user_id=owner.id)
    base_time = datetime(2026, 4, 1, tzinfo=timezone.utc)
    messages = [
        create_message(
            db_session,
            conversation_id=conversation.id,
            user_id=owner.id,
        role="user",
            content=f"Message {index}",
        )
        for index in range(5)
    ]
    concrete_messages = [message for message in messages if message is not None]
    for index, message in enumerate(concrete_messages):
        message.created_at = base_time + timedelta(minutes=index)
    db_session.flush()

    recent = get_recent_messages(
        db_session,
        conversation_id=conversation.id,
        user_id=owner.id,
        limit=3,
    )

    assert recent is not None
    assert [message.id for message in recent] == [
        message.id for message in concrete_messages[-3:]
    ]


def test_message_listing_and_insertion_hide_unowned_conversations(
    db_session: Session,
    repository_users: tuple[User, User],
) -> None:
    owner, other = repository_users
    conversation = create_conversation(db_session, user_id=owner.id)

    assert create_message(
        db_session,
        conversation_id=conversation.id,
        user_id=other.id,
        role="user",
        content="Must not be inserted",
    ) is None
    assert list_messages(
        db_session,
        conversation_id=conversation.id,
        user_id=other.id,
    ) is None
    assert get_recent_messages(
        db_session,
        conversation_id=conversation.id,
        user_id=other.id,
    ) is None
    assert db_session.scalar(select(Message.id)) is None


def test_missing_conversation_returns_none_for_message_operations(
    db_session: Session,
    repository_users: tuple[User, User],
) -> None:
    owner, _ = repository_users

    assert create_message(
        db_session,
        conversation_id=999,
        user_id=owner.id,
        role="user",
        content="Missing conversation",
    ) is None
    assert list_messages(
        db_session,
        conversation_id=999,
        user_id=owner.id,
    ) is None
    assert get_recent_messages(
        db_session,
        conversation_id=999,
        user_id=owner.id,
    ) is None


def test_message_pagination_rejects_out_of_bounds_values(
    db_session: Session,
    repository_users: tuple[User, User],
) -> None:
    owner, _ = repository_users
    conversation = create_conversation(db_session, user_id=owner.id)

    with pytest.raises(ValueError):
        list_messages(
            db_session,
            conversation_id=conversation.id,
            user_id=owner.id,
            limit=101,
        )


def test_recent_limit_is_bounded(
    db_session: Session,
    repository_users: tuple[User, User],
) -> None:
    owner, _ = repository_users
    conversation = create_conversation(db_session, user_id=owner.id)

    with pytest.raises(ValueError):
        get_recent_messages(
            db_session,
            conversation_id=conversation.id,
            user_id=owner.id,
            limit=101,
        )


def test_rollback_reverts_message_insert_and_conversation_timestamp(
    db_session: Session,
    repository_users: tuple[User, User],
) -> None:
    owner, _ = repository_users
    conversation = create_conversation(db_session, user_id=owner.id)
    original_time = datetime(2001, 1, 1, tzinfo=timezone.utc)
    conversation.updated_at = original_time
    db_session.commit()

    create_message(
        db_session,
        conversation_id=conversation.id,
        user_id=owner.id,
        role="assistant",
        content="This will be rolled back",
    )
    db_session.rollback()
    db_session.refresh(conversation)

    assert db_session.scalar(select(Message.id)) is None
    assert conversation.updated_at.replace(tzinfo=timezone.utc) == original_time
