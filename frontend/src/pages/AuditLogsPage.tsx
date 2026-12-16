import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import * as auditApi from "../api/audit";
import { EmptyState } from "../components/common/EmptyState";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { StatusBadge } from "../components/common/StatusBadge";
import { useAuth } from "../context/AuthContext";
import { useStore } from "../context/StoreContext";

const PAGE_SIZE = 25;

export function AuditLogsPage() {
  const { user } = useAuth();
  const { stores, activeStoreId } = useStore();
  const isAdmin = user?.role === "Administrator";
  const [eventType, setEventType] = useState("");
  const [storeFilter, setStoreFilter] = useState<string>(isAdmin ? "" : (activeStoreId ?? ""));
  const [offset, setOffset] = useState(0);

  const effectiveStoreId = isAdmin ? storeFilter || undefined : activeStoreId ?? undefined;

  const logsQuery = useQuery({
    queryKey: ["audit-logs", effectiveStoreId, eventType, offset],
    queryFn: () =>
      auditApi.listAuditLogs({
        store_id: effectiveStoreId,
        event_type: eventType.trim() || undefined,
        limit: PAGE_SIZE,
        offset,
      }),
    enabled: !!user && (isAdmin || !!activeStoreId),
  });

  const items = logsQuery.data?.items ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Audit Logs</h1>
          <p className="text-sm text-slate-500">
            {isAdmin
              ? "Organization-wide audit trail across all events and stores."
              : "Store-policy-permitted audit events for your assigned store."}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {isAdmin && (
            <select
              aria-label="Filter audit logs by store"
              value={storeFilter}
              onChange={(e) => {
                setOffset(0);
                setStoreFilter(e.target.value);
              }}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            >
              <option value="">All organization stores</option>
              {stores.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.code})
                </option>
              ))}
            </select>
          )}
          <input
            type="text"
            aria-label="Filter by event type"
            value={eventType}
            onChange={(e) => {
              setOffset(0);
              setEventType(e.target.value);
            }}
            placeholder="Filter event type..."
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
        </div>
      </div>

      {logsQuery.error && (
        <ErrorBanner message="Failed to load audit logs." onRetry={() => logsQuery.refetch()} />
      )}

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        {items.length ? (
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3">Timestamp</th>
                <th className="px-4 py-3">Event Type</th>
                <th className="px-4 py-3">Outcome</th>
                <th className="px-4 py-3">Actor Role</th>
                <th className="px-4 py-3">Scope</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200">
              {items.map((log) => (
                <tr key={log.id} className="hover:bg-slate-50">
                  <td className="px-4 py-3 text-xs text-slate-500">
                    {(() => {
                      const raw = log.occurred_at ?? log.created_at ?? "";
                      if (!raw) return "—";
                      const parsed = new Date(raw);
                      return Number.isNaN(parsed.getTime()) ? raw : parsed.toLocaleString();
                    })()}
                  </td>
                  <td className="px-4 py-3 font-medium text-slate-900">{log.event_type}</td>
                  <td className="px-4 py-3">
                    <StatusBadge label={log.outcome} />
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-600">{log.actor_role ?? "system"}</td>
                  <td className="px-4 py-3 text-xs text-slate-500">{log.visibility_scope}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <div className="p-6">
            <EmptyState title="No audit events" description="No audit records match your filters." />
          </div>
        )}
      </div>

      <div className="flex items-center justify-between">
        <button
          type="button"
          disabled={offset === 0}
          onClick={() => setOffset((o) => Math.max(0, o - PAGE_SIZE))}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 disabled:opacity-50"
        >
          Previous
        </button>
        <button
          type="button"
          disabled={items.length < PAGE_SIZE}
          onClick={() => setOffset((o) => o + PAGE_SIZE)}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 disabled:opacity-50"
        >
          Next
        </button>
      </div>
    </div>
  );
}
