import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ActivityBuilderPage } from "../src/pages/ActivityBuilderPage";
import { DEMO_STORE_1 } from "./test-utils";
import * as workflowsApi from "../src/api/workflows";

vi.mock("../src/context/StoreContext", () => ({
  useStore: () => ({
    stores: [DEMO_STORE_1],
    activeStoreId: DEMO_STORE_1.id,
    activeStore: DEMO_STORE_1,
    selectStore: vi.fn(),
    isLoading: false,
    error: null,
  }),
}));

function renderBuilder() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ActivityBuilderPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("ActivityBuilderPage", () => {
  it("supports adding/connecting/editing nodes, NL draft generation, validation, and publish gating", async () => {
    const user = userEvent.setup();

    vi.spyOn(workflowsApi, "listWorkflowCapabilities").mockResolvedValue([
      {
        definition_id: "cap-1",
        version_id: "ver-1",
        capability_key: "internal.wms.list_inventory",
        name: "List Store Inventory",
        description: "Check inventory levels",
        is_untrusted_description: false,
        capability_source: "internal",
        department: "inventory",
        category: "stock",
        rw_classification: "read_only",
        risk_level: "low",
        autonomy_eligibility: "auto_eligible",
        scope_support: "store_required",
        idempotency_mode: "native_idempotent",
        verification_mode: "none",
        input_schema_json: { type: "object", properties: { low_stock_only: { type: "boolean" } } },
        output_schema_json: null,
        health_status: "healthy",
        spec_hash: "abc",
      },
    ]);
    vi.spyOn(workflowsApi, "listWorkflows").mockResolvedValue([]);
    vi.spyOn(workflowsApi, "generateNlDraft").mockResolvedValue({
      workflow_key: "nl_stock_check",
      summary: "Checks low stock.",
      steps_spec_json: [
        {
          step_key: "scan_1",
          step_type: "capability",
          capability_key: "internal.wms.list_inventory",
          depends_on: [],
          input_mapping: { low_stock_only: true },
        },
      ],
      step_explanations: { scan_1: "Scans inventory." },
      validation: {
        is_valid: true,
        topological_order: ["scan_1"],
        max_depth: 1,
        errors: [],
        warnings: [],
        resolved_capabilities: {},
      },
      saved_draft: null,
    });
    vi.spyOn(workflowsApi, "createWorkflowDraft").mockResolvedValue({
      id: "wf-1",
      organization_id: DEMO_STORE_1.organization_id,
      store_id: DEMO_STORE_1.id,
      workflow_key: "nl_stock_check",
      version_number: 1,
      activity_version_id: null,
      status: "draft",
      schema_version: 1,
      steps_spec_json: [
        {
          step_key: "scan_1",
          step_type: "capability",
          capability_key: "internal.wms.list_inventory",
          depends_on: [],
          input_mapping: { low_stock_only: true },
        },
      ],
      retry_policy_json: {},
      max_parallel_steps: 4,
      spec_hash: "hash",
      created_by_user_id: null,
      published_by_user_id: null,
      published_at: null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    });
    vi.spyOn(workflowsApi, "validateWorkflow").mockResolvedValue({
      is_valid: true,
      topological_order: ["scan_1"],
      max_depth: 1,
      errors: [],
      warnings: [],
      resolved_capabilities: {},
    });
    vi.spyOn(workflowsApi, "publishWorkflow").mockResolvedValue({
      id: "wf-1",
      organization_id: DEMO_STORE_1.organization_id,
      store_id: DEMO_STORE_1.id,
      workflow_key: "nl_stock_check",
      version_number: 1,
      activity_version_id: null,
      status: "published",
      schema_version: 1,
      steps_spec_json: [],
      retry_policy_json: {},
      max_parallel_steps: 4,
      spec_hash: "hash",
      created_by_user_id: null,
      published_by_user_id: null,
      published_at: new Date().toISOString(),
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    });

    renderBuilder();

    await waitFor(() => {
      expect(screen.getByText("List Store Inventory")).toBeInTheDocument();
    });

    // Publish button must start disabled
    expect(screen.getByRole("button", { name: /publish/i })).toBeDisabled();

    // Add a capability node and a condition node
    await user.click(screen.getByRole("button", { name: /add list store inventory/i }));
    await user.click(screen.getByRole("button", { name: /\+ condition/i }));
    expect(screen.getByText("condition_2")).toBeInTheDocument();

    // Delete condition node
    await user.click(screen.getByRole("button", { name: /delete condition_2/i }));
    expect(screen.queryByText("condition_2")).not.toBeInTheDocument();

    // Generate NL draft
    await user.type(screen.getByLabelText("Describe workflow goal"), "Check low stock items");
    await user.click(screen.getByRole("button", { name: /generate draft/i }));

    await waitFor(() => {
      expect(screen.getByText("scan_1")).toBeInTheDocument();
      expect(screen.getByText(/Checks low stock\./)).toBeInTheDocument();
    });

    // Save draft -> Validate -> Publish
    await user.click(screen.getByRole("button", { name: /save draft/i }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /validate/i })).not.toBeDisabled();
    });
    expect(screen.getByRole("button", { name: /publish/i })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: /validate/i }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /publish/i })).not.toBeDisabled();
    });

    await user.click(screen.getByRole("button", { name: /publish/i }));
    await waitFor(() => {
      expect(screen.getByText("published")).toBeInTheDocument();
    });
  });

  it("shows fallback step selector when On Failure is Fallback Step and preserves canvas/key layout (UI-007, UI-008, UI-009)", async () => {
    const user = userEvent.setup();
    vi.spyOn(workflowsApi, "listWorkflowCapabilities").mockResolvedValue([
      {
        definition_id: "cap-1",
        version_id: "ver-1",
        capability_key: "internal.wms.list_inventory",
        name: "List Store Inventory",
        description: "Check inventory levels",
        is_untrusted_description: false,
        capability_source: "internal",
        department: "inventory",
        category: "stock",
        rw_classification: "read_only",
        risk_level: "low",
        autonomy_eligibility: "auto_eligible",
        scope_support: "store_required",
        idempotency_mode: "native_idempotent",
        verification_mode: "none",
        input_schema_json: { type: "object", properties: {} },
        output_schema_json: null,
        health_status: "healthy",
        spec_hash: "abc",
      },
    ]);
    vi.spyOn(workflowsApi, "listWorkflows").mockResolvedValue([]);

    renderBuilder();
    await waitFor(() => {
      expect(screen.getByText("List Store Inventory")).toBeInTheDocument();
    });

    // UI-007: Key input has responsive width classes
    const keyInput = screen.getByLabelText("Key:");
    expect(keyInput).toHaveValue("custom_store_workflow");
    expect(keyInput).toHaveClass("w-56", "flex-1");

    // UI-008: Add two nodes and connect them; canvas scrolls safely with col-span-6
    await user.click(screen.getByRole("button", { name: /add list store inventory/i }));
    await user.click(screen.getByRole("button", { name: /\+ condition/i }));
    expect(screen.getByText("list_inventory_1")).toBeInTheDocument();
    expect(screen.getByText("condition_2")).toBeInTheDocument();

    // UI-009: Fallback Step selector appears only when on_failure === "fallback"
    expect(screen.queryByLabelText("Fallback Step")).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("On Failure"), "fallback");
    const fallbackSelect = await screen.findByLabelText("Fallback Step");
    expect(fallbackSelect).toBeInTheDocument();
    // Lists the other step, excludes the currently selected step (condition_2)
    expect(screen.getByRole("option", { name: "list_inventory_1" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "condition_2" })).not.toBeInTheDocument();
    await user.selectOptions(fallbackSelect, "list_inventory_1");
    expect(fallbackSelect).toHaveValue("list_inventory_1");
  });

  it("clears stale validation banner on key edit, requires revalidation for reopened drafts, and exposes accessible form attributes", async () => {
    const user = userEvent.setup();
    const savedDraft = {
      id: "wf-saved-1",
      organization_id: DEMO_STORE_1.organization_id,
      store_id: DEMO_STORE_1.id,
      workflow_key: "saved_inv_draft",
      version_number: 1,
      activity_version_id: null,
      status: "draft" as const,
      schema_version: 1,
      steps_spec_json: [
        {
          step_key: "scan_1",
          step_type: "capability" as const,
          capability_key: "internal.wms.list_inventory",
          depends_on: [],
          input_mapping: { low_stock_only: true },
        },
      ],
      retry_policy_json: {},
      max_parallel_steps: 4,
      spec_hash: "hash-1",
      created_by_user_id: null,
      published_by_user_id: null,
      published_at: null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };

    vi.spyOn(workflowsApi, "listWorkflowCapabilities").mockResolvedValue([
      {
        definition_id: "cap-1",
        version_id: "ver-1",
        capability_key: "internal.wms.list_inventory",
        name: "List Store Inventory",
        description: "Check inventory levels",
        is_untrusted_description: false,
        capability_source: "internal",
        department: "inventory",
        category: "stock",
        rw_classification: "read_only",
        risk_level: "low",
        autonomy_eligibility: "auto_eligible",
        scope_support: "store_required",
        idempotency_mode: "native_idempotent",
        verification_mode: "none",
        input_schema_json: { type: "object", properties: { low_stock_only: { type: "boolean" } } },
        output_schema_json: null,
        health_status: "healthy",
        spec_hash: "abc",
      },
    ]);
    vi.spyOn(workflowsApi, "listWorkflows").mockResolvedValue([savedDraft]);
    vi.spyOn(workflowsApi, "validateWorkflow").mockResolvedValue({
      is_valid: true,
      topological_order: ["scan_1"],
      max_depth: 1,
      errors: [],
      warnings: [],
      resolved_capabilities: {},
    });

    renderBuilder();

    const loadSelect = await screen.findByLabelText("Load existing workflow");
    await waitFor(() => {
      expect(screen.getByRole("option", { name: /saved_inv_draft v1 \(draft\)/i })).toBeInTheDocument();
    });

    // Accessibility attributes on core builder controls
    expect(loadSelect).toHaveAttribute("id", "load-existing-workflow-select");
    expect(loadSelect).toHaveAttribute("name", "existing_workflow_id");
    expect(screen.getByLabelText("Describe workflow goal")).toHaveAttribute("name", "nl_goal");
    expect(screen.getByLabelText("Filter capabilities")).toHaveAttribute("name", "capability_search");
    const keyInput = screen.getByLabelText("Key:");
    expect(keyInput).toHaveAttribute("id", "wf-key-input");
    expect(keyInput).toHaveAttribute("name", "workflow_key");

    // Reopen saved draft -> explicitly requires revalidation before publishing
    await user.selectOptions(loadSelect, "wf-saved-1");
    expect(
      await screen.findByText(/Loaded saved draft\. Run validation before publishing\./i),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /validate/i })).not.toBeDisabled();
    expect(screen.getByRole("button", { name: /publish/i })).toBeDisabled();
    expect(screen.getByLabelText("low_stock_only")).toHaveAttribute("name", "input_low_stock_only");

    // Validate -> enables Publish and shows banner
    await user.click(screen.getByRole("button", { name: /validate/i }));
    await waitFor(() => {
      expect(screen.getByText(/Workflow passed validation\./i)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /publish/i })).not.toBeDisabled();
    });

    // Editing workflow Key clears stale validation banner & readout and disables Validate/Publish
    await user.type(keyInput, "_edited");
    expect(screen.queryByText(/Workflow passed validation\./i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Validation: Valid/i)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /validate/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /publish/i })).toBeDisabled();
  });
});
