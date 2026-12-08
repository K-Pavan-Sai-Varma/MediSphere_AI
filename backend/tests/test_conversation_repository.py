"""Isolated tests for conversation repository ownership and paging."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Conversation, Message, User
from app.repositories.conversation_repository import (
    create_conversation,
    delete_conversation,
    get_conversation_by_id,
    list_conversations,
    update_conversation_title,
)
from app.repositories.message_repository import create_message


def test_create_and_get_conversation_enforce_owner(
    db_session: Session,
    repository_users: tuple[User, User],
) -> None:
    owner, other = repository_users
    conversation = create_conversation(
        db_session,
        user_id=owner.id,
        title="Initial title",
    )

    assert conversation.id is not None
    assert conversation.user_id == owner.id
    assert get_conversation_by_id(db_session, conversation.id, owner.id) is conversation
    assert get_conversation_by_id(db_session, conversation.id, other.id) is None
    assert db_session.in_transaction()


def test_list_conversations_is_user_scoped_and_deterministically_ordered(
    db_session: Session,
    repository_users: tuple[User, User],
) -> None:
    owner, other = repository_users
    base_time = datetime(2026, 1, 1, tzinfo=timezone.utc)
    conversations = [
        create_conversation(db_session, user_id=owner.id, title=f"Chat {index}")
        for index in range(4)
    ]
    for index, conversation in enumerate(conversations):
        conversation.updated_at = base_time + timedelta(days=index)
    create_conversation(db_session, user_id=other.id, title="Other user's chat")
    db_session.flush()

    page = list_conversations(db_session, owner.id, limit=2, offset=1)

    assert [conversation.id for conversation in page] == [
        conversations[2].id,
        conversations[1].id,
    ]
    assert all(conversation.user_id == owner.id for conversation in page)


def test_conversation_order_uses_id_as_tie_breaker(
    db_session: Session,
    repository_users: tuple[User, User],
) -> None:
    owner, _ = repository_users
    same_time = datetime(2026, 2, 1, tzinfo=timezone.utc)
    older = create_conversation(db_session, user_id=owner.id, title="Older")
    tied_first = create_conversation(db_session, user_id=owner.id, title="Tie one")
    tied_second = create_conversation(db_session, user_id=owner.id, title="Tie two")
    older.updated_at = same_time - timedelta(days=1)
    tied_first.updated_at = same_time
    tied_second.updated_at = same_time
    db_session.flush()

    result = list_conversations(db_session, owner.id)

    assert [item.id for item in result] == [tied_second.id, tied_first.id, older.id]


def test_update_title_only_affects_owned_conversation(
    db_session: Session,
    repository_users: tuple[User, User],
) -> None:
    owner, other = repository_users
    conversation = create_conversation(db_session, user_id=owner.id, title="Before")

    updated = update_conversation_title(
        db_session,
        conversation.id,
        owner.id,
        "After",
    )
    hidden = update_conversation_title(
        db_session,
        conversation.id,
        other.id,
        "Unauthorized change",
    )

    assert updated is conversation
    assert updated.title == "After"
    assert updated.updated_at.tzinfo is not None
    assert hidden is None
    assert conversation.title == "After"
    assert db_session.in_transaction()


def test_delete_conversation_only_deletes_owned_record_and_messages(
    db_session: Session,
    repository_users: tuple[User, User],
) -> None:
    owner, other = repository_users
    conversation = create_conversation(db_session, user_id=owner.id)
    message = create_message(
        db_session,
        conversation_id=conversation.id,
        user_id=owner.id,
        role="user",
        content="Hello",
    )

    assert delete_conversation(db_session, conversation.id, other.id) is None
    assert delete_conversation(db_session, conversation.id, owner.id) is conversation
    assert db_session.get(Conversation, conversation.id) is None
    assert db_session.scalar(
        select(Message.id).where(Message.id == message.id)
    ) is None


def test_database_cascade_removes_messages_when_conversation_is_deleted(
    db_session: Session,
    repository_users: tuple[User, User],
) -> None:
    owner, _ = repository_users
    conversation = create_conversation(db_session, user_id=owner.id)
    message = create_message(
        db_session,
        conversation_id=conversation.id,
        user_id=owner.id,
        role="assistant",
        content="Hello",
    )
    db_session.flush()

    db_session.execute(
        delete(Conversation).where(Conversation.id == conversation.id)
    )
    db_session.flush()

    assert db_session.scalar(
        select(Message.id).where(Message.id == message.id)
    ) is None


def test_missing_conversation_returns_none_for_update_and_delete(
    db_session: Session,
    repository_users: tuple[User, User],
) -> None:
    owner, _ = repository_users

    assert get_conversation_by_id(db_session, 999, owner.id) is None
    assert update_conversation_title(db_session, 999, owner.id, "Missing") is None
    assert delete_conversation(db_session, 999, owner.id) is None


@pytest.mark.parametrize(
    ("limit", "offset"),
    [(0, 0), (101, 0), (1, -1)],
)
def test_conversation_pagination_rejects_out_of_bounds_values(
    db_session: Session,
    repository_users: tuple[User, User],
    limit: int,
    offset: int,
) -> None:
    owner, _ = repository_users

    with pytest.raises(ValueError):
        list_conversations(db_session, owner.id, limit=limit, offset=offset)
