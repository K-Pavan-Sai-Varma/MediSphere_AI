"""Authentication response schemas."""

from typing import Literal

from pydantic import BaseModel


class AccessTokenResponse(BaseModel):
    """OAuth2 bearer access-token response."""

    access_token: str
    token_type: Literal["bearer"]
