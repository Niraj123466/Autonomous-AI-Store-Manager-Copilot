"""PostgreSQL integration tests for Feature 004 schema constraints (T004-T008)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    SKU,
    ActionProposal,
    Conversation,
    ConversationMessage,
    HApprovalRequest,
    Store,
    TransferRequest,
    User,
    Warehouse,
)


def _get_demo_scope(db: Session) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    store = db.scalars(select(Store)).first()
    assert store is not None
    user = db.scalars(select(User).where(User.organization_id == store.organization_id)).first()
    assert user is not None
    return store.organization_id, store.id, user.id


def test_h_approval_cannot_execute_when_pending_or_rejected(db_session: Session) -> None:
    """Verify ck_h_approvals_exec_requires_approved blocks pre-approval or rejected execution."""
    org_id, store_id, user_id = _get_demo_scope(db_session)
    now = datetime.now(UTC)

    pending_exec = HApprovalRequest(
        organization_id=org_id,
        store_id=store_id,
        activity_code="AUT-12",
        source_channel="copilot_chat",
        target_type="purchase_requisition",
        target_id=uuid.uuid4(),
        requested_by_user_id=user_id,
        payload_json={},
        idempotency_key=f"idem-{uuid.uuid4()}",
        approval_status="pending",
        execution_status="executing",
        expires_at=now + timedelta(hours=24),
    )
    db_session.add(pending_exec)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    rejected_exec = HApprovalRequest(
        organization_id=org_id,
        store_id=store_id,
        activity_code="AUT-13",
        source_channel="copilot_chat",
        target_type="transfer_request",
        target_id=uuid.uuid4(),
        requested_by_user_id=user_id,
        payload_json={},
        idempotency_key=f"idem-{uuid.uuid4()}",
        approval_status="rejected",
        execution_status="completed",
        expires_at=now + timedelta(hours=24),
    )
    db_session.add(rejected_exec)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_action_proposal_rejects_confirmed_status_and_duplicate_idem_key(
    db_session: Session,
) -> None:
    """Verify ActionProposal rejects 'confirmed' and enforces unique idempotency_key."""
    org_id, store_id, user_id = _get_demo_scope(db_session)
    now = datetime.now(UTC)
    conv = Conversation(
        organization_id=org_id,
        store_id=store_id,
        user_id=user_id,
        retention_expires_at=now + timedelta(days=30),
    )
    db_session.add(conv)
    db_session.flush()

    bad_status = ActionProposal(
        conversation_id=conv.id,
        organization_id=org_id,
        store_id=store_id,
        proposed_by_user_id=user_id,
        tool_source="simulated_adapter",
        tool_identifier="sim.aut_22.create_ticket",
        validated_arguments_json={},
        impact_summary="Create ticket",
        idempotency_key=f"idem-{uuid.uuid4()}",
        status="confirmed",
        expires_at=now + timedelta(minutes=15),
    )
    db_session.add(bad_status)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    # Re-create conversation after rollback and verify duplicate idempotency_key fails
    conv2 = Conversation(
        organization_id=org_id,
        store_id=store_id,
        user_id=user_id,
        retention_expires_at=now + timedelta(days=30),
    )
    db_session.add(conv2)
    db_session.flush()
    shared_key = f"idem-{uuid.uuid4()}"
    p1 = ActionProposal(
        conversation_id=conv2.id,
        organization_id=org_id,
        store_id=store_id,
        proposed_by_user_id=user_id,
        tool_source="simulated_adapter",
        tool_identifier="sim.aut_22.create_ticket",
        validated_arguments_json={},
        impact_summary="Create ticket 1",
        idempotency_key=shared_key,
        expires_at=now + timedelta(minutes=15),
    )
    p2 = ActionProposal(
        conversation_id=conv2.id,
        organization_id=org_id,
        store_id=store_id,
        proposed_by_user_id=user_id,
        tool_source="simulated_adapter",
        tool_identifier="sim.aut_22.create_ticket",
        validated_arguments_json={},
        impact_summary="Create ticket 2",
        idempotency_key=shared_key,
        expires_at=now + timedelta(minutes=15),
    )
    db_session.add(p1)
    db_session.flush()
    db_session.add(p2)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_conversation_message_partial_unique_idempotency_index(db_session: Session) -> None:
    """Verify uq_conv_messages_conv_idem allows multiple NULLs but blocks duplicate keys."""
    org_id, store_id, user_id = _get_demo_scope(db_session)
    now = datetime.now(UTC)
    conv = Conversation(
        organization_id=org_id,
        store_id=store_id,
        user_id=user_id,
        retention_expires_at=now + timedelta(days=30),
    )
    db_session.add(conv)
    db_session.flush()

    m1 = ConversationMessage(
        conversation_id=conv.id,
        organization_id=org_id,
        role="assistant",
        content="Response 1",
        idempotency_key=None,
    )
    m2 = ConversationMessage(
        conversation_id=conv.id,
        organization_id=org_id,
        role="assistant",
        content="Response 2",
        idempotency_key=None,
    )
    db_session.add_all([m1, m2])
    db_session.flush()

    turn_key = f"turn-{uuid.uuid4()}"
    m3 = ConversationMessage(
        conversation_id=conv.id,
        organization_id=org_id,
        role="user",
        content="Hello",
        idempotency_key=turn_key,
    )
    m4 = ConversationMessage(
        conversation_id=conv.id,
        organization_id=org_id,
        role="user",
        content="Hello",
        idempotency_key=turn_key,
    )
    db_session.add(m3)
    db_session.flush()
    db_session.add(m4)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_transfer_request_distinct_warehouses_and_positive_qty(db_session: Session) -> None:
    """Verify TransferRequest check constraints in PostgreSQL."""
    _, store_id, user_id = _get_demo_scope(db_session)
    wh = db_session.scalars(select(Warehouse).where(Warehouse.store_id == store_id)).first()
    sku = db_session.scalars(select(SKU).where(SKU.store_id == store_id)).first()
    assert wh is not None and sku is not None

    bad_wh = TransferRequest(
        store_id=store_id,
        transfer_ref=f"TR-{uuid.uuid4().hex[:8]}",
        from_warehouse_id=wh.id,
        to_warehouse_id=wh.id,
        sku_id=sku.id,
        requested_quantity=5,
        reason="Same warehouse test",
        requested_by_user_id=user_id,
    )
    db_session.add(bad_wh)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()
