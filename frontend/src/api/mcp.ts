import type {
  MCPConfigSyncResponse,
  MCPServerCreate,
  MCPServerRead,
  MCPToolRead,
} from "../types/api";
import { apiRequest } from "./client";

export async function listServers(): Promise<MCPServerRead[]> {
  return apiRequest<MCPServerRead[]>("/api/v1/mcp/servers");
}

export async function createServer(payload: MCPServerCreate): Promise<MCPServerRead> {
  return apiRequest<MCPServerRead>("/api/v1/mcp/servers", {
    method: "POST",
    body: payload,
  });
}

export async function deleteServer(serverId: string): Promise<void> {
  await apiRequest(`/api/v1/mcp/servers/${serverId}`, { method: "DELETE" });
}

export async function validateServer(serverId: string): Promise<unknown> {
  return apiRequest(`/api/v1/mcp/servers/${serverId}/validate`, { method: "POST", body: {} });
}

export async function discoverTools(serverId: string): Promise<unknown> {
  return apiRequest(`/api/v1/mcp/servers/${serverId}/discover`, { method: "POST", body: {} });
}

export async function syncConfig(): Promise<MCPConfigSyncResponse> {
  return apiRequest<MCPConfigSyncResponse>("/api/v1/mcp/config/sync", {
    method: "POST",
    body: {},
  });
}

export async function listTools(serverId?: string): Promise<MCPToolRead[]> {
  const qs = serverId ? `?server_id=${encodeURIComponent(serverId)}` : "";
  return apiRequest<MCPToolRead[]>(`/api/v1/mcp/tools${qs}`);
}

export async function approveTool(
  toolId: string,
  payload: {
    action_policy: {
      allowed_roles: ("Administrator" | "Manager")[];
      require_confirmation: boolean;
      notes?: string;
    };
    effective_classification?: "read_only" | "write";
    classification_reason?: string;
  }
): Promise<MCPToolRead> {
  return apiRequest<MCPToolRead>(`/api/v1/mcp/tools/${toolId}/approve`, {
    method: "POST",
    body: payload,
  });
}

export async function rejectTool(toolId: string, reason: string): Promise<MCPToolRead> {
  return apiRequest<MCPToolRead>(`/api/v1/mcp/tools/${toolId}/reject`, {
    method: "POST",
    body: { reason },
  });
}

export async function overrideClassification(
  toolId: string,
  effectiveClassification: "read_only" | "write",
  reason: string
): Promise<MCPToolRead> {
  return apiRequest<MCPToolRead>(`/api/v1/mcp/tools/${toolId}/classification`, {
    method: "PATCH",
    body: { effective_classification: effectiveClassification, reason },
  });
}

export async function activateTool(toolId: string): Promise<MCPToolRead> {
  return apiRequest<MCPToolRead>(`/api/v1/mcp/tools/${toolId}/activate`, {
    method: "POST",
    body: {},
  });
}

export async function deactivateTool(toolId: string): Promise<MCPToolRead> {
  return apiRequest<MCPToolRead>(`/api/v1/mcp/tools/${toolId}/deactivate`, {
    method: "POST",
    body: {},
  });
}

