"""Flush-only repository for Capability Registry ORM models (Phase 2 Milestone B.1)."""

import uuid

from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.orm import Session

from app.models.capability import CapabilityDefinition, CapabilityHealth, CapabilityVersion


class CapabilityRepository:
    """Data access layer for capability_definitions, capability_versions, and capability_health."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_definition_by_id(self, definition_id: uuid.UUID) -> CapabilityDefinition | None:
        """Fetch a capability definition by primary key."""
        return self.db.get(CapabilityDefinition, definition_id)

    def get_definition_by_scope_key(
        self,
        *,
        organization_id: uuid.UUID | None,
        store_id: uuid.UUID | None,
        capability_key: str,
        include_retired: bool = False,
    ) -> CapabilityDefinition | None:
        """Fetch a capability definition for (organization_id, store_id, capability_key)."""
        stmt = select(CapabilityDefinition).where(
            CapabilityDefinition.capability_key == capability_key
        )
        if organization_id is None:
            stmt = stmt.where(CapabilityDefinition.organization_id.is_(None))
        else:
            stmt = stmt.where(CapabilityDefinition.organization_id == organization_id)

        if store_id is None:
            stmt = stmt.where(CapabilityDefinition.store_id.is_(None))
        else:
            stmt = stmt.where(CapabilityDefinition.store_id == store_id)

        if not include_retired:
            stmt = stmt.where(CapabilityDefinition.lifecycle_status != "retired")

        return self.db.execute(stmt).scalar_one_or_none()

    def get_global_definition_by_key(
        self,
        capability_key: str,
        *,
        include_retired: bool = False,
    ) -> CapabilityDefinition | None:
        """Fetch a platform-global capability definition (organization_id IS NULL)."""
        return self.get_definition_by_scope_key(
            organization_id=None,
            store_id=None,
            capability_key=capability_key,
            include_retired=include_retired,
        )

    def get_definition_by_mcp_tool_id(
        self,
        mcp_tool_id: uuid.UUID,
        *,
        include_retired: bool = False,
    ) -> CapabilityDefinition | None:
        """Fetch a capability definition bound to a specific MCPTool."""
        stmt = select(CapabilityDefinition).where(
            CapabilityDefinition.mcp_tool_id == mcp_tool_id
        )
        if not include_retired:
            stmt = stmt.where(CapabilityDefinition.lifecycle_status != "retired")
        return self.db.execute(stmt).scalar_one_or_none()

    def list_definitions(
        self,
        *,
        organization_id: uuid.UUID | None = None,
        store_id: uuid.UUID | None = None,
        include_global: bool = True,
        department: str | None = None,
        capability_source: str | None = None,
        enabled_only: bool = False,
    ) -> list[CapabilityDefinition]:
        """List capability definitions visible to the given organization/store scope."""
        stmt = select(CapabilityDefinition).where(
            CapabilityDefinition.lifecycle_status != "retired"
        )

        scope_filters: list[ColumnElement[bool]] = []
        if include_global:
            scope_filters.append(CapabilityDefinition.organization_id.is_(None))
        if organization_id is not None:
            if store_id is not None:
                scope_filters.append(
                    and_(
                        CapabilityDefinition.organization_id == organization_id,
                        or_(
                            CapabilityDefinition.store_id.is_(None),
                            CapabilityDefinition.store_id == store_id,
                        ),
                    )
                )
            else:
                scope_filters.append(CapabilityDefinition.organization_id == organization_id)

        if scope_filters:
            stmt = stmt.where(or_(*scope_filters))
        else:
            stmt = stmt.where(CapabilityDefinition.organization_id.is_(None))

        if department is not None:
            stmt = stmt.where(CapabilityDefinition.department == department)
        if capability_source is not None:
            stmt = stmt.where(CapabilityDefinition.capability_source == capability_source)
        if enabled_only:
            stmt = stmt.where(
                CapabilityDefinition.is_enabled.is_(True),
                CapabilityDefinition.lifecycle_status == "enabled",
            )

        stmt = stmt.order_by(CapabilityDefinition.capability_key.asc())
        return list(self.db.execute(stmt).scalars().all())

    def create_definition(self, definition: CapabilityDefinition) -> CapabilityDefinition:
        """Persist a new capability definition (flush only)."""
        self.db.add(definition)
        self.db.flush()
        return definition

    def get_version_by_id(self, version_id: uuid.UUID) -> CapabilityVersion | None:
        """Fetch a capability version by primary key."""
        return self.db.get(CapabilityVersion, version_id)

    def get_latest_version(self, definition_id: uuid.UUID) -> CapabilityVersion | None:
        """Fetch the highest-numbered version for a capability definition."""
        stmt = (
            select(CapabilityVersion)
            .where(CapabilityVersion.capability_definition_id == definition_id)
            .order_by(CapabilityVersion.version_number.desc())
            .limit(1)
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def list_versions(self, definition_id: uuid.UUID) -> list[CapabilityVersion]:
        """List all versions for a capability definition ordered by version_number."""
        stmt = (
            select(CapabilityVersion)
            .where(CapabilityVersion.capability_definition_id == definition_id)
            .order_by(CapabilityVersion.version_number.asc())
        )
        return list(self.db.execute(stmt).scalars().all())

    def create_version(self, version: CapabilityVersion) -> CapabilityVersion:
        """Persist a new capability version (flush only)."""
        self.db.add(version)
        self.db.flush()
        return version

    def get_health(
        self,
        definition_id: uuid.UUID,
        *,
        organization_id: uuid.UUID | None = None,
        store_id: uuid.UUID | None = None,
        for_update: bool = False,
    ) -> CapabilityHealth | None:
        """Fetch health state for a capability definition and scope."""
        stmt = select(CapabilityHealth).where(
            CapabilityHealth.capability_definition_id == definition_id
        )
        if organization_id is None:
            stmt = stmt.where(CapabilityHealth.organization_id.is_(None))
        else:
            stmt = stmt.where(CapabilityHealth.organization_id == organization_id)

        if store_id is None:
            stmt = stmt.where(CapabilityHealth.store_id.is_(None))
        else:
            stmt = stmt.where(CapabilityHealth.store_id == store_id)

        if for_update:
            stmt = stmt.with_for_update()

        return self.db.execute(stmt).scalar_one_or_none()

    def get_or_create_health(
        self,
        definition_id: uuid.UUID,
        *,
        organization_id: uuid.UUID | None = None,
        store_id: uuid.UUID | None = None,
        for_update: bool = False,
    ) -> CapabilityHealth:
        """Fetch or initialize a healthy CapabilityHealth record (flush only)."""
        existing = self.get_health(
            definition_id,
            organization_id=organization_id,
            store_id=store_id,
            for_update=for_update,
        )
        if existing is not None:
            return existing
        health = CapabilityHealth(
            capability_definition_id=definition_id,
            organization_id=organization_id,
            store_id=store_id,
            health_status="healthy",
            consecutive_failures=0,
        )
        self.db.add(health)
        self.db.flush()
        return health
