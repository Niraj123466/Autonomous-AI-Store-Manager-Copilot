import type {
  MonitoringFindingOut,
  MonitoringRunOut,
  MonitoringStateOut,
  PrioritizedIssuesResponse,
} from "../types/api";
import { apiRequest } from "./client";

export async function getMonitoringState(storeId: string): Promise<MonitoringStateOut> {
  return apiRequest<MonitoringStateOut>(`/api/v1/stores/${storeId}/monitoring/state`);
}

export async function pauseMonitoring(
  storeId: string,
  reason?: string
): Promise<MonitoringStateOut> {
  return apiRequest<MonitoringStateOut>(`/api/v1/stores/${storeId}/monitoring/pause`, {
    method: "POST",
    body: reason ? { reason } : {},
  });
}

export async function resumeMonitoring(
  storeId: string,
  reason?: string
): Promise<MonitoringStateOut> {
  return apiRequest<MonitoringStateOut>(`/api/v1/stores/${storeId}/monitoring/resume`, {
    method: "POST",
    body: reason ? { reason } : {},
  });
}

export async function listMonitoringRuns(storeId: string): Promise<MonitoringRunOut[]> {
  return apiRequest<MonitoringRunOut[]>(`/api/v1/stores/${storeId}/monitoring/runs`);
}

export async function triggerMonitoringRun(storeId: string): Promise<MonitoringRunOut> {
  return apiRequest<MonitoringRunOut>(`/api/v1/stores/${storeId}/monitoring/runs`, {
    method: "POST",
    body: {},
  });
}

export async function listFindings(
  storeId: string,
  params?: { status?: string; activity_id?: string; severity?: string }
): Promise<MonitoringFindingOut[]> {
  const qs = new URLSearchParams();
  if (params?.status) qs.set("status", params.status);
  if (params?.activity_id) qs.set("activity_id", params.activity_id);
  if (params?.severity) qs.set("severity", params.severity);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest<MonitoringFindingOut[]>(
    `/api/v1/stores/${storeId}/monitoring/findings${suffix}`
  );
}

export async function acknowledgeFinding(
  storeId: string,
  findingId: string,
  note?: string
): Promise<MonitoringFindingOut> {
  return apiRequest<MonitoringFindingOut>(
    `/api/v1/stores/${storeId}/monitoring/findings/${findingId}/acknowledge`,
    { method: "POST", body: note ? { note } : {} }
  );
}

export async function dismissFinding(
  storeId: string,
  findingId: string,
  note?: string
): Promise<MonitoringFindingOut> {
  return apiRequest<MonitoringFindingOut>(
    `/api/v1/stores/${storeId}/monitoring/findings/${findingId}/dismiss`,
    { method: "POST", body: note ? { note } : {} }
  );
}

export async function resolveFinding(
  storeId: string,
  findingId: string,
  note?: string
): Promise<MonitoringFindingOut> {
  return apiRequest<MonitoringFindingOut>(
    `/api/v1/stores/${storeId}/monitoring/findings/${findingId}/resolve`,
    { method: "POST", body: note ? { note } : {} }
  );
}

export async function getPriorities(storeId: string): Promise<PrioritizedIssuesResponse> {
  return apiRequest<PrioritizedIssuesResponse>(
    `/api/v1/stores/${storeId}/monitoring/priorities`
  );
}

