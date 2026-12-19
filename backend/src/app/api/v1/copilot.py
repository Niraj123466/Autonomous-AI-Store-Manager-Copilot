"""FastAPI v1 routes for Feature 004 Conversational Copilot (T021)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.deps import AuthenticatedContext, get_current_context, get_db
from app.schemas.copilot import (
    ActionProposalOut,
    ConversationCreate,
    ConversationDetailOut,
    ConversationOut,
    HApprovalDecisionOut,
    HApprovalDecisionRequest,
    HApprovalRequestOut,
    MessageCreate,
    MessageTurnOut,
    ProposalReconcileRequest,
    ProposalReconcileResponse,
    ProposalRejectRequest,
)
from app.services.copilot_service import CopilotService
from app.services.h_approval_service import HApprovalService

router = APIRouter(prefix="/copilot", tags=["copilot"])


def get_copilot_service() -> CopilotService:
    """Dependency factory for CopilotService (overridable in tests)."""
    return CopilotService()


def get_h_approval_service() -> HApprovalService:
    """Dependency factory for HApprovalService (overridable in tests)."""
    return HApprovalService()


@router.post(
    "/conversations",
    response_model=ConversationOut,
    status_code=status.HTTP_201_CREATED,
)
def create_conversation(
    payload: ConversationCreate,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[CopilotService, Depends(get_copilot_service)],
) -> ConversationOut:
    conv = service.create_conversation(db, ctx, payload)
    db.refresh(conv)
    out = ConversationOut.model_validate(conv)
    db.commit()
    return out


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[CopilotService, Depends(get_copilot_service)],
    store_id: Annotated[uuid.UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ConversationOut]:
    rows = service.list_conversations(
        db, ctx, filter_store_id=store_id, limit=limit, offset=offset
    )
    return [ConversationOut.model_validate(r) for r in rows]


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailOut)
def get_conversation(
    conversation_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[CopilotService, Depends(get_copilot_service)],
) -> ConversationDetailOut:
    return service.get_conversation_detail(db, ctx, conversation_id)


@router.delete("/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[CopilotService, Depends(get_copilot_service)],
) -> dict[str, str]:
    conv = service.delete_conversation(db, ctx, conversation_id)
    db.commit()
    return {"id": str(conv.id), "status": conv.status}


@router.post("/conversations/{conversation_id}/messages", response_model=MessageTurnOut)
def submit_message(
    conversation_id: uuid.UUID,
    payload: MessageCreate,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[CopilotService, Depends(get_copilot_service)],
) -> MessageTurnOut:
    turn = service.submit_message(db, ctx, conversation_id, payload)
    db.commit()
    return turn


@router.get("/proposals/{proposal_id}", response_model=ActionProposalOut)
def get_proposal(
    proposal_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[CopilotService, Depends(get_copilot_service)],
) -> ActionProposalOut:
    return ActionProposalOut.model_validate(service.get_proposal(db, ctx, proposal_id))


@router.post("/proposals/{proposal_id}/confirm", response_model=ActionProposalOut)
def confirm_proposal(
    proposal_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[CopilotService, Depends(get_copilot_service)],
) -> ActionProposalOut:
    return ActionProposalOut.model_validate(service.confirm_proposal(db, ctx, proposal_id))


@router.post("/proposals/{proposal_id}/reject", response_model=ActionProposalOut)
def reject_proposal(
    proposal_id: uuid.UUID,
    payload: ProposalRejectRequest,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[CopilotService, Depends(get_copilot_service)],
) -> ActionProposalOut:
    return ActionProposalOut.model_validate(
        service.reject_proposal(db, ctx, proposal_id, reason=payload.reason)
    )


@router.post("/proposals/{proposal_id}/reconcile", response_model=ProposalReconcileResponse)
def reconcile_proposal(
    proposal_id: uuid.UUID,
    _payload: ProposalReconcileRequest,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[CopilotService, Depends(get_copilot_service)],
) -> ProposalReconcileResponse:
    return service.reconcile_proposal(db, ctx, proposal_id)


@router.get("/approvals", response_model=list[HApprovalRequestOut])
def list_approvals(
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[HApprovalService, Depends(get_h_approval_service)],
    store_id: Annotated[uuid.UUID | None, Query()] = None,
    approval_status: Annotated[str | None, Query()] = None,
    execution_status: Annotated[str | None, Query()] = None,
    activity_code: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[HApprovalRequestOut]:
    rows = service.list_approvals(
        db,
        ctx,
        filter_store_id=store_id,
        approval_status=approval_status,
        execution_status=execution_status,
        activity_code=activity_code,
        limit=limit,
        offset=offset,
    )
    return [HApprovalRequestOut.model_validate(r) for r in rows]


@router.get("/approvals/{approval_id}", response_model=HApprovalRequestOut)
def get_approval(
    approval_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[HApprovalService, Depends(get_h_approval_service)],
) -> HApprovalRequestOut:
    return HApprovalRequestOut.model_validate(service.get_approval(db, ctx, approval_id))


@router.post("/approvals/{approval_id}/approve", response_model=HApprovalDecisionOut)
def approve_h_request(
    approval_id: uuid.UUID,
    payload: HApprovalDecisionRequest,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[HApprovalService, Depends(get_h_approval_service)],
) -> HApprovalDecisionOut:
    approval, verified = service.approve_and_execute(db, ctx, approval_id, reason=payload.reason)
    return HApprovalDecisionOut(
        approval=HApprovalRequestOut.model_validate(approval),
        execution_verified=verified,
    )


@router.post("/approvals/{approval_id}/reject", response_model=HApprovalRequestOut)
def reject_h_request(
    approval_id: uuid.UUID,
    payload: HApprovalDecisionRequest,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[HApprovalService, Depends(get_h_approval_service)],
) -> HApprovalRequestOut:
    return HApprovalRequestOut.model_validate(
        service.reject_approval(db, ctx, approval_id, reason=payload.reason)
    )

