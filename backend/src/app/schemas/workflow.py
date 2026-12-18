"""Pydantic v2 schemas for Phase 3 Workflow Definitions, Triggers & Executions."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class WorkflowDefinitionCreate(BaseModel):
    """Request schema to create a draft workflow definition."""

    workflow_key: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    steps_spec_json: list[dict[str, Any]] = Field(min_length=1, max_length=50)
    retry_policy_json: dict[str, Any] = Field(default_factory=dict)
    max_parallel_steps: int = Field(default=4, ge=1, le=16)
    store_id: uuid.UUID | None = None
    activity_version_id: uuid.UUID | None = None


class WorkflowDefinitionRead(BaseModel):
    """Response schema for WorkflowDefinition."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID | None
    store_id: uuid.UUID | None
    workflow_key: str
    version_number: int
    activity_version_id: uuid.UUID | None
    status: str
    schema_version: int
    steps_spec_json: list[dict[str, Any]]
    retry_policy_json: dict[str, Any]
    max_parallel_steps: int
    spec_hash: str
    created_by_user_id: uuid.UUID | None
    published_by_user_id: uuid.UUID | None
    published_at: datetime | None
    created_at: datetime
    updated_at: datetime


class WorkflowTriggerCreate(BaseModel):
    """Request schema to create a workflow trigger."""

    activity_definition_id: uuid.UUID
    workflow_definition_id: uuid.UUID | None = None
    trigger_type: Literal["manual", "schedule", "business_event"]
    store_id: uuid.UUID | None = None
    is_enabled: bool = True
    schedule_cron: str | None = Field(default=None, max_length=64)
    schedule_clock_mode: Literal["simulated", "wall_utc"] = "simulated"
    event_type: str | None = Field(default=None, max_length=64)
    event_filter_json: dict[str, Any] = Field(default_factory=dict)
    default_input_json: dict[str, Any] = Field(default_factory=dict)
    cooldown_seconds: int = Field(default=300, ge=0)


class WorkflowTriggerUpdate(BaseModel):
    """Request schema to update a workflow trigger."""

    workflow_definition_id: uuid.UUID | None = None
    schedule_cron: str | None = Field(default=None, max_length=64)
    cooldown_seconds: int | None = Field(default=None, ge=0)
    event_filter_json: dict[str, Any] | None = None
    default_input_json: dict[str, Any] | None = None


class WorkflowTriggerRead(BaseModel):
    """Response schema for WorkflowTrigger."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    store_id: uuid.UUID | None
    activity_definition_id: uuid.UUID
    workflow_definition_id: uuid.UUID | None
    trigger_type: str
    is_enabled: bool
    schedule_cron: str | None
    schedule_clock_mode: str
    event_type: str | None
    event_filter_json: dict[str, Any]
    default_input_json: dict[str, Any]
    cooldown_seconds: int
    last_fired_at: datetime | None
    next_fire_at: datetime | None
    created_at: datetime
    updated_at: datetime


class WorkflowManualRunRequest(BaseModel):
    """Request schema to manually trigger a published workflow."""

    store_id: uuid.UUID | None = None
    input_context_json: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = Field(default=None, max_length=128)
    concurrency_key: str | None = Field(default=None, max_length=128)


class WorkflowCancelRequest(BaseModel):
    """Request schema to cancel an active workflow execution."""

    reason: str | None = Field(default=None, max_length=500)


class WorkflowExecutionStepRead(BaseModel):
    """Response schema for WorkflowExecutionStep."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    store_id: uuid.UUID
    workflow_execution_id: uuid.UUID
    step_key: str
    step_type: str
    capability_key: str | None
    capability_version_id: uuid.UUID | None
    policy_evaluation_id: uuid.UUID | None
    h_approval_request_id: uuid.UUID | None
    status: str
    attempt_count: int
    max_retries: int
    next_retry_at: datetime | None
    input_json: dict[str, Any]
    output_json: dict[str, Any] | None
    error_code: str | None
    error_summary: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class WorkflowExecutionRead(BaseModel):
    """Response schema for WorkflowExecution."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    store_id: uuid.UUID
    activity_definition_id: uuid.UUID | None
    activity_version_id: uuid.UUID | None
    workflow_definition_id: uuid.UUID
    workflow_trigger_id: uuid.UUID | None
    trigger_type: str
    triggered_by_user_id: uuid.UUID | None
    idempotency_key: str
    concurrency_key: str | None
    status: str
    input_context_json: dict[str, Any]
    output_result_json: dict[str, Any] | None
    error_code: str | None
    error_summary: str | None
    triggered_at_sim_time: datetime
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class WorkflowExecutionDetailRead(WorkflowExecutionRead):
    """Detailed execution response including ordered step records."""

    steps: list[WorkflowExecutionStepRead] = Field(default_factory=list)


class WorkflowManualRunResponse(BaseModel):
    """Response for manual workflow execution start."""

    execution: WorkflowExecutionRead
    deduplicated: bool

