import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Play } from "lucide-react";
import { ApiError } from "../api/client";
import * as monApi from "../api/monitoring";
import { EmptyState } from "../components/common/EmptyState";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { StatusBadge } from "../components/common/StatusBadge";
import { useStore } from "../context/StoreContext";
import type { MonitoringFindingOut } from "../types/api";

export function MonitoringPage() {
  const { activeStoreId } = useStore();
  const queryClient = useQueryClient();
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
    },
    onError: (err) => {
      setActionError(err instanceof ApiError ? err.message : "Failed to run monitoring scan.");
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
    onSuccess: (updated) => {
      setActionError(null);
      setSelectedFinding(updated);
      setActionNote("");
      queryClient.invalidateQueries({ queryKey: ["findings", activeStoreId] });
      queryClient.invalidateQueries({ queryKey: ["priorities", activeStoreId] });
    },
    onError: (err) => {
      setActionError(err instanceof ApiError ? err.message : "Finding action failed.");
    },
  });

  if (!activeStoreId) {
    return <EmptyState title="No store selected" description="Select a store to view monitoring." />;
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Proactive Monitoring</h1>
          <p className="text-sm text-slate-500">
            Findings for MON-01, 05, 07, 09, and 10 with evidence and lifecycle actions.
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

          <button
            type="button"
            disabled={runMutation.isPending}
            onClick={() => runMutation.mutate()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            {runMutation.isPending ? "Running..." : "Run Monitoring Scan"}
          </button>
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
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-semibold text-indigo-600">
                        {finding.activity_id}
                      </span>
                      <StatusBadge label={finding.severity} />
                      <StatusBadge label={finding.status} />
                    </div>
                    <h3 className="mt-1 text-sm font-semibold text-slate-900">{finding.title}</h3>
                    {finding.summary && (
                      <p className="mt-1 text-xs text-slate-600">{finding.summary}</p>
                    )}
                  </div>
                </div>
              </div>
            ))
          ) : (
            <EmptyState
              title="No findings"
              description="No monitoring findings match the selected filter."
            />
          )}
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5">
          {selectedFinding ? (
            <div className="space-y-4">
              <div>
                <div className="text-xs font-semibold text-indigo-600">
                  {selectedFinding.activity_id}
                </div>
                <h2 className="mt-1 text-base font-semibold text-slate-900">
                  {selectedFinding.title}
                </h2>
                <div className="mt-2 flex gap-2">
                  <StatusBadge label={selectedFinding.severity} />
                  <StatusBadge label={selectedFinding.status} />
                </div>
              </div>

              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Evidence
                </h3>
                <pre className="mt-1 max-h-48 overflow-auto rounded-lg bg-slate-50 p-3 text-xs text-slate-700">
                  {JSON.stringify(selectedFinding.evidence_json, null, 2)}
                </pre>
              </div>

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
                      <button
                        type="button"
                        disabled={findingActionMutation.isPending}
                        onClick={() =>
                          findingActionMutation.mutate({
                            findingId: selectedFinding.id,
                            action: "acknowledge",
                            note: actionNote || undefined,
                          })
                        }
                        className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-700"
                      >
                        Acknowledge
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={findingActionMutation.isPending}
                      onClick={() =>
                        findingActionMutation.mutate({
                          findingId: selectedFinding.id,
                          action: "resolve",
                          note: actionNote || undefined,
                        })
                      }
                      className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                    >
                      Resolve
                    </button>
                    <button
                      type="button"
                      disabled={findingActionMutation.isPending}
                      onClick={() =>
                        findingActionMutation.mutate({
                          findingId: selectedFinding.id,
                          action: "dismiss",
                          note: actionNote || undefined,
                        })
                      }
                      className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      Dismiss
                    </button>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="text-sm text-slate-500">
              Select a finding to inspect evidence and take action.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

