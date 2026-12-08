"""Validation and ORM serialization tests for chat schemas."""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.models import Conversation, Message
from app.schemas.conversation import (
    ConversationCreate,
    ConversationListResponse,
    ConversationResponse,
    ConversationUpdate,
)
from app.schemas.message import (
    ChatResponse,
    MessageCreate,
    MessageListResponse,
    MessageResponse,
)


def test_conversation_create_strips_and_accepts_optional_title() -> None:
    request = ConversationCreate(title="  Wellness question  ")

    assert request.title == "Wellness question"
    assert ConversationCreate().title is None
    assert ConversationCreate(title=None).title is None


@pytest.mark.parametrize("title", ["", "   ", "x" * 201])
def test_conversation_create_rejects_blank_or_oversized_title(title: str) -> None:
    with pytest.raises(ValidationError):
        ConversationCreate(title=title)


def test_conversation_requests_forbid_ownership_fields() -> None:
    with pytest.raises(ValidationError):
        ConversationCreate(user_id=42)
    with pytest.raises(ValidationError):
        ConversationUpdate(title="Updated", user_id=42)


def test_conversation_update_requires_and_normalizes_title() -> None:
    assert ConversationUpdate(title="  Updated title ").title == "Updated title"

    with pytest.raises(ValidationError):
        ConversationUpdate()
    with pytest.raises(ValidationError):
        ConversationUpdate(title=" \t ")
    with pytest.raises(ValidationError):
        ConversationUpdate(title="x" * 201)


def test_message_create_strips_valid_content_and_accepts_maximum_length() -> None:
    request = MessageCreate(content="  How can I sleep better?  ")
    maximum = MessageCreate(content="x" * 4000)

    assert request.content == "How can I sleep better?"
    assert maximum.content == "x" * 4000
    assert "How can I sleep better?" not in repr(request)


@pytest.mark.parametrize("content", ["", "   ", "x" * 4001])
def test_message_create_rejects_blank_or_oversized_content(content: str) -> None:
    with pytest.raises(ValidationError):
        MessageCreate(content=content)


@pytest.mark.parametrize(
    "extra_fields",
    [
        {"role": "assistant"},
        {"user_id": 42},
        {"conversation_id": 42},
        {"id": 42},
    ],
)
def test_message_create_forbids_server_controlled_fields(
    extra_fields: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        MessageCreate(content="A question", **extra_fields)


def test_conversation_response_serializes_model_attributes_safely() -> None:
    now = datetime.now(timezone.utc)
    model = Conversation(
        id=7,
        user_id=99,
        title="Health question",
        created_at=now,
        updated_at=now,
    )

    response = ConversationResponse.model_validate(model)

    assert response.model_dump() == {
        "id": 7,
        "title": "Health question",
        "created_at": now,
        "updated_at": now,
    }
    assert "user_id" not in response.model_dump()


def test_message_response_serializes_model_attributes_and_limits_role() -> None:
    now = datetime.now(timezone.utc)
    model = Message(
        id=11,
        conversation_id=7,
        role="assistant",
        content="General information",
        created_at=now,
    )

    response = MessageResponse.model_validate(model)

    assert response.model_dump() == {
        "id": 11,
        "conversation_id": 7,
        "role": "assistant",
        "content": "General information",
        "created_at": now,
    }
    model.role = "system"
    with pytest.raises(ValidationError):
        MessageResponse.model_validate(model)


def test_conversation_and_message_list_responses_include_pagination() -> None:
    now = datetime.now(timezone.utc)
    conversation = Conversation(
        id=7,
        user_id=99,
        title=None,
        created_at=now,
        updated_at=now,
    )
    message = Message(
        id=11,
        conversation_id=7,
        role="user",
        content="Question",
        created_at=now,
    )

    conversations = ConversationListResponse(
        conversations=[conversation],
        limit=50,
        offset=0,
    )
    messages = MessageListResponse(messages=[message], limit=25, offset=10)

    assert conversations.conversations[0].id == 7
    assert (conversations.limit, conversations.offset) == (50, 0)
    assert messages.messages[0].id == 11
    assert (messages.limit, messages.offset) == (25, 10)
    with pytest.raises(ValidationError):
        ConversationListResponse(conversations=[], limit=101, offset=0)
    with pytest.raises(ValidationError):
        MessageListResponse(messages=[], limit=10, offset=-1)


def test_chat_response_serializes_persisted_user_and_assistant_messages() -> None:
    now = datetime.now(timezone.utc)
    user_message = Message(
        id=11,
        conversation_id=7,
        role="user",
        content="Question",
        created_at=now,
    )
    assistant_message = Message(
        id=12,
        conversation_id=7,
        role="assistant",
        content="Answer",
        created_at=now,
    )

    response = ChatResponse.model_validate(
        {
            "conversation_id": 7,
            "user_message": user_message,
            "assistant_message": assistant_message,
        }
    )

    assert response.user_message.id == 11
    assert response.assistant_message.id == 12
    assert response.conversation_id == 7
    with pytest.raises(ValidationError):
        ChatResponse(
            conversation_id=7,
            user_message=assistant_message,
            assistant_message=user_message,
        )
