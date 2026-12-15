"""Pydantic v2 audit log response schemas."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    occurred_at: datetime
    organization_id: uuid.UUID | None
    store_id: uuid.UUID | None
    actor_user_id: uuid.UUID | None
    actor_role: str | None
    event_type: str
    target_type: str | None
    target_id: str | None
    outcome: str
    visibility_scope: str
    details_json: dict[str, Any]


class AuditLogListResponse(BaseModel):
    items: list[AuditLogOut]

