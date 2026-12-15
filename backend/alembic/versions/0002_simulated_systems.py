"""Simulated operational systems, simulated clock, and timestamped event replay.

Revision ID: 0002_simulated_systems
Revises: 0001_platform_foundation
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_simulated_systems"
down_revision: str | Sequence[str] | None = "0001_platform_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Composite unique target on employees(store_id, id) for same-store FKs
    op.create_unique_constraint("uq_employees_store_id", "employees", ["store_id", "id"])

    # 1. POS tables
    op.create_table(
        "pos_transactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("transaction_ref", sa.String(length=64), nullable=False),
        sa.Column("transaction_type", sa.String(length=16), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("total_amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("transaction_type IN ('sale', 'return')", name="ck_pos_transactions_type"),
        sa.CheckConstraint("total_amount >= 0", name="ck_pos_transactions_total_non_negative"),
        sa.UniqueConstraint("store_id", "transaction_ref", name="uq_pos_transactions_store_ref"),
        sa.UniqueConstraint("store_id", "id", name="uq_pos_transactions_store_id"),
    )
    op.create_index(
        "ix_pos_transactions_store_occurred",
        "pos_transactions",
        ["store_id", "occurred_at"],
    )

    op.create_table(
        "pos_transaction_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("transaction_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sku_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("line_total", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_pos_items_quantity_positive"),
        sa.CheckConstraint("unit_price >= 0", name="ck_pos_items_unit_price_non_negative"),
        sa.CheckConstraint("line_total >= 0", name="ck_pos_items_line_total_non_negative"),
        sa.ForeignKeyConstraint(
            ["store_id", "transaction_id"],
            ["pos_transactions.store_id", "pos_transactions.id"],
            ondelete="CASCADE",
            name="fk_pos_items_store_transaction",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "sku_id"],
            ["skus.store_id", "skus.id"],
            ondelete="RESTRICT",
            name="fk_pos_items_store_sku",
        ),
    )
    op.create_index("ix_pos_items_transaction_id", "pos_transaction_items", ["transaction_id"])
    op.create_index("ix_pos_items_store_sku", "pos_transaction_items", ["store_id", "sku_id"])

    op.create_table(
        "sales_targets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("target_date", sa.Date(), nullable=False),
        sa.Column("target_amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("target_amount >= 0", name="ck_sales_targets_amount_non_negative"),
        sa.UniqueConstraint("store_id", "target_date", name="uq_sales_targets_store_date"),
    )

    # 2. ERP tables
    op.create_table(
        "suppliers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("supplier_code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("contact_email", sa.String(length=255), nullable=True),
        sa.Column("lead_time_days", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("lead_time_days >= 0", name="ck_suppliers_lead_time_non_negative"),
        sa.UniqueConstraint("store_id", "supplier_code", name="uq_suppliers_store_code"),
        sa.UniqueConstraint("store_id", "id", name="uq_suppliers_store_id"),
    )

    op.create_table(
        "purchase_requisitions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("requisition_ref", sa.String(length=64), nullable=False),
        sa.Column("sku_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("supplier_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("requested_quantity", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("requested_quantity > 0", name="ck_purchase_req_qty_positive"),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'converted', 'cancelled')",
            name="ck_purchase_req_status",
        ),
        sa.UniqueConstraint("store_id", "requisition_ref", name="uq_purchase_req_store_ref"),
        sa.ForeignKeyConstraint(
            ["store_id", "sku_id"],
            ["skus.store_id", "skus.id"],
            ondelete="RESTRICT",
            name="fk_purchase_req_store_sku",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "supplier_id"],
            ["suppliers.store_id", "suppliers.id"],
            ondelete="RESTRICT",
            name="fk_purchase_req_store_supplier",
        ),
    )

    op.create_table(
        "purchase_orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("po_number", sa.String(length=64), nullable=False),
        sa.Column(
            "requisition_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("purchase_requisitions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("supplier_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sku_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ordered_quantity", sa.Integer(), nullable=False),
        sa.Column("unit_cost", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("ordered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expected_delivery_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("ordered_quantity > 0", name="ck_purchase_orders_qty_positive"),
        sa.CheckConstraint("unit_cost >= 0", name="ck_purchase_orders_unit_cost_non_negative"),
        sa.CheckConstraint(
            "status IN ('ordered', 'in_transit', 'received', 'overdue', 'cancelled')",
            name="ck_purchase_orders_status",
        ),
        sa.UniqueConstraint("store_id", "po_number", name="uq_purchase_orders_store_po_number"),
        sa.ForeignKeyConstraint(
            ["store_id", "sku_id"],
            ["skus.store_id", "skus.id"],
            ondelete="RESTRICT",
            name="fk_purchase_orders_store_sku",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "supplier_id"],
            ["suppliers.store_id", "suppliers.id"],
            ondelete="RESTRICT",
            name="fk_purchase_orders_store_supplier",
        ),
    )

    # 3. WMS tables
    op.create_table(
        "inventory_balances",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("warehouse_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sku_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("backroom_quantity", sa.Integer(), nullable=False),
        sa.Column("shelf_quantity", sa.Integer(), nullable=False),
        sa.Column("reserved_quantity", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("backroom_quantity >= 0", name="ck_inv_bal_backroom_non_negative"),
        sa.CheckConstraint("shelf_quantity >= 0", name="ck_inv_bal_shelf_non_negative"),
        sa.CheckConstraint("reserved_quantity >= 0", name="ck_inv_bal_reserved_non_negative"),
        sa.CheckConstraint(
            "reserved_quantity <= backroom_quantity + shelf_quantity",
            name="ck_inv_bal_reserved_lte_on_hand",
        ),
        sa.UniqueConstraint("store_id", "warehouse_id", "sku_id", name="uq_inv_bal_store_wh_sku"),
        sa.ForeignKeyConstraint(
            ["store_id", "warehouse_id"],
            ["warehouses.store_id", "warehouses.id"],
            ondelete="RESTRICT",
            name="fk_inv_bal_store_warehouse",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "sku_id"],
            ["skus.store_id", "skus.id"],
            ondelete="RESTRICT",
            name="fk_inv_bal_store_sku",
        ),
    )

    op.create_table(
        "stock_movements",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("sku_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("from_warehouse_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("to_warehouse_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("movement_type", sa.String(length=32), nullable=False),
        sa.Column("quantity_delta", sa.Integer(), nullable=False),
        sa.Column("reference_id", sa.String(length=128), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "movement_type IN ('replenishment', 'transfer', 'receipt', 'adjustment', 'sale', 'return')",
            name="ck_stock_movements_type",
        ),
        sa.CheckConstraint("quantity_delta != 0", name="ck_stock_movements_delta_non_zero"),
        sa.ForeignKeyConstraint(
            ["store_id", "sku_id"],
            ["skus.store_id", "skus.id"],
            ondelete="RESTRICT",
            name="fk_stock_movements_store_sku",
        ),
    )
    op.create_index(
        "ix_stock_movements_store_sku_occurred",
        "stock_movements",
        ["store_id", "sku_id", "occurred_at"],
    )

    # 4. HR tables
    op.create_table(
        "employee_shifts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("shift_date", sa.Date(), nullable=False),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("role_required", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("end_time > start_time", name="ck_employee_shifts_time_range"),
        sa.CheckConstraint(
            "status IN ('scheduled', 'completed', 'absent', 'cancelled')",
            name="ck_employee_shifts_status",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "employee_id"],
            ["employees.store_id", "employees.id"],
            ondelete="RESTRICT",
            name="fk_employee_shifts_store_employee",
        ),
    )
    op.create_index("ix_employee_shifts_store_date", "employee_shifts", ["store_id", "shift_date"])

    op.create_table(
        "employee_availability",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("available_date", sa.Date(), nullable=False),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_available", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.CheckConstraint("end_time > start_time", name="ck_employee_avail_time_range"),
        sa.ForeignKeyConstraint(
            ["store_id", "employee_id"],
            ["employees.store_id", "employees.id"],
            ondelete="RESTRICT",
            name="fk_employee_avail_store_employee",
        ),
    )

    op.create_table(
        "shift_coverage_requirements",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("shift_date", sa.Date(), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("role_required", sa.String(length=128), nullable=False),
        sa.Column("required_count", sa.Integer(), nullable=False),
        sa.CheckConstraint("window_end > window_start", name="ck_shift_cov_time_range"),
        sa.CheckConstraint("required_count > 0", name="ck_shift_cov_required_positive"),
        sa.UniqueConstraint(
            "store_id",
            "window_start",
            "window_end",
            "role_required",
            name="uq_shift_cov_store_window_role",
        ),
    )

    # 5. Task & Service Desk tables
    op.create_table(
        "operational_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("task_ref", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("assigned_employee_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("priority", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("escalation_level", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("escalated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'critical')",
            name="ck_operational_tasks_priority",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'in_progress', 'completed', 'cancelled')",
            name="ck_operational_tasks_status",
        ),
        sa.CheckConstraint("escalation_level >= 0", name="ck_operational_tasks_escalation_non_neg"),
        sa.UniqueConstraint("store_id", "task_ref", name="uq_operational_tasks_store_ref"),
        sa.ForeignKeyConstraint(
            ["store_id", "assigned_employee_id"],
            ["employees.store_id", "employees.id"],
            ondelete="RESTRICT",
            name="fk_operational_tasks_store_employee",
        ),
    )

    op.create_table(
        "customer_complaints",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("complaint_ref", sa.String(length=64), nullable=False),
        sa.Column("customer_name", sa.String(length=255), nullable=True),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("reported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "severity IN ('low', 'medium', 'high', 'critical')",
            name="ck_customer_complaints_severity",
        ),
        sa.UniqueConstraint("store_id", "complaint_ref", name="uq_customer_complaints_store_ref"),
        sa.UniqueConstraint("store_id", "id", name="uq_customer_complaints_store_id"),
    )

    op.create_table(
        "service_tickets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("ticket_ref", sa.String(length=64), nullable=False),
        sa.Column("complaint_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("priority", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("assigned_queue", sa.String(length=64), nullable=False),
        sa.Column("assigned_employee_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("sla_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'critical')",
            name="ck_service_tickets_priority",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'in_progress', 'escalated', 'resolved', 'closed')",
            name="ck_service_tickets_status",
        ),
        sa.UniqueConstraint("store_id", "ticket_ref", name="uq_service_tickets_store_ref"),
        sa.ForeignKeyConstraint(
            ["store_id", "complaint_id"],
            ["customer_complaints.store_id", "customer_complaints.id"],
            ondelete="SET NULL",
            name="fk_service_tickets_store_complaint",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "assigned_employee_id"],
            ["employees.store_id", "employees.id"],
            ondelete="RESTRICT",
            name="fk_service_tickets_store_employee",
        ),
    )

    # 6. Simulated Clock & Event Replay tables
    op.create_table(
        "simulated_clocks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("current_sim_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("timezone", sa.String(length=64), server_default=sa.text("'UTC'"), nullable=False),
        sa.Column(
            "last_advanced_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("store_id", name="uq_simulated_clocks_store_id"),
    )

    op.create_table(
        "simulated_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("event_key", sa.String(length=128), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "payload_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("is_out_of_order", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'processed', 'failed')",
            name="ck_simulated_events_status",
        ),
        sa.UniqueConstraint("store_id", "event_key", name="uq_simulated_events_store_key"),
    )
    op.create_index(
        "ix_simulated_events_store_status_sched",
        "simulated_events",
        ["store_id", "status", "scheduled_at"],
    )

    # Runtime grants for app_runtime
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON "
        "pos_transactions, pos_transaction_items, sales_targets, "
        "suppliers, purchase_requisitions, purchase_orders, "
        "inventory_balances, employee_shifts, employee_availability, "
        "shift_coverage_requirements, operational_tasks, customer_complaints, "
        "service_tickets, simulated_clocks, simulated_events "
        "TO app_runtime;"
    )
    op.execute("GRANT SELECT, INSERT ON stock_movements TO app_runtime;")


def downgrade() -> None:
    op.drop_index("ix_simulated_events_store_status_sched", table_name="simulated_events")
    op.drop_table("simulated_events")
    op.drop_table("simulated_clocks")
    op.drop_table("service_tickets")
    op.drop_table("customer_complaints")
    op.drop_table("operational_tasks")
    op.drop_table("shift_coverage_requirements")
    op.drop_table("employee_availability")
    op.drop_index("ix_employee_shifts_store_date", table_name="employee_shifts")
    op.drop_table("employee_shifts")
    op.drop_index("ix_stock_movements_store_sku_occurred", table_name="stock_movements")
    op.drop_table("stock_movements")
    op.drop_table("inventory_balances")
    op.drop_table("purchase_orders")
    op.drop_table("purchase_requisitions")
    op.drop_table("suppliers")
    op.drop_table("sales_targets")
    op.drop_index("ix_pos_items_store_sku", table_name="pos_transaction_items")
    op.drop_index("ix_pos_items_transaction_id", table_name="pos_transaction_items")
    op.drop_table("pos_transaction_items")
    op.drop_index("ix_pos_transactions_store_occurred", table_name="pos_transactions")
    op.drop_table("pos_transactions")
    op.drop_constraint("uq_employees_store_id", "employees", type_="unique")

