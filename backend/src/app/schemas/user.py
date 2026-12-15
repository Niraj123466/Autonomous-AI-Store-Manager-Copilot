"""Pydantic v2 user governance schemas."""

import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import StrictRequestModel


class UserSummary(BaseModel):
    """Public/authenticated summary of a User account (never includes password_hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    role: str
    organization_id: uuid.UUID
    store_id: uuid.UUID | None
    is_active: bool


class UserListResponse(BaseModel):
    """List wrapper for Administrator user queries."""

    items: list[UserSummary]


class CreateManagerRequest(StrictRequestModel):
    """Administrator payload to provision a Manager account (role fixed server-side)."""

    email: str = Field(min_length=3, max_length=255)
    full_name: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=8, max_length=256)
    store_id: uuid.UUID

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if "@" not in normalized or "." not in normalized.split("@")[-1]:
            raise ValueError("Invalid email address format.")
        return normalized


class UpdateManagerRequest(StrictRequestModel):
    """Administrator payload to update a Manager's profile, store scope, or active status."""

    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    store_id: uuid.UUID | None = None
    is_active: bool | None = None

