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
});
