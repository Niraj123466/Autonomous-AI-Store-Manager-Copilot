"""Pydantic v2 API contracts for Feature 004 Conversational Copilot (T015)."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ConversationCreate(BaseModel):
    """Request to create a scoped conversation."""

    title: str = Field(default="New Conversation", min_length=1, max_length=200)
    store_id: uuid.UUID | None = None
    language: Literal["en"] = "en"


class ConversationOut(BaseModel):
    """Serialized conversation summary."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    store_id: uuid.UUID | None
    user_id: uuid.UUID
    title: str
    language: str
    status: str
    retention_expires_at: datetime
    created_at: datetime
    updated_at: datetime


class ConversationMessageOut(BaseModel):
    """Serialized conversation message."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: uuid.UUID
    role: str
    content: str
    intent: str | None
    evidence_json: dict[str, Any] | None = None
    action_proposal_id: uuid.UUID | None = None
    idempotency_key: str | None = None
    created_at: datetime


class ActionProposalOut(BaseModel):
    """Serialized ActionProposal lifecycle record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: uuid.UUID
    message_id: uuid.UUID | None
    organization_id: uuid.UUID
    store_id: uuid.UUID | None
    proposed_by_user_id: uuid.UUID
    tool_source: str
    tool_identifier: str
    mcp_tool_id: uuid.UUID | None
    validated_arguments_json: dict[str, Any]
    impact_summary: str
    requires_h_approval: bool
    h_approval_request_id: uuid.UUID | None
    idempotency_key: str
    status: str
    decided_by_user_id: uuid.UUID | None
    decision_reason: str | None
    verification_evidence_json: dict[str, Any] | None
    expires_at: datetime
    confirmed_at: datetime | None
    executing_started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class ConversationDetailOut(BaseModel):
    """Conversation with ordered messages and proposals."""

    conversation: ConversationOut
    messages: list[ConversationMessageOut]
    proposals: list[ActionProposalOut]


class MessageCreate(BaseModel):
    """Request to submit a chat turn."""

    content: str = Field(min_length=1, max_length=4000)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("content")
    @classmethod
    def _reject_control_chars_and_blank(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Null bytes are not permitted in message content.")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Message content cannot be blank.")
        return cleaned


class MessageTurnOut(BaseModel):
    """Response for a completed chat turn."""

    user_message: ConversationMessageOut
    assistant_message: ConversationMessageOut
    action_proposal: ActionProposalOut | None = None


class ProposalRejectRequest(BaseModel):
    """Request to reject or cancel a pending ActionProposal."""

    reason: str | None = Field(default=None, max_length=1000)


class ProposalReconcileRequest(BaseModel):
    """Optional request body for proposal reconciliation."""

    force_check: bool = True


class ProposalReconcileResponse(BaseModel):
    """Response from POST /proposals/{proposal_id}/reconcile."""

    proposal_id: uuid.UUID
    execution_status: str
    target_reference: str
    verification_outcome: Literal[
        "verified_committed", "verified_not_committed", "indeterminate"
    ]
    evidence: dict[str, Any] | None = None
    manual_resolution_required: bool


class HApprovalRequestOut(BaseModel):
    """Serialized reusable HApprovalRequest."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    store_id: uuid.UUID
    activity_code: str
    source_channel: str
    target_type: str
    target_id: uuid.UUID
    requested_by_user_id: uuid.UUID | None
    payload_json: dict[str, Any]
    idempotency_key: str
    approval_status: str
    execution_status: str
    decided_by_user_id: uuid.UUID | None
    decision_reason: str | None
    decision_evidence_json: dict[str, Any] | None
    expires_at: datetime
    decided_at: datetime | None
    executed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class HApprovalDecisionRequest(BaseModel):
    """Request body for approving or rejecting an HApprovalRequest."""

    reason: str | None = Field(default=None, max_length=1000)


class HApprovalDecisionOut(BaseModel):
    """Response after formal HApprovalRequest decision and optional execution."""

    approval: HApprovalRequestOut
    execution_verified: bool

