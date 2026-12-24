import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import * as auditApi from "../api/audit";
import { EmptyState } from "../components/common/EmptyState";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { StatusBadge, inferBadgeTone } from "../components/common/StatusBadge";
import { useAuth } from "../context/AuthContext";
import { useStore } from "../context/StoreContext";
import {
  formatAuditEventLabel,
  formatStatusLabel,
  formatVisibilityScope,
} from "../utils/displayLabels";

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
          <h1 className="page-title">Audit Logs</h1>
          <p className="page-subtitle">
            {isAdmin
              ? "Record of all system and user activity across your stores."
              : "Record of recent activity for your store."}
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
            aria-label="Filter activity"
            value={eventType}
            onChange={(e) => {
              setOffset(0);
              setEventType(e.target.value);
            }}
            placeholder="Filter activity..."
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
        </div>
      </div>

      {logsQuery.error && (
        <ErrorBanner message="Failed to load audit logs." onRetry={() => logsQuery.refetch()} />
      )}

      <div
        className={`overflow-x-auto rounded-xl border border-slate-200 bg-white transition-opacity ${logsQuery.isFetching ? "opacity-75" : ""}`}
        aria-busy={logsQuery.isFetching || undefined}
      >
        {items.length ? (
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold tracking-wide text-slate-600">
              <tr>
                <th className="whitespace-nowrap px-4 py-3">Date &amp; Time</th>
                <th className="whitespace-nowrap px-4 py-3">Activity</th>
                <th className="whitespace-nowrap px-4 py-3">Result</th>
                <th className="whitespace-nowrap px-4 py-3">Performed By</th>
                <th className="whitespace-nowrap px-4 py-3">Access</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200">
              {items.map((log) => (
                <tr key={log.id} className="hover:bg-slate-50">
                  <td className="px-4 py-3 text-[13px] tabular-nums text-slate-600">
                    {(() => {
                      const raw = log.occurred_at ?? log.created_at ?? "";
                      if (!raw) return "—";
                      const parsed = new Date(raw);
                      return Number.isNaN(parsed.getTime()) ? raw : parsed.toLocaleString();
                    })()}
                  </td>
                  <td className="px-4 py-3 text-slate-900">
                    <div className="font-medium">{formatAuditEventLabel(log.event_type)}</div>
                    <details className="mt-0.5 text-xs text-slate-500">
                      <summary className="cursor-pointer select-none hover:text-slate-700">
                        Technical details
                      </summary>
                      <div className="mt-0.5 font-mono text-xs text-slate-500">
                        {log.event_type}
                      </div>
                    </details>
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge
                      label={formatStatusLabel(log.outcome)}
                      tone={inferBadgeTone(log.outcome)}
                    />
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-600">{log.actor_role ?? "System"}</td>
                  <td className="px-4 py-3 text-[13px] tabular-nums text-slate-600">
                    {formatVisibilityScope(log.visibility_scope)}
                  </td>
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
          disabled={offset === 0 || logsQuery.isFetching}
          onClick={() => setOffset((o) => Math.max(0, o - PAGE_SIZE))}
          className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
        >
          Previous
        </button>
        {logsQuery.isFetching && (
          <span className="meta-text" role="status" aria-live="polite">
            Updating logs...
          </span>
        )}
        <button
          type="button"
          disabled={items.length < PAGE_SIZE || logsQuery.isFetching}
          onClick={() => setOffset((o) => o + PAGE_SIZE)}
          className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
        >
          Next
        </button>
      </div>
    </div>
  );
}
