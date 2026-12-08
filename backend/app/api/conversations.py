"""Authenticated REST endpoints for conversation and message history."""

from collections.abc import Callable
from typing import Annotated, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.api.routes import get_current_authenticated_user
from app.core.conversation_lock import ConversationBusyError
from app.core.rate_limit import rate_limit_dependency
from app.db.session import get_db
from app.models import User
from app.repositories.conversation_repository import (
    create_conversation,
    delete_conversation,
    get_conversation_by_id,
    list_conversations,
    update_conversation_title,
)
from app.repositories.message_repository import list_messages
from app.schemas.message import ChatResponse, MessageCreate, MessageListResponse, MessageResponse
from app.services.chat_service import (
    ChatPersistenceError,
    ConversationNotFoundError,
    send_chat_message,
)
from app.services.groq_service import (
    GroqAIService,
    GroqAuthenticationError,
    GroqConfigurationError,
    GroqModelError,
    GroqProviderError,
    GroqRateLimitError,
    GroqResponseError,
    GroqServiceError,
    GroqTimeoutError,
)
from app.schemas.conversation import (
    ConversationCreate,
    ConversationListResponse,
    ConversationResponse,
    ConversationUpdate,
)


router = APIRouter(
    prefix="/api/v1/conversations",
    tags=["Conversations"],
)
MAX_PAGE_SIZE = 100
_Result = TypeVar("_Result")


def get_groq_ai_service() -> GroqAIService:
    """Provide the AI service through a replaceable FastAPI dependency."""

    return GroqAIService()


def _run_database_operation(
    db: Session,
    operation: Callable[[], _Result],
) -> _Result:
    """Run one operation, rolling back failures without exposing DB details."""

    try:
        return operation()
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The conversation request could not be completed.",
        ) from None


@router.post(
    "",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_conversation_endpoint(
    payload: ConversationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_authenticated_user),
) -> ConversationResponse:
    """Create a conversation owned by the authenticated user."""

    def operation() -> ConversationResponse:
        conversation = create_conversation(
            db,
            user_id=current_user.id,
            title=payload.title,
        )
        db.refresh(conversation)
        response = ConversationResponse.model_validate(conversation)
        db.commit()
        return response

    return _run_database_operation(db, operation)


@router.get("", response_model=ConversationListResponse)
def read_conversations(
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_authenticated_user),
) -> ConversationListResponse:
    """Return one bounded page of conversations owned by the current user."""

    def operation() -> ConversationListResponse:
        conversations = list_conversations(
            db,
            current_user.id,
            limit=limit,
            offset=offset,
        )
        return ConversationListResponse(
            conversations=[
                ConversationResponse.model_validate(conversation)
                for conversation in conversations
            ],
            limit=limit,
            offset=offset,
        )

    return _run_database_operation(db, operation)


@router.get("/{conversation_id}", response_model=ConversationResponse)
def read_conversation(
    conversation_id: Annotated[int, Path(gt=0)],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_authenticated_user),
) -> ConversationResponse:
    """Return an owned conversation or the same 404 for unavailable IDs."""

    def operation() -> ConversationResponse:
        conversation = get_conversation_by_id(db, conversation_id, current_user.id)
        if conversation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation not found.",
            )
        return ConversationResponse.model_validate(conversation)

    return _run_database_operation(db, operation)


@router.patch("/{conversation_id}", response_model=ConversationResponse)
def rename_conversation(
    payload: ConversationUpdate,
    conversation_id: Annotated[int, Path(gt=0)],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_authenticated_user),
) -> ConversationResponse:
    """Rename an owned conversation."""

    def operation() -> ConversationResponse:
        conversation = update_conversation_title(
            db,
            conversation_id,
            current_user.id,
            payload.title,
        )
        if conversation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation not found.",
            )
        db.refresh(conversation)
        response = ConversationResponse.model_validate(conversation)
        db.commit()
        return response

    return _run_database_operation(db, operation)


@router.delete(
    "/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def remove_conversation(
    conversation_id: Annotated[int, Path(gt=0)],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_authenticated_user),
) -> Response:
    """Delete an owned conversation and its messages with no response body."""

    def operation() -> Response:
        conversation = delete_conversation(db, conversation_id, current_user.id)
        if conversation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation not found.",
            )
        db.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return _run_database_operation(db, operation)


@router.get("/{conversation_id}/messages", response_model=MessageListResponse)
def read_message_history(
    conversation_id: Annotated[int, Path(gt=0)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_authenticated_user),
) -> MessageListResponse:
    """Return chronologically ordered messages for an owned conversation."""

    def operation() -> MessageListResponse:
        messages = list_messages(
            db,
            conversation_id=conversation_id,
            user_id=current_user.id,
            limit=limit,
            offset=offset,
        )
        if messages is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation not found.",
            )
        return MessageListResponse(
            messages=[MessageResponse.model_validate(message) for message in messages],
            limit=limit,
            offset=offset,
        )

    return _run_database_operation(db, operation)


@router.post(
    "/{conversation_id}/messages",
    response_model=ChatResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        rate_limit_dependency(
            "ai_message",
            identity_dependency=get_current_authenticated_user,
        )
    ],
)
def create_chat_message(
    payload: MessageCreate,
    conversation_id: Annotated[int, Path(gt=0)],
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_authenticated_user),
    ai_service: GroqAIService = Depends(get_groq_ai_service),
) -> ChatResponse:
    """Generate and persist one authenticated user/assistant chat turn."""

    try:
        # Check ownership before consulting the keyed lock. Otherwise another
        # account could distinguish an active conversation by receiving 409.
        if get_conversation_by_id(db, conversation_id, current_user.id) is None:
            raise ConversationNotFoundError
        db.rollback()
        with request.app.state.conversation_locks.hold(conversation_id):
            return send_chat_message(
                db,
                conversation_id=conversation_id,
                user_id=current_user.id,
                content=payload.content,
                response_generator=ai_service,
            )
    except ConversationBusyError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A response is already being generated for this conversation.",
            headers={"Retry-After": "2"},
        ) from None
    except ConversationNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        ) from None
    except GroqRateLimitError:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="The AI assistant is busy. Please try again shortly.",
        ) from None
    except GroqTimeoutError:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="The AI assistant request timed out. Please try again.",
        ) from None
    except GroqResponseError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The AI assistant returned an unusable response.",
        ) from None
    except (
        GroqConfigurationError,
        GroqAuthenticationError,
        GroqModelError,
        GroqProviderError,
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The AI assistant is temporarily unavailable.",
        ) from None
    except ChatPersistenceError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The chat response could not be saved.",
        ) from None
    except GroqServiceError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The AI assistant could not complete this request.",
        ) from None
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The chat request could not be completed.",
        ) from None
