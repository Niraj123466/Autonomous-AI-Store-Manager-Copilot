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

describe("Copilot Proposals & H-Type Approvals", () => {
  it("hides Confirm Action when viewing another user's pending proposal", async () => {
    mockFetch((url) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(ADMIN_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (
        url.endsWith("/copilot/conversations") ||
        url.includes("/copilot/conversations?")
      ) {
        return jsonResponse([
          {
            id: "conv-1",
            organization_id: DEMO_STORE_1.organization_id,
            store_id: DEMO_STORE_1.id,
            user_id: MANAGER_USER.id,
            title: "Stock Check",
            language: "en",
            status: "active",
            retention_expires_at: null,
            created_at: "2026-12-17T12:00:00Z",
            updated_at: "2026-12-17T12:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/copilot/conversations/conv-1")) {
        return jsonResponse({
          conversation: { id: "conv-1", title: "Stock Check" },
          messages: [],
          proposals: [
            {
              id: "prop-1",
              conversation_id: "conv-1",
              proposed_by_user_id: MANAGER_USER.id,
              target_type: "transfer_request",
              tool_name: "wms.create_transfer",
              status: "pending_confirmation",
              impact_summary: "Transfer 10 units from WH-2 to WH-1",
              requires_h_approval: true,
              expires_at: "2026-12-17T13:00:00Z",
              created_at: "2026-12-17T12:00:00Z",
            },
          ],
        });
      }
      return jsonResponse({});
    });

    const user = userEvent.setup();
    renderApp(["/copilot"], ADMIN_USER);
    await user.click(await screen.findByText("Stock Check"));
    expect(await screen.findByText(/Action Proposal: wms.create_transfer/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Confirm Action/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Reject/i })).toBeInTheDocument();
  });

  it("requires a reason to approve an H-type approval request", async () => {
    let approved = false;
    mockFetch((url, init) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(MANAGER_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.includes("/copilot/approvals?")) {
        return jsonResponse(
          approved
            ? []
            : [
                {
                  id: "app-1",
                  organization_id: DEMO_STORE_1.organization_id,
                  store_id: DEMO_STORE_1.id,
                  activity_code: "AUT-12",
                  source_channel: "autonomous_execution",
                  target_type: "purchase_requisition",
                  target_id: "req-1",
                  approval_status: "pending",
                  execution_status: "not_started",
                  payload_json: { sku_code: "SKU-001", quantity: 20 },
                  decided_by_user_id: null,
                  decision_reason: null,
                  decision_evidence_json: null,
                  expires_at: null,
                  decided_at: null,
                  executed_at: null,
                  created_at: "2026-12-17T12:00:00Z",
                },
              ]
        );
      }
      if (url.endsWith("/copilot/approvals/app-1/approve") && init?.method === "POST") {
        approved = true;
        return jsonResponse({ execution_verified: true });
      }
      return jsonResponse({});
    });

    const user = userEvent.setup();
    renderApp(["/approvals"], MANAGER_USER);
    await user.click(await screen.findByRole("button", { name: /^Approve$/i }));

    const submitBtn = screen.getByRole("button", { name: /Approve & Execute/i });
    expect(submitBtn).toBeDisabled();

    await user.type(screen.getByPlaceholderText(/Enter reason/i), "Weekend restock");
    expect(submitBtn).toBeEnabled();
    await user.click(submitBtn);

    await waitFor(() => {
      expect(screen.getByText(/No approval requests/i)).toBeInTheDocument();
    });
  });
});
