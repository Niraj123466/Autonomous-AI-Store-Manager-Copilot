import { apiRequest } from "./client";
import type {
  ClockMode,
  NLDraftResponse,
  PlannerCapabilityItem,
  TriggerType,
  WorkflowDefinitionRead,
  WorkflowExecutionRead,
  WorkflowStepSpec,
  WorkflowTriggerRead,
  WorkflowValidationResult,
} from "../types/workflow";

export async function listWorkflowCapabilities(
  storeId?: string | null,
  department?: string | null,
): Promise<PlannerCapabilityItem[]> {
  const params = new URLSearchParams();
  if (storeId) params.set("store_id", storeId);
  if (department) params.set("department", department);
  const qs = params.toString();
  return apiRequest<PlannerCapabilityItem[]>(
    `/api/v1/workflows/capabilities${qs ? `?${qs}` : ""}`,
  );
}

export async function listWorkflows(storeId?: string | null): Promise<WorkflowDefinitionRead[]> {
  const params = new URLSearchParams();
  if (storeId) params.set("store_id", storeId);
  const qs = params.toString();
  return apiRequest<WorkflowDefinitionRead[]>(`/api/v1/workflows${qs ? `?${qs}` : ""}`);
}

export async function createWorkflowDraft(payload: {
  workflow_key: string;
  steps_spec_json: WorkflowStepSpec[];
  max_parallel_steps?: number;
  store_id?: string | null;
}): Promise<WorkflowDefinitionRead> {
  return apiRequest<WorkflowDefinitionRead>("/api/v1/workflows", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function validateWorkflow(workflowId: string): Promise<WorkflowValidationResult> {
  return apiRequest<WorkflowValidationResult>(`/api/v1/workflows/${workflowId}/validate`, {
    method: "POST",
  });
}

export async function publishWorkflow(workflowId: string): Promise<WorkflowDefinitionRead> {
  return apiRequest<WorkflowDefinitionRead>(`/api/v1/workflows/${workflowId}/publish`, {
    method: "POST",
  });
}

export async function disableWorkflow(workflowId: string): Promise<WorkflowDefinitionRead> {
  return apiRequest<WorkflowDefinitionRead>(`/api/v1/workflows/${workflowId}/disable`, {
    method: "POST",
  });
}

export async function archiveWorkflow(workflowId: string): Promise<WorkflowDefinitionRead> {
  return apiRequest<WorkflowDefinitionRead>(`/api/v1/workflows/${workflowId}/archive`, {
    method: "POST",
  });
}

export async function generateNlDraft(payload: {
  goal: string;
  store_id?: string | null;
  save_draft?: boolean;
}): Promise<NLDraftResponse> {
  return apiRequest<NLDraftResponse>("/api/v1/activities/nl-draft", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function listWorkflowTriggers(
  storeId?: string | null,
): Promise<WorkflowTriggerRead[]> {
  const params = new URLSearchParams();
  if (storeId) params.set("store_id", storeId);
  const qs = params.toString();
  return apiRequest<WorkflowTriggerRead[]>(`/api/v1/workflows/triggers${qs ? `?${qs}` : ""}`);
}

export async function createWorkflowTrigger(payload: {
  activity_definition_id: string;
  workflow_definition_id?: string | null;
  trigger_type: TriggerType;
  store_id?: string | null;
  is_enabled?: boolean;
  schedule_cron?: string | null;
  schedule_clock_mode?: ClockMode;
  event_type?: string | null;
  event_filter_json?: Record<string, unknown>;
  cooldown_seconds?: number;
}): Promise<WorkflowTriggerRead> {
  return apiRequest<WorkflowTriggerRead>("/api/v1/workflows/triggers", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateWorkflowTrigger(
  triggerId: string,
  payload: {
    schedule_cron?: string | null;
    cooldown_seconds?: number;
    event_filter_json?: Record<string, unknown>;
  },
): Promise<WorkflowTriggerRead> {
  return apiRequest<WorkflowTriggerRead>(`/api/v1/workflows/triggers/${triggerId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function enableWorkflowTrigger(triggerId: string): Promise<WorkflowTriggerRead> {
  return apiRequest<WorkflowTriggerRead>(`/api/v1/workflows/triggers/${triggerId}/enable`, {
    method: "POST",
  });
}

export async function disableWorkflowTrigger(triggerId: string): Promise<WorkflowTriggerRead> {
  return apiRequest<WorkflowTriggerRead>(`/api/v1/workflows/triggers/${triggerId}/disable`, {
    method: "POST",
  });
}

export async function listWorkflowExecutions(
  storeId?: string | null,
): Promise<WorkflowExecutionRead[]> {
  const params = new URLSearchParams();
  if (storeId) params.set("store_id", storeId);
  const qs = params.toString();
  return apiRequest<WorkflowExecutionRead[]>(
    `/api/v1/workflows/executions${qs ? `?${qs}` : ""}`,
  );
}
