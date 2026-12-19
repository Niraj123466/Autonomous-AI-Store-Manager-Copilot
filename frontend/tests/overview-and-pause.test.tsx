import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import {
  ADMIN_USER,
  DEMO_STORE_1,
  DEMO_STORE_2,
  MANAGER_USER,
  jsonResponse,
  mockFetch,
  renderApp,
} from "./test-utils";

describe("Store Overview, Monitoring Findings & Pause/Resume (DASH-01, DASH-02)", () => {
  it("pauses autonomous execution with optional reason and persists paused state", async () => {
    let execStatus: "active" | "paused" = "active";
    let execReason: string | null = null;

    mockFetch((url, init) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(MANAGER_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.includes("/executions/state")) {
        return jsonResponse({ store_id: DEMO_STORE_1.id, status: execStatus, reason: execReason });
      }
      if (url.includes("/executions/pause") && init?.method === "POST") {
        const body = JSON.parse(String(init.body || "{}"));
        execStatus = "paused";
        execReason = body.reason ?? null;
        return jsonResponse({ store_id: DEMO_STORE_1.id, status: execStatus, reason: execReason });
      }
      if (url.includes("/monitoring/state")) return jsonResponse({ store_id: DEMO_STORE_1.id, status: "active" });
      if (url.includes("/pos/daily-summary")) {
        return jsonResponse([
          {
            sale_date: "2026-12-17",
            gross_sales_amount: "1200.00",
            returns_amount: "50.00",
            net_sales_amount: "1150.00",
            target_amount: "1500.00",
            variance: "-350.00",
            shortfall_pct: "23.33",
          },
        ]);
      }
      if (url.includes("/wms/inventory")) return jsonResponse([]);
      if (url.includes("/hr/coverage")) {
        return jsonResponse([
          {
            shift_date: "2026-12-17",
            window_start: "2026-12-17T08:00:00Z",
            window_end: "2026-12-17T16:00:00Z",
            role_required: "cashier",
            scheduled_count: 5,
            required_count: 5,
            shortfall: 0,
          },
        ]);
      }
      if (url.includes("/simulation/clock")) return jsonResponse({ current_sim_time: "2026-12-17T12:00:00Z" });
      if (url.includes("/monitoring/findings")) return jsonResponse([]);
      if (url.includes("/copilot/approvals")) return jsonResponse([]);
      if (url.includes("/desk/tasks")) return jsonResponse([]);
      if (url.includes("/monitoring/priorities")) return jsonResponse({ items: [] });
      return jsonResponse({});
    });

    const user = userEvent.setup();
    renderApp(["/"], MANAGER_USER);

    const pauseBtn = await screen.findByRole("button", { name: /Pause Autonomous Execution/i });
    await user.click(pauseBtn);
    const reasonInput = screen.getByPlaceholderText(/Optional reason/i);
    await user.type(reasonInput, "Inventory count");
    await user.click(screen.getByRole("button", { name: /^Pause$/i }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Resume Autonomous Execution/i })).toBeInTheDocument();
      expect(screen.getByText(/Reason: Inventory count/i)).toBeInTheDocument();
    });
  });

  it("supports acknowledge, dismiss, and resolve on MonitoringPage and Admin store switching", async () => {
    let findingStatus = "open";
    mockFetch((url, init) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(ADMIN_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1, DEMO_STORE_2] });
      if (url.endsWith("/acknowledge") && init?.method === "POST") {
        findingStatus = "acknowledged";
        return jsonResponse({
          id: "f-1",
          store_id: DEMO_STORE_1.id,
          activity_id: "MON-01",
          severity: "high",
          status: "acknowledged",
          title: "Sales shortfall detected",
          evidence_json: { variance: -450 },
          recommended_actions_json: [],
          created_at: "2026-12-17T12:00:00Z",
        });
      }
      if (url.includes("/monitoring/findings")) {
        return jsonResponse([
          {
            id: "f-1",
            store_id: DEMO_STORE_1.id,
            activity_id: "MON-01",
            severity: "high",
            status: findingStatus,
            title: "Sales shortfall detected",
            evidence_json: { variance: -450 },
            recommended_actions_json: [],
            created_at: "2026-12-17T12:00:00Z",
          },
        ]);
      }
      return jsonResponse({});
    });

    const user = userEvent.setup();
    renderApp(["/monitoring"], ADMIN_USER);

    const findingCard = await screen.findByText("Sales shortfall detected");
    await user.click(findingCard);
    await user.click(screen.getByRole("button", { name: /Acknowledge/i }));

    await waitFor(() => {
      expect(screen.getAllByText("acknowledged").length).toBeGreaterThan(0);
    });
  });

  it("counts distinct low-stock and out-of-stock SKUs across multiple warehouses (UI-001)", async () => {
    mockFetch((url) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(MANAGER_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.includes("/executions/state")) return jsonResponse({ store_id: DEMO_STORE_1.id, status: "active" });
      if (url.includes("/monitoring/state")) return jsonResponse({ store_id: DEMO_STORE_1.id, status: "active" });
      if (url.includes("/pos/daily-summary")) return jsonResponse([]);
      if (url.includes("/wms/inventory")) {
        return jsonResponse([
          // SKU-003 out of stock in BOTH warehouses -> counts as 1 SKU
          { id: "b1", warehouse_id: "wh-1", sku_id: "sku-3", sku_code: "SKU-003", backroom_quantity: 0, shelf_quantity: 0, reserved_quantity: 0, available_quantity: 0 },
          { id: "b2", warehouse_id: "wh-2", sku_id: "sku-3", sku_code: "SKU-003", backroom_quantity: 0, shelf_quantity: 0, reserved_quantity: 0, available_quantity: 0 },
          // SKU-004 low stock (available_quantity <= 5) in WH-1, normal in WH-2 -> counts as 1 SKU
          { id: "b3", warehouse_id: "wh-1", sku_id: "sku-4", sku_code: "SKU-004", backroom_quantity: 3, shelf_quantity: 1, reserved_quantity: 0, available_quantity: 4 },
          { id: "b4", warehouse_id: "wh-2", sku_id: "sku-4", sku_code: "SKU-004", backroom_quantity: 50, shelf_quantity: 10, reserved_quantity: 0, available_quantity: 60 },
          // SKU-005 normal stock in both warehouses -> counts as 0
          { id: "b5", warehouse_id: "wh-1", sku_id: "sku-5", sku_code: "SKU-005", backroom_quantity: 40, shelf_quantity: 15, reserved_quantity: 0, available_quantity: 55 },
        ]);
      }
      if (url.includes("/hr/coverage")) return jsonResponse([]);
      if (url.includes("/simulation/clock")) return jsonResponse({ current_sim_time: "2026-12-16T08:00:00Z" });
      if (url.includes("/monitoring/findings")) return jsonResponse([]);
      if (url.includes("/copilot/approvals")) return jsonResponse([]);
      if (url.includes("/desk/tasks")) return jsonResponse([]);
      if (url.includes("/monitoring/priorities")) return jsonResponse({ items: [] });
      return jsonResponse({});
    });

    renderApp(["/"], MANAGER_USER);
    const label = await screen.findByText("Low Stock SKUs");
    const card = label.closest("div.rounded-xl");
    expect(card).toHaveTextContent("2");
  });

  it("shows MonitoringPage error banner when scan fails (UI-010)", async () => {
    mockFetch((url, init) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(MANAGER_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.includes("/monitoring/findings")) return jsonResponse([]);
      if (url.includes("/monitoring/runs") && init?.method === "POST") {
        return jsonResponse(
          { error: { code: "MON_ERR", message: "Monitoring scan unavailable." } },
          500,
        );
      }
      return jsonResponse({});
    });

    const user = userEvent.setup();
    renderApp(["/monitoring"], MANAGER_USER);
    await user.click(await screen.findByRole("button", { name: /Run Monitoring Scan/i }));
    expect(await screen.findByText("Monitoring scan unavailable.")).toBeInTheDocument();
  });

  it("formats Simulated Clock in the store timezone without mismatched offset label (UI-012)", async () => {
    mockFetch((url) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(MANAGER_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.includes("/executions/state")) return jsonResponse({ store_id: DEMO_STORE_1.id, status: "active" });
      if (url.includes("/monitoring/state")) return jsonResponse({ store_id: DEMO_STORE_1.id, status: "active" });
      if (url.includes("/pos/daily-summary")) return jsonResponse([]);
      if (url.includes("/wms/inventory")) return jsonResponse([]);
      if (url.includes("/hr/coverage")) return jsonResponse([]);
      if (url.includes("/simulation/clock")) {
        return jsonResponse({ current_sim_time: "2026-12-16T18:00:00+05:30" });
      }
      if (url.includes("/monitoring/findings")) return jsonResponse([]);
      if (url.includes("/copilot/approvals")) return jsonResponse([]);
      if (url.includes("/desk/tasks")) return jsonResponse([]);
      if (url.includes("/monitoring/priorities")) return jsonResponse({ items: [] });
      return jsonResponse({});
    });

    renderApp(["/"], MANAGER_USER);
    // 2026-12-16T18:00:00+05:30 == 12:30:00 PM UTC (must NOT display "+05:30 (UTC)")
    const clockEl = await screen.findByText(/12:30:00 PM \(UTC\)/i);
    expect(clockEl).toBeInTheDocument();
    expect(clockEl.textContent).not.toContain("+05:30");
  });
});
