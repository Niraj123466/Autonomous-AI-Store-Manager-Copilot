import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { DEMO_STORE_1, MANAGER_USER, jsonResponse, mockFetch, renderApp } from "./test-utils";

describe("Tasks & Autonomous Execution (AUT-11, AUT-12, AUT-13, AUT-22, AUT-30)", () => {
  it("shows paused banner and skipped_paused message on scan when paused", async () => {
    mockFetch((url, init) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(MANAGER_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.includes("/executions/state")) {
        return jsonResponse({ store_id: DEMO_STORE_1.id, status: "paused", reason: "Maintenance" });
      }
      if (url.includes("/executions/jobs")) return jsonResponse([]);
      if (url.includes("/executions/scan") && init?.method === "POST") {
        return jsonResponse({
          store_id: DEMO_STORE_1.id,
          status: "skipped_paused",
          jobs_enqueued: 0,
          jobs_deduplicated: 0,
          jobs_processed: 0,
          jobs: [],
        });
      }
      return jsonResponse({});
    });

    const user = userEvent.setup();
    renderApp(["/tasks"], MANAGER_USER);
    expect(await screen.findByText(/Automatic task handling is paused for this store/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Check for New Tasks/i }));
    await waitFor(() => {
      expect(screen.getByText(/Check skipped: automatic task handling is currently paused/i)).toBeInTheDocument();
    });
  });

  it("renders task_ref without leading bullet and displays ticket assigned_queue (UI-005, UI-006)", async () => {
    mockFetch((url) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(MANAGER_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.includes("/executions/state")) {
        return jsonResponse({ store_id: DEMO_STORE_1.id, status: "active" });
      }
      if (url.includes("/executions/jobs")) return jsonResponse([]);
      if (url.includes("/desk/tasks")) {
        return jsonResponse([
          {
            id: "task-1",
            task_ref: "TASK-DEMO-001",
            title: "Morning produce shelf check",
            priority: "medium",
            status: "open",
            escalation_level: 1,
            due_at: "2026-12-16T10:00:00Z",
          },
          {
            id: "task-2",
            title: "Fallback task without ref",
            priority: "low",
            status: "open",
            escalation_level: 0,
            due_at: null,
          },
        ]);
      }
      if (url.includes("/desk/tickets")) {
        return jsonResponse([
          {
            id: "tkt-1",
            ticket_ref: "TKT-001",
            title: "Damaged box on aisle 3",
            priority: "high",
            status: "open",
            assigned_queue: "customer_service",
          },
        ]);
      }
      return jsonResponse({});
    });

    const user = userEvent.setup();
    renderApp(["/tasks"], MANAGER_USER);

    await user.click(await screen.findByRole("button", { name: "Store Tasks" }));
    expect(
      await screen.findByText(/TASK-DEMO-001 • Escalation level: 1 • Due:/i),
    ).toBeInTheDocument();
    // Task without ref or type must NOT have a dangling leading bullet
    const noRefMeta = screen.getByText("Escalation level: 0");
    expect(noRefMeta.textContent).not.toMatch(/^•/);

    await user.click(screen.getByRole("button", { name: "Maintenance & Issue Requests" }));
    expect(await screen.findByText("Queue: Customer Service")).toBeInTheDocument();
  });

  it("renders job ID, target reference, and timestamp on AUT-30 execution cards (UI-013)", async () => {
    mockFetch((url) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(MANAGER_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.includes("/executions/state")) {
        return jsonResponse({ store_id: DEMO_STORE_1.id, status: "active" });
      }
      if (url.includes("/executions/jobs")) {
        return jsonResponse([
          {
            id: "12345678-aaaa-bbbb-cccc-000000000001",
            activity_code: "AUT-30",
            classification: "A",
            status: "blocked",
            linked_task_id: "task-overdue-001",
            payload_json: {},
            error_summary: "escalation_cooldown_active",
            created_at: "2026-12-16T08:00:00Z",
          },
        ]);
      }
      return jsonResponse({});
    });

    renderApp(["/tasks"], MANAGER_USER);
    expect(
      await screen.findByText(/A reminder was recently sent\. Another reminder is not due yet\./i)
    ).toBeInTheDocument();
    expect(screen.getByText("#12345678")).toBeInTheDocument();
    expect(screen.getByText(/task-overdue-001/i)).toBeInTheDocument();
  });
});

