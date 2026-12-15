"""Pydantic v2 authentication and token schemas."""

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import StrictRequestModel
from app.schemas.user import UserSummary


class LoginRequest(StrictRequestModel):
    """Credentials payload for user authentication."""

    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if "@" not in normalized or "." not in normalized.split("@")[-1]:
            raise ValueError("Invalid email address format.")
        return normalized


class RefreshRequest(StrictRequestModel):
    """Payload for rotating a refresh token."""

    refresh_token: str = Field(min_length=16, max_length=512)


class LogoutRequest(StrictRequestModel):
    """Optional payload for single-session or all-session logout."""

    all_sessions: bool = False


class TokenResponse(BaseModel):
    """Issued JWT access token and opaque refresh token."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserSummary | None = None

