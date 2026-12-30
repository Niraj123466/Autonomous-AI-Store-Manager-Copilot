import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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

  it("shows untrusted server hint vs effective classification and overrides via Mark Read-Only (MCP-BUG-001)", async () => {
    const user = userEvent.setup();
    let patchedBody: unknown = null;

    mockFetch((url, init) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(ADMIN_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.endsWith("/api/v1/mcp/servers")) return jsonResponse([]);
      if (url.endsWith("/api/v1/mcp/tools")) {
        return jsonResponse([
          {
            id: "tool-1",
            server_id: "srv-1",
            name: "get_local_events_calendar",
            description: "List upcoming local events.",
            discovered_classification: "read_only",
            effective_classification: "write",
            validation_status: "valid",
            approval_status: "pending_approval",
            is_active: false,
            action_policy_json: null,
            schema_hash: "abc",
          },
        ]);
      }
      if (url.endsWith("/api/v1/mcp/tools/tool-1/classification") && init?.method === "PATCH") {
        patchedBody = JSON.parse(String(init.body));
        return jsonResponse({
          id: "tool-1",
          server_id: "srv-1",
          name: "get_local_events_calendar",
          description: "List upcoming local events.",
          discovered_classification: "read_only",
          effective_classification: "read_only",
          validation_status: "valid",
          approval_status: "pending_approval",
          is_active: false,
          action_policy_json: null,
          schema_hash: "abc",
        });
      }
      return jsonResponse({});
    });

    renderApp(["/mcp"], ADMIN_USER);
    expect(await screen.findByText("get_local_events_calendar")).toBeInTheDocument();
    expect(screen.getByText(/untrusted — effective classification is/i)).toBeInTheDocument();
    expect(screen.getByText(/default to/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Mark Read-Only" }));
    await waitFor(() => {
      expect(patchedBody).toEqual({
        effective_classification: "read_only",
        reason: "Marked read_only by Administrator",
      });
      expect(
        screen.getByText(/Tool marked read-only\. Re-approve and activate to use in Copilot\./i),
      ).toBeInTheDocument();
    });
  });

  it("requires classification_reason when approving a read_only MCP tool (MCP-BUG-008)", async () => {
    const user = userEvent.setup();
    let approvePayload: unknown = null;

    mockFetch((url, init) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(ADMIN_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.endsWith("/api/v1/mcp/servers")) return jsonResponse([]);
      if (url.endsWith("/api/v1/mcp/tools")) {
        return jsonResponse([
          {
            id: "tool-ro-1",
            server_id: "srv-1",
            name: "check_store_weather",
            description: "Check weather impact on store footfall.",
            discovered_classification: "read_only",
            effective_classification: "read_only",
            validation_status: "valid",
            approval_status: "pending_approval",
            is_active: false,
            action_policy_json: null,
            schema_hash: "xyz",
          },
        ]);
      }
      if (url.endsWith("/api/v1/mcp/tools/tool-ro-1/approve") && init?.method === "POST") {
        approvePayload = JSON.parse(String(init.body));
        return jsonResponse({
          id: "tool-ro-1",
          server_id: "srv-1",
          name: "check_store_weather",
          description: "Check weather impact on store footfall.",
          discovered_classification: "read_only",
          effective_classification: "read_only",
          validation_status: "valid",
          approval_status: "approved",
          is_active: false,
          action_policy_json: null,
          schema_hash: "xyz",
        });
      }
      return jsonResponse({});
    });

    renderApp(["/mcp"], ADMIN_USER);
    expect(await screen.findByText("check_store_weather")).toBeInTheDocument();

    // Clicking Approve without a reason shows validation error and does not call API
    await user.click(screen.getByRole("button", { name: "Approve" }));
    expect(
      await screen.findAllByText(
        /Enter a classification reason before approving check_store_weather as read_only\./i,
      ),
    ).not.toHaveLength(0);
    expect(approvePayload).toBeNull();

    // Entering an explicit reason sends effective_classification + classification_reason
    await user.type(
      screen.getByLabelText("Classification reason for check_store_weather"),
      "Verified pure read-only weather lookup",
    );
    await user.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => {
      expect(approvePayload).toEqual({
        action_policy: { allowed_roles: ["Administrator", "Manager"], require_confirmation: true },
        effective_classification: "read_only",
        classification_reason: "Verified pure read-only weather lookup",
      });
    });
  });
});
