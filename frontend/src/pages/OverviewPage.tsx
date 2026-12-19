import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pause, Play, RefreshCw } from "lucide-react";
import * as copilotApi from "../api/copilot";
import * as execApi from "../api/executions";
import * as monApi from "../api/monitoring";
import * as storeApi from "../api/stores";
import { ConfirmModal } from "../components/common/ConfirmModal";
import { EmptyState } from "../components/common/EmptyState";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { StatusBadge } from "../components/common/StatusBadge";
import { useStore } from "../context/StoreContext";

export function OverviewPage() {
  const { activeStore, activeStoreId, isLoading: storeLoading } = useStore();
  const queryClient = useQueryClient();
  const [modalTarget, setModalTarget] = useState<{
    kind: "execution" | "monitoring";
    action: "pause" | "resume";
  } | null>(null);

  const clockQuery = useQuery({
    queryKey: ["sim-clock", activeStoreId],
    queryFn: () => storeApi.getSimClock(activeStoreId!),
    enabled: !!activeStoreId,
    refetchInterval: 30_000,
  });

  const simDate = clockQuery.data?.current_sim_time?.slice(0, 10);
  const summaryStartDate = simDate
    ? new Date(Date.parse(`${simDate}T00:00:00Z`) - 14 * 86_400_000).toISOString().slice(0, 10)
    : undefined;

  const summaryQuery = useQuery({
    queryKey: ["daily-summary", activeStoreId, summaryStartDate, simDate],
    queryFn: () => storeApi.getDailySummary(activeStoreId!, summaryStartDate!, simDate!),
    enabled: !!activeStoreId && !!summaryStartDate && !!simDate,
    refetchInterval: 30_000,
  });

  const inventoryQuery = useQuery({
    queryKey: ["inventory", activeStoreId],
    queryFn: () => storeApi.getInventory(activeStoreId!),
    enabled: !!activeStoreId,
  });

  const coverageQuery = useQuery({
    queryKey: ["coverage", activeStoreId, simDate],
    queryFn: () => storeApi.getShiftCoverage(activeStoreId!, simDate!),
    enabled: !!activeStoreId && !!simDate,
  });

  const monStateQuery = useQuery({
    queryKey: ["monitoring-state", activeStoreId],
    queryFn: () => monApi.getMonitoringState(activeStoreId!),
    enabled: !!activeStoreId,
    refetchInterval: 15_000,
  });

  const execStateQuery = useQuery({
    queryKey: ["execution-state", activeStoreId],
    queryFn: () => execApi.getExecutionState(activeStoreId!),
    enabled: !!activeStoreId,
    refetchInterval: 15_000,
  });

  const findingsQuery = useQuery({
    queryKey: ["findings", activeStoreId, "open"],
    queryFn: () => monApi.listFindings(activeStoreId!, { status: "open" }),
    enabled: !!activeStoreId,
    refetchInterval: 15_000,
  });

  const approvalsQuery = useQuery({
    queryKey: ["approvals", activeStoreId, "pending"],
    queryFn: () =>
      copilotApi.listApprovals({ approval_status: "pending", store_id: activeStoreId ?? undefined }),
    enabled: !!activeStoreId,
    refetchInterval: 15_000,
  });

  const tasksQuery = useQuery({
    queryKey: ["tasks", activeStoreId],
    queryFn: () => execApi.listTasks(activeStoreId!),
    enabled: !!activeStoreId,
  });

  const prioritiesQuery = useQuery({
    queryKey: ["priorities", activeStoreId],
    queryFn: () => monApi.getPriorities(activeStoreId!),
    enabled: !!activeStoreId,
  });

  const toggleStateMutation = useMutation({
    mutationFn: async ({
      kind,
      action,
      reason,
    }: {
      kind: "execution" | "monitoring";
      action: "pause" | "resume";
      reason: string;
    }) => {
      if (!activeStoreId) throw new Error("No active store selected.");
      if (kind === "execution") {
        return action === "pause"
          ? execApi.pauseExecution(activeStoreId, reason || undefined)
          : execApi.resumeExecution(activeStoreId, reason || undefined);
      }
      return action === "pause"
        ? monApi.pauseMonitoring(activeStoreId, reason || undefined)
        : monApi.resumeMonitoring(activeStoreId, reason || undefined);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["execution-state", activeStoreId] });
      queryClient.invalidateQueries({ queryKey: ["monitoring-state", activeStoreId] });
      setModalTarget(null);
    },
  });

  if (storeLoading) {
    return <div className="text-sm text-slate-500">Loading store context...</div>;
  }

  if (!activeStore || !activeStoreId) {
    return (
      <EmptyState
        title="No store available"
        description="No active store is assigned or available for your organization."
      />
    );
  }

  const latestSales = summaryQuery.data?.[summaryQuery.data.length - 1];
  const lowStockCount = new Set(
    (inventoryQuery.data ?? [])
      .filter((item) => {
        const availableQty = item.available_quantity ?? item.available ?? Number.POSITIVE_INFINITY;
        return item.shelf_quantity <= 2 || availableQty <= 5;
      })
      .map((item) => item.sku_id || item.sku_code || item.id)
  ).size;
  const openFindingsCount = findingsQuery.data?.length ?? 0;
  const pendingApprovalsCount = approvalsQuery.data?.length ?? 0;
  const openTasksCount =
    tasksQuery.data?.filter((t) => t.status === "open" || t.status === "in_progress").length ?? 0;

  const execStatus = execStateQuery.data?.status ?? "active";
  const monStatus = monStateQuery.data?.status ?? "active";

  const hasError =
    monStateQuery.error || execStateQuery.error || findingsQuery.error || summaryQuery.error;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">
            {activeStore.name} — Operational Overview
          </h1>
          <p className="text-sm text-slate-500">
            Simulated Clock:{" "}
            <span className="font-medium text-slate-700">
              {clockQuery.data?.current_sim_time
                ? (() => {
                    const parsed = new Date(clockQuery.data.current_sim_time);
                    return Number.isNaN(parsed.getTime())
                      ? clockQuery.data.current_sim_time
                      : `${parsed.toLocaleString("en-US", { timeZone: activeStore.timezone })} (${activeStore.timezone})`;
                  })()
                : "Loading..."}
            </span>
          </p>
        </div>

        <button
          type="button"
          onClick={() => queryClient.invalidateQueries()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </button>
      </div>

      {hasError && (
        <ErrorBanner
          message="Some store operational metrics failed to load."
          onRetry={() => queryClient.invalidateQueries()}
        />
      )}

      {/* Autonomous Execution & Monitoring Controls (DASH-02) */}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0">
              <div className="text-xs font-medium uppercase tracking-wide text-slate-500">
                Autonomous Execution
              </div>
              <div className="mt-1 flex flex-wrap items-center gap-2">
                <StatusBadge label={execStatus} />
                {execStateQuery.data?.reason && (
                  <span className="text-xs text-slate-500">Reason: {execStateQuery.data.reason}</span>
                )}
              </div>
            </div>
            {execStatus === "active" ? (
              <button
                type="button"
                onClick={() => setModalTarget({ kind: "execution", action: "pause" })}
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg bg-amber-600 px-3 py-2 text-xs font-semibold text-white hover:bg-amber-700"
              >
                <Pause className="h-3.5 w-3.5" />
                Pause Autonomous Execution
              </button>
            ) : (
              <button
                type="button"
                onClick={() => setModalTarget({ kind: "execution", action: "resume" })}
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
              >
                <Play className="h-3.5 w-3.5" />
                Resume Autonomous Execution
              </button>
            )}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0">
              <div className="text-xs font-medium uppercase tracking-wide text-slate-500">
                Proactive Monitoring
              </div>
              <div className="mt-1 flex flex-wrap items-center gap-2">
                <StatusBadge label={monStatus} />
                {monStateQuery.data?.reason && (
                  <span className="text-xs text-slate-500">Reason: {monStateQuery.data.reason}</span>
                )}
              </div>
            </div>
            {monStatus === "active" ? (
              <button
                type="button"
                onClick={() => setModalTarget({ kind: "monitoring", action: "pause" })}
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                <Pause className="h-3.5 w-3.5" />
                Pause Monitoring
              </button>
            ) : (
              <button
                type="button"
                onClick={() => setModalTarget({ kind: "monitoring", action: "resume" })}
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
              >
                <Play className="h-3.5 w-3.5" />
                Resume Monitoring
              </button>
            )}
          </div>
        </div>
      </div>

      {/* KPI Summary Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-xs font-medium text-slate-500">Latest Daily Sales</div>
          <div className="mt-1 text-2xl font-semibold text-slate-900">
            {latestSales ? `$${latestSales.net_sales_amount}` : "—"}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            Target: {latestSales?.target_amount ? `$${latestSales.target_amount}` : "—"}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-xs font-medium text-slate-500">Low Stock SKUs</div>
          <div className="mt-1 text-2xl font-semibold text-slate-900">{lowStockCount}</div>
          <div className="mt-1 text-xs text-slate-500">Tracked balances</div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-xs font-medium text-slate-500">Shift Coverage</div>
          <div className="mt-1 text-2xl font-semibold text-slate-900">
            {coverageQuery.data && coverageQuery.data.length > 0
              ? `${coverageQuery.data.reduce((s, c) => s + c.scheduled_count, 0)}/${coverageQuery.data.reduce((s, c) => s + c.required_count, 0)}`
              : "—"}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            Shortfall: {coverageQuery.data?.reduce((s, c) => s + c.shortfall, 0) ?? 0}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-xs font-medium text-slate-500">Open Findings</div>
          <div className="mt-1 text-2xl font-semibold text-slate-900">{openFindingsCount}</div>
          <div className="mt-1 text-xs text-slate-500">MON-01, 05, 07, 09, 10</div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-xs font-medium text-slate-500">Pending H-Approvals</div>
          <div className="mt-1 text-2xl font-semibold text-slate-900">{pendingApprovalsCount}</div>
          <div className="mt-1 text-xs text-slate-500">Open tasks: {openTasksCount}</div>
        </div>
      </div>

      {/* Prioritized Issue Queue (MON-10) */}
      <div className="rounded-xl border border-slate-200 bg-white p-5">
        <h2 className="text-base font-semibold text-slate-900">
          Prioritized Issue Queue (MON-10)
        </h2>
        <p className="mt-0.5 text-xs text-slate-500">
          Deterministic ranking of open monitoring findings, overdue tasks, and service tickets.
        </p>

        <div className="mt-4 space-y-2">
          {prioritiesQuery.data?.items?.length ? (
            prioritiesQuery.data.items.slice(0, 8).map((item) => (
              <div
                key={`${item.source_type}-${item.source_id}`}
                className="flex items-center justify-between rounded-lg border border-slate-200 px-4 py-2.5 text-sm"
              >
                <div className="flex items-center gap-3">
                  <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-slate-100 text-xs font-semibold text-slate-700">
                    {item.rank}
                  </span>
                  <div>
                    <div className="font-medium text-slate-900">{item.title}</div>
                    <div className="text-xs text-slate-500">
                      {item.activity_id ?? item.source_type} • Score{" "}
                      {item.composite_priority_score.toFixed(1)}
                    </div>
                  </div>
                </div>
                <StatusBadge label={item.severity_or_priority} />
              </div>
            ))
          ) : (
            <div className="text-sm text-slate-500">No prioritized issues detected.</div>
          )}
        </div>
      </div>

      <ConfirmModal
        open={modalTarget !== null}
        title={
          modalTarget
            ? `${modalTarget.action === "pause" ? "Pause" : "Resume"} ${
                modalTarget.kind === "execution" ? "Autonomous Execution" : "Proactive Monitoring"
              }`
            : ""
        }
        description={
          modalTarget?.action === "pause"
            ? "New background scans will be skipped while paused. You may provide an optional reason."
            : "Background scans and eligible queued work will resume for this store."
        }
        confirmLabel={modalTarget?.action === "pause" ? "Pause" : "Resume"}
        requireReason={false}
        reasonPlaceholder="Optional reason (max 500 characters)..."
        maxLength={500}
        isPending={toggleStateMutation.isPending}
        onCancel={() => setModalTarget(null)}
        onConfirm={(reason) => {
          if (modalTarget) {
            toggleStateMutation.mutate({ ...modalTarget, reason });
          }
        }}
      />
    </div>
  );
}

