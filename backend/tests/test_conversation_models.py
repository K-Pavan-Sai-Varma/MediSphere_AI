"""Isolated metadata and relationship tests for chat persistence models."""

from app.db.base import Base
from app.models import Conversation, Message, User
from sqlalchemy import Text


def test_conversation_table_columns_and_foreign_key_metadata() -> None:
    table = Conversation.__table__

    assert Conversation.metadata is Base.metadata
    assert table.name == "conversations"
    assert table.c.id.primary_key is True
    assert table.c.user_id.nullable is False
    assert table.c.title.nullable is True
    assert table.c.created_at.type.timezone is True
    assert table.c.created_at.server_default is not None
    assert table.c.updated_at.type.timezone is True
    assert table.c.updated_at.server_default is not None
    assert table.c.updated_at.onupdate is not None
    assert {fk.target_fullname for fk in table.c.user_id.foreign_keys} == {"users.id"}
    assert any(index.columns.keys() == ["user_id"] for index in table.indexes)


def test_message_table_columns_role_constraint_and_foreign_key() -> None:
    table = Message.__table__
    role_checks = [
        constraint
        for constraint in table.constraints
        if constraint.name == "ck_messages_role"
    ]

    assert Message.metadata is Base.metadata
    assert table.name == "messages"
    assert table.c.id.primary_key is True
    assert table.c.conversation_id.nullable is False
    assert table.c.role.nullable is False
    assert table.c.content.nullable is False
    assert isinstance(table.c.content.type, Text)
    assert table.c.created_at.type.timezone is True
    assert table.c.created_at.server_default is not None
    assert {fk.target_fullname for fk in table.c.conversation_id.foreign_keys} == {
        "conversations.id"
    }
    assert next(iter(table.c.conversation_id.foreign_keys)).ondelete == "CASCADE"
    assert any(
        index.columns.keys() == ["conversation_id"] for index in table.indexes
    )
    assert len(role_checks) == 1
    assert "user" in str(role_checks[0].sqltext)
    assert "assistant" in str(role_checks[0].sqltext)


def test_chat_model_relationships_are_bidirectional() -> None:
    user = User(
        username="sample",
        email="sample@example.com",
        hashed_password="hash",
    )
    conversation = Conversation(title="A question", user=user)
    message = Message(role="user", content="A question", conversation=conversation)

    assert conversation in user.conversations
    assert message in conversation.messages
    assert conversation.user is user
    assert message.conversation is conversation
