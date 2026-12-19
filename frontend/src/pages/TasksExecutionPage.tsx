import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pause, Play, RefreshCw } from "lucide-react";
import * as execApi from "../api/executions";
import { ApiError } from "../api/client";
import { ConfirmModal } from "../components/common/ConfirmModal";
import { EmptyState } from "../components/common/EmptyState";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { StatusBadge } from "../components/common/StatusBadge";
import { useStore } from "../context/StoreContext";

type TabKey = "jobs" | "tasks" | "tickets" | "notifications";

export function TasksExecutionPage() {
  const { activeStoreId } = useStore();
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<TabKey>("jobs");
  const [scanMessage, setScanMessage] = useState<string | null>(null);
  const [reconcileModal, setReconcileModal] = useState<{
    jobId: string;
    resolution: "confirm_completed" | "mark_failed";
  } | null>(null);
  const [pauseModal, setPauseModal] = useState<"pause" | "resume" | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const stateQuery = useQuery({
    queryKey: ["execution-state", activeStoreId],
    queryFn: () => execApi.getExecutionState(activeStoreId!),
    enabled: !!activeStoreId,
    refetchInterval: 15_000,
  });

  const jobsQuery = useQuery({
    queryKey: ["execution-jobs", activeStoreId],
    queryFn: () => execApi.listExecutionJobs(activeStoreId!),
    enabled: !!activeStoreId && tab === "jobs",
    refetchInterval: 15_000,
  });

  const tasksQuery = useQuery({
    queryKey: ["tasks", activeStoreId],
    queryFn: () => execApi.listTasks(activeStoreId!),
    enabled: !!activeStoreId && tab === "tasks",
  });

  const ticketsQuery = useQuery({
    queryKey: ["tickets", activeStoreId],
    queryFn: () => execApi.listTickets(activeStoreId!),
    enabled: !!activeStoreId && tab === "tickets",
  });

  const notificationsQuery = useQuery({
    queryKey: ["notifications", activeStoreId],
    queryFn: () => execApi.listNotifications(activeStoreId!),
    enabled: !!activeStoreId && tab === "notifications",
  });

  const scanMutation = useMutation({
    mutationFn: () => execApi.triggerExecutionScan(activeStoreId!),
    onSuccess: (res) => {
      setActionError(null);
      setScanMessage(
        res.status === "skipped_paused"
          ? "Scan skipped: autonomous execution is currently paused for this store."
          : `Scan ${res.status}: ${res.jobs_enqueued} enqueued, ${res.jobs_deduplicated} deduplicated.`
      );
      queryClient.invalidateQueries({ queryKey: ["execution-jobs", activeStoreId] });
      queryClient.invalidateQueries({ queryKey: ["execution-state", activeStoreId] });
    },
    onError: (err) => {
      setActionError(err instanceof ApiError ? err.message : "Scan failed.");
    },
  });

  const pauseMutation = useMutation({
    mutationFn: ({ action, reason }: { action: "pause" | "resume"; reason: string }) =>
      action === "pause"
        ? execApi.pauseExecution(activeStoreId!, reason || undefined)
        : execApi.resumeExecution(activeStoreId!, reason || undefined),
    onSuccess: () => {
      setPauseModal(null);
      queryClient.invalidateQueries({ queryKey: ["execution-state", activeStoreId] });
    },
  });

  const reconcileMutation = useMutation({
    mutationFn: ({
      jobId,
      resolution,
      note,
    }: {
      jobId: string;
      resolution: "confirm_completed" | "mark_failed";
      note: string;
    }) =>
      execApi.reconcileExecutionJob(activeStoreId!, jobId, {
        resolution,
        operator_note: note,
      }),
    onSuccess: () => {
      setActionError(null);
      setReconcileModal(null);
      queryClient.invalidateQueries({ queryKey: ["execution-jobs", activeStoreId] });
    },
    onError: (err) => {
      setReconcileModal(null);
      setActionError(err instanceof ApiError ? err.message : "Reconciliation failed.");
    },
  });

  if (!activeStoreId) {
    return <EmptyState title="No store selected" description="Select a store to view tasks." />;
  }

  const execStatus = stateQuery.data?.status ?? "active";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Tasks & Autonomous Execution</h1>
          <p className="text-sm text-slate-500">
            Track AUT-11, AUT-12, AUT-13, AUT-22, and AUT-30 jobs, operational tasks, tickets, and notifications.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <StatusBadge label={`Execution: ${execStatus}`} tone={execStatus === "active" ? "green" : "amber"} />
          {execStatus === "active" ? (
            <button
              type="button"
              onClick={() => setPauseModal("pause")}
              className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-2 text-xs font-semibold text-white hover:bg-amber-700"
            >
              <Pause className="h-3.5 w-3.5" />
              Pause
            </button>
          ) : (
            <button
              type="button"
              onClick={() => setPauseModal("resume")}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
            >
              <Play className="h-3.5 w-3.5" />
              Resume
            </button>
          )}
          <button
            type="button"
            disabled={scanMutation.isPending}
            onClick={() => scanMutation.mutate()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Trigger Scan
          </button>
        </div>
      </div>

      {execStatus === "paused" && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
          Autonomous execution is paused for this store
          {stateQuery.data?.reason ? ` (${stateQuery.data.reason})` : ""}. New scans will return{" "}
          <code>skipped_paused</code>.
        </div>
      )}

      {scanMessage && (
        <div className="rounded-lg border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-800">
          {scanMessage}
        </div>
      )}

      {actionError && <ErrorBanner message={actionError} />}

      <div className="flex gap-2 border-b border-slate-200">
        {(
          [
            ["jobs", "Execution Jobs"],
            ["tasks", "Operational Tasks"],
            ["tickets", "Service Tickets"],
            ["notifications", "Notifications"],
          ] as [TabKey, string][]
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
            className={`border-b-2 px-4 py-2 text-sm font-medium ${
              tab === key
                ? "border-indigo-600 text-indigo-600"
                : "border-transparent text-slate-500 hover:text-slate-700"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === "jobs" && (
        <div className="space-y-3">
          {jobsQuery.data?.length ? (
            jobsQuery.data.map((job) => {
              const targetRef =
                job.linked_task_id ??
                job.linked_ticket_id ??
                (typeof job.payload_json?.task_ref === "string"
                  ? job.payload_json.task_ref
                  : undefined);
              const createdLabel = (() => {
                const d = new Date(job.created_at);
                return Number.isNaN(d.getTime()) ? job.created_at : d.toLocaleString();
              })();
              return (
              <div key={job.id} className="rounded-xl border border-slate-200 bg-white p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-semibold text-indigo-600">
                      {job.activity_code} ({job.classification})
                    </span>
                    <StatusBadge label={job.status} />
                    <span className="font-mono text-[11px] text-slate-400">
                      #{job.id.slice(0, 8)}
                    </span>
                    {targetRef && (
                      <span className="truncate text-[11px] text-slate-500">
                        Target: {targetRef.slice(0, 18)}
                      </span>
                    )}
                    <span className="text-[11px] text-slate-400">{createdLabel}</span>
                  </div>
                  {job.status === "reconciliation_required" && (
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() =>
                          setReconcileModal({ jobId: job.id, resolution: "confirm_completed" })
                        }
                        className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                      >
                        Confirm Completed
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          setReconcileModal({ jobId: job.id, resolution: "mark_failed" })
                        }
                        className="rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50"
                      >
                        Mark Failed
                      </button>
                    </div>
                  )}
                </div>
                {job.error_summary && (
                  <p className="mt-2 text-xs text-rose-700">{job.error_summary}</p>
                )}
                {job.verification_evidence_json && (
                  <pre className="mt-2 max-h-32 overflow-auto rounded-lg bg-slate-50 p-2.5 text-xs text-slate-700">
                    {JSON.stringify(job.verification_evidence_json, null, 2)}
                  </pre>
                )}
              </div>
              );
            })
          ) : (
            <EmptyState title="No execution jobs" description="No autonomous execution jobs found." />
          )}
        </div>
      )}

      {tab === "tasks" && (
        <div className="space-y-2">
          {tasksQuery.data?.length ? (
            tasksQuery.data.map((task) => (
              <div
                key={task.id}
                className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm"
              >
                <div>
                  <div className="font-medium text-slate-900">{task.title}</div>
                  <div className="text-xs text-slate-500">
                    {[
                      task.task_ref || task.task_type,
                      `Escalation level: ${task.escalation_level}`,
                      task.due_at ? `Due: ${task.due_at}` : null,
                    ]
                      .filter(Boolean)
                      .join(" • ")}
                  </div>
                </div>
                <div className="flex gap-2">
                  <StatusBadge label={task.priority} />
                  <StatusBadge label={task.status} />
                </div>
              </div>
            ))
          ) : (
            <EmptyState title="No tasks" description="No operational tasks recorded." />
          )}
        </div>
      )}

      {tab === "tickets" && (
        <div className="space-y-2">
          {ticketsQuery.data?.length ? (
            ticketsQuery.data.map((ticket) => (
              <div
                key={ticket.id}
                className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm"
              >
                <div>
                  <div className="font-medium text-slate-900">{ticket.title}</div>
                  <div className="text-xs text-slate-500">
                    Queue: {ticket.assigned_queue ?? ticket.queue ?? "—"}
                  </div>
                </div>
                <div className="flex gap-2">
                  <StatusBadge label={ticket.priority} />
                  <StatusBadge label={ticket.status} />
                </div>
              </div>
            ))
          ) : (
            <EmptyState title="No service tickets" description="No service tickets recorded." />
          )}
        </div>
      )}

      {tab === "notifications" && (
        <div className="space-y-2">
          {notificationsQuery.data?.length ? (
            notificationsQuery.data.map((notif) => (
              <div
                key={notif.id}
                className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-indigo-600">
                    {notif.notification_type} ({notif.recipient_type})
                  </span>
                  <span className="text-xs text-slate-500">
                    Level {notif.escalation_level} • {notif.sent_at_sim_time}
                  </span>
                </div>
                <p className="mt-1 text-slate-800">{notif.message}</p>
              </div>
            ))
          ) : (
            <EmptyState title="No notifications" description="No simulated notifications sent yet." />
          )}
        </div>
      )}

      <ConfirmModal
        open={pauseModal !== null}
        title={pauseModal === "pause" ? "Pause Autonomous Execution" : "Resume Autonomous Execution"}
        description="Optionally record a reason for this state change."
        confirmLabel={pauseModal === "pause" ? "Pause" : "Resume"}
        requireReason={false}
        maxLength={500}
        isPending={pauseMutation.isPending}
        onCancel={() => setPauseModal(null)}
        onConfirm={(reason) => {
          if (pauseModal) pauseMutation.mutate({ action: pauseModal, reason });
        }}
      />

      <ConfirmModal
        open={reconcileModal !== null}
        title={
          reconcileModal?.resolution === "confirm_completed"
            ? "Confirm Job Completed"
            : "Mark Job Failed"
        }
        description="Provide an operator note for the audit log."
        confirmLabel="Submit Reconciliation"
        requireReason={true}
        reasonLabel="Operator Note"
        isPending={reconcileMutation.isPending}
        onCancel={() => setReconcileModal(null)}
        onConfirm={(note) => {
          if (reconcileModal) {
            reconcileMutation.mutate({ ...reconcileModal, note });
          }
        }}
      />
    </div>
  );
}

