export interface PlannerCapabilityItem {
  definition_id: string;
  version_id: string;
  capability_key: string;
  name: string;
  description: string | null;
  is_untrusted_description: boolean;
  capability_source: string;
  department: string;
  category: string;
  rw_classification: string;
  risk_level: string;
  autonomy_eligibility: string;
  scope_support: string;
  idempotency_mode: string;
  verification_mode: string;
  input_schema_json: {
    type?: string;
    required?: string[];
    properties?: Record<string, { type?: string; description?: string }>;
    additionalProperties?: boolean;
  };
  output_schema_json: Record<string, unknown> | null;
  health_status: string;
  spec_hash: string;
}

export interface WorkflowStepSpec {
  step_key: string;
  step_type: "capability" | "condition";
  capability_key?: string;
  depends_on: string[];
  when?: string | Record<string, unknown>;
  condition?: string | Record<string, unknown>;
  input_mapping?: Record<string, unknown>;
  retry_policy?: {
    max_retries?: number;
    backoff_seconds?: number;
  };
  on_failure?: "fail_fast" | "continue_on_error" | "fallback";
  fallback_step_key?: string;
}

export interface WorkflowDefinitionRead {
  id: string;
  organization_id: string | null;
  store_id: string | null;
  workflow_key: string;
  version_number: number;
  activity_version_id: string | null;
  status: "draft" | "published" | "disabled" | "archived";
  schema_version: number;
  steps_spec_json: WorkflowStepSpec[];
  retry_policy_json: Record<string, unknown>;
  max_parallel_steps: number;
  spec_hash: string;
  created_by_user_id: string | null;
  published_by_user_id: string | null;
  published_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkflowValidationResult {
  is_valid: boolean;
  topological_order: string[];
  max_depth: number;
  errors: string[];
  warnings: string[];
  resolved_capabilities: Record<string, string>;
}

export interface NLDraftResponse {
  workflow_key: string;
  summary: string;
  steps_spec_json: WorkflowStepSpec[];
  step_explanations: Record<string, string>;
  validation: WorkflowValidationResult;
  saved_draft: WorkflowDefinitionRead | null;
}

export const SUPPORTED_BUSINESS_EVENTS = [
  "monitoring.finding.created",
  "inventory.below_reorder",
  "erp.purchase_order.overdue",
  "pos.sales_shortfall",
  "hr.shift_coverage_gap",
  "simulation.event_replayed",
] as const;

export type TriggerType = "manual" | "schedule" | "business_event";
export type ClockMode = "simulated" | "wall_utc";

export interface WorkflowTriggerRead {
  id: string;
  organization_id: string;
  store_id: string | null;
  activity_definition_id: string;
  workflow_definition_id: string | null;
  trigger_type: TriggerType;
  is_enabled: boolean;
  schedule_cron: string | null;
  schedule_clock_mode: ClockMode;
  event_type: string | null;
  event_filter_json: Record<string, unknown>;
  default_input_json: Record<string, unknown>;
  cooldown_seconds: number;
  last_fired_at: string | null;
  next_fire_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkflowExecutionRead {
  id: string;
  organization_id: string;
  store_id: string;
  activity_definition_id: string | null;
  activity_version_id: string | null;
  workflow_definition_id: string;
  workflow_trigger_id: string | null;
  trigger_type: string;
  triggered_by_user_id: string | null;
  idempotency_key: string;
  concurrency_key: string | null;
  status: string;
  input_context_json: Record<string, unknown>;
  output_result_json: Record<string, unknown> | null;
  error_code: string | null;
  error_summary: string | null;
  triggered_at_sim_time: string;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

