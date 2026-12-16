"""Pydantic v2 schemas for Feature 009 Manager & Store Memory."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.common import StrictRequestModel


def _clean_text(value: str, *, field_name: str, max_length: int) -> str:
    if "\x00" in value:
        raise ValueError(f"{field_name} must not contain null bytes.")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be blank.")
    if len(cleaned) > max_length:
        raise ValueError(f"{field_name} exceeds maximum length of {max_length} characters.")
    return cleaned


class StoreMemoryCreate(StrictRequestModel):
    """Strict request payload to create a store-scoped memory record."""

    store_id: uuid.UUID | None = None
    category: str = Field(default="operational_note", min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=160)
    content: str = Field(min_length=1, max_length=4000)
    is_active: bool = True

    @field_validator("category")
    @classmethod
    def validate_category(cls, value: str) -> str:
        return _clean_text(value, field_name="category", max_length=64)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        return _clean_text(value, field_name="title", max_length=160)

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str) -> str:
        return _clean_text(value, field_name="content", max_length=4000)


class StoreMemoryUpdate(StrictRequestModel):
    """Strict partial update payload for an existing store memory record."""

    category: str | None = Field(default=None, min_length=1, max_length=64)
    title: str | None = Field(default=None, min_length=1, max_length=160)
    content: str | None = Field(default=None, min_length=1, max_length=4000)
    is_active: bool | None = None

    @field_validator("category")
    @classmethod
    def validate_category(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _clean_text(value, field_name="category", max_length=64)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _clean_text(value, field_name="title", max_length=160)

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _clean_text(value, field_name="content", max_length=4000)

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> "StoreMemoryUpdate":
        if (
            self.category is None
            and self.title is None
            and self.content is None
            and self.is_active is None
        ):
            raise ValueError("At least one field must be provided for update.")
        return self


class StoreMemoryOut(BaseModel):
    """Serialized store memory record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    store_id: uuid.UUID
    category: str
    title: str
    content: str
    is_active: bool
    created_by_user_id: uuid.UUID | None
    updated_by_user_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class StoreMemoryListOut(BaseModel):
    """List wrapper for store memory records."""

    items: list[StoreMemoryOut]

