"""PostgreSQL integration tests for Feature 004 repositories and WMS transfer requests."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters.simulated.wms_adapter import SimulatedWMSAdapter
from app.models import (
    SKU,
    ActionProposal,
    AuditLog,
    Conversation,
    ConversationMessage,
    HApprovalRequest,
    InventoryBalance,
    Organization,
    StockMovement,
    Store,
    User,
    Warehouse,
)
from app.repositories.action_proposal_repository import ActionProposalRepository
from app.repositories.conversation_repository import ConversationRepository
from app.repositories.h_approval_repository import HApprovalRepository


def _get_demo_scope(db: Session) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    store = db.scalars(select(Store)).first()
    assert store is not None
    user = db.scalars(select(User).where(User.organization_id == store.organization_id)).first()
    assert user is not None
    return store.organization_id, store.id, user.id


def test_conversation_repo_isolation_idempotency_and_safe_purge(db_session: Session) -> None:
    """Verify tenant/user isolation, turn idempotency lookup, and safe retention purge."""
    org_id, store_id, user_id = _get_demo_scope(db_session)
    other_org = db_session.scalar(select(Organization).where(Organization.id != org_id))
    assert other_org is not None

    repo = ConversationRepository()
    now = datetime.now(UTC)

    expired_clean = repo.create(
        db_session,
        Conversation(
            organization_id=org_id,
            store_id=store_id,
            user_id=user_id,
            title="Expired Clean",
            retention_expires_at=now - timedelta(days=1),
        ),
    )
    expired_with_active_proposal = repo.create(
        db_session,
        Conversation(
            organization_id=org_id,
            store_id=store_id,
            user_id=user_id,
            title="Expired Protected",
            retention_expires_at=now - timedelta(days=1),
        ),
    )
    db_session.add(
        ActionProposal(
            conversation_id=expired_with_active_proposal.id,
            organization_id=org_id,
            store_id=store_id,
            proposed_by_user_id=user_id,
            tool_source="simulated_adapter",
            tool_identifier="sim.aut_22.create_ticket",
            validated_arguments_json={},
            impact_summary="Active proposal",
            idempotency_key=f"idem-{uuid.uuid4()}",
            status="pending_confirmation",
            expires_at=now + timedelta(minutes=15),
        )
    )
    db_session.flush()

    # Cross-org isolation
    assert repo.get_by_id(db_session, expired_clean.id, organization_id=other_org.id) is None
    assert repo.get_by_id(db_session, expired_clean.id, organization_id=org_id) is not None

    # Turn idempotency lookup
    msg = repo.add_message(
        db_session,
        ConversationMessage(
            conversation_id=expired_with_active_proposal.id,
            organization_id=org_id,
            role="user",
            content="Check sales",
            idempotency_key="turn-abc",
        ),
    )
    found = repo.get_message_by_idempotency_key(
        db_session,
        conversation_id=expired_with_active_proposal.id,
        organization_id=org_id,
        idempotency_key="turn-abc",
    )
    assert found is not None and found.id == msg.id

    audit_before = db_session.scalar(select(func.count()).select_from(AuditLog))
    purged = repo.purge_expired(db_session, now=now, organization_id=org_id)
    audit_after = db_session.scalar(select(func.count()).select_from(AuditLog))

    assert purged == 1
    assert repo.get_by_id(db_session, expired_clean.id, organization_id=org_id) is None
    assert (
        repo.get_by_id(db_session, expired_with_active_proposal.id, organization_id=org_id)
        is not None
    )
    assert audit_before == audit_after


def test_action_proposal_and_h_approval_atomic_claims(db_session: Session) -> None:
    """Verify atomic claims prevent duplicate execution and support recovery."""
    org_id, store_id, user_id = _get_demo_scope(db_session)
    now = datetime.now(UTC)

    conv_repo = ConversationRepository()
    prop_repo = ActionProposalRepository()
    app_repo = HApprovalRepository()

    conv = conv_repo.create(
        db_session,
        Conversation(
            organization_id=org_id,
            store_id=store_id,
            user_id=user_id,
            retention_expires_at=now + timedelta(days=30),
        ),
    )

    non_h = prop_repo.create(
        db_session,
        ActionProposal(
            conversation_id=conv.id,
            organization_id=org_id,
            store_id=store_id,
            proposed_by_user_id=user_id,
            tool_source="simulated_adapter",
            tool_identifier="sim.aut_22.create_ticket",
            validated_arguments_json={},
            impact_summary="Create ticket",
            requires_h_approval=False,
            idempotency_key=f"idem-{uuid.uuid4()}",
            expires_at=now + timedelta(minutes=15),
        ),
    )
    claim_1 = prop_repo.atomic_claim_for_execution(
        db_session,
        proposal_id=non_h.id,
        organization_id=org_id,
        proposed_by_user_id=user_id,
        now=now,
    )
    claim_2 = prop_repo.atomic_claim_for_execution(
        db_session,
        proposal_id=non_h.id,
        organization_id=org_id,
        proposed_by_user_id=user_id,
        now=now,
    )
    assert claim_1 is not None and claim_1.status == "executing"
    assert claim_2 is None

    approval = app_repo.create(
        db_session,
        HApprovalRequest(
            organization_id=org_id,
            store_id=store_id,
            activity_code="AUT-13",
            source_channel="copilot_chat",
            target_type="transfer_request",
            target_id=uuid.uuid4(),
            requested_by_user_id=user_id,
            payload_json={"qty": 10},
            idempotency_key=f"idem-{uuid.uuid4()}",
            expires_at=now + timedelta(hours=24),
        ),
    )
    approved_1 = app_repo.atomic_claim_approval(
        db_session,
        approval_id=approval.id,
        organization_id=org_id,
        store_id=store_id,
        decided_by_user_id=user_id,
        now=now,
    )
    approved_2 = app_repo.atomic_claim_approval(
        db_session,
        approval_id=approval.id,
        organization_id=org_id,
        store_id=store_id,
        decided_by_user_id=user_id,
        now=now,
    )
    assert approved_1 is not None and approved_1.approval_status == "approved"
    assert approved_2 is None

    exec_claim = app_repo.atomic_claim_execution(
        db_session,
        approval_id=approval.id,
        organization_id=org_id,
        now=now,
    )
    assert exec_claim is not None and exec_claim.execution_status == "executing"


def test_wms_create_transfer_request_does_not_mutate_inventory(db_session: Session) -> None:
    """Verify SimulatedWMSAdapter.create_transfer_request leaves inventory/movements untouched."""
    _, store_id, user_id = _get_demo_scope(db_session)
    warehouses = list(
        db_session.scalars(select(Warehouse).where(Warehouse.store_id == store_id)).all()
    )
    sku = db_session.scalars(select(SKU).where(SKU.store_id == store_id)).first()
    assert len(warehouses) >= 2 and sku is not None

    movements_before = db_session.scalar(select(func.count()).select_from(StockMovement))
    balances_before = [
        (b.warehouse_id, b.backroom_quantity, b.shelf_quantity, b.reserved_quantity)
        for b in db_session.scalars(
            select(InventoryBalance).where(
                InventoryBalance.store_id == store_id,
                InventoryBalance.sku_id == sku.id,
            )
        ).all()
    ]

    wms = SimulatedWMSAdapter(db_session)
    ref = f"TR-{uuid.uuid4().hex[:8]}"
    created = wms.create_transfer_request(
        store_id=store_id,
        transfer_ref=ref,
        from_warehouse_id=warehouses[0].id,
        to_warehouse_id=warehouses[1].id,
        sku_id=sku.id,
        requested_quantity=5,
        reason="Local shelf shortage",
        requested_by_user_id=user_id,
        actor_role="Manager",
    )
    # Idempotent duplicate ref returns same record
    duplicate = wms.create_transfer_request(
        store_id=store_id,
        transfer_ref=ref,
        from_warehouse_id=warehouses[0].id,
        to_warehouse_id=warehouses[1].id,
        sku_id=sku.id,
        requested_quantity=5,
        reason="Local shelf shortage",
        requested_by_user_id=user_id,
        actor_role="Manager",
    )
    assert created["id"] == duplicate["id"]
    assert created["status"] == "pending"

    movements_after = db_session.scalar(select(func.count()).select_from(StockMovement))
    balances_after = [
        (b.warehouse_id, b.backroom_quantity, b.shelf_quantity, b.reserved_quantity)
        for b in db_session.scalars(
            select(InventoryBalance).where(
                InventoryBalance.store_id == store_id,
                InventoryBalance.sku_id == sku.id,
            )
        ).all()
    ]
    assert movements_before == movements_after
    assert balances_before == balances_after

