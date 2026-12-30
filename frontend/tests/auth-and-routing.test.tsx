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

function baseMock(user = MANAGER_USER, stores = [DEMO_STORE_1]) {
  return mockFetch((url) => {
    if (url.endsWith("/api/v1/auth/me")) return jsonResponse(user);
    if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: stores });
    if (url.includes("/pos/daily-summary")) return jsonResponse([]);
    if (url.includes("/wms/inventory")) return jsonResponse([]);
    if (url.includes("/hr/coverage"))
      return jsonResponse([{ scheduled_count: 5, required_count: 5, shortfall: 0 }]);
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
    expect(await screen.findByText(/Store Management Sign-In/i)).toBeInTheDocument();
  });

  it("hides admin-only nav items and blocks /mcp for Manager", async () => {
    baseMock(MANAGER_USER, [DEMO_STORE_1]);
    renderApp(["/mcp"], MANAGER_USER);
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /Store Overview/i })).toBeInTheDocument();
    });
    expect(screen.queryByText(/Connected Systems \(MCP\)/i)).not.toBeInTheDocument();
    expect(screen.queryByText("User Management")).not.toBeInTheDocument();
  });

  it("hides Activity Builder from nav and redirects /activity-builder to Store Overview", async () => {
    baseMock(MANAGER_USER, [DEMO_STORE_1]);
    renderApp(["/activity-builder"], MANAGER_USER);
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /Store Overview/i })).toBeInTheDocument();
    });
    expect(screen.queryByRole("link", { name: /Activity Builder/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /Activity Builder/i })).not.toBeInTheDocument();
  });

  it("shows store selector and admin routes for Administrator without Activity Builder", async () => {
    baseMock(ADMIN_USER, [DEMO_STORE_1, DEMO_STORE_2]);
    renderApp(["/activity-builder"], ADMIN_USER);
    const selector = await screen.findByLabelText("Active Store");
    expect(selector).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /Store Overview/i })).toBeInTheDocument();
    });
    expect(screen.getByText("Connected Systems (MCP)")).toBeInTheDocument();
    expect(screen.getByText("User Management")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Activity Builder/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /Activity Builder/i })).not.toBeInTheDocument();
  });

  it("opens and closes mobile navigation drawer while keeping Sign out accessible (UI-003, UI-004)", async () => {
    baseMock(MANAGER_USER, [DEMO_STORE_1]);
    const user = userEvent.setup();
    renderApp(["/"], MANAGER_USER);

    const openBtn = await screen.findByRole("button", { name: "Open navigation" });
    expect(openBtn).toHaveClass("md:hidden");
    expect(screen.getByRole("button", { name: /Sign out/i })).toBeInTheDocument();

    // Open mobile drawer and verify navigation links & close button
    await user.click(openBtn);
    const closeButtons = await screen.findAllByRole("button", { name: "Close navigation" });
    expect(closeButtons.length).toBeGreaterThanOrEqual(2); // desktop hidden + mobile drawer

    // Clicking a drawer close button dismisses the mobile overlay
    await user.click(closeButtons[closeButtons.length - 1]);
    await waitFor(() => {
      expect(screen.getAllByRole("button", { name: "Close navigation" })).toHaveLength(1);
    });
  });
});

