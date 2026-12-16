import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as copilotApi from "../api/copilot";
import { ApiError } from "../api/client";
import { ConfirmModal } from "../components/common/ConfirmModal";
import { EmptyState } from "../components/common/EmptyState";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { StatusBadge } from "../components/common/StatusBadge";
import { useStore } from "../context/StoreContext";

export function ApprovalsPage() {
  const { activeStoreId } = useStore();
  const queryClient = useQueryClient();
  const [statusFilter, setStatusFilter] = useState("pending");
  const [modal, setModal] = useState<{
    approvalId: string;
    action: "approve" | "reject";
  } | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const approvalsQuery = useQuery({
    queryKey: ["approvals", activeStoreId, statusFilter],
    queryFn: () =>
      copilotApi.listApprovals({
        ...(statusFilter ? { approval_status: statusFilter } : {}),
        ...(activeStoreId ? { store_id: activeStoreId } : {}),
      }),
    enabled: !!activeStoreId,
    refetchInterval: 15_000,
  });

  const decideMutation = useMutation({
    mutationFn: async ({
      approvalId,
      action,
      reason,
    }: {
      approvalId: string;
      action: "approve" | "reject";
      reason: string;
    }): Promise<unknown> =>
      action === "approve"
        ? copilotApi.approveRequest(approvalId, reason)
        : copilotApi.rejectRequest(approvalId, reason),
    onSuccess: () => {
      setActionError(null);
      setModal(null);
      queryClient.invalidateQueries({ queryKey: ["approvals"] });
    },
    onError: (err) => {
      setModal(null);
      setActionError(err instanceof ApiError ? err.message : "Approval decision failed.");
    },
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Human Approval Management</h1>
          <p className="text-sm text-slate-500">
            Review and decide H-type approvals (AUT-12, AUT-13, and H-policy MCP actions).
          </p>
        </div>

        <select
          aria-label="Filter approvals by status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
        >
          <option value="pending">Pending</option>
          <option value="approved">Approved</option>
          <option value="rejected">Rejected</option>
          <option value="expired">Expired</option>
          <option value="">All</option>
        </select>
      </div>

      {actionError && <ErrorBanner message={actionError} />}
      {approvalsQuery.error && (
        <ErrorBanner
          message="Failed to load approval requests."
          onRetry={() => approvalsQuery.refetch()}
        />
      )}

      <div className="space-y-3">
        {approvalsQuery.data?.length ? (
          approvalsQuery.data.map((req) => (
            <div
              key={req.id}
              className="rounded-xl border border-slate-200 bg-white p-5"
            >
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-semibold text-indigo-600">
                      {req.activity_code}
                    </span>
                    <StatusBadge label={req.approval_status} />
                    <StatusBadge label={`exec: ${req.execution_status}`} />
                  </div>
                  <div className="mt-1 text-sm font-semibold text-slate-900">
                    {req.target_type} ({req.target_id})
                  </div>
                  <div className="mt-0.5 text-xs text-slate-500">
                    Channel: {req.source_channel} • Created: {req.created_at}
                  </div>
                </div>

                {req.approval_status === "pending" && (
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => setModal({ approvalId: req.id, action: "approve" })}
                      className="rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
                    >
                      Approve
                    </button>
                    <button
                      type="button"
                      onClick={() => setModal({ approvalId: req.id, action: "reject" })}
                      className="rounded-lg border border-rose-300 bg-white px-3.5 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-50"
                    >
                      Reject
                    </button>
                  </div>
                )}
              </div>

              <pre className="mt-3 max-h-40 overflow-auto rounded-lg bg-slate-50 p-3 text-xs text-slate-700">
                {JSON.stringify(req.payload_json, null, 2)}
              </pre>

              {req.decision_reason && (
                <div className="mt-2 text-xs text-slate-600">
                  Decision reason: {req.decision_reason}
                </div>
              )}
            </div>
          ))
        ) : (
          <EmptyState
            title="No approval requests"
            description="There are no H-type approval requests matching the current filter."
          />
        )}
      </div>

      <ConfirmModal
        open={modal !== null}
        title={modal?.action === "approve" ? "Approve H-Type Request" : "Reject H-Type Request"}
        description={
          modal?.action === "approve"
            ? "Approving will commit the governed operation and verify source-system state."
            : "Rejecting will cancel the pending purchase, transfer, or tool request."
        }
        confirmLabel={modal?.action === "approve" ? "Approve & Execute" : "Reject"}
        requireReason={true}
        reasonLabel="Decision Reason"
        reasonPlaceholder="Enter reason for audit log..."
        isPending={decideMutation.isPending}
        onCancel={() => setModal(null)}
        onConfirm={(reason) => {
          if (modal) {
            decideMutation.mutate({ ...modal, reason });
          }
        }}
      />
    </div>
  );
}
