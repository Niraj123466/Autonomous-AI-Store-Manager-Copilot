import { screen, waitFor } from "@testing-library/react";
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

function baseMock(user = MANAGER_USER, stores = [DEMO_STORE_1]) {
  return mockFetch((url) => {
    if (url.endsWith("/api/v1/auth/me")) return jsonResponse(user);
    if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: stores });
    if (url.includes("/pos/daily-summary")) return jsonResponse([]);
    if (url.includes("/wms/inventory")) return jsonResponse([]);
    if (url.includes("/hr/coverage"))
      return jsonResponse({ scheduled_count: 5, required_count: 5, shortfall: 0 });
    if (url.includes("/simulation/clock"))
      return jsonResponse({ store_id: stores[0]?.id, current_sim_time: "2026-12-17T12:00:00Z", timezone: "UTC" });
    if (url.includes("/monitoring/state")) return jsonResponse({ status: "active", store_id: stores[0]?.id });
    if (url.includes("/executions/state")) return jsonResponse({ status: "active", store_id: stores[0]?.id });
    if (url.includes("/monitoring/findings")) return jsonResponse([]);
    if (url.includes("/copilot/approvals")) return jsonResponse([]);
    if (url.includes("/desk/tasks")) return jsonResponse([]);
    if (url.includes("/monitoring/priorities"))
      return jsonResponse({ store_id: stores[0]?.id, evaluated_at_sim_time: "2026-12-17T12:00:00Z", total_items: 0, items: [] });
    return jsonResponse({});
  });
}

describe("Authentication and Role-Based Routing", () => {
  it("redirects unauthenticated users to /login", async () => {
    mockFetch(() => jsonResponse({}, 401));
    renderApp(["/"]);
    expect(await screen.findByText(/Supervisor Dashboard Sign-In/i)).toBeInTheDocument();
  });

  it("hides admin-only nav items and blocks /mcp for Manager", async () => {
    baseMock(MANAGER_USER, [DEMO_STORE_1]);
    renderApp(["/mcp"], MANAGER_USER);
    await waitFor(() => {
      expect(screen.getByText(/Operational Overview/i)).toBeInTheDocument();
    });
    expect(screen.queryByText("MCP Governance")).not.toBeInTheDocument();
    expect(screen.queryByText("User Management")).not.toBeInTheDocument();
  });

  it("shows store selector and admin routes for Administrator", async () => {
    baseMock(ADMIN_USER, [DEMO_STORE_1, DEMO_STORE_2]);
    renderApp(["/"], ADMIN_USER);
    const selector = await screen.findByLabelText("Active Store");
    expect(selector).toBeInTheDocument();
    expect(screen.getByText("MCP Governance")).toBeInTheDocument();
    expect(screen.getByText("User Management")).toBeInTheDocument();
  });
});

