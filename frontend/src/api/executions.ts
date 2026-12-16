import type {
  AutonomousExecutionJobOut,
  AutonomousExecutionStateOut,
  CustomerComplaintOut,
  ExecutionScanResponse,
  OperationalTaskOut,
  ServiceTicketOut,
  SimulatedNotificationOut,
} from "../types/api";
import { apiRequest } from "./client";

export async function getExecutionState(
  storeId: string
): Promise<AutonomousExecutionStateOut> {
  return apiRequest<AutonomousExecutionStateOut>(
    `/api/v1/stores/${storeId}/executions/state`
  );
}

export async function pauseExecution(
  storeId: string,
  reason?: string
): Promise<AutonomousExecutionStateOut> {
  return apiRequest<AutonomousExecutionStateOut>(
    `/api/v1/stores/${storeId}/executions/pause`,
    {
      method: "POST",
      body: reason ? { reason } : {},
    }
  );
}

export async function resumeExecution(
  storeId: string,
  reason?: string
): Promise<AutonomousExecutionStateOut> {
  return apiRequest<AutonomousExecutionStateOut>(
    `/api/v1/stores/${storeId}/executions/resume`,
    {
      method: "POST",
      body: reason ? { reason } : {},
    }
  );
}

export async function triggerExecutionScan(
  storeId: string
): Promise<ExecutionScanResponse> {
  return apiRequest<ExecutionScanResponse>(`/api/v1/stores/${storeId}/executions/scan`, {
    method: "POST",
    body: {
      activities: ["AUT-11", "AUT-12", "AUT-13", "AUT-22", "AUT-30"],
    },
  });
}

export async function listExecutionJobs(
  storeId: string,
  params?: { status?: string; activity_code?: string; classification?: string }
): Promise<AutonomousExecutionJobOut[]> {
  const qs = new URLSearchParams();
  if (params?.status) qs.set("status", params.status);
  if (params?.activity_code) qs.set("activity_code", params.activity_code);
  if (params?.classification) qs.set("classification", params.classification);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest<AutonomousExecutionJobOut[]>(
    `/api/v1/stores/${storeId}/executions/jobs${suffix}`
  );
}

export async function reconcileExecutionJob(
  storeId: string,
  jobId: string,
  payload: {
    resolution: "confirm_completed" | "mark_failed";
    operator_note: string;
    source_reference_id?: string;
  }
): Promise<AutonomousExecutionJobOut> {
  return apiRequest<AutonomousExecutionJobOut>(
    `/api/v1/stores/${storeId}/executions/jobs/${jobId}/reconcile`,
    { method: "POST", body: payload }
  );
}

export async function listNotifications(
  storeId: string
): Promise<SimulatedNotificationOut[]> {
  return apiRequest<SimulatedNotificationOut[]>(
    `/api/v1/stores/${storeId}/executions/notifications`
  );
}

export async function listTasks(storeId: string): Promise<OperationalTaskOut[]> {
  return apiRequest<OperationalTaskOut[]>(`/api/v1/sim/stores/${storeId}/desk/tasks`);
}

export async function listTickets(storeId: string): Promise<ServiceTicketOut[]> {
  return apiRequest<ServiceTicketOut[]>(`/api/v1/sim/stores/${storeId}/desk/tickets`);
}

export async function listComplaints(storeId: string): Promise<CustomerComplaintOut[]> {
  return apiRequest<CustomerComplaintOut[]>(
    `/api/v1/sim/stores/${storeId}/desk/complaints`
  );
}

