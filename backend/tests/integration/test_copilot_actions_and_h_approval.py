"""Integration tests for ActionProposal, HApprovalService, and reconciliation (T025-T029)."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters.llm import MockLLMProvider
from app.api.v1.copilot import get_copilot_service, get_h_approval_service
from app.core.deps import get_db
from app.core.security import create_access_token
from app.main import create_app
from app.models import (
    SKU,
    ActionProposal,
    AuditLog,
    HApprovalRequest,
    PurchaseOrder,
    PurchaseRequisition,
    ServiceTicket,
    StockMovement,
    Store,
    Supplier,
    TransferRequest,
    User,
    UserSession,
    Warehouse,
)
from app.services.copilot_graph import ActionProposalDraft, IntentClassification
from app.services.copilot_service import CopilotService
from app.services.h_approval_service import HApprovalService


def _create_user_and_token(
    db: Session,
    *,
    organization_id: uuid.UUID,
    store_id: uuid.UUID | None,
    role: str = "Manager",
) -> tuple[User, str]:
    user = User(
        organization_id=organization_id,
        store_id=store_id,
        email=f"{role.lower()}-{uuid.uuid4().hex[:8]}@example.com",
        full_name=f"Test {role}",
        role=role,
        password_hash="hashed",
        is_active=True,
    )
    db.add(user)
    db.flush()
    sess = UserSession(user_id=user.id, expires_at=datetime.now(UTC) + timedelta(hours=1))
    db.add(sess)
    db.flush()
    token = create_access_token(
        user_id=user.id,
        session_id=sess.id,
        role=user.role,
        organization_id=user.organization_id,
        store_id=user.store_id,
    )
    return user, token


def test_a_type_action_proposal_confirm_verify_and_idempotency(db_session: Session) -> None:
    """T029: AUT-22 [A] proposes without mutating, executes once on confirm, verifies ticket."""
    store = db_session.scalars(select(Store)).first()
    assert store is not None
    _, mgr_token = _create_user_and_token(
        db_session, organization_id=store.organization_id, store_id=store.id, role="Manager"
    )
    _, admin_token = _create_user_and_token(
        db_session, organization_id=store.organization_id, store_id=None, role="Administrator"
    )

    llm = MockLLMProvider(
        structured_responses=[
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="sim.aut_22.create_ticket",
                arguments={"title": "Spoiled milk complaint", "priority": "high"},
                impact_summary="Create high-priority service ticket for spoiled milk",
            ),
        ]
    )
    tickets_before = db_session.scalar(select(func.count()).select_from(ServiceTicket))

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_copilot_service] = lambda: CopilotService(llm_provider=llm)
    app.dependency_overrides[get_h_approval_service] = lambda: HApprovalService()

    with TestClient(app) as client:
        h_mgr = {"Authorization": f"Bearer {mgr_token}"}
        h_adm = {"Authorization": f"Bearer {admin_token}"}
        conv_id = client.post(
            "/api/v1/copilot/conversations", json={"title": "A-Action"}, headers=h_mgr
        ).json()["id"]

        turn = client.post(
            f"/api/v1/copilot/conversations/{conv_id}/messages",
            json={"content": "Create a high priority ticket for spoiled milk"},
            headers=h_mgr,
        )
        assert turn.status_code == 200
        proposal = turn.json()["action_proposal"]
        assert proposal is not None
        assert proposal["status"] == "pending_confirmation"
        assert proposal["requires_h_approval"] is False
        # Zero tickets created before confirmation
        assert db_session.scalar(select(func.count()).select_from(ServiceTicket)) == tickets_before

        prop_id = proposal["id"]
        # Org-scoped Admin can view Manager's proposal (FR-017) but cannot confirm it
        assert client.get(f"/api/v1/copilot/proposals/{prop_id}", headers=h_adm).status_code == 200
        assert (
            client.post(f"/api/v1/copilot/proposals/{prop_id}/confirm", headers=h_adm).status_code
            == 403
        )

        # Initiating Manager confirms
        c1 = client.post(f"/api/v1/copilot/proposals/{prop_id}/confirm", headers=h_mgr)
        assert c1.status_code == 200
        assert c1.json()["status"] == "completed"
        assert c1.json()["verification_evidence_json"]["verified"] is True
        assert (
            db_session.scalar(select(func.count()).select_from(ServiceTicket))
            == (tickets_before or 0) + 1
        )

        # Repeated confirmation is idempotent (still only +1 ticket)
        c2 = client.post(f"/api/v1/copilot/proposals/{prop_id}/confirm", headers=h_mgr)
        assert c2.status_code == 200
        assert c2.json()["status"] == "completed"
        assert (
            db_session.scalar(select(func.count()).select_from(ServiceTicket))
            == (tickets_before or 0) + 1
        )


def test_h_type_aut12_and_aut13_formal_approval_and_rejection(db_session: Session) -> None:
    """T029: AUT-12 & AUT-13 require formal H-approval after chat confirmation."""
    store = db_session.scalars(select(Store)).first()
    assert store is not None
    sku = db_session.scalars(select(SKU).where(SKU.store_id == store.id)).first()
    supplier = db_session.scalars(select(Supplier).where(Supplier.store_id == store.id)).first()
    whs = list(db_session.scalars(select(Warehouse).where(Warehouse.store_id == store.id)).all())
    assert sku is not None and supplier is not None and len(whs) >= 2

    _, mgr_token = _create_user_and_token(
        db_session, organization_id=store.organization_id, store_id=store.id, role="Manager"
    )
    other_store = Store(
        organization_id=store.organization_id,
        code=f"ST-{uuid.uuid4().hex[:6]}",
        name="Other Store",
    )
    db_session.add(other_store)
    db_session.flush()
    _, other_mgr_token = _create_user_and_token(
        db_session, organization_id=store.organization_id, store_id=other_store.id, role="Manager"
    )

    llm = MockLLMProvider(
        structured_responses=[
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="sim.aut_13.create_transfer_request",
                arguments={
                    "from_warehouse_id": str(whs[0].id),
                    "to_warehouse_id": str(whs[1].id),
                    "sku_id": str(sku.id),
                    "requested_quantity": 2,
                    "reason": "Rebalance dairy stock",
                },
                impact_summary="Request transfer of 2 units between warehouses",
            ),
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="sim.aut_12.create_requisition",
                arguments={
                    "sku_id": str(sku.id),
                    "supplier_id": str(supplier.id),
                    "requested_quantity": 10,
                    "reason": "Low total stock",
                },
                impact_summary="Prepare purchase requisition for 10 units",
            ),
        ]
    )

    movs_before = db_session.scalar(select(func.count()).select_from(StockMovement))
    pos_before = db_session.scalar(select(func.count()).select_from(PurchaseOrder))

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_copilot_service] = lambda: CopilotService(llm_provider=llm)
    app.dependency_overrides[get_h_approval_service] = lambda: HApprovalService()

    with TestClient(app) as client:
        h_mgr = {"Authorization": f"Bearer {mgr_token}"}
        h_other = {"Authorization": f"Bearer {other_mgr_token}"}
        conv_id = client.post(
            "/api/v1/copilot/conversations", json={"title": "H-Actions"}, headers=h_mgr
        ).json()["id"]

        # 1) AUT-13 TransferRequest: chat confirm -> awaiting_h_approval (0 StockMovements)
        t1 = client.post(
            f"/api/v1/copilot/conversations/{conv_id}/messages",
            json={"content": "Transfer 2 units to warehouse 2"},
            headers=h_mgr,
        ).json()
        p_tr_id = t1["action_proposal"]["id"]
        c_tr = client.post(f"/api/v1/copilot/proposals/{p_tr_id}/confirm", headers=h_mgr)
        assert c_tr.status_code == 200
        assert c_tr.json()["status"] == "awaiting_h_approval"
        app_tr_id = c_tr.json()["h_approval_request_id"]
        assert app_tr_id is not None
        assert db_session.scalar(select(func.count()).select_from(StockMovement)) == movs_before

        # Cross-store Manager denied from approving
        assert (
            client.post(
                f"/api/v1/copilot/approvals/{app_tr_id}/approve", json={}, headers=h_other
            ).status_code
            == 403
        )

        # Formal H-approval executes transfer & verifies StockMovement
        app_res = client.post(
            f"/api/v1/copilot/approvals/{app_tr_id}/approve",
            json={"reason": "Approved"},
            headers=h_mgr,
        )
        assert app_res.status_code == 200
        assert app_res.json()["execution_verified"] is True
        assert app_res.json()["approval"]["approval_status"] == "approved"
        assert app_res.json()["approval"]["execution_status"] == "completed"
        assert (
            db_session.scalar(select(func.count()).select_from(StockMovement))
            == (movs_before or 0) + 1
        )
        assert (
            client.get(f"/api/v1/copilot/proposals/{p_tr_id}", headers=h_mgr).json()["status"]
            == "completed"
        )

        # 2) AUT-12 PurchaseRequisition: chat confirm -> awaiting_h_approval -> formal reject
        t2 = client.post(
            f"/api/v1/copilot/conversations/{conv_id}/messages",
            json={"content": "Prepare purchase requisition for 10 units"},
            headers=h_mgr,
        ).json()
        p_req_id = t2["action_proposal"]["id"]
        c_req = client.post(f"/api/v1/copilot/proposals/{p_req_id}/confirm", headers=h_mgr).json()
        assert c_req["status"] == "awaiting_h_approval"
        app_req_id = c_req["h_approval_request_id"]

        rej_res = client.post(
            f"/api/v1/copilot/approvals/{app_req_id}/reject",
            json={"reason": "Not needed"},
            headers=h_mgr,
        )
        assert rej_res.status_code == 200
        assert rej_res.json()["approval_status"] == "rejected"
        assert rej_res.json()["execution_status"] == "not_started"
        assert db_session.scalar(select(func.count()).select_from(PurchaseOrder)) == pos_before
        assert (
            client.get(f"/api/v1/copilot/proposals/{p_req_id}", headers=h_mgr).json()["status"]
            == "rejected"
        )
        req_row = db_session.scalar(
            select(PurchaseRequisition).where(
                PurchaseRequisition.requisition_ref == c_req["idempotency_key"]
            )
        )
        assert req_row is not None and req_row.status == "rejected"
        assert db_session.scalar(select(func.count()).select_from(TransferRequest)) >= 1


def test_expiry_rejection_crash_reconciliation_and_h_recovery(db_session: Session) -> None:
    """T029: Verify expiry (409), proposal reject, /reconcile, and post-approval H recovery."""
    store = db_session.scalars(select(Store)).first()
    assert store is not None
    sku = db_session.scalars(select(SKU).where(SKU.store_id == store.id)).first()
    supplier = db_session.scalars(select(Supplier).where(Supplier.store_id == store.id)).first()
    assert sku is not None and supplier is not None

    user, mgr_token = _create_user_and_token(
        db_session, organization_id=store.organization_id, store_id=store.id, role="Manager"
    )
    now = datetime.now(UTC)

    llm = MockLLMProvider(
        structured_responses=[
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="sim.aut_22.create_ticket",
                arguments={"title": "To reject"},
                impact_summary="Create ticket",
            ),
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="sim.aut_22.create_ticket",
                arguments={"title": "To expire"},
                impact_summary="Create ticket",
            ),
        ]
    )
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_copilot_service] = lambda: CopilotService(llm_provider=llm)
    app.dependency_overrides[get_h_approval_service] = lambda: HApprovalService()

    with TestClient(app) as client:
        h_mgr = {"Authorization": f"Bearer {mgr_token}"}
        conv_id = client.post(
            "/api/v1/copilot/conversations", json={"title": "Recovery"}, headers=h_mgr
        ).json()["id"]

        # Reject pending proposal
        p1 = client.post(
            f"/api/v1/copilot/conversations/{conv_id}/messages",
            json={"content": "Create ticket 1"},
            headers=h_mgr,
        ).json()["action_proposal"]
        rej = client.post(
            f"/api/v1/copilot/proposals/{p1['id']}/reject",
            json={"reason": "Cancelled"},
            headers=h_mgr,
        )
        assert rej.status_code == 200
        assert rej.json()["status"] == "rejected"

        # Expired proposal -> 409
        p2 = client.post(
            f"/api/v1/copilot/conversations/{conv_id}/messages",
            json={"content": "Create ticket 2"},
            headers=h_mgr,
        ).json()["action_proposal"]
        prop2 = db_session.get(ActionProposal, uuid.UUID(p2["id"]))
        assert prop2 is not None
        prop2.expires_at = now - timedelta(minutes=1)
        db_session.flush()
        exp_res = client.post(f"/api/v1/copilot/proposals/{p2['id']}/confirm", headers=h_mgr)
        assert exp_res.status_code == 409
        assert exp_res.json()["error"]["code"] == "COPILOT_PROPOSAL_EXPIRED"

        # Crash reconciliation: MCP remote indeterminate -> preserves reconciliation_required
        mcp_prop = ActionProposal(
            conversation_id=uuid.UUID(conv_id),
            organization_id=store.organization_id,
            store_id=store.id,
            proposed_by_user_id=user.id,
            tool_source="mcp_tool",
            tool_identifier="mcp.remote_write",
            validated_arguments_json={},
            impact_summary="Remote write",
            idempotency_key=f"idem-{uuid.uuid4().hex}",
            status="executing",
            expires_at=now + timedelta(minutes=15),
        )
        db_session.add(mcp_prop)
        db_session.flush()
        rec_mcp = client.post(
            f"/api/v1/copilot/proposals/{mcp_prop.id}/reconcile", json={}, headers=h_mgr
        )
        assert rec_mcp.status_code == 200
        assert rec_mcp.json()["execution_status"] == "reconciliation_required"
        assert rec_mcp.json()["verification_outcome"] == "indeterminate"
        assert rec_mcp.json()["manual_resolution_required"] is True

        # Post-approval H recovery: approval already 'approved' with execution_status='failed'
        req = PurchaseRequisition(
            store_id=store.id,
            requisition_ref=f"REQ-{uuid.uuid4().hex[:8]}",
            sku_id=sku.id,
            supplier_id=supplier.id,
            requested_quantity=4,
            reason="Recovery test",
            status="pending",
            requested_at=now,
            updated_at=now,
        )
        db_session.add(req)
        db_session.flush()
        h_app = HApprovalRequest(
            organization_id=store.organization_id,
            store_id=store.id,
            activity_code="AUT-12",
            source_channel="copilot_chat",
            target_type="purchase_requisition",
            target_id=req.id,
            requested_by_user_id=user.id,
            payload_json={},
            idempotency_key=f"hrec-{uuid.uuid4().hex[:12]}",
            approval_status="approved",
            execution_status="failed",
            decided_by_user_id=user.id,
            decided_at=now,
            expires_at=now + timedelta(hours=24),
        )
        db_session.add(h_app)
        db_session.flush()

        rec_h = client.post(
            f"/api/v1/copilot/approvals/{h_app.id}/approve", json={}, headers=h_mgr
        )
        assert rec_h.status_code == 200
        assert rec_h.json()["execution_verified"] is True, (
            rec_h.json()["approval"]["execution_status"],
            rec_h.json()["approval"]["decision_evidence_json"],
        )
        assert rec_h.json()["approval"]["execution_status"] == "completed"
        assert db_session.scalar(select(func.count()).select_from(AuditLog)) >= 1


def test_bug001_date_evidence_json_serializable_on_hr_coverage(db_session: Session) -> None:
    """BUG-001: date/datetime values in tool evidence serialize cleanly to JSONB."""
    from app.adapters.llm import LLMToolCall, LLMToolResult

    store = db_session.scalars(select(Store)).first()
    assert store is not None
    _, mgr_token = _create_user_and_token(
        db_session, organization_id=store.organization_id, store_id=store.id, role="Manager"
    )
    llm = MockLLMProvider(
        structured_responses=[IntentClassification(intent="analysis", in_domain=True)],
        tool_responses=[
            LLMToolResult(
                text="",
                tool_calls=[
                    LLMToolCall(
                        name="sim.hr.get_coverage_report",
                        arguments={"shift_date": "2026-12-16"},
                    )
                ],
            ),
            LLMToolResult(text="Shift coverage checked cleanly."),
        ],
    )
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_copilot_service] = lambda: CopilotService(llm_provider=llm)

    with TestClient(app) as client:
        h_mgr = {"Authorization": f"Bearer {mgr_token}"}
        conv_id = client.post(
            "/api/v1/copilot/conversations", json={"title": "BUG-001 Coverage"}, headers=h_mgr
        ).json()["id"]
        res = client.post(
            f"/api/v1/copilot/conversations/{conv_id}/messages",
            json={"content": "Show me today's shift coverage."},
            headers=h_mgr,
        )
        assert res.status_code == 200
        assert res.json()["assistant_message"]["content"] == "Shift coverage checked cleanly."


def test_bug006_aut12_resolves_sku_and_supplier_codes_and_blocks_invalid(
    db_session: Session,
) -> None:
    """BUG-006: AUT-12 resolves sku_code/supplier_code and asks clarification on invalid codes."""
    store = db_session.scalars(select(Store)).first()
    assert store is not None
    sku = db_session.scalars(select(SKU).where(SKU.store_id == store.id)).first()
    sup = db_session.scalars(select(Supplier).where(Supplier.store_id == store.id)).first()
    assert sku is not None and sup is not None
    _, mgr_token = _create_user_and_token(
        db_session, organization_id=store.organization_id, store_id=store.id, role="Manager"
    )
    llm = MockLLMProvider(
        structured_responses=[
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="sim.aut_12.create_requisition",
                arguments={
                    "sku_code": "UNKNOWN-SKU-999",
                    "supplier_code": sup.supplier_code,
                    "quantity": 10,
                },
                impact_summary="Invalid SKU test",
            ),
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="sim.aut_12.create_requisition",
                arguments={
                    "sku_code": sku.sku_code,
                    "supplier_code": sup.supplier_code,
                    "quantity": 25,
                    "reason": "Low stock",
                },
                impact_summary="Requisition 25 units",
            ),
        ]
    )
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_copilot_service] = lambda: CopilotService(llm_provider=llm)
    app.dependency_overrides[get_h_approval_service] = lambda: HApprovalService()

    with TestClient(app) as client:
        h_mgr = {"Authorization": f"Bearer {mgr_token}"}
        conv_id = client.post(
            "/api/v1/copilot/conversations", json={"title": "BUG-006 Requisition"}, headers=h_mgr
        ).json()["id"]

        # 1. Unknown SKU code -> clarification, no unconfirmable ActionProposal
        bad = client.post(
            f"/api/v1/copilot/conversations/{conv_id}/messages",
            json={"content": "Order 10 of UNKNOWN-SKU-999"},
            headers=h_mgr,
        )
        assert bad.status_code == 200
        assert bad.json()["action_proposal"] is None
        assert "UNKNOWN-SKU-999" in bad.json()["assistant_message"]["content"]

        # 2. Valid sku_code & supplier_code -> resolves to UUIDs and confirms cleanly
        ok = client.post(
            f"/api/v1/copilot/conversations/{conv_id}/messages",
            json={
                "content": f"Create requisition for 25 of {sku.sku_code} from {sup.supplier_code}"
            },
            headers=h_mgr,
        )
        assert ok.status_code == 200
        prop = ok.json()["action_proposal"]
        assert prop is not None
        assert prop["validated_arguments_json"]["sku_id"] == str(sku.id)
        assert prop["validated_arguments_json"]["supplier_id"] == str(sup.id)
        assert prop["validated_arguments_json"]["requested_quantity"] == 25

        conf = client.post(f"/api/v1/copilot/proposals/{prop['id']}/confirm", headers=h_mgr)
        assert conf.status_code == 200
        assert conf.json()["status"] == "awaiting_h_approval"
        assert conf.json()["h_approval_request_id"] is not None


def test_bug003_aut22_create_ticket_normalizes_summary_and_reconciles(
    db_session: Session,
) -> None:
    """BUG-003: AUT-22 normalizes summary/title, persists ServiceTicket, and reconciles cleanly."""
    from app.models.task_desk import ServiceTicket

    store = db_session.scalars(select(Store)).first()
    assert store is not None
    _, mgr_token = _create_user_and_token(
        db_session, organization_id=store.organization_id, store_id=store.id, role="Manager"
    )
    llm = MockLLMProvider(
        structured_responses=[
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="sim.aut_22.create_ticket",
                arguments={"summary": "Expired milk in Dairy", "priority": "HIGH"},
                impact_summary="Create customer service ticket",
            ),
        ]
    )
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_copilot_service] = lambda: CopilotService(llm_provider=llm)

    with TestClient(app) as client:
        h_mgr = {"Authorization": f"Bearer {mgr_token}"}
        conv_id = client.post(
            "/api/v1/copilot/conversations", json={"title": "BUG-003 Ticket"}, headers=h_mgr
        ).json()["id"]
        msg = client.post(
            f"/api/v1/copilot/conversations/{conv_id}/messages",
            json={"content": "Create a high-priority ticket for expired milk in Dairy."},
            headers=h_mgr,
        )
        assert msg.status_code == 200
        prop = msg.json()["action_proposal"]
        assert prop is not None
        assert prop["validated_arguments_json"]["title"] == "Expired milk in Dairy"
        assert prop["validated_arguments_json"]["priority"] == "high"

        conf = client.post(f"/api/v1/copilot/proposals/{prop['id']}/confirm", headers=h_mgr)
        assert conf.status_code == 200
        assert conf.json()["status"] == "completed"
        ticket_id = conf.json()["verification_evidence_json"]["ticket_id"]
        assert db_session.get(ServiceTicket, uuid.UUID(ticket_id)) is not None

        # Verify reconcile_non_h_action also supports sim.aut_22.create_ticket
        from app.services.copilot_tool_executor import CopilotToolExecutor

        prop_obj = db_session.get(ActionProposal, uuid.UUID(prop["id"]))
        assert prop_obj is not None
        status_out, outcome, _ev, _manual = CopilotToolExecutor().reconcile_proposal(
            db_session, proposal=prop_obj
        )
        assert status_out == "completed"
        assert outcome == "verified_committed"
