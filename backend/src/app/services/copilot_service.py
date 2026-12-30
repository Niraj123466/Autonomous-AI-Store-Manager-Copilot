"""CopilotService orchestrating conversation lifecycle, retention, and turns (T021)."""

import logging
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.adapters.exceptions import (
    CopilotConflictError,
    CopilotForbiddenError,
    CopilotNotFoundError,
    CopilotValidationError,
)
from app.adapters.llm.base import LLMMessage, LLMProvider
from app.adapters.llm.gemini import GeminiLLMProvider
from app.core.config import Settings, get_settings
from app.core.deps import AuthenticatedContext
from app.db import security_context
from app.models.action_proposal import ActionProposal
from app.models.capability import CapabilityDefinition
from app.models.conversation import Conversation, ConversationMessage
from app.models.erp import PurchaseOrder, PurchaseRequisition
from app.models.h_approval_request import HApprovalRequest
from app.models.policy_record import PolicyRecord
from app.repositories.action_proposal_repository import ActionProposalRepository
from app.repositories.capability_repository import CapabilityRepository
from app.repositories.conversation_repository import ConversationRepository
from app.schemas.capability import compute_canonical_arguments_hash
from app.schemas.copilot import (
    ActionProposalOut,
    ConversationCreate,
    ConversationDetailOut,
    ConversationMessageOut,
    ConversationOut,
    MessageCreate,
    MessageTurnOut,
    ProposalReconcileResponse,
)
from app.schemas.policy import PolicyActorContext, PolicyScopeContext
from app.services import audit_service
from app.services.capability_registry_service import CapabilityRegistryError
from app.services.copilot_graph import CopilotGraph
from app.services.copilot_guardrails import validate_and_sanitize_user_input
from app.services.copilot_tool_executor import CopilotToolExecutor
from app.services.h_approval_service import HApprovalService
from app.services.memory_service import MemoryService
from app.services.policy_context_builder import PolicyContextBuilder
from app.services.policy_engine import PolicyEngine

logger = logging.getLogger(__name__)

# Explicit mapping from Copilot write-tool identifiers to Capability Registry keys (no UUIDs).
COPILOT_TOOL_CAPABILITY_KEYS: dict[str, str] = {
    "sim.aut_11.replenish_shelf": "internal.wms.replenish_shelf",
    "sim.aut_12.create_requisition": "internal.erp.create_purchase_order",
    "sim.aut_13.create_transfer_request": "internal.wms.transfer_stock",
    "sim.aut_22.create_ticket": "internal.task_desk.create_ticket",
    "sim.aut_30.escalate_task": "internal.task_desk.escalate_task",
}


def _normalize_json_value(value: Any) -> Any:
    """Recursively normalize date/datetime/Decimal/UUID values for JSONB persistence."""
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _normalize_json_value(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_normalize_json_value(v) for v in value]
    return value


class CopilotService:
    """Service layer for Feature 004 conversations, retention, and guarded turns."""

    def __init__(
        self,
        *,
        conv_repo: ConversationRepository | None = None,
        proposal_repo: ActionProposalRepository | None = None,
        llm_provider: LLMProvider | None = None,
        executor: CopilotToolExecutor | None = None,
        h_approval_service: HApprovalService | None = None,
        memory_service: MemoryService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._conv_repo = conv_repo or ConversationRepository()
        self._proposal_repo = proposal_repo or ActionProposalRepository()
        self._settings = settings or get_settings()
        self._executor = executor or CopilotToolExecutor()
        self._h_approval_service = h_approval_service or HApprovalService(
            executor=self._executor, settings=self._settings
        )
        self._memory_service = memory_service or MemoryService()
        self._llm = llm_provider or GeminiLLMProvider(
            api_key=self._settings.gemini_api_key,
            model=self._settings.gemini_model,
            timeout_seconds=self._settings.llm_timeout_seconds,
        )

    @staticmethod
    def _restore_security_context(db: Session, ctx: AuthenticatedContext) -> None:
        """Re-establish transaction-scoped RLS context after commit/rollback."""
        security_context.set_security_context(
            db,
            organization_id=ctx.organization_id,
            store_id=None if ctx.role == "Administrator" else ctx.store_id,
            actor_role=ctx.role,
            scope_mode="org_wide" if ctx.role == "Administrator" else "store",
            actor_user_id=ctx.user_id,
        )

    def resolve_proposal_ttl_minutes(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None,
    ) -> int:
        """Resolve PolicyRecord-authoritative proposal TTL minutes with Settings fallback."""
        if store_id is not None:
            store_pol = db.scalar(
                select(PolicyRecord).where(
                    PolicyRecord.organization_id == organization_id,
                    PolicyRecord.store_id == store_id,
                    PolicyRecord.policy_key == "copilot.action_proposal_ttl_minutes",
                )
            )
            if store_pol and isinstance(store_pol.policy_value_json.get("minutes"), int):
                return max(1, int(store_pol.policy_value_json["minutes"]))
        org_pol = db.scalar(
            select(PolicyRecord).where(
                PolicyRecord.organization_id == organization_id,
                PolicyRecord.store_id.is_(None),
                PolicyRecord.policy_key == "copilot.action_proposal_ttl_minutes",
            )
        )
        if org_pol and isinstance(org_pol.policy_value_json.get("minutes"), int):
            return max(1, int(org_pol.policy_value_json["minutes"]))
        return self._settings.action_proposal_ttl_minutes

    def resolve_retention_days(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None,
    ) -> int:
        """Resolve PolicyRecord-authoritative conversation retention days with Settings fallback."""
        if store_id is not None:
            store_policy = db.scalar(
                select(PolicyRecord).where(
                    PolicyRecord.organization_id == organization_id,
                    PolicyRecord.store_id == store_id,
                    PolicyRecord.policy_key == "copilot.conversation_retention_days",
                )
            )
            if store_policy and isinstance(store_policy.policy_value_json.get("days"), int):
                return max(1, int(store_policy.policy_value_json["days"]))

        org_policy = db.scalar(
            select(PolicyRecord).where(
                PolicyRecord.organization_id == organization_id,
                PolicyRecord.store_id.is_(None),
                PolicyRecord.policy_key == "copilot.conversation_retention_days",
            )
        )
        if org_policy and isinstance(org_policy.policy_value_json.get("days"), int):
            return max(1, int(org_policy.policy_value_json["days"]))

        return self._settings.conversation_retention_days

    def create_conversation(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        payload: ConversationCreate,
    ) -> Conversation:
        target_store_id = payload.store_id
        if ctx.role != "Administrator":
            if target_store_id is not None and target_store_id != ctx.store_id:
                self._audit_denied(
                    db,
                    ctx,
                    target_type="conversation",
                    reason="cross_store_conversation_create",
                )
                raise CopilotForbiddenError("Cross-store conversation access is forbidden.")
            target_store_id = ctx.store_id

        now = datetime.now(UTC)
        retention_days = self.resolve_retention_days(
            db, organization_id=ctx.organization_id, store_id=target_store_id
        )
        conv = Conversation(
            organization_id=ctx.organization_id,
            store_id=target_store_id,
            user_id=ctx.user_id,
            title=payload.title,
            language=payload.language,
            retention_expires_at=now + timedelta(days=retention_days),
        )
        self._conv_repo.create(db, conv)
        audit_service.record_event(
            db,
            event_type="copilot.conversation.created",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=ctx.organization_id,
            store_id=target_store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="conversation",
            target_id=str(conv.id),
        )
        return conv

    def list_conversations(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        *,
        filter_store_id: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Conversation]:
        if ctx.role != "Administrator":
            if filter_store_id is not None and filter_store_id != ctx.store_id:
                self._audit_denied(
                    db, ctx, target_type="conversation", reason="cross_store_conversation_list"
                )
                raise CopilotForbiddenError("Cross-store conversation access is forbidden.")
            return self._conv_repo.list_conversations(
                db,
                organization_id=ctx.organization_id,
                user_id=ctx.user_id,
                store_id=ctx.store_id,
                limit=limit,
                offset=offset,
            )
        return self._conv_repo.list_conversations(
            db,
            organization_id=ctx.organization_id,
            store_id=filter_store_id,
            limit=limit,
            offset=offset,
        )

    def _get_scoped_conversation(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        conversation_id: uuid.UUID,
        *,
        require_owner: bool = False,
    ) -> Conversation:
        conv = self._conv_repo.get_by_id(
            db, conversation_id, organization_id=ctx.organization_id
        )
        if conv is None:
            raise CopilotNotFoundError("Conversation not found.")
        if ctx.role != "Administrator":
            if conv.store_id != ctx.store_id or conv.user_id != ctx.user_id:
                self._audit_denied(
                    db,
                    ctx,
                    target_type="conversation",
                    target_id=str(conversation_id),
                    reason="cross_scope_or_non_owner_conversation_access",
                )
                raise CopilotForbiddenError("Access to this conversation is forbidden.")
        elif require_owner and conv.user_id != ctx.user_id:
            self._audit_denied(
                db,
                ctx,
                target_type="conversation",
                target_id=str(conversation_id),
                reason="non_owner_conversation_mutation",
            )
            raise CopilotForbiddenError("Only the conversation owner may send messages.")
        return conv

    def get_conversation_detail(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        conversation_id: uuid.UUID,
    ) -> ConversationDetailOut:
        conv = self._get_scoped_conversation(db, ctx, conversation_id)
        messages = self._conv_repo.list_messages(
            db, conversation_id=conv.id, organization_id=ctx.organization_id, limit=100
        )
        proposals = self._proposal_repo.list_for_conversation(
            db, conversation_id=conv.id, organization_id=ctx.organization_id
        )
        return ConversationDetailOut(
            conversation=ConversationOut.model_validate(conv),
            messages=[ConversationMessageOut.model_validate(m) for m in messages],
            proposals=[ActionProposalOut.model_validate(p) for p in proposals],
        )

    def delete_conversation(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        conversation_id: uuid.UUID,
    ) -> Conversation:
        conv = self._get_scoped_conversation(db, ctx, conversation_id)
        self._conv_repo.soft_delete(db, conv)
        audit_service.record_event(
            db,
            event_type="copilot.conversation.deleted",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=ctx.organization_id,
            store_id=conv.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="conversation",
            target_id=str(conv.id),
        )
        return conv

    def submit_message(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        conversation_id: uuid.UUID,
        payload: MessageCreate,
    ) -> MessageTurnOut:
        conv = self._get_scoped_conversation(db, ctx, conversation_id, require_owner=True)
        cleaned_content = validate_and_sanitize_user_input(payload.content)

        # Turn-level idempotency check
        if payload.idempotency_key is not None:
            existing_user = self._conv_repo.get_message_by_idempotency_key(
                db,
                conversation_id=conv.id,
                organization_id=ctx.organization_id,
                idempotency_key=payload.idempotency_key,
            )
            if existing_user is not None:
                return self._build_idempotent_turn_response(db, conv, ctx, existing_user)

        prior_msgs = self._conv_repo.list_messages(
            db, conversation_id=conv.id, organization_id=ctx.organization_id, limit=20
        )
        action_status_context = self.build_action_status_context(
            db,
            ctx=ctx,
            conversation_id=conv.id,
            store_id=conv.store_id,
            prior_msgs=prior_msgs,
        )
        prior_analytics_context: dict[str, Any] | None = None
        for m in reversed(prior_msgs):
            if m.role == "assistant" and isinstance(m.evidence_json, dict):
                candidate = m.evidence_json.get("last_analytics_plan")
                if isinstance(candidate, dict) and candidate.get("dataset"):
                    prior_analytics_context = candidate
                    break
        history = [
            LLMMessage(
                role="assistant" if m.role == "assistant" else "user",
                content=m.content,
            )
            for m in prior_msgs
            if m.role in ("user", "assistant")
        ]

        memory_context = self._memory_service.retrieve_copilot_memory_context(
            db,
            ctx=ctx,
            store_id=conv.store_id,
            query_text=cleaned_content,
        )
        graph = CopilotGraph(
            db=db,
            llm_provider=self._llm,
            settings=self._settings,
            dynamic_analytics_enabled=self._settings.copilot_dynamic_analytics_enabled,
        )
        state = graph.run_turn(
            user_message=cleaned_content,
            history=history,
            organization_id=ctx.organization_id,
            store_id=conv.store_id,
            user_id=ctx.user_id,
            role=ctx.role,
            language=conv.language,
            memory_context=memory_context,
            action_status_context=action_status_context,
            prior_analytics_context=prior_analytics_context,
        )

        try:
            user_msg = self._conv_repo.add_message(
                db,
                ConversationMessage(
                    conversation_id=conv.id,
                    organization_id=ctx.organization_id,
                    role="user",
                    content=cleaned_content,
                    idempotency_key=payload.idempotency_key,
                ),
            )
        except IntegrityError:
            if payload.idempotency_key is None:
                raise
            db.rollback()
            existing_user = self._conv_repo.get_message_by_idempotency_key(
                db,
                conversation_id=conv.id,
                organization_id=ctx.organization_id,
                idempotency_key=payload.idempotency_key,
            )
            if existing_user is None:
                raise
            return self._build_idempotent_turn_response(db, conv, ctx, existing_user)

        if state["injection_signals"]:
            audit_service.record_event(
                db,
                event_type="copilot.injection_suspected",
                outcome="blocked",
                visibility_scope="admin_only",
                organization_id=ctx.organization_id,
                store_id=conv.store_id,
                actor_user_id=ctx.user_id,
                actor_role=ctx.role,
                target_type="conversation",
                target_id=str(conv.id),
                details={"signal_count": len(state["injection_signals"])},
            )

        if not state["in_domain"] or state["intent"] == "out_of_domain":
            audit_service.record_event(
                db,
                event_type="copilot.guardrail_blocked",
                outcome="denied",
                visibility_scope="admin_only",
                organization_id=ctx.organization_id,
                store_id=conv.store_id,
                actor_user_id=ctx.user_id,
                actor_role=ctx.role,
                target_type="conversation",
                target_id=str(conv.id),
                details={"reason": state["guardrail_reason"]},
            )

        proposal_obj: ActionProposal | None = None
        draft = state.get("proposal_draft")
        if draft is not None:
            try:
                normalized_args = self._executor.validate_and_normalize_proposal_args(
                    db,
                    store_id=conv.store_id,
                    tool_identifier=str(draft["tool_identifier"]),
                    arguments=dict(draft["validated_arguments_json"]),
                )
            except CopilotValidationError as exc:
                state["assistant_response"] = (
                    f"I need a bit more detail before I can prepare that action: {exc.message}"
                )
                state["evidence"] = {
                    **dict(state.get("evidence") or {}),
                    "clarification_requested": True,
                    "validation_error": exc.message,
                    "executed": False,
                }
                draft = None

        if draft is not None:
            now = datetime.now(UTC)
            ttl_mins = self.resolve_proposal_ttl_minutes(
                db, organization_id=ctx.organization_id, store_id=conv.store_id
            )
            proposal_obj = self._proposal_repo.create(
                db,
                ActionProposal(
                    conversation_id=conv.id,
                    message_id=user_msg.id,
                    organization_id=ctx.organization_id,
                    store_id=conv.store_id,
                    proposed_by_user_id=ctx.user_id,
                    tool_source=str(draft["tool_source"]),
                    tool_identifier=str(draft["tool_identifier"]),
                    mcp_tool_id=draft.get("mcp_tool_id"),
                    validated_arguments_json=_normalize_json_value(normalized_args),
                    impact_summary=str(draft["impact_summary"]),
                    requires_h_approval=bool(draft["requires_h_approval"]),
                    idempotency_key=f"prop-{uuid.uuid4().hex}",
                    status="pending_confirmation",
                    expires_at=now + timedelta(minutes=ttl_mins),
                ),
            )
            audit_service.record_event(
                db,
                event_type="copilot.proposal",
                outcome="success",
                visibility_scope="store_policy_permitted",
                organization_id=ctx.organization_id,
                store_id=conv.store_id,
                actor_user_id=ctx.user_id,
                actor_role=ctx.role,
                target_type="action_proposal",
                target_id=str(proposal_obj.id),
                details={
                    "tool_identifier": proposal_obj.tool_identifier,
                    "requires_h_approval": proposal_obj.requires_h_approval,
                },
            )

        assistant_msg = self._conv_repo.add_message(
            db,
            ConversationMessage(
                conversation_id=conv.id,
                organization_id=ctx.organization_id,
                role="assistant",
                content=state["assistant_response"],
                intent=state["intent"],
                evidence_json=_normalize_json_value(state["evidence"]),
                action_proposal_id=proposal_obj.id if proposal_obj else None,
            ),
        )
        self._conv_repo.touch_updated_at(db, conv.id, organization_id=ctx.organization_id)

        audit_service.record_event(
            db,
            event_type="copilot.turn",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=ctx.organization_id,
            store_id=conv.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="conversation",
            target_id=str(conv.id),
            details={"intent": state["intent"], "tools_used": state["tools_used"]},
        )

        return MessageTurnOut(
            user_message=ConversationMessageOut.model_validate(user_msg),
            assistant_message=ConversationMessageOut.model_validate(assistant_msg),
            action_proposal=ActionProposalOut.model_validate(proposal_obj)
            if proposal_obj is not None
            else None,
        )

    @staticmethod
    def _safe_uuid(value: Any) -> uuid.UUID | None:
        if isinstance(value, uuid.UUID):
            return value
        if isinstance(value, str):
            try:
                return uuid.UUID(value)
            except ValueError:
                return None
        return None

    @staticmethod
    def _resolve_lifecycle_state(
        *,
        proposal_status: str,
        approval_status: str | None,
        approval_exec_status: str | None,
        po_status: str | None,
    ) -> tuple[str, str]:
        """Map live DB records to an explicit lifecycle label and inventory note."""
        if po_status == "received":
            return (
                "goods_received_inventory_updated",
                "Goods have been received; backroom inventory has been updated.",
            )
        if po_status in ("in_transit", "overdue"):
            return (
                "purchase_order_awaiting_delivery",
                "Purchase order is awaiting delivery; available stock does NOT increase "
                "until goods are received.",
            )
        if po_status == "ordered":
            return (
                "purchase_order_placed",
                "Purchase order has been placed and is NOT yet received; available stock "
                "does NOT increase until goods are received.",
            )
        if po_status == "cancelled":
            return (
                "purchase_order_cancelled",
                "Purchase order was cancelled; no inventory was added.",
            )
        if approval_status == "approved" and approval_exec_status == "completed":
            return (
                "manager_approval_completed",
                "Manager approval completed; verify live ERP/WMS records for current stock.",
            )
        if approval_status == "pending" or proposal_status == "awaiting_h_approval":
            return (
                "manager_approval_pending",
                "Waiting for manager approval; no order placed and no inventory added yet.",
            )
        if approval_status in ("rejected", "expired", "invalidated", "cancelled"):
            return (
                f"approval_{approval_status}",
                "Approval did not proceed; no purchase order placed and no inventory added.",
            )
        if proposal_status == "pending_confirmation":
            return (
                "proposal_created",
                "Proposal is waiting for confirmation; no order placed and no inventory added.",
            )
        return (
            proposal_status,
            "Verify current live ERP and inventory records before assuming any stock change.",
        )

    def build_action_status_context(
        self,
        db: Session,
        *,
        ctx: AuthenticatedContext,
        conversation_id: uuid.UUID,
        store_id: uuid.UUID | None,
        prior_msgs: list[ConversationMessage],
    ) -> list[dict[str, Any]]:
        """Build authoritative live status summaries for proposals referenced in this thread."""
        proposal_ids = [
            m.action_proposal_id for m in prior_msgs if m.action_proposal_id is not None
        ]
        if not proposal_ids:
            return []

        unique_ids = list(dict.fromkeys(proposal_ids))
        results: list[dict[str, Any]] = []

        for pid in unique_ids:
            proposal = db.scalar(
                select(ActionProposal).where(
                    ActionProposal.id == pid,
                    ActionProposal.conversation_id == conversation_id,
                    ActionProposal.organization_id == ctx.organization_id,
                )
            )
            if proposal is None:
                continue
            if store_id is not None and proposal.store_id != store_id:
                continue

            approval_obj: HApprovalRequest | None = None
            if proposal.h_approval_request_id is not None:
                approval_obj = db.scalar(
                    select(HApprovalRequest).where(
                        HApprovalRequest.id == proposal.h_approval_request_id,
                        HApprovalRequest.organization_id == ctx.organization_id,
                    )
                )
                if (
                    approval_obj is not None
                    and store_id is not None
                    and approval_obj.store_id != store_id
                ):
                    approval_obj = None

            evidence: dict[str, Any] = {}
            if isinstance(proposal.verification_evidence_json, dict):
                evidence.update(proposal.verification_evidence_json)
            if approval_obj is not None and isinstance(approval_obj.decision_evidence_json, dict):
                evidence.update(approval_obj.decision_evidence_json)

            po_obj: PurchaseOrder | None = None
            po_id = self._safe_uuid(evidence.get("po_id"))
            po_number = evidence.get("po_number")
            if store_id is not None:
                if po_id is not None:
                    po_obj = db.scalar(
                        select(PurchaseOrder).where(
                            PurchaseOrder.id == po_id,
                            PurchaseOrder.store_id == store_id,
                        )
                    )
                elif isinstance(po_number, str) and po_number.strip():
                    po_obj = db.scalar(
                        select(PurchaseOrder).where(
                            PurchaseOrder.po_number == po_number.strip(),
                            PurchaseOrder.store_id == store_id,
                        )
                    )

            req_obj: PurchaseRequisition | None = None
            req_id = self._safe_uuid(evidence.get("requisition_id"))
            if po_obj is None and store_id is not None and req_id is not None:
                req_obj = db.scalar(
                    select(PurchaseRequisition).where(
                        PurchaseRequisition.id == req_id,
                        PurchaseRequisition.store_id == store_id,
                    )
                )

            lifecycle_state, inventory_note = self._resolve_lifecycle_state(
                proposal_status=proposal.status,
                approval_status=approval_obj.approval_status if approval_obj else None,
                approval_exec_status=approval_obj.execution_status if approval_obj else None,
                po_status=po_obj.status if po_obj else None,
            )

            args = proposal.validated_arguments_json or {}
            entry: dict[str, Any] = {
                "proposal_id": str(proposal.id),
                "action_status": proposal.status,
                "lifecycle_state": lifecycle_state,
                "sku_code": args.get("sku_code"),
                "requested_quantity": args.get("requested_quantity"),
                "supplier_code": args.get("supplier_code"),
                "impact_summary": proposal.impact_summary,
                "inventory_note": inventory_note,
            }
            if approval_obj is not None:
                entry["approval_status"] = approval_obj.approval_status
                entry["approval_execution_status"] = approval_obj.execution_status
            if po_obj is not None:
                entry["purchase_order_number"] = po_obj.po_number
                entry["purchase_order_status"] = po_obj.status
                entry["ordered_quantity"] = po_obj.ordered_quantity
                entry["expected_delivery_at"] = po_obj.expected_delivery_at.isoformat()
                if po_obj.received_at is not None:
                    entry["received_at"] = po_obj.received_at.isoformat()
            elif isinstance(po_number, str) and po_number.strip():
                entry["purchase_order_number"] = po_number.strip()
            if req_obj is not None:
                entry["requisition_ref"] = req_obj.requisition_ref
                entry["requisition_status"] = req_obj.status
                entry["requested_quantity"] = req_obj.requested_quantity

            results.append(entry)

        return results

    def _build_idempotent_turn_response(
        self,
        db: Session,
        conv: Conversation,
        ctx: AuthenticatedContext,
        existing_user: ConversationMessage,
    ) -> MessageTurnOut:
        all_msgs = self._conv_repo.list_messages(
            db, conversation_id=conv.id, organization_id=ctx.organization_id, limit=50
        )
        assistant_msg = next(
            (
                m
                for m in all_msgs
                if m.role == "assistant" and m.created_at >= existing_user.created_at
            ),
            existing_user,
        )
        proposal_out: ActionProposalOut | None = None
        if assistant_msg.action_proposal_id is not None:
            prop = self._proposal_repo.get_by_id(
                db, assistant_msg.action_proposal_id, organization_id=ctx.organization_id
            )
            if prop is not None:
                proposal_out = ActionProposalOut.model_validate(prop)
        return MessageTurnOut(
            user_message=ConversationMessageOut.model_validate(existing_user),
            assistant_message=ConversationMessageOut.model_validate(assistant_msg),
            action_proposal=proposal_out,
        )

    def _get_scoped_proposal(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        proposal_id: uuid.UUID,
        *,
        require_initiator_for_confirm: bool = False,
    ) -> ActionProposal:
        proposal = self._proposal_repo.get_by_id(
            db, proposal_id, organization_id=ctx.organization_id
        )
        if proposal is None:
            raise CopilotNotFoundError("Action proposal not found.")
        if ctx.role != "Administrator" and proposal.store_id != ctx.store_id:
            self._audit_denied(
                db,
                ctx,
                target_type="action_proposal",
                target_id=str(proposal_id),
                reason="cross_store_proposal_access",
            )
            raise CopilotForbiddenError("Cross-store proposal access is forbidden.")
        if require_initiator_for_confirm:
            if proposal.proposed_by_user_id != ctx.user_id:
                self._audit_denied(
                    db,
                    ctx,
                    target_type="action_proposal",
                    target_id=str(proposal_id),
                    reason="non_initiator_proposal_confirmation",
                )
                raise CopilotForbiddenError("Only the initiating user may confirm this proposal.")
        elif ctx.role != "Administrator" and proposal.proposed_by_user_id != ctx.user_id:
            self._audit_denied(
                db,
                ctx,
                target_type="action_proposal",
                target_id=str(proposal_id),
                reason="non_owner_proposal_access",
            )
            raise CopilotForbiddenError("Access to this proposal is forbidden.")
        return proposal

    def get_proposal(
        self, db: Session, ctx: AuthenticatedContext, proposal_id: uuid.UUID
    ) -> ActionProposal:
        return self._get_scoped_proposal(db, ctx, proposal_id)

    @staticmethod
    def _resolve_proposal_capability(
        db: Session,
        proposal: ActionProposal,
    ) -> tuple[CapabilityDefinition, uuid.UUID]:
        """Resolve enabled CapabilityDefinition and active version for a Copilot proposal."""
        cap_repo = CapabilityRepository(db)
        cap_def: CapabilityDefinition | None = None
        if proposal.tool_source == "mcp_tool":
            if proposal.mcp_tool_id is None:
                raise CopilotForbiddenError(
                    "MCP action proposal is missing its bound capability tool reference."
                )
            cap_def = cap_repo.get_definition_by_mcp_tool_id(proposal.mcp_tool_id)
        else:
            capability_key = COPILOT_TOOL_CAPABILITY_KEYS.get(proposal.tool_identifier)
            if capability_key is None:
                raise CopilotForbiddenError(
                    "This action is not mapped to an authorized capability and cannot proceed."
                )
            cap_def = cap_repo.get_global_definition_by_key(capability_key)

        if cap_def is None:
            raise CopilotForbiddenError(
                "The requested action capability is not registered and cannot proceed."
            )
        if (
            not cap_def.is_enabled
            or cap_def.lifecycle_status != "enabled"
            or cap_def.active_version_id is None
        ):
            raise CopilotForbiddenError(
                "The requested action capability is currently disabled or unavailable."
            )
        return cap_def, cap_def.active_version_id

    def _block_proposal_policy(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        proposal: ActionProposal,
        *,
        user_reason: str,
        audit_details: dict[str, Any],
    ) -> ActionProposal:
        """Persist blocked status and audit record without executing the proposal."""
        proposal.status = "blocked"
        proposal.decision_reason = user_reason
        audit_service.record_event(
            db,
            event_type="copilot.confirmation",
            outcome="denied",
            visibility_scope="store_policy_permitted",
            organization_id=proposal.organization_id,
            store_id=proposal.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="action_proposal",
            target_id=str(proposal.id),
            details=audit_details,
        )
        db.flush()
        db.commit()
        return proposal

    def confirm_proposal(
        self, db: Session, ctx: AuthenticatedContext, proposal_id: uuid.UUID
    ) -> ActionProposal:
        proposal = self._get_scoped_proposal(
            db, ctx, proposal_id, require_initiator_for_confirm=True
        )
        now = datetime.now(UTC)

        # Idempotent return if already progressed
        if proposal.status in (
            "awaiting_h_approval",
            "executing",
            "completed",
            "reconciliation_required",
        ):
            return proposal

        if proposal.status != "pending_confirmation":
            raise CopilotConflictError(
                f"Cannot confirm proposal in status '{proposal.status}'."
            )

        if proposal.expires_at <= now:
            self._proposal_repo.mark_expired_if_past(
                db, proposal_id=proposal.id, organization_id=ctx.organization_id, now=now
            )
            db.commit()
            raise CopilotConflictError(
                "Action proposal has expired.", code="COPILOT_PROPOSAL_EXPIRED"
            )

        # 3. Resolve registered capability definition and active version (fail closed)
        try:
            cap_def, active_version_id = self._resolve_proposal_capability(db, proposal)
        except CopilotForbiddenError as exc:
            return self._block_proposal_policy(
                db,
                ctx,
                proposal,
                user_reason=exc.message,
                audit_details={
                    "status": "blocked",
                    "reason": "capability_unavailable_or_unmapped",
                    "tool_identifier": proposal.tool_identifier,
                },
            )

        # 4. Normalize and validate arguments using existing executor
        try:
            normalized_args = self._executor.validate_and_normalize_proposal_args(
                db,
                store_id=proposal.store_id,
                tool_identifier=proposal.tool_identifier,
                arguments=proposal.validated_arguments_json,
            )
        except CopilotValidationError as exc:
            proposal.status = "failed"
            proposal.decision_reason = exc.message
            audit_service.record_event(
                db,
                event_type="copilot.confirmation",
                outcome="failure",
                visibility_scope="store_policy_permitted",
                organization_id=proposal.organization_id,
                store_id=proposal.store_id,
                actor_user_id=ctx.user_id,
                actor_role=ctx.role,
                target_type="action_proposal",
                target_id=str(proposal.id),
                details={"status": "failed", "reason": exc.message},
            )
            db.flush()
            db.commit()
            return proposal

        canonical_args = _normalize_json_value(normalized_args)

        # 5. Compute canonical argument hash (must match persisted HApproval payload_json)
        canonical_args_hash = compute_canonical_arguments_hash(canonical_args)

        # 6-7. Build trusted policy context and evaluate via PolicyEngine.evaluate_and_log()
        try:
            policy_req = PolicyContextBuilder(db).build_request(
                actor=PolicyActorContext(user_id=ctx.user_id, role=ctx.role),
                scope=PolicyScopeContext(
                    organization_id=ctx.organization_id,
                    store_id=proposal.store_id,
                    scope_mode="store" if proposal.store_id is not None else "org_wide",
                ),
                channel="copilot",
                capability_definition_id=cap_def.id,
                capability_version_id=active_version_id,
                validated_arguments=canonical_args,
            )
        except CapabilityRegistryError as exc:
            return self._block_proposal_policy(
                db,
                ctx,
                proposal,
                user_reason="This action capability is unavailable and cannot proceed.",
                audit_details={
                    "status": "blocked",
                    "reason": "policy_context_capability_error",
                    "error_type": type(exc).__name__,
                },
            )

        decision, eval_log = PolicyEngine.evaluate_and_log(db, policy_req)

        # 8a. DENY -> block proposal, record audit, do not execute
        if decision.outcome == "DENY":
            return self._block_proposal_policy(
                db,
                ctx,
                proposal,
                user_reason="This action is not permitted by store policy and was not executed.",
                audit_details={
                    "status": "blocked",
                    "policy_outcome": decision.outcome,
                    "policy_reason_code": decision.reason_code,
                    "policy_evaluation_id": str(eval_log.id),
                },
            )

        # 8b. REQUIRE_APPROVAL (or legacy H-approval flag) -> bind capability/hash/evaluation
        must_require_h = bool(
            decision.outcome == "REQUIRE_APPROVAL"
            or decision.requires_h_approval
            or proposal.requires_h_approval
        )
        if must_require_h:
            claimed = self._proposal_repo.atomic_claim_for_h_approval(
                db,
                proposal_id=proposal.id,
                organization_id=ctx.organization_id,
                proposed_by_user_id=ctx.user_id,
                now=now,
            )
            if claimed is None:
                db.refresh(proposal)
                return proposal
            claimed.requires_h_approval = True
            claimed.validated_arguments_json = canonical_args
            try:
                target_type, target_id, activity_code = self._executor.prepare_h_action(
                    db, proposal=claimed, actor_user_id=ctx.user_id, actor_role=ctx.role
                )
            except (CopilotForbiddenError, CopilotValidationError) as exc:
                claimed.status = "blocked" if isinstance(exc, CopilotForbiddenError) else "failed"
                claimed.decision_reason = exc.message
                audit_service.record_event(
                    db,
                    event_type="copilot.confirmation",
                    outcome="denied" if isinstance(exc, CopilotForbiddenError) else "failure",
                    visibility_scope="store_policy_permitted",
                    organization_id=claimed.organization_id,
                    store_id=claimed.store_id,
                    actor_user_id=ctx.user_id,
                    actor_role=ctx.role,
                    target_type="action_proposal",
                    target_id=str(claimed.id),
                    details={
                        "status": claimed.status,
                        "reason": exc.message,
                        "policy_evaluation_id": str(eval_log.id),
                    },
                )
                db.flush()
                db.commit()
                return claimed
            assert claimed.store_id is not None
            approval = self._h_approval_service.create_approval_request(
                db,
                organization_id=claimed.organization_id,
                store_id=claimed.store_id,
                activity_code=activity_code,
                source_channel="copilot_chat",
                target_type=target_type,
                target_id=target_id,
                requested_by_user_id=ctx.user_id,
                payload=canonical_args,
                idempotency_key=claimed.idempotency_key,
                capability_definition_id=cap_def.id,
                capability_version_id=active_version_id,
                canonical_arguments_hash=canonical_args_hash,
                policy_evaluation_id=eval_log.id,
            )
            claimed.h_approval_request_id = approval.id
            audit_service.record_event(
                db,
                event_type="copilot.confirmation",
                outcome="success",
                visibility_scope="store_policy_permitted",
                organization_id=claimed.organization_id,
                store_id=claimed.store_id,
                actor_user_id=ctx.user_id,
                actor_role=ctx.role,
                target_type="action_proposal",
                target_id=str(claimed.id),
                details={
                    "requires_h_approval": True,
                    "h_approval_request_id": str(approval.id),
                    "policy_outcome": decision.outcome,
                    "policy_evaluation_id": str(eval_log.id),
                    "capability_definition_id": str(cap_def.id),
                    "capability_version_id": str(active_version_id),
                },
            )
            db.flush()
            db.commit()
            return claimed

        # 8c. ALLOW / ALLOW_WITH_CONSTRAINTS -> atomic claim -> execute -> verify
        # Honor returned constraints explicitly (require_chat_confirmation is satisfied by
        # confirm_proposal initiator check; require_db_read_back is enforced by executor).
        constraints = dict(decision.constraints)
        claimed = self._proposal_repo.atomic_claim_for_execution(
            db,
            proposal_id=proposal.id,
            organization_id=ctx.organization_id,
            proposed_by_user_id=ctx.user_id,
            now=now,
        )
        if claimed is None:
            db.refresh(proposal)
            return proposal

        claimed.validated_arguments_json = canonical_args
        db.commit()  # Persist 'executing' before execution
        self._restore_security_context(db, ctx)
        try:
            evidence = self._executor.execute_non_h_action(
                db, proposal=claimed, actor_user_id=ctx.user_id, actor_role=ctx.role
            )
            if (
                constraints.get("require_db_read_back")
                or constraints.get("require_verification")
            ) and not evidence.get("verified"):
                raise CopilotValidationError(
                    "Policy-required verification could not confirm the action outcome."
                )
            done_at = datetime.now(UTC)
            claimed.status = "completed"
            claimed.verification_evidence_json = _normalize_json_value(
                {
                    **evidence,
                    "policy_evaluation_id": str(eval_log.id),
                    "policy_outcome": decision.outcome,
                    "policy_constraints": constraints,
                }
            )
            claimed.completed_at = done_at
            audit_service.record_event(
                db,
                event_type="copilot.confirmation",
                outcome="success",
                visibility_scope="store_policy_permitted",
                organization_id=claimed.organization_id,
                store_id=claimed.store_id,
                actor_user_id=ctx.user_id,
                actor_role=ctx.role,
                target_type="action_proposal",
                target_id=str(claimed.id),
                details={
                    "requires_h_approval": False,
                    "verified": bool(evidence.get("verified")),
                    "policy_outcome": decision.outcome,
                    "policy_evaluation_id": str(eval_log.id),
                    "policy_constraints": constraints,
                },
            )
            db.flush()
            db.commit()
            return claimed
        except (CopilotForbiddenError, CopilotValidationError) as exc:
            claimed.status = "blocked" if isinstance(exc, CopilotForbiddenError) else "failed"
            claimed.decision_reason = exc.message
            audit_service.record_event(
                db,
                event_type="copilot.confirmation",
                outcome="denied" if isinstance(exc, CopilotForbiddenError) else "failure",
                visibility_scope="store_policy_permitted",
                organization_id=claimed.organization_id,
                store_id=claimed.store_id,
                actor_user_id=ctx.user_id,
                actor_role=ctx.role,
                target_type="action_proposal",
                target_id=str(claimed.id),
                details={
                    "status": claimed.status,
                    "reason": exc.message,
                    "policy_evaluation_id": str(eval_log.id),
                },
            )
            db.flush()
            db.commit()
            return claimed
        except Exception:
            logger.exception("Copilot proposal execution failed for proposal_id=%s", proposal_id)
            db.rollback()
            self._restore_security_context(db, ctx)
            refreshed = self._proposal_repo.get_by_id(
                db, proposal_id, organization_id=ctx.organization_id
            )
            if refreshed is not None:
                refreshed.status = "reconciliation_required"
                refreshed.decision_reason = (
                    "This action could not be confirmed automatically and needs "
                    "a manual check before trying again."
                )
                audit_service.record_event(
                    db,
                    event_type="copilot.confirmation",
                    outcome="failure",
                    visibility_scope="store_policy_permitted",
                    organization_id=refreshed.organization_id,
                    store_id=refreshed.store_id,
                    actor_user_id=ctx.user_id,
                    actor_role=ctx.role,
                    target_type="action_proposal",
                    target_id=str(refreshed.id),
                    details={"status": "reconciliation_required"},
                )
                db.flush()
                db.commit()
                return refreshed
            raise

    def reject_proposal(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        proposal_id: uuid.UUID,
        *,
        reason: str | None = None,
    ) -> ActionProposal:
        proposal = self._get_scoped_proposal(db, ctx, proposal_id)
        if proposal.status != "pending_confirmation":
            raise CopilotConflictError(
                f"Cannot reject proposal in status '{proposal.status}'."
            )
        proposal.status = "rejected"
        proposal.decided_by_user_id = ctx.user_id
        proposal.decision_reason = reason
        audit_service.record_event(
            db,
            event_type="copilot.rejection",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=proposal.organization_id,
            store_id=proposal.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="action_proposal",
            target_id=str(proposal.id),
            details={"reason": reason},
        )
        db.flush()
        db.commit()
        return proposal

    def reconcile_proposal(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        proposal_id: uuid.UUID,
    ) -> ProposalReconcileResponse:
        proposal = self._get_scoped_proposal(db, ctx, proposal_id)
        if proposal.status not in ("executing", "reconciliation_required"):
            raise CopilotConflictError(
                f"Proposal in status '{proposal.status}' does not require reconciliation."
            )
        exec_status, outcome, evidence, manual = self._executor.reconcile_proposal(
            db, proposal=proposal
        )
        proposal.status = exec_status
        proposal.verification_evidence_json = evidence
        if exec_status == "completed":
            proposal.completed_at = datetime.now(UTC)
        audit_service.record_event(
            db,
            event_type="copilot.reconciliation",
            outcome="success" if exec_status == "completed" else "indeterminate",
            visibility_scope="store_policy_permitted",
            organization_id=proposal.organization_id,
            store_id=proposal.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="action_proposal",
            target_id=str(proposal.id),
            details={"execution_status": exec_status, "verification_outcome": outcome},
        )
        db.commit()
        return ProposalReconcileResponse(
            proposal_id=proposal.id,
            execution_status=exec_status,
            target_reference=proposal.idempotency_key,
            verification_outcome=outcome,
            evidence=evidence,
            manual_resolution_required=manual,
        )

    @staticmethod
    def _audit_denied(
        db: Session,
        ctx: AuthenticatedContext,
        *,
        target_type: str,
        reason: str,
        target_id: str | None = None,
    ) -> None:
        audit_service.record_event(
            db,
            event_type="authz.denied",
            outcome="denied",
            visibility_scope="admin_only",
            organization_id=ctx.organization_id,
            store_id=ctx.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type=target_type,
            target_id=target_id,
            details={"reason": reason},
        )
        db.commit()
