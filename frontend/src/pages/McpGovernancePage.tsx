import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import * as mcpApi from "../api/mcp";
import { ApiError } from "../api/client";
import { EmptyState } from "../components/common/EmptyState";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { StatusBadge } from "../components/common/StatusBadge";

export function McpGovernancePage() {
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [endpointUrl, setEndpointUrl] = useState("");
  const [authType, setAuthType] = useState<"none" | "bearer">("none");
  const [secretValue, setSecretValue] = useState("");
  const [error, setError] = useState<string | null>(null);

  const serversQuery = useQuery({
    queryKey: ["mcp-servers"],
    queryFn: mcpApi.listServers,
  });

  const toolsQuery = useQuery({
    queryKey: ["mcp-tools"],
    queryFn: () => mcpApi.listTools(),
  });

  const createMutation = useMutation({
    mutationFn: () =>
      mcpApi.createServer({
        name: name.trim(),
        transport_type: "streamable_http",
        endpoint_url: endpointUrl.trim(),
        auth_config:
          authType === "none"
            ? { auth_type: "none", secret_mode: "none" }
            : {
                auth_type: "bearer",
                secret_mode: "encrypted_db",
                secret_value: secretValue,
              },
      }),
    onSuccess: () => {
      setName("");
      setEndpointUrl("");
      setSecretValue("");
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Failed to register server."),
  });

  const serverActionMutation = useMutation({
    mutationFn: async ({
      serverId,
      action,
    }: {
      serverId: string;
      action: "validate" | "discover" | "delete";
    }) => {
      if (action === "validate") return mcpApi.validateServer(serverId);
      if (action === "discover") return mcpApi.discoverTools(serverId);
      return mcpApi.deleteServer(serverId);
    },
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
      queryClient.invalidateQueries({ queryKey: ["mcp-tools"] });
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Server action failed."),
  });

  const toolActionMutation = useMutation({
    mutationFn: async ({
      toolId,
      action,
    }: {
      toolId: string;
      action: "approve" | "reject" | "activate" | "deactivate";
    }) => {
      if (action === "approve") {
        return mcpApi.approveTool(toolId, {
          action_policy: { allowed_roles: ["Administrator", "Manager"], require_confirmation: true },
        });
      }
      if (action === "reject") return mcpApi.rejectTool(toolId, "Rejected by Administrator");
      if (action === "activate") return mcpApi.activateTool(toolId);
      return mcpApi.deactivateTool(toolId);
    },
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["mcp-tools"] });
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Tool action failed."),
  });

  const syncMutation = useMutation({
    mutationFn: mcpApi.syncConfig,
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
      queryClient.invalidateQueries({ queryKey: ["mcp-tools"] });
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Failed to sync MCP config."),
  });

  function handleRegister(e: FormEvent) {
    e.preventDefault();
    createMutation.mutate();
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">MCP Server & Tool Governance</h1>
          <p className="text-sm text-slate-500">
            Register Streamable HTTP MCP servers, discover tools, and govern approvals/activation.
          </p>
        </div>

        <button
          type="button"
          disabled={syncMutation.isPending}
          onClick={() => syncMutation.mutate()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Sync Config
        </button>
      </div>

      {error && <ErrorBanner message={error} />}

      {/* Register Server Form */}
      <form
        onSubmit={handleRegister}
        className="grid gap-3 rounded-xl border border-slate-200 bg-white p-5 md:grid-cols-5"
      >
        <input
          type="text"
          required
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Server name"
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
        />
        <input
          type="url"
          required
          value={endpointUrl}
          onChange={(e) => setEndpointUrl(e.target.value)}
          placeholder="https://mcp.example.com/mcp"
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm md:col-span-2"
        />
        <select
          aria-label="Auth type"
          value={authType}
          onChange={(e) => setAuthType(e.target.value as "none" | "bearer")}
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
        >
          <option value="none">No Auth</option>
          <option value="bearer">Bearer Token</option>
        </select>
        <button
          type="submit"
          disabled={createMutation.isPending}
          className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700"
        >
          Register Server
        </button>
        {authType === "bearer" && (
          <input
            type="password"
            required
            value={secretValue}
            onChange={(e) => setSecretValue(e.target.value)}
            placeholder="Bearer secret (write-only)"
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm md:col-span-2"
          />
        )}
      </form>

      {/* Registered Servers */}
      <div className="space-y-3">
        <h2 className="text-base font-semibold text-slate-900">Registered Servers</h2>
        {serversQuery.data?.length ? (
          serversQuery.data.map((srv) => (
            <div
              key={srv.id}
              className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-4"
            >
              <div>
                <div className="flex items-center gap-2">
                  <span className="text-sm font-semibold text-slate-900">{srv.name}</span>
                  <StatusBadge label={srv.health_status} />
                  <StatusBadge label={srv.is_active ? "active" : "inactive"} />
                </div>
                <div className="mt-1 text-xs text-slate-500">
                  {srv.endpoint_url} • Auth: {srv.auth_summary.auth_type} (
                  {srv.auth_summary.secret_mode})
                </div>
              </div>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => serverActionMutation.mutate({ serverId: srv.id, action: "validate" })}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Validate
                </button>
                <button
                  type="button"
                  onClick={() => serverActionMutation.mutate({ serverId: srv.id, action: "discover" })}
                  className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700"
                >
                  Discover Tools
                </button>
                <button
                  type="button"
                  onClick={() => serverActionMutation.mutate({ serverId: srv.id, action: "delete" })}
                  className="rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-50"
                >
                  Remove
                </button>
              </div>
            </div>
          ))
        ) : (
          <EmptyState title="No MCP servers" description="Register a Streamable HTTP MCP server above." />
        )}
      </div>

      {/* Discovered Tools */}
      <div className="space-y-3">
        <h2 className="text-base font-semibold text-slate-900">Discovered Tools</h2>
        {toolsQuery.data?.length ? (
          toolsQuery.data.map((tool) => (
            <div
              key={tool.id}
              className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-4"
            >
              <div>
                <div className="flex items-center gap-2">
                  <span className="text-sm font-semibold text-slate-900">{tool.name}</span>
                  <StatusBadge label={tool.effective_classification} />
                  <StatusBadge label={tool.approval_status} />
                  <StatusBadge label={tool.is_active ? "active" : "inactive"} />
                </div>
                {tool.description && (
                  <p className="mt-1 text-xs text-slate-600">{tool.description}</p>
                )}
              </div>
              <div className="flex gap-2">
                {tool.approval_status === "pending_approval" && (
                  <>
                    <button
                      type="button"
                      onClick={() => toolActionMutation.mutate({ toolId: tool.id, action: "approve" })}
                      className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                    >
                      Approve
                    </button>
                    <button
                      type="button"
                      onClick={() => toolActionMutation.mutate({ toolId: tool.id, action: "reject" })}
                      className="rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50"
                    >
                      Reject
                    </button>
                  </>
                )}
                {tool.approval_status === "approved" && !tool.is_active && (
                  <button
                    type="button"
                    onClick={() => toolActionMutation.mutate({ toolId: tool.id, action: "activate" })}
                    className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                  >
                    Activate
                  </button>
                )}
                {tool.is_active && (
                  <button
                    type="button"
                    onClick={() => toolActionMutation.mutate({ toolId: tool.id, action: "deactivate" })}
                    className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                  >
                    Deactivate
                  </button>
                )}
              </div>
            </div>
          ))
        ) : (
          <EmptyState title="No tools discovered" description="Discover tools from a registered server." />
        )}
      </div>
    </div>
  );
}

