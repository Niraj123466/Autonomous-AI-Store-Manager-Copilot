import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pause, Play, RefreshCw } from "lucide-react";
import * as copilotApi from "../api/copilot";
import * as execApi from "../api/executions";
import * as monApi from "../api/monitoring";
import * as storeApi from "../api/stores";
import { Button } from "../components/common/Button";
import { ConfirmModal } from "../components/common/ConfirmModal";
import { EmptyState } from "../components/common/EmptyState";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { StatusBadge } from "../components/common/StatusBadge";
import { useStore } from "../context/StoreContext";
import { useToast } from "../context/ToastContext";
import { formatComplaintTitle, formatSourceType, formatStatusLabel } from "../utils/displayLabels";

export function OverviewPage() {
  const { activeStore, activeStoreId, isLoading: storeLoading } = useStore();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [isRefreshing, setIsRefreshing] = useState(false);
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
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({ queryKey: ["execution-state", activeStoreId] });
      queryClient.invalidateQueries({ queryKey: ["monitoring-state", activeStoreId] });
      const targetLabel =
        variables.kind === "execution" ? "Automatic task handling" : "Automatic store monitoring";
      toast.success(`${targetLabel} ${variables.action === "pause" ? "paused" : "resumed"}.`);
      setModalTarget(null);
    },
    onError: () => {
      toast.error("Unable to update store automation state. Please try again.");
      setModalTarget(null);
    },
  });

  async function handleRefresh() {
    if (isRefreshing) return;
    setIsRefreshing(true);
    try {
      await queryClient.invalidateQueries({ refetchType: "active" });
      toast.success("Store data refreshed successfully.");
    } catch {
      toast.error("Failed to refresh store data. Please try again.");
    } finally {
      setIsRefreshing(false);
    }
  }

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
        <div className="min-w-0">
          <h1 className="page-title">Store overview</h1>
          <p className="page-subtitle">
            Your store&apos;s sales, staffing, stock levels and operational issues at a glance.
          </p>
          <p className="meta-text mt-1 tabular-nums">
            Store time:{" "}
            <span className="font-medium text-slate-700">
              {clockQuery.data?.current_sim_time
                ? (() => {
                    const parsed = new Date(clockQuery.data.current_sim_time);
                    return Number.isNaN(parsed.getTime())
                      ? clockQuery.data.current_sim_time
                      : `${parsed.toLocaleString("en-US", {
                          month: "short",
                          day: "numeric",
                          year: "numeric",
                          hour: "numeric",
                          minute: "2-digit",
                          second: "2-digit",
                          timeZone: activeStore.timezone,
                        })} (${activeStore.timezone})`;
                  })()
                : "Loading..."}
            </span>
          </p>
        </div>

        <Button
          variant="secondary"
          loading={isRefreshing}
          loadingText="Refreshing..."
          icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />}
          onClick={handleRefresh}
        >
          Refresh
        </Button>
      </div>

      {hasError && (
        <ErrorBanner
          message="Some store operational metrics failed to load."
          onRetry={() => queryClient.invalidateQueries()}
        />
      )}

      {/* Automatic Task Handling & Monitoring Controls (DASH-02) */}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0">
              <div className="card-title">Automatic task handling</div>
              <div className="mt-1 flex flex-wrap items-center gap-2">
                <StatusBadge
                  label={formatStatusLabel(execStatus)}
                  tone={execStatus === "active" ? "green" : "amber"}
                />
                {execStateQuery.data?.reason && (
                  <span className="meta-text">Reason: {execStateQuery.data.reason}</span>
                )}
              </div>
            </div>
            {execStatus === "active" ? (
              <button
                type="button"
                onClick={() => setModalTarget({ kind: "execution", action: "pause" })}
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg bg-amber-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-amber-700"
              >
                <Pause className="h-3.5 w-3.5" />
                Pause Automatic Handling
              </button>
            ) : (
              <button
                type="button"
                onClick={() => setModalTarget({ kind: "execution", action: "resume" })}
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg bg-emerald-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-emerald-700"
              >
                <Play className="h-3.5 w-3.5" />
                Resume Automatic Handling
              </button>
            )}
          </div>
          <p className="mt-2.5 text-sm leading-5 text-slate-600">
            Routine tasks can be handled automatically. Purchases, stock transfers and other actions
            requiring manager approval will wait for your approval before proceeding.
          </p>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0">
              <div className="card-title">Automatic store monitoring</div>
              <div className="mt-1 flex flex-wrap items-center gap-2">
                <StatusBadge
                  label={formatStatusLabel(monStatus)}
                  tone={monStatus === "active" ? "green" : "amber"}
                />
                {monStateQuery.data?.reason && (
                  <span className="meta-text">Reason: {monStateQuery.data.reason}</span>
                )}
              </div>
            </div>
            {monStatus === "active" ? (
              <button
                type="button"
                onClick={() => setModalTarget({ kind: "monitoring", action: "pause" })}
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
              >
                <Pause className="h-3.5 w-3.5" />
                Pause Monitoring
              </button>
            ) : (
              <button
                type="button"
                onClick={() => setModalTarget({ kind: "monitoring", action: "resume" })}
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg bg-emerald-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-emerald-700"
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
          <div className="label-text">Latest daily sales</div>
          <div className="kpi-value mt-1.5">
            {latestSales ? `$${latestSales.net_sales_amount}` : "—"}
          </div>
          <div className="meta-text mt-1 tabular-nums">
            Target: {latestSales?.target_amount ? `$${latestSales.target_amount}` : "—"}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="label-text">Products running low</div>
          <div className="kpi-value mt-1.5">{lowStockCount}</div>
          <div className="meta-text mt-1">Items needing restock</div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="label-text">Shift coverage</div>
          <div className="kpi-value mt-1.5">
            {coverageQuery.data && coverageQuery.data.length > 0
              ? `${coverageQuery.data.reduce((s, c) => s + c.scheduled_count, 0)}/${coverageQuery.data.reduce((s, c) => s + c.required_count, 0)}`
              : "—"}
          </div>
          <div className="meta-text mt-1 tabular-nums">
            Shortfall: {coverageQuery.data?.reduce((s, c) => s + c.shortfall, 0) ?? 0}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="label-text">Open store issues</div>
          <div className="kpi-value mt-1.5">{openFindingsCount}</div>
          <div className="meta-text mt-1">Automatic store checks</div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="label-text">Actions awaiting approval</div>
          <div className="kpi-value mt-1.5">{pendingApprovalsCount}</div>
          <div className="meta-text mt-1 tabular-nums">Open tasks: {openTasksCount}</div>
        </div>
      </div>

      {/* Top Issues to Review (MON-10) */}
      <div className="rounded-xl border border-slate-200 bg-white p-5">
        <h2 className="section-title">Top issues to review</h2>
        <p className="mt-1 text-sm text-slate-600">
          Ordered by urgency across open store issues, overdue tasks, and maintenance requests.
        </p>

        <div className="mt-4 space-y-2">
          {prioritiesQuery.data?.items?.length ? (
            prioritiesQuery.data.items.slice(0, 8).map((item) => (
              <div
                key={`${item.source_type}-${item.source_id}`}
                className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 px-4 py-3 text-sm"
              >
                <div className="flex min-w-0 items-center gap-3">
                  <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-slate-100 text-[13px] font-semibold tabular-nums text-slate-700">
                    {item.rank}
                  </span>
                  <div className="min-w-0">
                    <div className="font-medium leading-5 text-slate-900">
                      {formatComplaintTitle(item.title)}
                    </div>
                    <div className="meta-text tabular-nums">
                      {formatSourceType(item.source_type)} • Urgency{" "}
                      {item.composite_priority_score.toFixed(1)}
                    </div>
                  </div>
                </div>
                <StatusBadge
                  label={formatStatusLabel(item.severity_or_priority)}
                  tone={
                    ["critical", "high"].includes(item.severity_or_priority.toLowerCase())
                      ? "red"
                      : item.severity_or_priority.toLowerCase() === "medium"
                        ? "amber"
                        : "slate"
                  }
                />
              </div>
            ))
          ) : (
            <div className="text-sm text-slate-500">No urgent issues right now.</div>
          )}
        </div>
      </div>

      <ConfirmModal
        open={modalTarget !== null}
        title={
          modalTarget
            ? `${modalTarget.action === "pause" ? "Pause" : "Resume"} ${
                modalTarget.kind === "execution"
                  ? "Automatic Task Handling"
                  : "Automatic Store Monitoring"
              }`
            : ""
        }
        description={
          modalTarget?.action === "pause"
            ? "Automatic checks will pause for this store until resumed. You can add an optional reason below."
            : "Automatic checks and waiting tasks will start again for this store."
        }
        confirmLabel={modalTarget?.action === "pause" ? "Pause" : "Resume"}
        loadingText={modalTarget?.action === "pause" ? "Pausing..." : "Resuming..."}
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

