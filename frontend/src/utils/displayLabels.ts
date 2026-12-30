const STATUS_LABELS: Record<string, string> = {
  active: "Active",
  inactive: "Inactive",
  paused: "Paused",
  healthy: "Healthy",
  degraded: "Needs attention",
  unreachable: "Unavailable",
  pending: "Pending",
  pending_confirmation: "Awaiting confirmation",
  pending_approval: "Awaiting approval",
  awaiting_h_approval: "Awaiting manager approval",
  awaiting_task_completion: "Waiting on task",
  reconciliation_required: "Needs verification",
  not_started: "Not started",
  in_progress: "In progress",
  queued: "Waiting",
  executing: "Running",
  approved: "Approved",
  rejected: "Rejected",
  completed: "Completed",
  resolved: "Resolved",
  dismissed: "Dismissed",
  acknowledged: "Acknowledged",
  open: "Open",
  failed: "Failed",
  failure: "Failed",
  expired: "Expired",
  blocked: "Paused by rule",
  success: "Success",
  ok: "OK",
  critical: "Critical",
  high: "High",
  medium: "Medium",
  low: "Low",
  read_only: "Read only",
  draft: "Draft",
  validated: "Checked",
  published: "Active",
  disabled: "Turned off",
  archived: "Archived",
};

const ACTIVITY_LABELS: Record<string, string> = {
  "AUT-11": "Automatic Restock Check",
  "AUT-12": "Purchase Request",
  "AUT-13": "Stock Transfer",
  "AUT-22": "Issue Request",
  "AUT-30": "Overdue Task Follow-up",
  "MON-01": "Sales Check",
  "MON-05": "Stock Level Check",
  "MON-07": "Delivery & Supply Check",
  "MON-09": "Staff Coverage Check",
  "MON-10": "Priority Review",
};

const SOURCE_TYPE_LABELS: Record<string, string> = {
  finding: "Store Issue",
  monitoring_finding: "Store Issue",
  task: "Overdue Task",
  overdue_task: "Overdue Task",
  ticket: "Maintenance Request",
  service_ticket: "Maintenance Request",
};

const CHANNEL_LABELS: Record<string, string> = {
  autonomous_execution: "Automatic Handling",
  copilot: "AI Copilot",
  copilot_chat: "AI Copilot",
  manual: "Manual",
  monitoring: "Store Monitoring",
};

const VISIBILITY_SCOPE_LABELS: Record<string, string> = {
  store_policy_permitted: "Store access",
  admin_only: "Admin only",
  organization: "All stores",
};

export function formatStatusLabel(value: string): string {
  const key = value.toLowerCase().trim();
  if (STATUS_LABELS[key]) return STATUS_LABELS[key];
  return value.replace(/_/g, " ");
}

export function formatActivityLabel(code?: string | null): string {
  if (!code) return "Store action";
  return ACTIVITY_LABELS[code] ?? code;
}

export function formatSourceType(sourceType: string): string {
  const key = sourceType.toLowerCase().trim();
  return SOURCE_TYPE_LABELS[key] ?? sourceType.replace(/_/g, " ");
}

export function formatChannel(channel: string): string {
  const key = channel.toLowerCase().trim();
  return CHANNEL_LABELS[key] ?? channel.replace(/_/g, " ");
}

export function formatVisibilityScope(scope: string): string {
  const key = scope.toLowerCase().trim();
  return VISIBILITY_SCOPE_LABELS[key] ?? scope.replace(/_/g, " ");
}

export function formatTargetType(targetType: string): string {
  const map: Record<string, string> = {
    purchase_requisition: "Purchase Request",
    transfer_request: "Stock Transfer",
    service_ticket: "Maintenance Request",
    task: "Store Task",
  };
  const key = targetType.toLowerCase().trim();
  return map[key] ?? targetType.replace(/_/g, " ");
}

export function formatClassification(classification: string): string {
  if (classification === "A") return "Automatic";
  if (classification === "H") return "Needs Approval";
  return classification;
}

export function formatDateTime(raw?: string | null, timeZone?: string): string {
  if (!raw) return "—";
  const parsed = new Date(raw);
  if (Number.isNaN(parsed.getTime())) return raw;
  return parsed.toLocaleString("en-US", timeZone ? { timeZone } : undefined);
}

const TOOL_LABELS: Record<string, string> = {
  "sim.aut_11.replenish_shelf": "Restock Shelves",
  "sim.aut_12.create_requisition": "Create Purchase Request",
  "sim.aut_13.create_transfer_request": "Request Stock Transfer",
  "sim.aut_22.create_ticket": "Create Store Issue Follow-up",
  "sim.aut_30.escalate_task": "Escalate Overdue Task",
};

export function formatToolLabel(toolIdentifier?: string | null): string {
  if (!toolIdentifier) return "Store Action";
  return TOOL_LABELS[toolIdentifier] ?? "Store Action";
}

const EXECUTION_REASON_LABELS: Record<string, string> = {
  escalation_cooldown_active:
    "A reminder was recently sent. Another reminder is not due yet.",
  reminder_cooldown_active:
    "A reminder was recently sent. Waiting before sending another.",
  overdue_past_escalation_sla: "This task has passed its follow-up deadline.",
  overdue_past_reminder_sla: "This task is overdue and needs a reminder.",
  within_grace_period: "Still within the allowed time window.",
  max_escalation_level_reached: "Maximum number of escalations already sent.",
  missing_assignee: "No active staff member is assigned to this task.",
  cooldown_active: "Restocked recently. Waiting before creating another restock task.",
  no_eligible_active_employee: "No active employee is available to assign this task.",
  shelf_below_threshold_backroom_available:
    "Shelf stock is low and backroom stock is available.",
  insufficient_backroom_or_shelf_ok:
    "Shelf stock is sufficient or backroom stock is too low.",
  single_warehouse_only: "Only one storage location is available.",
  no_feasible_surplus_transfer: "No storage location has extra stock to transfer.",
  no_distinct_surplus_warehouse: "No other storage location has extra stock.",
  surplus_below_min_transfer_qty:
    "Extra stock is below the minimum transfer quantity.",
  local_shortage_with_warehouse_surplus:
    "Local shortage can be covered by another storage location.",
  deferred_to_active_aut_13:
    "Waiting for an active stock transfer before ordering more.",
  total_stock_above_reorder: "Total stock is still above the reorder level.",
};

export function formatExecutionReason(reason?: string | null): string {
  if (!reason) return "";
  return EXECUTION_REASON_LABELS[reason.trim()] ?? reason;
}

const QUEUE_LABELS: Record<string, string> = {
  customer_service: "Customer Service",
  customer_complaints: "Customer Complaints",
  store_operations: "Store Operations",
  maintenance: "Maintenance",
};

export function formatQueueLabel(queue?: string | null): string {
  if (!queue) return "—";
  const key = queue.toLowerCase().trim();
  return QUEUE_LABELS[key] ?? queue.replace(/_/g, " ");
}

const COMPLAINT_CATEGORY_LABELS: Record<string, string> = {
  product_quality: "Customer reported a product-quality problem.",
  checkout_wait: "Customer reported a long checkout wait.",
  service: "Customer reported a service problem.",
  pricing: "Customer reported a pricing problem.",
  availability: "Customer reported an availability problem.",
};

export function formatComplaintTitle(title: string): string {
  const match = title.match(/^Complaint \[([a-z_]+)\]:\s*(.+)$/i);
  if (!match) return title;
  const category = match[1].toLowerCase();
  return COMPLAINT_CATEGORY_LABELS[category] ?? title;
}

export function formatTaskRefLabel(ref?: string | null): string | null {
  if (!ref) return null;
  if (ref.startsWith("aut11:")) return "Automatic restock task";
  if (ref.startsWith("aut22:")) return "Store issue follow-up";
  if (ref.startsWith("aut30:")) return "Overdue task follow-up";
  return ref;
}

const NOTIFICATION_TYPE_LABELS: Record<string, string> = {
  escalation: "Escalation",
  reminder: "Reminder",
};

const RECIPIENT_TYPE_LABELS: Record<string, string> = {
  manager: "Manager",
  employee: "Staff Member",
};

export function formatNotificationType(value: string): string {
  const key = value.toLowerCase().trim();
  return NOTIFICATION_TYPE_LABELS[key] ?? value.replace(/_/g, " ");
}

export function formatRecipientType(value: string): string {
  const key = value.toLowerCase().trim();
  return RECIPIENT_TYPE_LABELS[key] ?? value.replace(/_/g, " ");
}

export function formatAlertMessage(message: string): string {
  let result = message;
  result = result.replace(/\bTask aut11:[^\s]+/gi, "Restock task");
  result = result.replace(/\bTask aut22:[^\s]+/gi, "Store issue task");
  result = result.replace(/\bTask aut30:[^\s]+/gi, "Follow-up task");
  result = result.replace(/aut11:[^\s]+/gi, "restock task");
  result = result.replace(/aut22:[^\s]+/gi, "store issue task");
  result = result.replace(/aut30:[^\s]+/gi, "follow-up task");
  result = result.replace(
    /\(overdue_past_escalation_sla\)/gi,
    "(passed its follow-up deadline)"
  );
  result = result.replace(
    /\(overdue_past_reminder_sla\)/gi,
    "(overdue for reminder)"
  );
  result = result.replace(/\(missing_assignee\)/gi, "(no staff member assigned)");
  return result;
}

const CAPABILITY_DESCRIPTIONS: Record<string, string> = {
  "internal.pos.get_daily_summary":
    "View daily store sales and compare against the target.",
  "internal.wms.list_inventory":
    "Check shelf and backroom stock levels for low-stock items.",
  "internal.erp.list_purchase_orders":
    "Review open and overdue supplier orders.",
  "internal.hr.get_coverage_report":
    "Check staff shift schedules for understaffed periods.",
  "internal.monitoring.rank_unresolved_issues":
    "Order open store issues, overdue tasks, and requests by urgency.",
  "internal.wms.replenish_shelf":
    "Move available stock from the backroom to the shelf.",
  "internal.erp.create_purchase_order":
    "Create a supplier purchase order (requires manager approval).",
  "internal.wms.transfer_stock":
    "Transfer stock between storage locations (requires manager approval).",
  "internal.task_desk.create_ticket":
    "Create a store issue or customer follow-up request.",
  "internal.task_desk.escalate_task":
    "Escalate an overdue store task and alert the manager.",
  "analytics.query.execute": "Run a read-only report query on store data.",
  "platform.h_approval.request":
    "Send a high-impact or financial action for manager approval.",
};

const DEPARTMENT_LABELS: Record<string, string> = {
  sales_revenue: "Sales",
  inventory: "Inventory",
  warehouse_supply_chain: "Storage & Transfers",
  procurement_suppliers: "Purchasing",
  employee_hr: "Staffing",
  expiry_waste: "Expiry & Waste",
  pricing_promotions: "Pricing & Promotions",
  finance_profitability: "Finance",
  store_operations: "Store Operations",
  risk_anomaly: "Issue Monitoring",
  reporting_bi: "Reports",
  custom: "Custom",
};

export function formatCapabilityDescription(
  capabilityKey: string,
  fallbackDescription?: string | null
): string {
  return CAPABILITY_DESCRIPTIONS[capabilityKey] ?? fallbackDescription ?? "";
}

export function formatDepartmentLabel(department: string): string {
  const key = department.toLowerCase().trim();
  return DEPARTMENT_LABELS[key] ?? department.replace(/_/g, " ");
}

export function formatRiskLabel(riskLevel: string): string {
  const key = riskLevel.toLowerCase().trim();
  if (key === "low") return "Low risk";
  if (key === "medium") return "Medium risk";
  if (key === "high") return "High risk";
  return riskLevel;
}

const AUDIT_EVENT_LABELS: Record<string, string> = {
  "auth.login_success": "User signed in",
  "auth.login_failed": "Sign-in attempt failed",
  "auth.refresh_failed": "Session refresh failed",
  "auth.refresh_replay_detected": "Security alert: reused session blocked",
  "auth.scheduled_token_denied": "Scheduled access denied",
  "authz.denied": "Access denied",
  "admin.user_created": "Manager account created",
  "monitoring.run_executed": "Store monitoring completed",
  "monitoring.run_skipped_paused": "Store monitoring skipped (paused)",
  "monitoring.finding.created": "New store issue detected",
  "monitoring.paused": "Store monitoring paused",
  "monitoring.resumed": "Store monitoring resumed",
  "monitoring.policy_updated": "Monitoring settings updated",
  "copilot.turn": "Manager interacted with AI Copilot",
  "copilot.tool_call": "AI Copilot checked store data",
  "copilot.proposal": "AI Copilot proposed an action",
  "copilot.confirmation": "Proposed action confirmed",
  "copilot.rejection": "Proposed action rejected",
  "copilot.reconciliation": "Action outcome checked",
  "copilot.conversation.created": "Copilot conversation started",
  "copilot.conversation.deleted": "Copilot conversation deleted",
  "copilot.guardrail_blocked": "Copilot blocked an unsafe request",
  "copilot.h_approval.created": "Approval request submitted",
  "copilot.h_approval.approved": "Manager approved an action",
  "copilot.h_approval.rejected": "Manager rejected an action",
  "copilot.h_approval.executed": "Approved action completed",
  "autonomous.aut_11.task_assigned": "Restock task assigned automatically",
  "autonomous.execution_paused": "Automatic task handling paused",
  "autonomous.execution_resumed": "Automatic task handling resumed",
  "autonomous.job_reconciled": "Automated task outcome verified",
  "autonomous.policy_updated": "Automatic handling settings updated",
  "autonomous.scan_skipped_paused": "Task check skipped (paused)",
  "desk.ticket_created": "Store issue request created",
  "desk.ticket_updated": "Store issue request updated",
  "desk.task_created": "Store task created",
  "desk.task_updated": "Store task updated",
  "desk.complaint_recorded": "Customer complaint recorded",
  "desk.customer_complaint": "Customer complaint received",
  "desk.notification_sent": "Store alert sent",
  "erp.purchase_order_created": "Purchase order created",
  "erp.requisition_created": "Purchase request created",
  "wms.replenishment_completed": "Shelf restock completed",
  "wms.transfer_request_created": "Stock transfer requested",
  "wms.transfer_completed": "Stock transfer completed",
  "pos.sale": "Sale recorded",
  "workflow.definition.draft_created": "Routine draft saved",
  "workflow.definition.published": "Routine published",
  "workflow.trigger.created": "Routine schedule created",
  "workflow.trigger.enabled": "Routine schedule enabled",
  "workflow.trigger.updated": "Routine schedule updated",
  "workflow.nl_draft.generated": "Routine draft generated",
  "workflow.execution.manual_started": "Routine started manually",
  "workflow.execution.cancelled": "Routine cancelled",
};

export function formatAuditEventLabel(eventType: string): string {
  return AUDIT_EVENT_LABELS[eventType] ?? eventType;
}

