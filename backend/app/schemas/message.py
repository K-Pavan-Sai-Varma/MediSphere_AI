"""Request and response schemas for persisted chat messages."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator


MessageRole = Literal["user", "assistant"]
MessageContent = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=4000),
]


class MessageCreate(BaseModel):
    """Client-editable message content; role and ownership come from the server."""

    model_config = ConfigDict(extra="forbid")

    content: MessageContent = Field(repr=False)


class MessageResponse(BaseModel):
    """Safe persisted message fields for API responses."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    conversation_id: int
    role: MessageRole
    content: str
    created_at: datetime


class MessageListResponse(BaseModel):
    """A page of messages and the limit/offset used to retrieve it."""

    messages: list[MessageResponse]
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)


class ChatResponse(BaseModel):
    """Persisted user and assistant messages returned for one conversation turn."""

    conversation_id: int
    user_message: MessageResponse
    assistant_message: MessageResponse

    @field_validator("user_message")
    @classmethod
    def require_user_message(cls, message: MessageResponse) -> MessageResponse:
        if message.role != "user":
            raise ValueError("user_message must have the user role")
        return message

    @field_validator("assistant_message")
    @classmethod
    def require_assistant_message(cls, message: MessageResponse) -> MessageResponse:
        if message.role != "assistant":
            raise ValueError("assistant_message must have the assistant role")
        return message
