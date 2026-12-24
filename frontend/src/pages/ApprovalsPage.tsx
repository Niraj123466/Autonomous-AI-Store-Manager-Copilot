import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as copilotApi from "../api/copilot";
import * as storeApi from "../api/stores";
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
  formatChannel,
  formatDateTime,
  formatStatusLabel,
  formatTargetType,
} from "../utils/displayLabels";

export function ApprovalsPage() {
  const { activeStoreId } = useStore();
  const queryClient = useQueryClient();
  const toast = useToast();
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

  const inventoryQuery = useQuery({
    queryKey: ["inventory", activeStoreId],
    queryFn: () => storeApi.getInventory(activeStoreId!),
    enabled: !!activeStoreId,
  });

  const skuById = new Map<string, string>();
  const whIndexById = new Map<string, string>();
  const inventoryItems = Array.isArray(inventoryQuery.data) ? inventoryQuery.data : [];
  for (const item of inventoryItems) {
    if (item.sku_id && !skuById.has(item.sku_id)) {
      const label =
        item.sku_name && item.sku_code
          ? `${item.sku_name} (${item.sku_code})`
          : item.sku_name || item.sku_code;
      if (label) skuById.set(item.sku_id, label);
    }
    if (item.warehouse_id && !whIndexById.has(item.warehouse_id)) {
      whIndexById.set(item.warehouse_id, `Storage #${whIndexById.size + 1}`);
    }
  }

  function buildSummaryItems(payload: Record<string, unknown>, targetType: string) {
    const items: Array<{ label: string; value: string }> = [];
    const str = (key: string) =>
      typeof payload[key] === "string" && payload[key].trim().length > 0
        ? payload[key].trim()
        : null;
    const num = (key: string) =>
      typeof payload[key] === "number" && Number.isFinite(payload[key])
        ? String(payload[key])
        : typeof payload[key] === "string" && payload[key].trim().length > 0
          ? payload[key].trim()
          : null;

    const skuId = str("sku_id");
    const product =
      str("sku_name") ??
      str("product_name") ??
      (skuId ? skuById.get(skuId) : null) ??
      str("sku_code");
    if (product) {
      items.push({ label: "Product", value: product });
    }

    const quantity = num("requested_quantity") ?? num("quantity");
    if (quantity) {
      items.push({ label: "Quantity", value: `${quantity} unit(s)` });
    }

    if (targetType === "purchase_requisition") {
      const supplier = str("supplier_name") ?? str("supplier_code") ?? str("supplier_id");
      if (supplier) {
        items.push({
          label: "Supplier",
          value: str("supplier_name") ?? str("supplier_code") ?? `Supplier #${supplier.slice(0, 8)}`,
        });
      }
    }

    if (targetType === "transfer_request") {
      const fromId = str("from_warehouse_id");
      const toId = str("to_warehouse_id");
      const fromLabel =
        str("from_warehouse_name") ??
        str("from_warehouse_code") ??
        (fromId ? whIndexById.get(fromId) ?? `Location #${fromId.slice(0, 8)}` : null);
      const toLabel =
        str("to_warehouse_name") ??
        str("to_warehouse_code") ??
        (toId ? whIndexById.get(toId) ?? `Location #${toId.slice(0, 8)}` : null);
      if (fromLabel) items.push({ label: "From", value: fromLabel });
      if (toLabel) items.push({ label: "To", value: toLabel });
    }

    const reason = str("reason");
    if (reason) {
      items.push({ label: "Reason", value: reason });
    }

    return items;
  }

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
    onSuccess: (_data, variables) => {
      setActionError(null);
      setModal(null);
      queryClient.invalidateQueries({ queryKey: ["approvals"] });
      if (variables.action === "approve") {
        toast.success("Approval submitted. Action queued for execution — track progress in Tasks & Progress.");
      } else {
        toast.info("Request rejected.");
      }
    },
    onError: (err) => {
      setModal(null);
      const msg = err instanceof ApiError ? err.message : "Approval decision failed.";
      setActionError(msg);
      toast.error(msg);
    },
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="page-title">Approvals</h1>
          <p className="page-subtitle">
            Review and approve or reject actions that need a manager&apos;s decision before proceeding.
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
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="card-title">
                      {formatActivityLabel(req.activity_code) !== req.activity_code
                        ? formatActivityLabel(req.activity_code)
                        : formatTargetType(req.target_type)}
                    </h2>
                    <StatusBadge
                      label={formatStatusLabel(req.approval_status)}
                      tone={inferBadgeTone(req.approval_status)}
                    />
                    <StatusBadge
                      label={`Execution: ${formatStatusLabel(req.execution_status)}`}
                      tone={inferBadgeTone(`exec: ${req.execution_status}`)}
                    />
                  </div>
                  <div className="meta-text mt-0.5 tabular-nums">
                    Source: {formatChannel(req.source_channel)} • Created:{" "}
                    {formatDateTime(req.created_at)}
                  </div>
                </div>

                {req.approval_status === "pending" && (
                  <div className="flex gap-2">
                    <Button
                      variant="success"
                      loading={
                        decideMutation.isPending &&
                        decideMutation.variables?.approvalId === req.id &&
                        decideMutation.variables?.action === "approve"
                      }
                      loadingText="Submitting..."
                      disabled={decideMutation.isPending && decideMutation.variables?.approvalId === req.id}
                      onClick={() => {
                        if (decideMutation.isPending) return;
                        setModal({ approvalId: req.id, action: "approve" });
                      }}
                    >
                      Approve
                    </Button>
                    <Button
                      variant="danger"
                      loading={
                        decideMutation.isPending &&
                        decideMutation.variables?.approvalId === req.id &&
                        decideMutation.variables?.action === "reject"
                      }
                      loadingText="Submitting..."
                      disabled={decideMutation.isPending && decideMutation.variables?.approvalId === req.id}
                      onClick={() => {
                        if (decideMutation.isPending) return;
                        setModal({ approvalId: req.id, action: "reject" });
                      }}
                    >
                      Reject
                    </Button>
                  </div>
                )}
              </div>

              {(() => {
                const summaryItems = buildSummaryItems(req.payload_json ?? {}, req.target_type);
                return summaryItems.length > 0 ? (
                  <dl className="mt-3 grid gap-2 rounded-lg bg-slate-50 px-3 py-2.5 text-xs sm:grid-cols-2 lg:grid-cols-4">
                    {summaryItems.map((item) => (
                      <div
                        key={item.label}
                        className={item.label === "Reason" ? "min-w-0 sm:col-span-2 lg:col-span-4" : "min-w-0"}
                      >
                        <dt className="meta-text font-medium">{item.label}</dt>
                        <dd
                          className={
                            item.label === "Reason"
                              ? "break-words font-medium text-slate-900"
                              : "truncate font-medium text-slate-900"
                          }
                          title={item.value}
                        >
                          {item.value}
                        </dd>
                      </div>
                    ))}
                  </dl>
                ) : (
                  <p className="mt-3 text-xs text-slate-500">
                    Additional request details are available under Technical details below.
                  </p>
                );
              })()}

              <details className="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
                <summary className="cursor-pointer select-none font-medium text-slate-500 hover:text-slate-700">
                  Technical details
                </summary>
                <div className="mt-2 space-y-1 text-xs text-slate-500">
                  <div>
                    Activity: {req.activity_code} • Target ID: {req.target_id}
                  </div>
                  <pre className="max-h-40 overflow-auto rounded bg-white p-2 text-xs text-slate-700">
                    {JSON.stringify(req.payload_json, null, 2)}
                  </pre>
                </div>
              </details>

              {req.decision_reason && (
                <div className="mt-2 text-xs text-slate-600">
                  Decision reason: {req.decision_reason}
                </div>
              )}
            </div>
          ))
        ) : (
          <EmptyState
            title="No actions awaiting approval"
            description="There are no approval requests matching the selected filter."
          />
        )}
      </div>

      <ConfirmModal
        open={modal !== null}
        title={modal?.action === "approve" ? "Approve Action" : "Reject Action"}
        description={
          modal?.action === "approve"
            ? "Approving will carry out this action and confirm that the store system is updated."
            : "Rejecting will cancel this pending request. No changes will be made."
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
