"""Database and AI orchestration for one persisted chat turn."""

from collections.abc import Mapping, Sequence
from typing import Protocol

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.repositories.conversation_repository import (
    get_conversation_by_id,
    set_conversation_title_if_missing,
)
from app.repositories.message_repository import create_message, get_recent_messages
from app.schemas.message import ChatResponse, MessageResponse


class ResponseGenerator(Protocol):
    """Minimal interface implemented by GroqAIService and test doubles."""

    def generate_response(
        self,
        previous_messages: Sequence[Mapping[str, str]],
        latest_user_message: str,
    ) -> str: ...


class ConversationNotFoundError(LookupError):
    """The requested conversation is absent or not owned by this user."""


class ChatPersistenceError(RuntimeError):
    """A sanitized failure while storing a complete chat turn."""


def _initial_title(message: str) -> str:
    """Derive a compact title from the first successful user message."""

    normalized = " ".join(message.split())
    return normalized[:60].rstrip()


def send_chat_message(
    db: Session,
    *,
    conversation_id: int,
    user_id: int,
    content: str,
    response_generator: ResponseGenerator,
) -> ChatResponse:
    """Generate an answer and atomically persist both sides of the turn.

    The history read transaction is rolled back before calling the external AI
    service. Ownership is rechecked afterwards, so deletion during generation
    cannot result in orphaned or partial messages.
    """

    try:
        conversation = get_conversation_by_id(db, conversation_id, user_id)
        if conversation is None:
            raise ConversationNotFoundError

        history_limit = get_settings().chat_history_limit
        if history_limit:
            history_rows = get_recent_messages(
                db,
                conversation_id=conversation_id,
                user_id=user_id,
                limit=history_limit,
            )
            if history_rows is None:
                raise ConversationNotFoundError
        else:
            history_rows = []
        previous_messages = [
            {"role": row.role, "content": row.content} for row in history_rows
        ]
        db.rollback()
    except ConversationNotFoundError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise ChatPersistenceError(
            "The conversation could not be loaded."
        ) from None

    # No database transaction is held while waiting for the provider.
    assistant_content = response_generator.generate_response(
        previous_messages,
        content,
    )

    try:
        conversation = get_conversation_by_id(db, conversation_id, user_id)
        if conversation is None:
            raise ConversationNotFoundError

        user_message = create_message(
            db,
            conversation_id=conversation_id,
            user_id=user_id,
            role="user",
            content=content,
        )
        if user_message is None:
            raise ConversationNotFoundError

        assistant_message = create_message(
            db,
            conversation_id=conversation_id,
            user_id=user_id,
            role="assistant",
            content=assistant_content,
        )
        if assistant_message is None:
            raise ConversationNotFoundError

        if conversation.title is None:
            conversation = set_conversation_title_if_missing(
                db,
                conversation_id,
                user_id,
                _initial_title(content),
            )
            if conversation is None:
                raise ConversationNotFoundError

        db.flush()
        # Refresh generated timestamps before creating detached response data.
        db.refresh(user_message)
        db.refresh(assistant_message)
        response = ChatResponse(
            conversation_id=conversation_id,
            user_message=MessageResponse.model_validate(user_message),
            assistant_message=MessageResponse.model_validate(assistant_message),
        )
        db.commit()
        return response
    except ConversationNotFoundError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise ChatPersistenceError(
            "The chat response could not be saved."
        ) from None
