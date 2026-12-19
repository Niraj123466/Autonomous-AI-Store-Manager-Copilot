export type UserRole = "Administrator" | "Manager";

export interface ApiErrorDetail {
  code: string;
  message: string;
  details?: unknown;
}

export interface ApiErrorEnvelope {
  error?: ApiErrorDetail;
  detail?: ApiErrorDetail | string;
}

export interface UserSummary {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  organization_id: string;
  store_id: string | null;
  is_active: boolean;
}

export interface LoginResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user: UserSummary;
}

export interface RefreshResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface StoreDetail {
  id: string;
  organization_id: string;
  code: string;
  name: string;
  timezone: string;
  is_active: boolean;
}

export interface StoreListResponse {
  items: StoreDetail[];
}

export interface DailySummaryOut {
  sale_date: string;
  gross_sales_amount: string;
  returns_amount: string;
  net_sales_amount: string;
  target_amount: string | null;
  variance: string | null;
  shortfall_pct: string | null;
}

export interface InventoryBalanceOut {
  id: string;
  warehouse_id: string;
  sku_id: string;
  sku_code?: string;
  sku_name?: string;
  backroom_quantity: number;
  shelf_quantity: number;
  reserved_quantity: number;
  on_hand?: number;
  on_hand_quantity?: number;
  available?: number;
  available_quantity?: number;
}

export interface ShiftCoverageOut {
  shift_date: string;
  window_start: string;
  window_end: string;
  role_required: string;
  required_count: number;
  scheduled_count: number;
  shortfall: number;
}

export interface SimClockOut {
  store_id: string;
  current_sim_time: string;
  timezone: string;
}

// Copilot (Feature 004)
export interface ConversationOut {
  id: string;
  organization_id: string;
  store_id: string;
  user_id: string;
  title: string | null;
  language: string;
  status: string;
  retention_expires_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ConversationMessageOut {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  intent?: string | null;
  evidence_json?: {
    tools_used?: string[];
    kpis?: Record<string, unknown>;
    [key: string]: unknown;
  } | null;
  evidence?: {
    tools_used?: string[];
    kpis?: Record<string, unknown>;
    [key: string]: unknown;
  } | null;
  action_proposal_id?: string | null;
  created_at: string;
}

export interface ActionProposalOut {
  id: string;
  conversation_id: string;
  message_id?: string | null;
  proposed_by_user_id: string;
  target_type?: string;
  tool_source?: string;
  tool_identifier: string;
  tool_name?: string;
  validated_arguments_json?: Record<string, unknown>;
  status:
    | "pending_confirmation"
    | "executing"
    | "awaiting_h_approval"
    | "completed"
    | "rejected"
    | "expired"
    | "failed"
    | "reconciliation_required";
  impact_summary: string;
  requires_h_approval: boolean;
  h_approval_request_id?: string | null;
  decision_reason?: string | null;
  expires_at: string;
  verification_evidence_json?: Record<string, unknown> | null;
  created_at: string;
}

export interface ConversationDetailOut {
  conversation: ConversationOut;
  messages: ConversationMessageOut[];
  proposals: ActionProposalOut[];
}

export interface ChatTurnResponse {
  user_message: ConversationMessageOut;
  assistant_message: ConversationMessageOut;
  action_proposal: ActionProposalOut | null;
}

export interface ReconcileProposalResponse {
  proposal_id: string;
  execution_status: string;
  target_reference: string | null;
  verification_outcome: string;
  evidence: Record<string, unknown>;
  manual_resolution_required: boolean;
}

export interface HApprovalRequestOut {
  id: string;
  organization_id: string;
  store_id: string;
  activity_code: string;
  source_channel: string;
  target_type: string;
  target_id: string;
  approval_status: "pending" | "approved" | "rejected" | "expired";
  execution_status:
    | "not_started"
    | "executing"
    | "completed"
    | "blocked"
    | "failed"
    | "reconciliation_required";
  payload_json: Record<string, unknown>;
  decided_by_user_id: string | null;
  decision_reason: string | null;
  decision_evidence_json: Record<string, unknown> | null;
  expires_at: string | null;
  decided_at: string | null;
  executed_at: string | null;
  created_at: string;
}

export interface HApprovalDecisionOut {
  approval: HApprovalRequestOut;
  execution_verified: boolean;
}

// Monitoring (Feature 005)
export interface MonitoringStateOut {
  store_id: string;
  status: "active" | "paused";
  reason: string | null;
  paused_by_user_id: string | null;
  paused_at: string | null;
  resumed_by_user_id: string | null;
  resumed_at: string | null;
  latest_run?: MonitoringRunOut | null;
}

export interface MonitoringRunOut {
  id: string;
  store_id: string;
  trigger_type: string;
  evaluated_at_sim_time: string;
  status: string;
  findings_created: number;
  findings_updated: number;
  findings_resolved: number;
  started_at: string;
  completed_at: string | null;
}

export interface MonitoringFindingOut {
  id: string;
  store_id: string;
  activity_id: string;
  severity: "critical" | "high" | "medium" | "low";
  status: "open" | "acknowledged" | "resolved" | "dismissed";
  title: string;
  summary?: string | null;
  evidence_json: Record<string, unknown>;
  recommended_actions_json: unknown[];
  detected_at_sim_time?: string | null;
  acknowledged_at?: string | null;
  resolved_at?: string | null;
  created_at: string;
}

export interface PrioritizedIssueOut {
  rank: number;
  source_type: string;
  source_id: string;
  activity_id: string | null;
  title: string;
  severity_or_priority: string;
  urgency_score: number;
  impact_score: number;
  composite_priority_score: number;
  due_or_detected_at: string;
}

export interface PrioritizedIssuesResponse {
  store_id: string;
  evaluated_at_sim_time: string;
  total_items: number;
  items: PrioritizedIssueOut[];
}

// Autonomous Execution & Tasks (Feature 006 + Feature 002)
export type AutonomousActivityCode = "AUT-11" | "AUT-12" | "AUT-13" | "AUT-22" | "AUT-30";

export interface AutonomousExecutionStateOut {
  store_id: string;
  organization_id: string;
  status: "active" | "paused";
  reason: string | null;
  paused_by_user_id: string | null;
  paused_at: string | null;
  resumed_by_user_id: string | null;
  resumed_at: string | null;
  updated_at: string;
  queue_counts: Record<string, number>;
}

export interface AutonomousExecutionJobOut {
  id: string;
  store_id: string;
  activity_code: AutonomousActivityCode;
  classification: "A" | "H";
  status: string;
  lifecycle_stage?: string | null;
  h_approval_request_id: string | null;
  linked_task_id: string | null;
  linked_ticket_id: string | null;
  payload_json: Record<string, unknown>;
  verification_evidence_json: Record<string, unknown> | null;
  error_summary: string | null;
  lease_owner: string | null;
  lease_expires_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ExecutionScanResponse {
  store_id: string;
  status: "completed" | "partial_failure" | "skipped_paused";
  jobs_enqueued: number;
  jobs_deduplicated: number;
  jobs_processed: number;
  jobs: AutonomousExecutionJobOut[];
}

export interface OperationalTaskOut {
  id: string;
  store_id: string;
  task_ref?: string | null;
  title: string;
  task_type?: string | null;
  status: string;
  priority: string;
  due_at: string | null;
  escalation_level: number;
  escalated_at: string | null;
  assigned_employee_id: string | null;
}

export interface ServiceTicketOut {
  id: string;
  store_id: string;
  ticket_ref?: string | null;
  title: string;
  status: string;
  priority: string;
  queue?: string | null;
  assigned_queue?: string | null;
  sla_due_at: string | null;
  created_at: string;
}

export interface CustomerComplaintOut {
  id: string;
  store_id: string;
  summary: string;
  severity: string;
  status: string;
  created_at: string;
}

export interface SimulatedNotificationOut {
  id: string;
  store_id: string;
  task_id: string;
  recipient_type: string;
  notification_type: string;
  escalation_level: number;
  message: string;
  sent_at_sim_time: string;
}

// Audit Logs (Feature 001)
export interface AuditLogOut {
  id: string;
  organization_id: string;
  store_id: string | null;
  actor_user_id: string | null;
  actor_role: string | null;
  event_type: string;
  outcome: string;
  visibility_scope: string;
  target_type: string | null;
  target_id: string | null;
  details: Record<string, unknown> | null;
  occurred_at: string;
  created_at?: string;
}

export interface AuditLogListResponse {
  items: AuditLogOut[];
}

// MCP Registry (Feature 003)
export interface MCPAuthSummary {
  auth_type: string;
  secret_mode: string;
  key_version?: string | null;
  env_var_name?: string | null;
  header_name?: string | null;
  has_secret: boolean;
}

export interface MCPServerRead {
  id: string;
  organization_id: string;
  store_id: string | null;
  name: string;
  description: string | null;
  transport_type: "streamable_http";
  endpoint_url: string;
  auth_summary: MCPAuthSummary;
  health_status: "pending" | "healthy" | "degraded" | "unreachable";
  health_message: string | null;
  is_active: boolean;
  last_validated_at: string | null;
  last_discovered_at: string | null;
  created_at: string;
}

export interface MCPServerCreate {
  name: string;
  store_id?: string | null;
  description?: string | null;
  transport_type: "streamable_http";
  endpoint_url: string;
  auth_config: {
    auth_type: "none" | "bearer" | "api_key" | "custom_headers";
    secret_mode: "none" | "encrypted_db" | "env_ref";
    secret_value?: string | null;
    env_var_name?: string | null;
    header_name?: string | null;
  };
  connect_timeout_seconds?: number;
  timeout_seconds?: number;
  max_retries?: number;
}

export interface MCPToolRead {
  id: string;
  server_id: string;
  name: string;
  description: string | null;
  discovered_classification: "read_only" | "write" | "unknown";
  effective_classification: "read_only" | "write";
  validation_status: string;
  approval_status: "pending_approval" | "approved" | "rejected";
  is_active: boolean;
  action_policy_json: Record<string, unknown> | null;
  schema_hash: string | null;
}

export interface MCPConfigSyncResponse {
  created: number;
  updated: number;
  unchanged: number;
  failed: number;
  errors: string[];
}

export interface AdminUserListResponse {
  items: UserSummary[];
}

export interface AdminUserCreateRequest {
  email: string;
  full_name: string;
  password: string;
  store_id: string;
}

export interface AdminUserUpdateRequest {
  full_name?: string;
  store_id?: string;
  is_active?: boolean;
}

