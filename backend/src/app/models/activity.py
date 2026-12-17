"""Dynamic ActivityDefinition and ActivityVersion ORM models."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

_DEPARTMENT_CHECK = (
    "department IN ("
    "'sales_revenue', 'inventory', 'warehouse_supply_chain', 'procurement_suppliers', "
    "'employee_hr', 'expiry_waste', 'pricing_promotions', 'finance_profitability', "
    "'store_operations', 'risk_anomaly', 'reporting_bi', 'custom'"
    ")"
)


class ActivityDefinition(Base):
    """Logical identity and scope of a business activity (global template or tenant/store)."""

    __tablename__ = "activity_definitions"
    __table_args__ = (
        CheckConstraint(
            "organization_id IS NOT NULL OR store_id IS NULL",
            name="ck_activity_defs_global_null_store",
        ),
        CheckConstraint(_DEPARTMENT_CHECK, name="ck_activity_defs_department"),
        CheckConstraint(
            "activity_kind IN ('monitoring', 'autonomous', 'reporting', 'hybrid')",
            name="ck_activity_defs_kind",
        ),
        CheckConstraint(
            "creation_source IN ('system_seed', 'visual_builder', 'natural_language', 'api')",
            name="ck_activity_defs_source",
        ),
        CheckConstraint(
            "status IN ('draft', 'published', 'disabled', 'archived')",
            name="ck_activity_defs_status",
        ),
        ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_activity_defs_org_store",
        ),
        UniqueConstraint("id", "organization_id", "store_id", name="uq_activity_defs_id_org_store"),
        Index(
            "ix_activity_defs_org_store_status",
            "organization_id",
            "store_id",
            "status",
            "department",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=True,
    )
    store_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    activity_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    department: Mapped[str] = mapped_column(String(64), nullable=False)
    activity_kind: Mapped[str] = mapped_column(String(24), nullable=False)
    creation_source: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default=text("'draft'"))
    active_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "activity_versions.id",
            ondelete="SET NULL",
            name="fk_activity_defs_active_version",
            use_alter=True,
        ),
        nullable=True,
    )
    legacy_code: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ActivityVersion(Base):
    """Immutable versioned snapshot of an activity specification."""

    __tablename__ = "activity_versions"
    __table_args__ = (
        CheckConstraint(
            "organization_id IS NOT NULL OR store_id IS NULL",
            name="ck_activity_vers_global_null_store",
        ),
        CheckConstraint("version_number >= 1", name="ck_activity_vers_number_pos"),
        CheckConstraint(
            "version_status IN ('draft', 'published')",
            name="ck_activity_vers_status",
        ),
        CheckConstraint(
            "autonomy_tier IN ('read_only', 'auto_execute', 'confirm_required', "
            "'h_approval_required')",
            name="ck_activity_vers_autonomy_tier",
        ),
        ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_activity_vers_org_store",
        ),
        UniqueConstraint(
            "activity_definition_id",
            "version_number",
            name="uq_activity_versions_def_num",
        ),
        Index("ix_activity_versions_def_status", "activity_definition_id", "version_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=True,
    )
    store_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    activity_definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("activity_definitions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    version_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'draft'")
    )
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    autonomy_tier: Mapped[str] = mapped_column(String(24), nullable=False)
    spec_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    spec_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    change_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

