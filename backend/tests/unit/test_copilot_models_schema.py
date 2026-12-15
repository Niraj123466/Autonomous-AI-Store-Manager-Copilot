"""Unit tests verifying Feature 004 ORM model schemas, constraints, and indexes (T004-T008)."""

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index, UniqueConstraint

from app.models import (
    ActionProposal,
    Conversation,
    ConversationMessage,
    HApprovalRequest,
    TransferRequest,
)


def _constraint_names(model: type[object]) -> set[str]:
    table = model.__table__  # type: ignore[attr-defined]
    return {c.name for c in table.constraints if c.name}


def _index_names(model: type[object]) -> set[str]:
    table = model.__table__  # type: ignore[attr-defined]
    return {idx.name for idx in table.indexes if idx.name}


def test_conversation_and_message_schema_constraints() -> None:
    """Verify Conversation & ConversationMessage constraints and partial unique index (T004)."""
    assert "ck_conversations_status" in _constraint_names(Conversation)
    assert "fk_conversations_org_store" in _constraint_names(Conversation)
    assert {"ix_conversations_user_scope", "ix_conversations_retention"} <= _index_names(
        Conversation
    )

    assert "ck_conversation_messages_role" in _constraint_names(ConversationMessage)
    msg_indexes: dict[str, Index] = {
        idx.name: idx for idx in ConversationMessage.__table__.indexes if idx.name
    }
    assert "ix_conversation_messages_conv_created" in msg_indexes
    assert "uq_conv_messages_conv_idem" in msg_indexes
    idem_idx = msg_indexes["uq_conv_messages_conv_idem"]
    assert idem_idx.unique is True
    assert [col.name for col in idem_idx.columns] == ["conversation_id", "idempotency_key"]
    where_clause = idem_idx.dialect_options["postgresql"]["where"]
    assert where_clause is not None
    assert "idempotency_key IS NOT NULL" in str(where_clause)


def test_action_proposal_schema_constraints_exclude_confirmed() -> None:
    """Verify ActionProposal constraints, unique idempotency_key, and no 'confirmed' (T005)."""
    names = _constraint_names(ActionProposal)
    assert {
        "ck_action_proposals_tool_source",
        "ck_action_proposals_status",
        "fk_action_proposals_org_store",
    } <= names
    assert {"ix_action_proposals_conv_status", "ix_action_proposals_user_status"} <= _index_names(
        ActionProposal
    )

    status_ck = next(
        c
        for c in ActionProposal.__table__.constraints
        if isinstance(c, CheckConstraint) and c.name == "ck_action_proposals_status"
    )
    sql_text = str(status_ck.sqltext)
    assert "'confirmed'" not in sql_text
    assert "'pending_confirmation'" in sql_text
    assert "'awaiting_h_approval'" in sql_text
    assert "'reconciliation_required'" in sql_text

    idem_col = ActionProposal.__table__.c.idempotency_key
    assert idem_col.unique is True
    assert idem_col.nullable is False


def test_h_approval_request_schema_constraints() -> None:
    """Verify HApprovalRequest independent statuses and approval-before-execution check (T006)."""
    names = _constraint_names(HApprovalRequest)
    assert {
        "ck_h_approvals_approval_status",
        "ck_h_approvals_execution_status",
        "ck_h_approvals_exec_requires_approved",
        "fk_h_approvals_org_store",
    } <= names
    assert "ix_h_approvals_scope_status" in _index_names(HApprovalRequest)
    assert HApprovalRequest.__table__.c.idempotency_key.unique is True


def test_transfer_request_wms_schema_constraints() -> None:
    """Verify TransferRequest constraints and composite WMS tenant FKs (T007)."""
    names = _constraint_names(TransferRequest)
    assert {
        "ck_transfer_req_qty_positive",
        "ck_transfer_req_status",
        "ck_transfer_req_distinct_warehouses",
        "uq_transfer_req_store_ref",
        "fk_transfer_req_from_wh",
        "fk_transfer_req_to_wh",
        "fk_transfer_req_store_sku",
    } <= names
    fks = [
        c for c in TransferRequest.__table__.constraints if isinstance(c, ForeignKeyConstraint)
    ]
    assert any(c.name == "fk_transfer_req_from_wh" for c in fks)
    uqs = [c for c in TransferRequest.__table__.constraints if isinstance(c, UniqueConstraint)]
    assert any(c.name == "uq_transfer_req_store_ref" for c in uqs)
