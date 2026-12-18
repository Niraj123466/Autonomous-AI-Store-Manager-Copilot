"""FastAPI v1 routes for Natural-Language Activity Builder (Phase 3 C.5)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import AuthenticatedContext, get_current_context, get_db
from app.services.nl_activity_builder_service import (
    NLActivityBuilderService,
    NLDraftResponse,
)

router = APIRouter(prefix="/activities", tags=["activities"])


class NLDraftRequest(BaseModel):
    """Request payload for natural-language workflow draft generation."""

    goal: str = Field(min_length=5, max_length=2000)
    store_id: uuid.UUID | None = None
    department: str | None = Field(default=None, max_length=64)
    save_draft: bool = False


@router.post("/nl-draft", response_model=NLDraftResponse)
def generate_nl_activity_draft(
    body: NLDraftRequest,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> NLDraftResponse:
    """Generate a validated workflow DAG draft from a natural-language goal."""
    res = NLActivityBuilderService(db).generate_draft(
        ctx,
        goal=body.goal,
        store_id=body.store_id,
        department=body.department,
        save_draft=body.save_draft,
    )
    db.commit()
    return res

