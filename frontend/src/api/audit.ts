import type { AuditLogListResponse } from "../types/api";
import { apiRequest } from "./client";

export async function listAuditLogs(params?: {
  store_id?: string;
  event_type?: string;
  limit?: number;
  offset?: number;
}): Promise<AuditLogListResponse> {
  const qs = new URLSearchParams();
  if (params?.store_id) qs.set("store_id", params.store_id);
  if (params?.event_type) qs.set("event_type", params.event_type);
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest<AuditLogListResponse>(`/api/v1/audit-logs${suffix}`);
}

