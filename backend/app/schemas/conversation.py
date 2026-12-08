"""Request and response schemas for conversation history."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


ConversationTitle = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]


class _StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConversationCreate(_StrictRequest):
    """Client-editable fields accepted when creating a conversation."""

    title: ConversationTitle | None = None


class ConversationUpdate(_StrictRequest):
    """Validated title for renaming an existing conversation."""

    title: ConversationTitle


class ConversationResponse(BaseModel):
    """Safe conversation fields for API responses."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str | None
    created_at: datetime
    updated_at: datetime


class ConversationListResponse(BaseModel):
    """A page of conversations and the limit/offset used to retrieve it."""

    conversations: list[ConversationResponse]
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)
