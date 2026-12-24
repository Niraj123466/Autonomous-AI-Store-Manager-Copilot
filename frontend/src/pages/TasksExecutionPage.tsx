import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pause, Play, RefreshCw } from "lucide-react";
import * as execApi from "../api/executions";
import { ApiError } from "../api/client";
import { Button } from "../components/common/Button";
import { ConfirmModal } from "../components/common/ConfirmModal";
import { EmptyState } from "../components/common/EmptyState";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { StatusBadge, inferBadgeTone } from "../components/common/StatusBadge";
import { useStore } from "../context/StoreContext";
import { useToast } from "../context/ToastContext";
import {
  formatActivityLabel,
  formatAlertMessage,
  formatClassification,
  formatComplaintTitle,
  formatDateTime,
  formatExecutionReason,
  formatNotificationType,
  formatQueueLabel,
  formatRecipientType,
  formatStatusLabel,
  formatTaskRefLabel,
} from "../utils/displayLabels";

type TabKey = "jobs" | "tasks" | "tickets" | "notifications";

export function TasksExecutionPage() {
  const { activeStoreId } = useStore();
  const queryClient = useQueryClient();
  const toast = useToast();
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
      const msg =
        res.status === "skipped_paused"
          ? "Check skipped: automatic task handling is currently paused for this store."
          : res.jobs_enqueued > 0
            ? `Task scan queued ${res.jobs_enqueued} task(s) for background execution (${res.jobs_deduplicated} already in progress).`
            : `Task scan complete: no new tasks queued (${res.jobs_deduplicated} already in progress).`;
      setScanMessage(msg);
      if (res.status !== "skipped_paused") {
        toast.info(msg);
      }
      queryClient.invalidateQueries({ queryKey: ["execution-jobs", activeStoreId] });
      queryClient.invalidateQueries({ queryKey: ["execution-state", activeStoreId] });
    },
    onError: (err) => {
      const msg = err instanceof ApiError ? err.message : "Scan failed.";
      setActionError(msg);
      toast.error(msg);
    },
  });

  const pauseMutation = useMutation({
    mutationFn: ({ action, reason }: { action: "pause" | "resume"; reason: string }) =>
      action === "pause"
        ? execApi.pauseExecution(activeStoreId!, reason || undefined)
        : execApi.resumeExecution(activeStoreId!, reason || undefined),
    onSuccess: (_data, variables) => {
      setPauseModal(null);
      queryClient.invalidateQueries({ queryKey: ["execution-state", activeStoreId] });
      toast.success(
        variables.action === "pause"
          ? "Automatic task handling paused."
          : "Automatic task handling resumed."
      );
    },
    onError: (err) => {
      setPauseModal(null);
      const msg = err instanceof ApiError ? err.message : "Failed to update task handling state.";
      setActionError(msg);
      toast.error(msg);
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
      toast.success("Task outcome saved.");
    },
    onError: (err) => {
      setReconcileModal(null);
      const msg = err instanceof ApiError ? err.message : "Reconciliation failed.";
      setActionError(msg);
      toast.error(msg);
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
          <h1 className="page-title">Tasks &amp; Progress</h1>
          <p className="page-subtitle">
            Track automated tasks, store tasks, maintenance requests, and alerts.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <StatusBadge
            label={`Automatic handling: ${formatStatusLabel(execStatus)}`}
            tone={execStatus === "active" ? "green" : "amber"}
          />
          {execStatus === "active" ? (
            <button
              type="button"
              onClick={() => setPauseModal("pause")}
              className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-amber-700"
            >
              <Pause className="h-3.5 w-3.5" />
              Pause
            </button>
          ) : (
            <button
              type="button"
              onClick={() => setPauseModal("resume")}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-emerald-700"
            >
              <Play className="h-3.5 w-3.5" />
              Resume
            </button>
          )}
          <Button
            variant="primary"
            loading={scanMutation.isPending}
            loadingText="Checking tasks..."
            icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />}
            onClick={() => {
              if (scanMutation.isPending) return;
              scanMutation.mutate();
            }}
          >
            Check for New Tasks
          </Button>
        </div>
      </div>

      {execStatus === "paused" && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
          Automatic task handling is paused for this store
          {stateQuery.data?.reason ? ` (${stateQuery.data.reason})` : ""}. New checks will be
          skipped until resumed.
        </div>
      )}

      {scanMessage && (
        <div className="rounded-lg border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-800">
          {scanMessage}
        </div>
      )}

      {actionError && <ErrorBanner message={actionError} />}

      <p className="text-sm text-slate-600">
        Routine tasks can be handled automatically. Purchases, stock transfers and other actions
        requiring manager approval will wait for your approval before proceeding.
      </p>

      <div className="flex flex-wrap gap-2 border-b border-slate-200">
        {(
          [
            ["jobs", "Task Progress"],
            ["tasks", "Store Tasks"],
            ["tickets", "Maintenance & Issue Requests"],
            ["notifications", "Alerts"],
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
                      {formatActivityLabel(job.activity_code)} ({formatClassification(job.classification)})
                    </span>
                    <StatusBadge
                      label={formatStatusLabel(job.status)}
                      tone={inferBadgeTone(job.status)}
                    />
                    <span className="meta-text tabular-nums">{createdLabel}</span>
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
                  <p className="mt-2 text-xs text-slate-700">
                    {formatExecutionReason(job.error_summary)}
                  </p>
                )}
                <details className="mt-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-600">
                  <summary className="cursor-pointer select-none font-medium text-slate-500 hover:text-slate-700">
                    Technical details
                  </summary>
                  <div className="mt-1.5 space-y-1 text-xs text-slate-500">
                    <div>
                      Job: <span className="font-mono">#{job.id.slice(0, 8)}</span>
                      {" • "}Activity: {job.activity_code}
                      {targetRef ? (
                        <>
                          {" • "}Target: <span className="font-mono">{targetRef}</span>
                        </>
                      ) : null}
                    </div>
                    {job.error_summary && job.error_summary !== formatExecutionReason(job.error_summary) && (
                      <div>
                        Reason code: <span className="font-mono">{job.error_summary}</span>
                      </div>
                    )}
                    {job.verification_evidence_json && (
                      <pre className="mt-1 max-h-32 overflow-auto rounded bg-white p-2 text-xs text-slate-700">
                        {JSON.stringify(job.verification_evidence_json, null, 2)}
                      </pre>
                    )}
                  </div>
                </details>
              </div>
              );
            })
          ) : (
            <EmptyState
              title="No automated tasks"
              description="No automated task progress records found."
            />
          )}
        </div>
      )}

      {tab === "tasks" && (
        <div className="space-y-2">
          {tasksQuery.data?.length ? (
            tasksQuery.data.map((task) => (
              <div
                key={task.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm"
              >
                <div className="min-w-0">
                  <div className="font-medium text-slate-900">{task.title}</div>
                  <div className="text-xs text-slate-500">
                    {[
                      formatTaskRefLabel(task.task_ref || task.task_type),
                      `Escalation level: ${task.escalation_level}`,
                      task.due_at ? `Due: ${formatDateTime(task.due_at)}` : null,
                    ]
                      .filter(Boolean)
                      .join(" • ")}
                  </div>
                </div>
                <div className="flex gap-2">
                  <StatusBadge label={formatStatusLabel(task.priority)} tone={inferBadgeTone(task.priority)} />
                  <StatusBadge label={formatStatusLabel(task.status)} tone={inferBadgeTone(task.status)} />
                </div>
              </div>
            ))
          ) : (
            <EmptyState title="No store tasks" description="No store tasks recorded." />
          )}
        </div>
      )}

      {tab === "tickets" && (
        <div className="space-y-2">
          {ticketsQuery.data?.length ? (
            ticketsQuery.data.map((ticket) => (
              <div
                key={ticket.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm"
              >
                <div className="min-w-0">
                  <div className="font-medium text-slate-900">
                    {formatComplaintTitle(ticket.title)}
                  </div>
                  <div className="text-xs text-slate-500">
                    Queue: {formatQueueLabel(ticket.assigned_queue ?? ticket.queue)}
                  </div>
                </div>
                <div className="flex gap-2">
                  <StatusBadge label={formatStatusLabel(ticket.priority)} tone={inferBadgeTone(ticket.priority)} />
                  <StatusBadge label={formatStatusLabel(ticket.status)} tone={inferBadgeTone(ticket.status)} />
                </div>
              </div>
            ))
          ) : (
            <EmptyState
              title="No maintenance or issue requests"
              description="No maintenance or issue requests recorded."
            />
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
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-indigo-600">
                    {formatNotificationType(notif.notification_type)} ({formatRecipientType(notif.recipient_type)})
                  </span>
                  <span className="text-xs text-slate-500">
                    Level {notif.escalation_level} • {formatDateTime(notif.sent_at_sim_time)}
                  </span>
                </div>
                <p className="mt-1 text-slate-800">{formatAlertMessage(notif.message)}</p>
              </div>
            ))
          ) : (
            <EmptyState title="No alerts" description="No store alerts sent yet." />
          )}
        </div>
      )}

      <ConfirmModal
        open={pauseModal !== null}
        title={pauseModal === "pause" ? "Pause Automatic Task Handling" : "Resume Automatic Task Handling"}
        description="Optionally record a reason for this change."
        confirmLabel={pauseModal === "pause" ? "Pause" : "Resume"}
        loadingText={pauseModal === "pause" ? "Pausing..." : "Resuming..."}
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
            ? "Confirm Task Completed"
            : "Mark Task Failed"
        }
        description="Add a short note explaining this outcome for the audit log."
        confirmLabel="Save Outcome"
        loadingText="Saving..."
        requireReason={true}
        reasonLabel="Manager Note"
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

