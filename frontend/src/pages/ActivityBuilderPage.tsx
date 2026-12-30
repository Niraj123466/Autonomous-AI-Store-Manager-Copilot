import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  GitBranch,
  Link2,
  PlayCircle,
  Plus,
  Save,
  ShieldAlert,
  Sparkles,
  Trash2,
} from "lucide-react";
import {
  archiveWorkflow,
  createWorkflowDraft,
  disableWorkflow,
  generateNlDraft,
  listWorkflowCapabilities,
  listWorkflows,
  publishWorkflow,
  validateWorkflow,
} from "../api/workflows";
import { Button } from "../components/common/Button";
import { TriggerManagementPanel } from "../components/workflows/TriggerManagementPanel";
import { useStore } from "../context/StoreContext";
import { useToast } from "../context/ToastContext";
import {
  formatCapabilityDescription,
  formatDepartmentLabel,
  formatRiskLabel,
} from "../utils/displayLabels";
import type {
  PlannerCapabilityItem,
  WorkflowDefinitionRead,
  WorkflowStepSpec,
  WorkflowValidationResult,
} from "../types/workflow";

const STATUS_BADGE: Record<string, string> = {
  draft: "bg-slate-100 text-slate-700",
  validated: "bg-emerald-100 text-emerald-700",
  published: "bg-indigo-100 text-indigo-700",
  disabled: "bg-amber-100 text-amber-800",
  archived: "bg-rose-100 text-rose-700",
};

function computeNodeLayers(steps: WorkflowStepSpec[]): Record<string, number> {
  const depth: Record<string, number> = {};
  const byKey = new Map(steps.map((s) => [s.step_key, s]));
  const visiting = new Set<string>();

  function getDepth(key: string): number {
    if (depth[key] !== undefined) return depth[key];
    if (visiting.has(key)) return 0;
    visiting.add(key);
    const step = byKey.get(key);
    const deps = step?.depends_on ?? [];
    const maxParent = deps.length ? Math.max(...deps.map((d) => getDepth(d) + 1)) : 0;
    visiting.delete(key);
    depth[key] = maxParent;
    return maxParent;
  }

  for (const s of steps) {
    getDepth(s.step_key);
  }
  return depth;
}

export function ActivityBuilderPage() {
  const { activeStoreId } = useStore();

  const [capabilities, setCapabilities] = useState<PlannerCapabilityItem[]>([]);
  const [workflows, setWorkflows] = useState<WorkflowDefinitionRead[]>([]);
  const [capSearch, setCapSearch] = useState("");

  const [workflowKey, setWorkflowKey] = useState("custom_store_workflow");
  const [steps, setSteps] = useState<WorkflowStepSpec[]>([]);
  const [selectedStepKey, setSelectedStepKey] = useState<string | null>(null);
  const [connectSourceKey, setConnectSourceKey] = useState<string | null>(null);

  const [activeWorkflow, setActiveWorkflow] = useState<WorkflowDefinitionRead | null>(null);
  const [validation, setValidation] = useState<WorkflowValidationResult | null>(null);
  const [isDirty, setIsDirty] = useState(false);

  const [nlGoal, setNlGoal] = useState("");
  const [nlSummary, setNlSummary] = useState<string | null>(null);
  const [stepExplanations, setStepExplanations] = useState<Record<string, string>>({});

  const [pendingAction, setPendingAction] = useState<
    "generate" | "save" | "validate" | "publish" | "disable" | "archive" | null
  >(null);
  const busy = pendingAction !== null;
  const toast = useToast();
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const [caps, wfs] = await Promise.all([
          listWorkflowCapabilities(activeStoreId),
          listWorkflows(activeStoreId),
        ]);
        if (!active) return;
        setCapabilities(caps);
        setWorkflows(wfs);
      } catch (err) {
        if (!active) return;
        setErrorMsg(err instanceof Error ? err.message : "Failed to load builder data.");
      }
    }
    void load();
    return () => {
      active = false;
    };
  }, [activeStoreId]);

  const filteredCapabilities = useMemo(() => {
    const q = capSearch.trim().toLowerCase();
    if (!q) return capabilities;
    return capabilities.filter(
      (c) =>
        c.name.toLowerCase().includes(q) ||
        c.capability_key.toLowerCase().includes(q) ||
        c.department.toLowerCase().includes(q),
    );
  }, [capabilities, capSearch]);

  const capMap = useMemo(
    () => new Map(capabilities.map((c) => [c.capability_key, c])),
    [capabilities],
  );

  const selectedStep = useMemo(
    () => steps.find((s) => s.step_key === selectedStepKey) ?? null,
    [steps, selectedStepKey],
  );

  const nodeLayers = useMemo(() => computeNodeLayers(steps), [steps]);

  const nodePositions = useMemo(() => {
    const columns: Record<number, WorkflowStepSpec[]> = {};
    for (const s of steps) {
      const col = nodeLayers[s.step_key] ?? 0;
      columns[col] = columns[col] ?? [];
      columns[col].push(s);
    }
    const pos: Record<string, { x: number; y: number }> = {};
    for (const [colStr, list] of Object.entries(columns)) {
      const col = Number(colStr);
      list.forEach((s, rowIdx) => {
        pos[s.step_key] = { x: 16 + col * 204, y: 20 + rowIdx * 110 };
      });
    }
    return pos;
  }, [steps, nodeLayers]);

  const isReadOnly =
    activeWorkflow !== null && activeWorkflow.status !== "draft" && !isDirty;

  function markEdited(nextSteps: WorkflowStepSpec[]) {
    setSteps(nextSteps);
    setValidation(null);
    setIsDirty(true);
    setStatusMsg(null);
  }

  function handleAddCapabilityNode(cap: PlannerCapabilityItem) {
    const base = cap.capability_key.split(".").pop() ?? "step";
    let idx = steps.length + 1;
    let key = `${base}_${idx}`;
    const existing = new Set(steps.map((s) => s.step_key));
    while (existing.has(key)) {
      idx += 1;
      key = `${base}_${idx}`;
    }
    const defaultMapping: Record<string, unknown> = {};
    for (const req of cap.input_schema_json.required ?? []) {
      defaultMapping[req] = "";
    }
    const newStep: WorkflowStepSpec = {
      step_key: key,
      step_type: "capability",
      capability_key: cap.capability_key,
      depends_on: [],
      input_mapping: defaultMapping,
      on_failure: "fail_fast",
    };
    markEdited([...steps, newStep]);
    setSelectedStepKey(key);
  }

  function handleAddConditionNode() {
    let idx = steps.length + 1;
    let key = `condition_${idx}`;
    const existing = new Set(steps.map((s) => s.step_key));
    while (existing.has(key)) {
      idx += 1;
      key = `condition_${idx}`;
    }
    const newStep: WorkflowStepSpec = {
      step_key: key,
      step_type: "condition",
      depends_on: [],
      condition: "1 == 1",
      on_failure: "fail_fast",
    };
    markEdited([...steps, newStep]);
    setSelectedStepKey(key);
  }

  function handleDeleteStep(stepKey: string) {
    const next = steps
      .filter((s) => s.step_key !== stepKey)
      .map((s) => ({
        ...s,
        depends_on: s.depends_on.filter((d) => d !== stepKey),
      }));
    markEdited(next);
    if (selectedStepKey === stepKey) setSelectedStepKey(null);
    if (connectSourceKey === stepKey) setConnectSourceKey(null);
  }

  function handleConnectTarget(targetKey: string) {
    if (!connectSourceKey || connectSourceKey === targetKey) {
      setConnectSourceKey(null);
      return;
    }
    const next = steps.map((s) => {
      if (s.step_key !== targetKey) return s;
      if (s.depends_on.includes(connectSourceKey)) return s;
      return { ...s, depends_on: [...s.depends_on, connectSourceKey] };
    });
    markEdited(next);
    setConnectSourceKey(null);
  }

  function handleUpdateSelectedStep(patch: Partial<WorkflowStepSpec>) {
    if (!selectedStep) return;
    const oldKey = selectedStep.step_key;
    const newKey = patch.step_key ?? oldKey;
    const next = steps.map((s) => {
      if (s.step_key === oldKey) {
        return { ...s, ...patch };
      }
      if (newKey !== oldKey && s.depends_on.includes(oldKey)) {
        return {
          ...s,
          depends_on: s.depends_on.map((d) => (d === oldKey ? newKey : d)),
        };
      }
      return s;
    });
    markEdited(next);
    if (newKey !== oldKey) setSelectedStepKey(newKey);
  }

  async function handleGenerateNl() {
    if (busy || !nlGoal.trim()) return;
    setPendingAction("generate");
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const res = await generateNlDraft({
        goal: nlGoal.trim(),
        store_id: activeStoreId,
        save_draft: false,
      });
      setWorkflowKey(res.workflow_key);
      setSteps(res.steps_spec_json);
      setNlSummary(res.summary);
      setStepExplanations(res.step_explanations);
      setValidation(res.validation);
      setActiveWorkflow(null);
      setIsDirty(true);
      setSelectedStepKey(res.steps_spec_json[0]?.step_key ?? null);
      const msg = "Generated draft from natural language. Review and save before publishing.";
      setStatusMsg(msg);
      toast.success("Workflow draft generated. Review and save before publishing.");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to generate workflow draft.";
      setErrorMsg(msg);
      toast.error(msg);
    } finally {
      setPendingAction(null);
    }
  }

  async function handleSaveDraft() {
    if (busy) return;
    setPendingAction("save");
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const saved = await createWorkflowDraft({
        workflow_key: workflowKey,
        steps_spec_json: steps,
        store_id: activeStoreId,
      });
      setActiveWorkflow(saved);
      setIsDirty(false);
      setValidation(null);
      setWorkflows((prev) => [saved, ...prev]);
      setStatusMsg(`Saved draft v${saved.version_number}. Run validation before publishing.`);
      toast.success(`Saved draft v${saved.version_number}.`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to save draft.";
      setErrorMsg(msg);
      toast.error(msg);
    } finally {
      setPendingAction(null);
    }
  }

  async function handleValidate() {
    if (busy) return;
    if (!activeWorkflow || isDirty) {
      setErrorMsg("Save your draft before validating.");
      return;
    }
    setPendingAction("validate");
    setErrorMsg(null);
    try {
      const res = await validateWorkflow(activeWorkflow.id);
      setValidation(res);
      setStatusMsg(res.is_valid ? "Workflow passed validation." : "Validation found issues.");
      if (res.is_valid) {
        toast.success("Workflow passed validation.");
      } else {
        toast.error("Validation found issues. Review the details below.");
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Validation failed.";
      setErrorMsg(msg);
      toast.error(msg);
    } finally {
      setPendingAction(null);
    }
  }

  async function handlePublish() {
    if (busy) return;
    if (!activeWorkflow || isDirty || !validation?.is_valid) {
      setErrorMsg("Draft must be saved and validated before publishing.");
      return;
    }
    setPendingAction("publish");
    setErrorMsg(null);
    try {
      const pub = await publishWorkflow(activeWorkflow.id);
      setActiveWorkflow(pub);
      setWorkflows((prev) => prev.map((w) => (w.id === pub.id ? pub : w)));
      setStatusMsg(`Published ${pub.workflow_key} v${pub.version_number}.`);
      toast.success(`Published ${pub.workflow_key} v${pub.version_number}.`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Publish failed.";
      setErrorMsg(msg);
      toast.error(msg);
    } finally {
      setPendingAction(null);
    }
  }

  async function handleStatusAction(action: "disable" | "archive") {
    if (busy || !activeWorkflow) return;
    setPendingAction(action);
    setErrorMsg(null);
    try {
      const updated =
        action === "disable"
          ? await disableWorkflow(activeWorkflow.id)
          : await archiveWorkflow(activeWorkflow.id);
      setActiveWorkflow(updated);
      setWorkflows((prev) => prev.map((w) => (w.id === updated.id ? updated : w)));
      setStatusMsg(`Workflow marked ${updated.status}.`);
      toast.success(`Workflow marked ${updated.status}.`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Status update failed.";
      setErrorMsg(msg);
      toast.error(msg);
    } finally {
      setPendingAction(null);
    }
  }

  const displayStatus =
    activeWorkflow?.status === "draft" && validation?.is_valid && !isDirty
      ? "validated"
      : activeWorkflow?.status ?? "draft";

  const canPublish =
    activeWorkflow !== null &&
    activeWorkflow.status === "draft" &&
    !isDirty &&
    validation?.is_valid === true &&
    !busy;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Activity Builder</h1>
          <p className="text-sm text-slate-500">
            Create, check, and activate automated store routines from approved actions.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            id="load-existing-workflow-select"
            name="existing_workflow_id"
            aria-label="Load existing workflow"
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm"
            value={activeWorkflow?.id ?? ""}
            onChange={(e) => {
              const found = workflows.find((w) => w.id === e.target.value) ?? null;
              if (found) {
                setActiveWorkflow(found);
                setWorkflowKey(found.workflow_key);
                setSteps(found.steps_spec_json);
                setIsDirty(false);
                setValidation(null);
                setNlSummary(null);
                setStepExplanations({});
                setErrorMsg(null);
                setStatusMsg(
                  found.status === "draft"
                    ? "Loaded saved draft. Run validation before publishing."
                    : null,
                );
                setSelectedStepKey(found.steps_spec_json[0]?.step_key ?? null);
              }
            }}
          >
            <option value="">-- Load Saved Workflow --</option>
            {workflows.map((w) => (
              <option key={w.id} value={w.id}>
                {w.workflow_key} v{w.version_number} ({w.status})
              </option>
            ))}
          </select>

          <span
            className={`rounded-full px-2.5 py-1 text-xs font-medium capitalize ${
              STATUS_BADGE[displayStatus] ?? STATUS_BADGE.draft
            }`}
          >
            {displayStatus}
          </span>
        </div>
      </div>

      {/* Natural Language Builder */}
      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
        <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-slate-800">
          <Sparkles className="h-4 w-4 text-indigo-600" />
          <span>Describe a Routine in Plain English</span>
        </div>
        <div className="flex flex-col gap-2 sm:flex-row">
          <textarea
            id="nl-goal-textarea"
            name="nl_goal"
            aria-label="Describe workflow goal"
            rows={2}
            className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            placeholder="e.g. Check low-stock inventory and create a replenishment task if items are low..."
            value={nlGoal}
            onChange={(e) => setNlGoal(e.target.value)}
          />
          <Button
            variant="primary"
            loading={pendingAction === "generate"}
            loadingText="Generating..."
            disabled={busy || nlGoal.trim().length < 5}
            icon={<Sparkles className="h-4 w-4" aria-hidden="true" />}
            onClick={() => void handleGenerateNl()}
          >
            Generate Draft
          </Button>
        </div>
        {nlSummary && (
          <div className="mt-2 rounded-lg bg-indigo-50 p-2.5 text-xs text-indigo-900">
            <strong>AI Summary:</strong> {nlSummary}
          </div>
        )}
      </section>

      {errorMsg && (
        <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}
      {statusMsg && (
        <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{statusMsg}</span>
        </div>
      )}

      {/* Main 3-Pane Visual Builder */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Left: Capability Palette */}
        <aside className="rounded-xl border border-slate-200 bg-white p-3 lg:col-span-3">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-800">Available Actions</h2>
            <button
              type="button"
              onClick={handleAddConditionNode}
              className="inline-flex items-center gap-1 rounded-md border border-slate-300 px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <GitBranch className="h-3 w-3" />
              <span>+ Condition</span>
            </button>
          </div>
          <input
            id="capability-search-input"
            name="capability_search"
            type="search"
            aria-label="Filter capabilities"
            placeholder="Search available actions..."
            className="mb-2 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
            value={capSearch}
            onChange={(e) => setCapSearch(e.target.value)}
          />
          <div className="max-h-[420px] space-y-2 overflow-y-auto pr-1">
            {filteredCapabilities.map((cap) => (
              <div
                key={cap.capability_key}
                className="rounded-lg border border-slate-200 p-2.5 text-xs hover:border-indigo-300"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="font-medium text-slate-900">{cap.name}</div>
                  <button
                    type="button"
                    aria-label={`Add ${cap.name}`}
                    onClick={() => handleAddCapabilityNode(cap)}
                    className="inline-flex shrink-0 items-center gap-0.5 rounded bg-indigo-50 px-1.5 py-0.5 text-[11px] font-medium text-indigo-700 hover:bg-indigo-100"
                  >
                    <Plus className="h-3 w-3" />
                    <span>Add</span>
                  </button>
                </div>
                <div className="mt-1 text-[11px] text-slate-500">
                  {formatCapabilityDescription(cap.capability_key, cap.description)}
                </div>
                <div className="mt-1.5 flex flex-wrap gap-1">
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-700">
                    {formatDepartmentLabel(cap.department)}
                  </span>
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-700">
                    {formatRiskLabel(cap.risk_level)}
                  </span>
                  {cap.autonomy_eligibility === "h_approval_required" && (
                    <span className="inline-flex items-center gap-0.5 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] text-amber-800">
                      <ShieldAlert className="h-2.5 w-2.5" />
                      Needs Approval
                    </span>
                  )}
                </div>
                <details className="mt-1.5 text-[10px] text-slate-500">
                  <summary className="cursor-pointer select-none hover:text-slate-700">
                    Technical details
                  </summary>
                  <div className="mt-1 space-y-0.5 break-all rounded bg-slate-50 p-1.5">
                    <div className="font-mono">{cap.capability_key}</div>
                    <div>Source: {cap.capability_source}</div>
                  </div>
                </details>
              </div>
            ))}
          </div>
        </aside>

        {/* Center: Visual DAG Canvas */}
        <section className="flex flex-col rounded-xl border border-slate-200 bg-white p-3 lg:col-span-6">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2">
            <div className="flex min-w-0 flex-1 items-center gap-2">
              <label htmlFor="wf-key-input" className="shrink-0 text-xs font-medium text-slate-600">
                Key:
              </label>
              <input
                id="wf-key-input"
                name="workflow_key"
                type="text"
                className="w-56 min-w-0 flex-1 rounded border border-slate-300 px-2 py-1 font-mono text-xs sm:max-w-xs"
                value={workflowKey}
                onChange={(e) => {
                  setWorkflowKey(e.target.value);
                  setIsDirty(true);
                  setValidation(null);
                  setStatusMsg(null);
                }}
              />
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                variant="secondary"
                size="sm"
                loading={pendingAction === "save"}
                loadingText="Saving..."
                disabled={busy || steps.length === 0}
                icon={<Save className="h-3.5 w-3.5" aria-hidden="true" />}
                onClick={() => void handleSaveDraft()}
              >
                Save Draft
              </Button>
              <Button
                variant="secondary"
                size="sm"
                loading={pendingAction === "validate"}
                loadingText="Validating..."
                disabled={busy || !activeWorkflow || isDirty}
                icon={<CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />}
                onClick={() => void handleValidate()}
              >
                Validate
              </Button>
              <Button
                variant="success"
                size="sm"
                loading={pendingAction === "publish"}
                loadingText="Publishing..."
                disabled={!canPublish}
                icon={<PlayCircle className="h-3.5 w-3.5" aria-hidden="true" />}
                onClick={() => void handlePublish()}
              >
                Publish
              </Button>
              {activeWorkflow && activeWorkflow.status === "published" && (
                <>
                  <Button
                    variant="warning"
                    size="sm"
                    loading={pendingAction === "disable"}
                    loadingText="Disabling..."
                    disabled={busy}
                    onClick={() => void handleStatusAction("disable")}
                  >
                    Disable
                  </Button>
                  <Button
                    variant="danger"
                    size="sm"
                    loading={pendingAction === "archive"}
                    loadingText="Archiving..."
                    disabled={busy}
                    onClick={() => void handleStatusAction("archive")}
                  >
                    Archive
                  </Button>
                </>
              )}
            </div>
          </div>

          {connectSourceKey && (
            <div className="mb-2 rounded bg-indigo-50 px-2.5 py-1 text-xs text-indigo-800">
              Select a target node to connect from <strong>{connectSourceKey}</strong>, or{" "}
              <button
                type="button"
                className="underline"
                onClick={() => setConnectSourceKey(null)}
              >
                cancel
              </button>
              .
            </div>
          )}

          <div className="relative min-h-[340px] flex-1 overflow-auto rounded-lg border border-dashed border-slate-200 bg-slate-50">
            {steps.length === 0 ? (
              <div className="flex h-full min-h-[340px] items-center justify-center p-6 text-center text-xs text-slate-500">
                Add actions or conditions from Available Actions on the left, or describe a routine above.
              </div>
            ) : (
              <div className="relative min-h-[340px] min-w-[440px]">
                <svg className="pointer-events-none absolute inset-0 h-full w-full">
                  {steps.flatMap((s) =>
                    s.depends_on.map((dep) => {
                      const from = nodePositions[dep];
                      const to = nodePositions[s.step_key];
                      if (!from || !to) return null;
                      const x1 = from.x + 176;
                      const y1 = from.y + 34;
                      const x2 = to.x;
                      const y2 = to.y + 34;
                      return (
                        <path
                          key={`${dep}->${s.step_key}`}
                          d={`M ${x1} ${y1} C ${(x1 + x2) / 2} ${y1}, ${(x1 + x2) / 2} ${y2}, ${x2} ${y2}`}
                          fill="none"
                          stroke="#6366f1"
                          strokeWidth="2"
                        />
                      );
                    }),
                  )}
                </svg>

                {steps.map((s) => {
                  const pos = nodePositions[s.step_key] ?? { x: 20, y: 20 };
                  const isSelected = selectedStepKey === s.step_key;
                  return (
                    <div
                      key={s.step_key}
                      style={{ left: pos.x, top: pos.y }}
                      onClick={() => {
                        if (connectSourceKey) {
                          handleConnectTarget(s.step_key);
                        } else {
                          setSelectedStepKey(s.step_key);
                        }
                      }}
                      className={`absolute w-44 cursor-pointer rounded-lg border bg-white p-2.5 shadow-xs transition-colors ${
                        isSelected
                          ? "border-indigo-600 ring-2 ring-indigo-100"
                          : "border-slate-300 hover:border-indigo-400"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1">
                        <span className="truncate text-xs font-semibold text-slate-900">
                          {s.step_key}
                        </span>
                        <span className="rounded bg-slate-100 px-1 py-0.5 text-[10px] text-slate-600">
                          {s.step_type}
                        </span>
                      </div>
                      <div className="mt-1 truncate text-[11px] text-slate-500">
                        {s.step_type === "capability"
                          ? s.capability_key ?? "unassigned"
                          : String(s.condition ?? "")}
                      </div>
                      <div className="mt-2 flex items-center justify-between">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            setConnectSourceKey(s.step_key);
                          }}
                          className="inline-flex items-center gap-0.5 text-[10px] font-medium text-indigo-600 hover:underline"
                        >
                          <Link2 className="h-3 w-3" />
                          <span>Connect</span>
                        </button>
                        <button
                          type="button"
                          aria-label={`Delete ${s.step_key}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            handleDeleteStep(s.step_key);
                          }}
                          className="text-slate-400 hover:text-rose-600"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {validation && (
            <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-2.5 text-xs">
              <div className="font-semibold text-slate-800">
                Validation: {validation.is_valid ? "Valid" : "Invalid"} (Depth:{" "}
                {validation.max_depth})
              </div>
              {validation.errors.length > 0 && (
                <ul className="mt-1 list-disc pl-4 text-rose-700">
                  {validation.errors.map((err, i) => (
                    <li key={i}>{err}</li>
                  ))}
                </ul>
              )}
              {validation.warnings.length > 0 && (
                <ul className="mt-1 list-disc pl-4 text-amber-700">
                  {validation.warnings.map((w, i) => (
                    <li key={i}>{w}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </section>

        {/* Right: Step Inspector */}
        <aside className="rounded-xl border border-slate-200 bg-white p-3 lg:col-span-3">
          <h2 className="mb-2 text-sm font-semibold text-slate-800">Step Configuration</h2>
          {!selectedStep ? (
            <p className="text-xs text-slate-500">Select a node on the canvas to configure it.</p>
          ) : (
            <div className="space-y-3 text-xs">
              {isReadOnly && (
                <div className="rounded bg-amber-50 p-2 text-amber-800">
                  Editing a {activeWorkflow?.status} workflow creates a new draft when saved.
                </div>
              )}

              <div>
                <label htmlFor="step-key-input" className="mb-1 block font-medium text-slate-700">
                  Step Key
                </label>
                <input
                  id="step-key-input"
                  name="step_key"
                  type="text"
                  className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono"
                  value={selectedStep.step_key}
                  onChange={(e) => handleUpdateSelectedStep({ step_key: e.target.value })}
                />
              </div>

              {stepExplanations[selectedStep.step_key] && (
                <div className="rounded bg-slate-50 p-2 text-slate-700">
                  <strong>Explanation:</strong> {stepExplanations[selectedStep.step_key]}
                </div>
              )}

              {selectedStep.step_type === "capability" && (
                <div>
                  <label
                    htmlFor="step-capability-select"
                    className="mb-1 block font-medium text-slate-700"
                  >
                    Capability
                  </label>
                  <select
                    id="step-capability-select"
                    name="capability_key"
                    className="w-full rounded border border-slate-300 bg-white px-2.5 py-1.5"
                    value={selectedStep.capability_key ?? ""}
                    onChange={(e) =>
                      handleUpdateSelectedStep({ capability_key: e.target.value })
                    }
                  >
                    {capabilities.map((c) => (
                      <option key={c.capability_key} value={c.capability_key}>
                        {c.name} ({c.capability_key})
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {selectedStep.step_type === "condition" && (
                <div>
                  <label
                    htmlFor="step-condition-input"
                    className="mb-1 block font-medium text-slate-700"
                  >
                    Condition Expression
                  </label>
                  <input
                    id="step-condition-input"
                    name="condition"
                    type="text"
                    aria-label="Condition Expression"
                    className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono"
                    value={
                      typeof selectedStep.condition === "string"
                        ? selectedStep.condition
                        : JSON.stringify(selectedStep.condition ?? "")
                    }
                    onChange={(e) => handleUpdateSelectedStep({ condition: e.target.value })}
                  />
                </div>
              )}

              {selectedStep.step_type === "capability" && (
                <div>
                  <div className="mb-1 block font-medium text-slate-700">Input Mappings</div>
                  <div className="space-y-1.5 rounded border border-slate-200 p-2">
                    {Object.keys(
                      capMap.get(selectedStep.capability_key ?? "")?.input_schema_json
                        .properties ??
                        selectedStep.input_mapping ??
                        {},
                    ).map((field) => {
                      const val = (selectedStep.input_mapping ?? {})[field];
                      const fieldId = `step-input-${field}`;
                      return (
                        <div key={field} className="flex items-center gap-2">
                          <label
                            htmlFor={fieldId}
                            className="w-28 shrink-0 truncate font-mono text-[11px] text-slate-600"
                          >
                            {field}
                          </label>
                          <input
                            id={fieldId}
                            name={`input_${field}`}
                            type="text"
                            className="flex-1 rounded border border-slate-300 px-2 py-1 text-xs"
                            value={val === undefined ? "" : String(val)}
                            onChange={(e) => {
                              const nextMap = {
                                ...(selectedStep.input_mapping ?? {}),
                                [field]: e.target.value,
                              };
                              handleUpdateSelectedStep({ input_mapping: nextMap });
                            }}
                          />
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              <div>
                <label className="mb-1 block font-medium text-slate-700">Dependencies</label>
                {selectedStep.depends_on.length === 0 ? (
                  <p className="text-slate-400">None (entry step)</p>
                ) : (
                  <div className="flex flex-wrap gap-1">
                    {selectedStep.depends_on.map((dep) => (
                      <span
                        key={dep}
                        className="inline-flex items-center gap-1 rounded bg-indigo-50 px-2 py-0.5 text-indigo-700"
                      >
                        {dep}
                        <button
                          type="button"
                          onClick={() =>
                            handleUpdateSelectedStep({
                              depends_on: selectedStep.depends_on.filter((d) => d !== dep),
                            })
                          }
                        >
                          ×
                        </button>
                      </span>
                    ))}
                  </div>
                )}
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label htmlFor="step-on-failure" className="mb-1 block font-medium text-slate-700">
                    On Failure
                  </label>
                  <select
                    id="step-on-failure"
                    name="on_failure"
                    aria-label="On Failure"
                    className="w-full rounded border border-slate-300 bg-white px-2 py-1.5"
                    value={selectedStep.on_failure ?? "fail_fast"}
                    onChange={(e) => {
                      const nextMode = e.target.value as WorkflowStepSpec["on_failure"];
                      handleUpdateSelectedStep({
                        on_failure: nextMode,
                        fallback_step_key:
                          nextMode === "fallback" ? selectedStep.fallback_step_key : undefined,
                      });
                    }}
                  >
                    <option value="fail_fast">Stop on error</option>
                    <option value="continue_on_error">Continue on error</option>
                    <option value="fallback">Fallback Step</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="step-max-retries" className="mb-1 block font-medium text-slate-700">
                    Max Retries
                  </label>
                  <input
                    id="step-max-retries"
                    name="max_retries"
                    type="number"
                    min={0}
                    max={5}
                    className="w-full rounded border border-slate-300 px-2 py-1.5"
                    value={selectedStep.retry_policy?.max_retries ?? 0}
                    onChange={(e) =>
                      handleUpdateSelectedStep({
                        retry_policy: {
                          ...(selectedStep.retry_policy ?? {}),
                          max_retries: Number(e.target.value),
                        },
                      })
                    }
                  />
                </div>
              </div>
              {selectedStep.on_failure === "fallback" && (
                <div>
                  <label
                    htmlFor="step-fallback-select"
                    className="mb-1 block font-medium text-slate-700"
                  >
                    Fallback Step
                  </label>
                  <select
                    id="step-fallback-select"
                    name="fallback_step_key"
                    aria-label="Fallback Step"
                    className="w-full rounded border border-slate-300 bg-white px-2 py-1.5"
                    value={selectedStep.fallback_step_key ?? ""}
                    onChange={(e) =>
                      handleUpdateSelectedStep({
                        fallback_step_key: e.target.value || undefined,
                      })
                    }
                  >
                    <option value="">-- Select fallback step --</option>
                    {steps
                      .filter((s) => s.step_key !== selectedStep.step_key)
                      .map((s) => (
                        <option key={s.step_key} value={s.step_key}>
                          {s.step_key}
                        </option>
                      ))}
                  </select>
                </div>
              )}
            </div>
          )}
        </aside>
      </div>

      <TriggerManagementPanel storeId={activeStoreId} workflows={workflows} />
    </div>
  );
}
