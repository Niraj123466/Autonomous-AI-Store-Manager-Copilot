import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Play } from "lucide-react";
import { ApiError } from "../api/client";
import * as monApi from "../api/monitoring";
import { Button } from "../components/common/Button";
import { EmptyState } from "../components/common/EmptyState";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { StatusBadge, inferBadgeTone } from "../components/common/StatusBadge";
import { useStore } from "../context/StoreContext";
import { useToast } from "../context/ToastContext";
import type { MonitoringFindingOut } from "../types/api";
import { formatActivityLabel, formatStatusLabel } from "../utils/displayLabels";

export function MonitoringPage() {
  const { activeStoreId } = useStore();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [selectedFinding, setSelectedFinding] = useState<MonitoringFindingOut | null>(null);
  const [actionNote, setActionNote] = useState("");
  const [actionError, setActionError] = useState<string | null>(null);

  const findingsQuery = useQuery({
    queryKey: ["findings", activeStoreId, statusFilter],
    queryFn: () =>
      monApi.listFindings(activeStoreId!, statusFilter ? { status: statusFilter } : undefined),
    enabled: !!activeStoreId,
    refetchInterval: 15_000,
  });

  const runMutation = useMutation({
    mutationFn: () => monApi.triggerMonitoringRun(activeStoreId!),
    onSuccess: () => {
      setActionError(null);
      queryClient.invalidateQueries({ queryKey: ["findings", activeStoreId] });
      queryClient.invalidateQueries({ queryKey: ["monitoring-state", activeStoreId] });
      queryClient.invalidateQueries({ queryKey: ["priorities", activeStoreId] });
      toast.success("Store monitoring check completed.");
    },
    onError: (err) => {
      const msg = err instanceof ApiError ? err.message : "Failed to run monitoring scan.";
      setActionError(msg);
    },
  });

  const findingActionMutation = useMutation({
    mutationFn: ({
      findingId,
      action,
      note,
    }: {
      findingId: string;
      action: "acknowledge" | "dismiss" | "resolve";
      note?: string;
    }) => {
      if (action === "acknowledge") return monApi.acknowledgeFinding(activeStoreId!, findingId, note);
      if (action === "dismiss") return monApi.dismissFinding(activeStoreId!, findingId, note);
      return monApi.resolveFinding(activeStoreId!, findingId, note);
    },
    onSuccess: (updated, variables) => {
      setActionError(null);
      setSelectedFinding(updated);
      setActionNote("");
      queryClient.invalidateQueries({ queryKey: ["findings", activeStoreId] });
      queryClient.invalidateQueries({ queryKey: ["priorities", activeStoreId] });
      const labels = {
        acknowledge: "Issue acknowledged.",
        resolve: "Issue marked as resolved.",
        dismiss: "Issue dismissed.",
      };
      toast.success(labels[variables.action]);
    },
    onError: (err) => {
      const msg = err instanceof ApiError ? err.message : "Finding action failed.";
      setActionError(msg);
      toast.error(msg);
    },
  });

  if (!activeStoreId) {
    return <EmptyState title="No store selected" description="Select a store to view monitoring." />;
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="page-title">Automatic Store Monitoring</h1>
          <p className="page-subtitle">
            Review store issues detected automatically and mark them as acknowledged, resolved, or dismissed.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <select
            aria-label="Filter findings by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          >
            <option value="">All statuses</option>
            <option value="open">Open</option>
            <option value="acknowledged">Acknowledged</option>
            <option value="resolved">Resolved</option>
            <option value="dismissed">Dismissed</option>
          </select>

          <Button
            variant="primary"
            loading={runMutation.isPending}
            loadingText="Checking store..."
            icon={<Play className="h-3.5 w-3.5" aria-hidden="true" />}
            onClick={() => {
              if (runMutation.isPending) return;
              runMutation.mutate();
            }}
          >
            Check Store Now
          </Button>
        </div>
      </div>

      {actionError && <ErrorBanner message={actionError} />}
      {findingsQuery.error && (
        <ErrorBanner
          message="Failed to load monitoring findings."
          onRetry={() => findingsQuery.refetch()}
        />
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-3 lg:col-span-2">
          {findingsQuery.data?.length ? (
            findingsQuery.data.map((finding) => (
              <div
                key={finding.id}
                role="button"
                tabIndex={0}
                onClick={() => setSelectedFinding(finding)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setSelectedFinding(finding);
                  }
                }}
                className={`cursor-pointer rounded-xl border bg-white p-4 transition-colors focus:outline-none focus:ring-2 focus:ring-indigo-500 ${
                  selectedFinding?.id === finding.id
                    ? "border-indigo-500 ring-1 ring-indigo-500"
                    : "border-slate-200 hover:border-slate-300"
                }`}
              >
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-semibold text-indigo-600">
                        {formatActivityLabel(finding.activity_id)}
                      </span>
                      <StatusBadge
                        label={formatStatusLabel(finding.severity)}
                        tone={inferBadgeTone(finding.severity)}
                      />
                      <StatusBadge
                        label={formatStatusLabel(finding.status)}
                        tone={inferBadgeTone(finding.status)}
                      />
                    </div>
                    <h3 className="card-title mt-1">{finding.title}</h3>
                    {finding.summary && (
                      <p className="mt-1 text-sm text-slate-600">{finding.summary}</p>
                    )}
                  </div>
                </div>
              </div>
            ))
          ) : (
            <EmptyState
              title="No store issues"
              description="No store issues match the selected filter."
            />
          )}
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5">
          {selectedFinding ? (
            <div className="space-y-4">
              <div>
                <div className="text-xs font-semibold text-indigo-600">
                  {formatActivityLabel(selectedFinding.activity_id)}
                </div>
                <h2 className="section-title mt-1">
                  {selectedFinding.title}
                </h2>
                <div className="mt-2 flex gap-2">
                  <StatusBadge
                    label={formatStatusLabel(selectedFinding.severity)}
                    tone={inferBadgeTone(selectedFinding.severity)}
                  />
                  <StatusBadge
                    label={formatStatusLabel(selectedFinding.status)}
                    tone={inferBadgeTone(selectedFinding.status)}
                  />
                </div>
              </div>

              <details className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
                <summary className="cursor-pointer select-none font-medium text-slate-500 hover:text-slate-700">
                  Technical details
                </summary>
                <div className="mt-2 space-y-1 text-xs text-slate-500">
                  <div>Check code: {selectedFinding.activity_id}</div>
                  <pre className="max-h-48 overflow-auto rounded bg-white p-2 text-xs text-slate-700">
                    {JSON.stringify(selectedFinding.evidence_json, null, 2)}
                  </pre>
                </div>
              </details>

              {(selectedFinding.status === "open" || selectedFinding.status === "acknowledged") && (
                <div className="space-y-3 border-t border-slate-200 pt-4">
                  <input
                    type="text"
                    aria-label="Action note"
                    value={actionNote}
                    onChange={(e) => setActionNote(e.target.value)}
                    placeholder="Optional note..."
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  />
                  <div className="flex flex-wrap gap-2">
                    {selectedFinding.status === "open" && (
                      <Button
                        variant="primary"
                        size="sm"
                        loading={
                          findingActionMutation.isPending &&
                          findingActionMutation.variables?.findingId === selectedFinding.id &&
                          findingActionMutation.variables?.action === "acknowledge"
                        }
                        loadingText="Acknowledging..."
                        disabled={findingActionMutation.isPending}
                        onClick={() => {
                          if (findingActionMutation.isPending) return;
                          findingActionMutation.mutate({
                            findingId: selectedFinding.id,
                            action: "acknowledge",
                            note: actionNote || undefined,
                          });
                        }}
                      >
                        Acknowledge
                      </Button>
                    )}
                    <Button
                      variant="success"
                      size="sm"
                      loading={
                        findingActionMutation.isPending &&
                        findingActionMutation.variables?.findingId === selectedFinding.id &&
                        findingActionMutation.variables?.action === "resolve"
                      }
                      loadingText="Resolving..."
                      disabled={findingActionMutation.isPending}
                      onClick={() => {
                        if (findingActionMutation.isPending) return;
                        findingActionMutation.mutate({
                          findingId: selectedFinding.id,
                          action: "resolve",
                          note: actionNote || undefined,
                        });
                      }}
                    >
                      Resolve
                    </Button>
                    <Button
                      variant="secondary"
                      size="sm"
                      loading={
                        findingActionMutation.isPending &&
                        findingActionMutation.variables?.findingId === selectedFinding.id &&
                        findingActionMutation.variables?.action === "dismiss"
                      }
                      loadingText="Dismissing..."
                      disabled={findingActionMutation.isPending}
                      onClick={() => {
                        if (findingActionMutation.isPending) return;
                        findingActionMutation.mutate({
                          findingId: selectedFinding.id,
                          action: "dismiss",
                          note: actionNote || undefined,
                        });
                      }}
                    >
                      Dismiss
                    </Button>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="text-sm text-slate-500">
              Select an issue to review details and take action.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

