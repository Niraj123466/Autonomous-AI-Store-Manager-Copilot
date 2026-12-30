import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import * as mcpApi from "../api/mcp";
import { ApiError } from "../api/client";
import { Button } from "../components/common/Button";
import { EmptyState } from "../components/common/EmptyState";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { StatusBadge } from "../components/common/StatusBadge";
import { useToast } from "../context/ToastContext";

export function McpGovernancePage() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState("");
  const [endpointUrl, setEndpointUrl] = useState("");
  const [authType, setAuthType] = useState<"none" | "bearer">("none");
  const [secretValue, setSecretValue] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [approvalReasons, setApprovalReasons] = useState<Record<string, string>>({});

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
      toast.success("MCP server registered successfully.");
    },
    onError: (err) => {
      const msg = err instanceof ApiError ? err.message : "Failed to register server.";
      setError(msg);
      toast.error(msg);
    },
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
    onSuccess: (_data, variables) => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
      queryClient.invalidateQueries({ queryKey: ["mcp-tools"] });
      const labels = {
        validate: "Server connection validated.",
        discover: "Tool discovery completed.",
        delete: "Server removed.",
      };
      toast.success(labels[variables.action]);
    },
    onError: (err) => {
      const msg = err instanceof ApiError ? err.message : "Server action failed.";
      setError(msg);
      toast.error(msg);
    },
  });

  const toolActionMutation = useMutation({
    mutationFn: async ({
      toolId,
      action,
      targetClassification,
      effectiveClassification,
      classificationReason,
    }: {
      toolId: string;
      action: "approve" | "reject" | "activate" | "deactivate" | "classify";
      targetClassification?: "read_only" | "write";
      effectiveClassification?: "read_only" | "write";
      classificationReason?: string;
    }) => {
      if (action === "approve") {
        return mcpApi.approveTool(toolId, {
          action_policy: { allowed_roles: ["Administrator", "Manager"], require_confirmation: true },
          ...(effectiveClassification === "read_only"
            ? {
                effective_classification: "read_only",
                classification_reason: classificationReason?.trim(),
              }
            : {}),
        });
      }
      if (action === "reject") return mcpApi.rejectTool(toolId, "Rejected by Administrator");
      if (action === "activate") return mcpApi.activateTool(toolId);
      if (action === "classify" && targetClassification) {
        return mcpApi.overrideClassification(
          toolId,
          targetClassification,
          `Marked ${targetClassification} by Administrator`,
        );
      }
      return mcpApi.deactivateTool(toolId);
    },
    onSuccess: (_data, variables) => {
      setError(null);
      if (variables.action === "approve") {
        setApprovalReasons((prev) => {
          const next = { ...prev };
          delete next[variables.toolId];
          return next;
        });
      }
      queryClient.invalidateQueries({ queryKey: ["mcp-tools"] });
      const labels = {
        approve: "Tool approved.",
        reject: "Tool rejected.",
        activate: "Tool activated and available to Copilot.",
        deactivate: "Tool deactivated.",
        classify:
          variables.targetClassification === "read_only"
            ? "Tool marked read-only. Re-approve and activate to use in Copilot."
            : "Tool marked write. Re-approve and activate to use in Copilot.",
      };
      toast.success(labels[variables.action]);
    },
    onError: (err) => {
      const msg = err instanceof ApiError ? err.message : "Tool action failed.";
      setError(msg);
      toast.error(msg);
    },
  });

  const syncMutation = useMutation({
    mutationFn: mcpApi.syncConfig,
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
      queryClient.invalidateQueries({ queryKey: ["mcp-tools"] });
      toast.success("MCP configuration synced.");
    },
    onError: (err) => {
      const msg = err instanceof ApiError ? err.message : "Failed to sync MCP config.";
      setError(msg);
    },
  });

  function handleRegister(e: FormEvent) {
    e.preventDefault();
    if (createMutation.isPending) return;
    createMutation.mutate();
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="page-title">Connected Systems (MCP)</h1>
          <p className="page-subtitle">
            Connect external MCP servers, review available actions, and control which ones are approved for store use.
          </p>
        </div>

        <Button
          variant="secondary"
          loading={syncMutation.isPending}
          loadingText="Syncing..."
          icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />}
          onClick={() => {
            if (syncMutation.isPending) return;
            syncMutation.mutate();
          }}
        >
          Sync Config
        </Button>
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
        <Button
          type="submit"
          loading={createMutation.isPending}
          loadingText="Registering..."
        >
          Register Server
        </Button>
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
        <h2 className="section-title">Registered Servers</h2>
        {serversQuery.data?.length ? (
          serversQuery.data.map((srv) => (
            <div
              key={srv.id}
              className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-4"
            >
              <div>
                <div className="flex items-center gap-2">
                  <span className="card-title">{srv.name}</span>
                  <StatusBadge label={srv.health_status} />
                  <StatusBadge label={srv.is_active ? "active" : "inactive"} />
                </div>
                <div className="mt-1 text-xs text-slate-500">
                  {srv.endpoint_url} • Auth: {srv.auth_summary.auth_type} (
                  {srv.auth_summary.secret_mode})
                </div>
              </div>
              <div className="flex gap-2">
                <Button
                  variant="secondary"
                  size="sm"
                  loading={
                    serverActionMutation.isPending &&
                    serverActionMutation.variables?.serverId === srv.id &&
                    serverActionMutation.variables?.action === "validate"
                  }
                  loadingText="Validating..."
                  disabled={
                    serverActionMutation.isPending &&
                    serverActionMutation.variables?.serverId === srv.id
                  }
                  onClick={() => {
                    if (serverActionMutation.isPending) return;
                    serverActionMutation.mutate({ serverId: srv.id, action: "validate" });
                  }}
                >
                  Validate
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  loading={
                    serverActionMutation.isPending &&
                    serverActionMutation.variables?.serverId === srv.id &&
                    serverActionMutation.variables?.action === "discover"
                  }
                  loadingText="Discovering..."
                  disabled={
                    serverActionMutation.isPending &&
                    serverActionMutation.variables?.serverId === srv.id
                  }
                  onClick={() => {
                    if (serverActionMutation.isPending) return;
                    serverActionMutation.mutate({ serverId: srv.id, action: "discover" });
                  }}
                >
                  Discover Tools
                </Button>
                <Button
                  variant="danger"
                  size="sm"
                  loading={
                    serverActionMutation.isPending &&
                    serverActionMutation.variables?.serverId === srv.id &&
                    serverActionMutation.variables?.action === "delete"
                  }
                  loadingText="Removing..."
                  disabled={
                    serverActionMutation.isPending &&
                    serverActionMutation.variables?.serverId === srv.id
                  }
                  onClick={() => {
                    if (serverActionMutation.isPending) return;
                    serverActionMutation.mutate({ serverId: srv.id, action: "delete" });
                  }}
                >
                  Remove
                </Button>
              </div>
            </div>
          ))
        ) : (
          <EmptyState title="No MCP servers" description="Register a Streamable HTTP MCP server above." />
        )}
      </div>

      {/* Discovered Tools */}
      <div className="space-y-3">
        <div>
          <h2 className="section-title">Discovered Tools</h2>
          <p className="mt-1 text-xs text-slate-600">
            Newly discovered tools default to <strong>write</strong> (fail-closed) because external
            hints are untrusted. Only <strong>approved</strong>, <strong>active</strong>,{" "}
            <strong>read_only</strong> tools are called automatically by AI Copilot for questions.
            Changing a tool&apos;s classification resets approval so it must be re-approved and
            activated.
          </p>
        </div>
        {toolsQuery.data?.length ? (
          toolsQuery.data.map((tool) => (
            <div
              key={tool.id}
              className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-4"
            >
              <div>
                <div className="flex items-center gap-2">
                  <span className="card-title">{tool.name}</span>
                  <StatusBadge label={tool.effective_classification} />
                  <StatusBadge label={tool.approval_status} />
                  <StatusBadge label={tool.is_active ? "active" : "inactive"} />
                </div>
                {tool.description && (
                  <p className="mt-1 text-xs text-slate-600">{tool.description}</p>
                )}
                {tool.discovered_classification !== tool.effective_classification && (
                  <p className="mt-1 text-[11px] text-amber-800">
                    Server hint: <strong>{tool.discovered_classification}</strong> (untrusted —
                    effective classification is <strong>{tool.effective_classification}</strong>).
                  </p>
                )}
              </div>
              <div className="flex gap-2">
                <Button
                  variant="secondary"
                  size="sm"
                  loading={
                    toolActionMutation.isPending &&
                    toolActionMutation.variables?.toolId === tool.id &&
                    toolActionMutation.variables?.action === "classify"
                  }
                  loadingText="Updating..."
                  disabled={
                    toolActionMutation.isPending &&
                    toolActionMutation.variables?.toolId === tool.id
                  }
                  onClick={() => {
                    if (toolActionMutation.isPending) return;
                    const nextClass =
                      tool.effective_classification === "write" ? "read_only" : "write";
                    toolActionMutation.mutate({
                      toolId: tool.id,
                      action: "classify",
                      targetClassification: nextClass,
                    });
                  }}
                >
                  {tool.effective_classification === "write" ? "Mark Read-Only" : "Mark Write"}
                </Button>
                {tool.approval_status === "pending_approval" && (
                  <>
                    {tool.effective_classification === "read_only" && (
                      <input
                        id={`approval-reason-${tool.id}`}
                        name={`approval_reason_${tool.name}`}
                        type="text"
                        aria-label={`Classification reason for ${tool.name}`}
                        placeholder="Reason confirming read-only"
                        value={approvalReasons[tool.id] ?? ""}
                        onChange={(e) =>
                          setApprovalReasons((prev) => ({
                            ...prev,
                            [tool.id]: e.target.value,
                          }))
                        }
                        className="w-56 rounded-lg border border-slate-300 px-2.5 py-1 text-xs"
                      />
                    )}
                    <Button
                      variant="success"
                      size="sm"
                      loading={
                        toolActionMutation.isPending &&
                        toolActionMutation.variables?.toolId === tool.id &&
                        toolActionMutation.variables?.action === "approve"
                      }
                      loadingText="Approving..."
                      disabled={
                        toolActionMutation.isPending &&
                        toolActionMutation.variables?.toolId === tool.id
                      }
                      onClick={() => {
                        if (toolActionMutation.isPending) return;
                        if (tool.effective_classification === "read_only") {
                          const reason = (approvalReasons[tool.id] ?? "").trim();
                          if (!reason) {
                            const msg = `Enter a classification reason before approving ${tool.name} as read_only.`;
                            setError(msg);
                            toast.error(msg);
                            return;
                          }
                          toolActionMutation.mutate({
                            toolId: tool.id,
                            action: "approve",
                            effectiveClassification: "read_only",
                            classificationReason: reason,
                          });
                          return;
                        }
                        toolActionMutation.mutate({ toolId: tool.id, action: "approve" });
                      }}
                    >
                      Approve
                    </Button>
                    <Button
                      variant="danger"
                      size="sm"
                      loading={
                        toolActionMutation.isPending &&
                        toolActionMutation.variables?.toolId === tool.id &&
                        toolActionMutation.variables?.action === "reject"
                      }
                      loadingText="Rejecting..."
                      disabled={
                        toolActionMutation.isPending &&
                        toolActionMutation.variables?.toolId === tool.id
                      }
                      onClick={() => {
                        if (toolActionMutation.isPending) return;
                        toolActionMutation.mutate({ toolId: tool.id, action: "reject" });
                      }}
                    >
                      Reject
                    </Button>
                  </>
                )}
                {tool.approval_status === "approved" && !tool.is_active && (
                  <Button
                    variant="primary"
                    size="sm"
                    loading={
                      toolActionMutation.isPending &&
                      toolActionMutation.variables?.toolId === tool.id &&
                      toolActionMutation.variables?.action === "activate"
                    }
                    loadingText="Activating..."
                    onClick={() => {
                      if (toolActionMutation.isPending) return;
                      toolActionMutation.mutate({ toolId: tool.id, action: "activate" });
                    }}
                  >
                    Activate
                  </Button>
                )}
                {tool.is_active && (
                  <Button
                    variant="secondary"
                    size="sm"
                    loading={
                      toolActionMutation.isPending &&
                      toolActionMutation.variables?.toolId === tool.id &&
                      toolActionMutation.variables?.action === "deactivate"
                    }
                    loadingText="Deactivating..."
                    onClick={() => {
                      if (toolActionMutation.isPending) return;
                      toolActionMutation.mutate({ toolId: tool.id, action: "deactivate" });
                    }}
                  >
                    Deactivate
                  </Button>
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

