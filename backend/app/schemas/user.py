"""Request and response schemas for user accounts."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserRegistration(BaseModel):
    """Validated fields accepted when creating a user account."""

    username: str = Field(min_length=3, max_length=50)
    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128, repr=False)
    full_name: str | None = Field(default=None, max_length=120)


class UserResponse(BaseModel):
    """Safe public user fields; password hashes are deliberately excluded."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    email: EmailStr
    full_name: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime
