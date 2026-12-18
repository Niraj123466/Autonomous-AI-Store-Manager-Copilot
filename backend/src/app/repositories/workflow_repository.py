"""Flush-only repository for Phase 3 Workflow Engine & Generated Artifacts."""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.workflow import (
    GeneratedArtifact,
    WorkflowDefinition,
    WorkflowExecution,
    WorkflowExecutionStep,
    WorkflowTrigger,
)


class WorkflowRepository:
    """Data access layer for workflow definitions, triggers, executions, steps, and artifacts."""

    def __init__(self, db: Session) -> None:
        self.db = db

    # --- WorkflowDefinition ---
    def create_definition(self, definition: WorkflowDefinition) -> WorkflowDefinition:
        self.db.add(definition)
        self.db.flush()
        return definition

    def get_definition_by_id(self, definition_id: uuid.UUID) -> WorkflowDefinition | None:
        return self.db.get(WorkflowDefinition, definition_id)

    def get_definition_by_scope_key_version(
        self,
        *,
        organization_id: uuid.UUID | None,
        store_id: uuid.UUID | None,
        workflow_key: str,
        version_number: int,
    ) -> WorkflowDefinition | None:
        stmt = select(WorkflowDefinition).where(
            WorkflowDefinition.workflow_key == workflow_key,
            WorkflowDefinition.version_number == version_number,
        )
        if organization_id is None:
            stmt = stmt.where(WorkflowDefinition.organization_id.is_(None))
        else:
            stmt = stmt.where(WorkflowDefinition.organization_id == organization_id)

        if store_id is None:
            stmt = stmt.where(WorkflowDefinition.store_id.is_(None))
        else:
            stmt = stmt.where(WorkflowDefinition.store_id == store_id)

        return self.db.execute(stmt).scalar_one_or_none()

    def list_definitions(
        self,
        *,
        organization_id: uuid.UUID | None = None,
        store_id: uuid.UUID | None = None,
        workflow_key: str | None = None,
        status: str | None = None,
    ) -> list[WorkflowDefinition]:
        stmt = select(WorkflowDefinition)
        if organization_id is not None:
            stmt = stmt.where(WorkflowDefinition.organization_id == organization_id)
        if store_id is not None:
            stmt = stmt.where(WorkflowDefinition.store_id == store_id)
        if workflow_key is not None:
            stmt = stmt.where(WorkflowDefinition.workflow_key == workflow_key)
        if status is not None:
            stmt = stmt.where(WorkflowDefinition.status == status)
        stmt = stmt.order_by(
            WorkflowDefinition.workflow_key,
            WorkflowDefinition.version_number.desc(),
        )
        return list(self.db.execute(stmt).scalars().all())

    # --- WorkflowTrigger ---
    def create_trigger(self, trigger: WorkflowTrigger) -> WorkflowTrigger:
        self.db.add(trigger)
        self.db.flush()
        return trigger

    def get_trigger_by_id(self, trigger_id: uuid.UUID) -> WorkflowTrigger | None:
        return self.db.get(WorkflowTrigger, trigger_id)

    def list_triggers(
        self,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None = None,
        activity_definition_id: uuid.UUID | None = None,
        enabled_only: bool = False,
    ) -> list[WorkflowTrigger]:
        stmt = select(WorkflowTrigger).where(WorkflowTrigger.organization_id == organization_id)
        if store_id is not None:
            stmt = stmt.where(WorkflowTrigger.store_id == store_id)
        if activity_definition_id is not None:
            stmt = stmt.where(WorkflowTrigger.activity_definition_id == activity_definition_id)
        if enabled_only:
            stmt = stmt.where(WorkflowTrigger.is_enabled.is_(True))
        stmt = stmt.order_by(WorkflowTrigger.created_at.desc())
        return list(self.db.execute(stmt).scalars().all())

    # --- WorkflowExecution ---
    def create_execution(self, execution: WorkflowExecution) -> WorkflowExecution:
        self.db.add(execution)
        self.db.flush()
        return execution

    def get_execution_by_id(self, execution_id: uuid.UUID) -> WorkflowExecution | None:
        return self.db.get(WorkflowExecution, execution_id)

    def get_execution_by_idempotency(
        self,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
        idempotency_key: str,
    ) -> WorkflowExecution | None:
        stmt = select(WorkflowExecution).where(
            WorkflowExecution.organization_id == organization_id,
            WorkflowExecution.store_id == store_id,
            WorkflowExecution.idempotency_key == idempotency_key,
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def list_executions(
        self,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[WorkflowExecution]:
        stmt = select(WorkflowExecution).where(WorkflowExecution.organization_id == organization_id)
        if store_id is not None:
            stmt = stmt.where(WorkflowExecution.store_id == store_id)
        if status is not None:
            stmt = stmt.where(WorkflowExecution.status == status)
        stmt = (
            stmt.order_by(WorkflowExecution.created_at.desc())
            .limit(max(1, min(limit, 200)))
            .offset(max(0, offset))
        )
        return list(self.db.execute(stmt).scalars().all())

    # --- WorkflowExecutionStep ---
    def create_step(self, step: WorkflowExecutionStep) -> WorkflowExecutionStep:
        self.db.add(step)
        self.db.flush()
        return step

    def get_step_by_id(self, step_id: uuid.UUID) -> WorkflowExecutionStep | None:
        return self.db.get(WorkflowExecutionStep, step_id)

    def list_steps_for_execution(
        self, workflow_execution_id: uuid.UUID
    ) -> list[WorkflowExecutionStep]:
        stmt = (
            select(WorkflowExecutionStep)
            .where(WorkflowExecutionStep.workflow_execution_id == workflow_execution_id)
            .order_by(WorkflowExecutionStep.created_at.asc(), WorkflowExecutionStep.step_key.asc())
        )
        return list(self.db.execute(stmt).scalars().all())

    # --- GeneratedArtifact ---
    def create_artifact(self, artifact: GeneratedArtifact) -> GeneratedArtifact:
        self.db.add(artifact)
        self.db.flush()
        return artifact

    def get_artifact_by_id(self, artifact_id: uuid.UUID) -> GeneratedArtifact | None:
        return self.db.get(GeneratedArtifact, artifact_id)

    def list_artifacts(
        self,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None = None,
        source_type: str | None = None,
        source_id: uuid.UUID | None = None,
        now: datetime | None = None,
    ) -> list[GeneratedArtifact]:
        stmt = select(GeneratedArtifact).where(GeneratedArtifact.organization_id == organization_id)
        if store_id is not None:
            stmt = stmt.where(GeneratedArtifact.store_id == store_id)
        if source_type is not None:
            stmt = stmt.where(GeneratedArtifact.source_type == source_type)
        if source_id is not None:
            stmt = stmt.where(GeneratedArtifact.source_id == source_id)
        if now is not None:
            stmt = stmt.where(
                (GeneratedArtifact.expires_at.is_(None)) | (GeneratedArtifact.expires_at > now)
            )
        stmt = stmt.order_by(GeneratedArtifact.created_at.desc())
        return list(self.db.execute(stmt).scalars().all())
