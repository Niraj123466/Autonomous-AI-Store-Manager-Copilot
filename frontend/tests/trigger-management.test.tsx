import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { TriggerManagementPanel } from "../src/components/workflows/TriggerManagementPanel";
import * as workflowsApi from "../src/api/workflows";
import { DEMO_STORE_1 } from "./test-utils";

describe("TriggerManagementPanel", () => {
  it("creates schedule trigger, toggles enable/disable, and renders execution history", async () => {
    const user = userEvent.setup();

    vi.spyOn(workflowsApi, "listWorkflowTriggers").mockResolvedValue([]);
    vi.spyOn(workflowsApi, "listWorkflowExecutions").mockResolvedValue([
      {
        id: "exec-12345678",
        organization_id: DEMO_STORE_1.organization_id,
        store_id: DEMO_STORE_1.id,
        activity_definition_id: null,
        activity_version_id: null,
        workflow_definition_id: "wf-pub-1",
        workflow_trigger_id: null,
        trigger_type: "manual",
        triggered_by_user_id: null,
        idempotency_key: "manual-1",
        concurrency_key: null,
        status: "completed",
        input_context_json: {},
        output_result_json: null,
        error_code: null,
        error_summary: null,
        triggered_at_sim_time: new Date().toISOString(),
        started_at: null,
        completed_at: null,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      },
    ]);
    vi.spyOn(workflowsApi, "createWorkflowTrigger").mockResolvedValue({
      id: "trig-1",
      organization_id: DEMO_STORE_1.organization_id,
      store_id: DEMO_STORE_1.id,
      activity_definition_id: "act-1",
      workflow_definition_id: "wf-pub-1",
      trigger_type: "schedule",
      is_enabled: true,
      schedule_cron: "0 6 * * *",
      schedule_clock_mode: "simulated",
      event_type: null,
      event_filter_json: {},
      default_input_json: {},
      cooldown_seconds: 300,
      last_fired_at: null,
      next_fire_at: new Date().toISOString(),
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    });
    vi.spyOn(workflowsApi, "disableWorkflowTrigger").mockResolvedValue({
      id: "trig-1",
      organization_id: DEMO_STORE_1.organization_id,
      store_id: DEMO_STORE_1.id,
      activity_definition_id: "act-1",
      workflow_definition_id: "wf-pub-1",
      trigger_type: "schedule",
      is_enabled: false,
      schedule_cron: "0 6 * * *",
      schedule_clock_mode: "simulated",
      event_type: null,
      event_filter_json: {},
      default_input_json: {},
      cooldown_seconds: 300,
      last_fired_at: null,
      next_fire_at: null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    });

    render(
      <TriggerManagementPanel
        storeId={DEMO_STORE_1.id}
        workflows={[
          {
            id: "wf-pub-1",
            organization_id: DEMO_STORE_1.organization_id,
            store_id: DEMO_STORE_1.id,
            workflow_key: "wf_ref1",
            version_number: 1,
            activity_version_id: null,
            status: "published",
            schema_version: 1,
            steps_spec_json: [],
            retry_policy_json: {},
            max_parallel_steps: 4,
            spec_hash: "h",
            created_by_user_id: null,
            published_by_user_id: null,
            published_at: new Date().toISOString(),
            created_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
          },
        ]}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText(/exec-123/)).toBeInTheDocument();
      expect(screen.getByText("completed")).toBeInTheDocument();
    });

    await user.type(screen.getByLabelText("Activity Definition ID"), "act-1");
    expect(screen.getByLabelText("Cron Expression")).toHaveAttribute("id", "trigger-schedule-cron");
    expect(screen.getByLabelText("Cron Expression")).toHaveAttribute("name", "schedule_cron");
    expect(screen.getByLabelText("Clock Mode")).toHaveAttribute("id", "trigger-clock-mode");
    expect(screen.getByLabelText("Clock Mode")).toHaveAttribute("name", "schedule_clock_mode");
    await user.click(screen.getByRole("button", { name: /create trigger/i }));

    await waitFor(() => {
      expect(screen.getByText(/Schedule: 0 6 \* \* \* \(simulated\)/)).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: /enabled/i }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /disabled/i })).toBeInTheDocument();
    });
  });
});

