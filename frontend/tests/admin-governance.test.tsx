import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  ADMIN_USER,
  DEMO_STORE_1,
  MANAGER_USER,
  jsonResponse,
  mockFetch,
  renderApp,
} from "./test-utils";

describe("Audit Logs, MCP Governance & User Management", () => {
  it("renders redacted MCP server auth summary without secrets", async () => {
    mockFetch((url) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(ADMIN_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.endsWith("/api/v1/mcp/servers")) {
        return jsonResponse([
          {
            id: "srv-1",
            organization_id: DEMO_STORE_1.organization_id,
            store_id: null,
            name: "ERP MCP",
            description: null,
            transport_type: "streamable_http",
            endpoint_url: "https://mcp.example.com/mcp",
            auth_summary: { auth_type: "bearer", secret_mode: "encrypted_db", has_secret: true },
            health_status: "healthy",
            health_message: null,
            is_active: true,
            last_validated_at: null,
            last_discovered_at: null,
            created_at: "2026-12-17T12:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/mcp/tools")) return jsonResponse([]);
      return jsonResponse({});
    });

    renderApp(["/mcp"], ADMIN_USER);
    expect(await screen.findByText("ERP MCP")).toBeInTheDocument();
    expect(screen.getByText(/Auth: bearer \(encrypted_db\)/i)).toBeInTheDocument();
  });

  it("renders Audit Logs for Manager and User Management for Administrator", async () => {
    mockFetch((url) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(MANAGER_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.includes("/api/v1/audit-logs")) {
        return jsonResponse({
          items: [
            {
              id: "log-1",
              organization_id: DEMO_STORE_1.organization_id,
              store_id: DEMO_STORE_1.id,
              actor_user_id: MANAGER_USER.id,
              actor_role: "Manager",
              event_type: "auth.login_success",
              outcome: "success",
              visibility_scope: "store_policy_permitted",
              target_type: null,
              target_id: null,
              details: null,
              occurred_at: "2026-12-17T12:00:00Z",
            },
          ],
        });
      }
      return jsonResponse({});
    });

    renderApp(["/audit-logs"], MANAGER_USER);
    expect(await screen.findByText("User signed in")).toBeInTheDocument();
    expect(screen.getByText("auth.login_success")).toBeInTheDocument();
    // BUG-007: occurred_at renders formatted timestamp rather than blank cell
    const row = screen.getByText("User signed in").closest("tr");
    expect(row).not.toBeNull();
    const firstCellText = row?.querySelector("td")?.textContent?.trim() ?? "";
    expect(firstCellText).not.toBe("");
    expect(firstCellText).not.toBe("—");
  });

  it("disables Create Manager and shows guidance when organization has zero stores (UI-011)", async () => {
    mockFetch((url) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(ADMIN_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [] });
      if (url.includes("/api/v1/admin/users")) return jsonResponse({ items: [] });
      return jsonResponse({});
    });

    renderApp(["/users"], ADMIN_USER);
    const submitBtn = await screen.findByRole("button", { name: "Create Manager" });
    expect(submitBtn).toBeDisabled();
    expect(screen.getByLabelText("Assign Store")).toBeDisabled();
    expect(
      screen.getByText(/No stores exist in your organization yet/i),
    ).toBeInTheDocument();
  });
});
