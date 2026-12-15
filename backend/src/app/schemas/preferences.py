"""Pydantic v2 schemas for manager-private profile preferences."""

from typing import Any

from pydantic import BaseModel

from app.schemas.common import StrictRequestModel


class PreferencesResponse(BaseModel):
    """Manager-private preferences payload."""

    preferences: dict[str, Any]


class UpdatePreferencesRequest(StrictRequestModel):
    """Strict update payload rejecting extra fields such as role or store_id."""

    preferences: dict[str, Any]

