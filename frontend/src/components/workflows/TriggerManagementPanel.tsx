import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, Clock, Play, Power, Zap } from "lucide-react";
import {
  createWorkflowTrigger,
  disableWorkflowTrigger,
  enableWorkflowTrigger,
  listWorkflowExecutions,
  listWorkflowTriggers,
} from "../../api/workflows";
import {
  SUPPORTED_BUSINESS_EVENTS,
  type ClockMode,
  type TriggerType,
  type WorkflowDefinitionRead,
  type WorkflowExecutionRead,
  type WorkflowTriggerRead,
} from "../../types/workflow";

interface Props {
  storeId: string | null;
  workflows: WorkflowDefinitionRead[];
}

export function TriggerManagementPanel({ storeId, workflows }: Props) {
  const [triggers, setTriggers] = useState<WorkflowTriggerRead[]>([]);
  const [executions, setExecutions] = useState<WorkflowExecutionRead[]>([]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const publishedWorkflows = useMemo(
    () => workflows.filter((w) => w.status === "published"),
    [workflows],
  );

  const [selectedWfId, setSelectedWfId] = useState("");
  const [activityDefId, setActivityDefId] = useState("");
  const [triggerType, setTriggerType] = useState<TriggerType>("schedule");
  const [scheduleCron, setScheduleCron] = useState("0 6 * * *");
  const [clockMode, setClockMode] = useState<ClockMode>("simulated");
  const [eventType, setEventType] = useState<string>(SUPPORTED_BUSINESS_EVENTS[0]);
  const [eventFilterText, setEventFilterText] = useState("{}");
  const [cooldownSeconds, setCooldownSeconds] = useState(300);

  async function refresh() {
    try {
      const [trigs, exes] = await Promise.all([
        listWorkflowTriggers(storeId),
        listWorkflowExecutions(storeId),
      ]);
      setTriggers(trigs);
      setExecutions(exes);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load triggers.");
    }
  }

  useEffect(() => {
    void refresh();
  }, [storeId]);

  useEffect(() => {
    if (!selectedWfId && publishedWorkflows.length > 0) {
      setSelectedWfId(publishedWorkflows[0].id);
    }
  }, [publishedWorkflows, selectedWfId]);

  async function handleCreateTrigger() {
    if (!selectedWfId || !activityDefId.trim()) {
      setErrorMsg("Select a published workflow and provide an Activity Definition ID.");
      return;
    }
    let parsedFilter: Record<string, unknown> = {};
    if (triggerType === "business_event") {
      try {
        parsedFilter = JSON.parse(eventFilterText) as Record<string, unknown>;
      } catch {
        setErrorMsg("Event filter must be valid JSON.");
        return;
      }
    }
    setBusy(true);
    setErrorMsg(null);
    try {
      const created = await createWorkflowTrigger({
        activity_definition_id: activityDefId.trim(),
        workflow_definition_id: selectedWfId,
        trigger_type: triggerType,
        store_id: storeId,
        is_enabled: true,
        schedule_cron: triggerType === "schedule" ? scheduleCron.trim() : null,
        schedule_clock_mode: clockMode,
        event_type: triggerType === "business_event" ? eventType : null,
        event_filter_json: parsedFilter,
        cooldown_seconds: cooldownSeconds,
      });
      setTriggers((prev) => [created, ...prev]);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to create trigger.");
    } finally {
      setBusy(false);
    }
  }

  async function handleToggle(trig: WorkflowTriggerRead) {
    setBusy(true);
    setErrorMsg(null);
    try {
      const updated = trig.is_enabled
        ? await disableWorkflowTrigger(trig.id)
        : await enableWorkflowTrigger(trig.id);
      setTriggers((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to toggle trigger.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
      <div className="flex items-center gap-2 text-sm font-semibold text-slate-800">
        <Clock className="h-4 w-4 text-indigo-600" />
        <span>Schedules &amp; Recent Runs</span>
      </div>

      {errorMsg && (
        <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* Create Trigger Form */}
      <div className="grid grid-cols-1 gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs md:grid-cols-6">
        <div className="md:col-span-2">
          <label
            htmlFor="trigger-workflow-select"
            className="mb-1 block font-medium text-slate-700"
          >
            Published Workflow
          </label>
          <select
            id="trigger-workflow-select"
            aria-label="Trigger workflow version"
            className="w-full rounded border border-slate-300 bg-white px-2 py-1.5"
            value={selectedWfId}
            onChange={(e) => setSelectedWfId(e.target.value)}
          >
            <option value="">-- Select published workflow --</option>
            {publishedWorkflows.map((w) => (
              <option key={w.id} value={w.id}>
                {w.workflow_key} v{w.version_number}
              </option>
            ))}
          </select>
        </div>

        <div className="md:col-span-2">
          <label
            htmlFor="trigger-activity-def-id"
            className="mb-1 block font-medium text-slate-700"
          >
            Activity Definition ID
          </label>
          <input
            id="trigger-activity-def-id"
            type="text"
            list="activity-definition-options"
            aria-label="Activity Definition ID"
            placeholder="Select or enter activity definition UUID"
            className="w-full rounded border border-slate-300 bg-white px-2 py-1.5 font-mono"
            value={activityDefId}
            onChange={(e) => setActivityDefId(e.target.value)}
          />
          <datalist id="activity-definition-options">
            {Array.from(
              new Set(
                triggers
                  .map((t) => t.activity_definition_id)
                  .filter((id): id is string => Boolean(id)),
              ),
            ).map((id) => (
              <option key={id} value={id} />
            ))}
          </datalist>
          <p className="mt-1 text-[10px] text-slate-500">
            Internal ID — ask an Administrator if unsure.
          </p>
        </div>

        <div>
          <label htmlFor="trigger-type-select" className="mb-1 block font-medium text-slate-700">
            Trigger Type
          </label>
          <select
            id="trigger-type-select"
            aria-label="Trigger Type"
            className="w-full rounded border border-slate-300 bg-white px-2 py-1.5"
            value={triggerType}
            onChange={(e) => setTriggerType(e.target.value as TriggerType)}
          >
            <option value="schedule">Schedule</option>
            <option value="business_event">Business Event</option>
            <option value="manual">Manual</option>
          </select>
        </div>

        <div>
          <label
            htmlFor="trigger-cooldown-input"
            className="mb-1 block font-medium text-slate-700"
          >
            Cooldown (sec)
          </label>
          <input
            id="trigger-cooldown-input"
            type="number"
            min={0}
            aria-label="Cooldown seconds"
            className="w-full rounded border border-slate-300 bg-white px-2 py-1.5"
            value={cooldownSeconds}
            onChange={(e) => setCooldownSeconds(Number(e.target.value))}
          />
        </div>

        {triggerType === "schedule" && (
          <>
            <div className="md:col-span-2">
              <label className="mb-1 block font-medium text-slate-700">Cron Expression</label>
              <input
                type="text"
                aria-label="Cron Expression"
                className="w-full rounded border border-slate-300 bg-white px-2 py-1.5 font-mono"
                value={scheduleCron}
                onChange={(e) => setScheduleCron(e.target.value)}
              />
            </div>
            <div>
              <label className="mb-1 block font-medium text-slate-700">Clock Mode</label>
              <select
                aria-label="Clock Mode"
                className="w-full rounded border border-slate-300 bg-white px-2 py-1.5"
                value={clockMode}
                onChange={(e) => setClockMode(e.target.value as ClockMode)}
              >
                <option value="simulated">Store Time</option>
                <option value="wall_utc">Real-World Time (UTC)</option>
              </select>
            </div>
          </>
        )}

        {triggerType === "business_event" && (
          <>
            <div className="md:col-span-2">
              <label className="mb-1 block font-medium text-slate-700">Event Type</label>
              <select
                aria-label="Event Type"
                className="w-full rounded border border-slate-300 bg-white px-2 py-1.5"
                value={eventType}
                onChange={(e) => setEventType(e.target.value)}
              >
                {SUPPORTED_BUSINESS_EVENTS.map((ev) => (
                  <option key={ev} value={ev}>
                    {ev}
                  </option>
                ))}
              </select>
            </div>
            <div className="md:col-span-2">
              <label className="mb-1 block font-medium text-slate-700">
                Event Filter (optional JSON)
              </label>
              <input
                type="text"
                aria-label="Event Filter JSON"
                className="w-full rounded border border-slate-300 bg-white px-2 py-1.5 font-mono"
                value={eventFilterText}
                onChange={(e) => setEventFilterText(e.target.value)}
              />
            </div>
          </>
        )}

        <div className="flex items-end md:col-span-2">
          <button
            type="button"
            disabled={busy || publishedWorkflows.length === 0}
            onClick={() => void handleCreateTrigger()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            <Zap className="h-3.5 w-3.5" />
            <span>Create Trigger</span>
          </button>
        </div>
      </div>

      {/* Configured Triggers */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
            Configured Triggers ({triggers.length})
          </h3>
          {triggers.length === 0 ? (
            <p className="text-xs text-slate-400">No triggers configured for this store.</p>
          ) : (
            <div className="space-y-2">
              {triggers.map((t) => (
                <div
                  key={t.id}
                  className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 p-2.5 text-xs"
                >
                  <div>
                    <div className="font-medium text-slate-900">
                      {t.trigger_type === "schedule"
                        ? `Schedule: ${t.schedule_cron} (${t.schedule_clock_mode})`
                        : t.trigger_type === "business_event"
                          ? `Event: ${t.event_type}`
                          : "Manual Trigger"}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      Cooldown: {t.cooldown_seconds}s
                      {t.next_fire_at ? ` · Next: ${new Date(t.next_fire_at).toLocaleString()}` : ""}
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleToggle(t)}
                    className={`inline-flex items-center gap-1 rounded px-2 py-1 text-[11px] font-medium ${
                      t.is_enabled
                        ? "bg-emerald-50 text-emerald-700 hover:bg-emerald-100"
                        : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                    }`}
                  >
                    <Power className="h-3 w-3" />
                    <span>{t.is_enabled ? "Enabled" : "Disabled"}</span>
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Recent Executions */}
        <div>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
            Recent Executions ({executions.length})
          </h3>
          {executions.length === 0 ? (
            <p className="text-xs text-slate-400">No workflow executions recorded yet.</p>
          ) : (
            <div className="space-y-2">
              {executions.slice(0, 10).map((ex) => (
                <div
                  key={ex.id}
                  className="flex items-center justify-between rounded-lg border border-slate-200 p-2.5 text-xs"
                >
                  <div className="flex items-center gap-2">
                    <Play className="h-3.5 w-3.5 text-slate-400" />
                    <div>
                      <div className="font-mono text-[11px] text-slate-800">
                        {ex.trigger_type} · {ex.id.slice(0, 8)}
                      </div>
                      <div className="text-[10px] text-slate-500">
                        {new Date(ex.created_at).toLocaleString()}
                      </div>
                    </div>
                  </div>
                  <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-700">
                    {ex.status}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}

