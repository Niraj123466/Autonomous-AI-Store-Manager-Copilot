"""Shared API response and error envelope schemas."""

from typing import Any

from pydantic import BaseModel, ConfigDict


class StrictRequestModel(BaseModel):
    """Base schema for strict request bodies rejecting unexpected fields."""

    model_config = ConfigDict(extra="forbid")


class ErrorDetail(BaseModel):
    """Structured error payload."""

    code: str
    message: str
    details: Any = None


class ErrorResponse(BaseModel):
    """Standard API error envelope."""

    error: ErrorDetail

