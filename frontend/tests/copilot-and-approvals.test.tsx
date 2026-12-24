import { fireEvent, screen, waitFor } from "@testing-library/react";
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
              tool_identifier: "wms.create_transfer",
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
    expect(await screen.findByText(/Proposed Action: Store Action/i)).toBeInTheDocument();
    expect(screen.getByText(/Action ID: wms.create_transfer/i)).toBeInTheDocument();
    expect(
      screen.getByText(/Submitting sends this request to the Approvals page/i)
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Submit for Approval/i })).not.toBeInTheDocument();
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
    expect(await screen.findAllByRole("heading", { name: "Purchase Request" })).toHaveLength(1);
    expect(screen.getByText("SKU-001")).toBeInTheDocument();
    expect(screen.getByText("20 unit(s)")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^Approve$/i }));

    const submitBtn = screen.getByRole("button", { name: /Approve & Execute/i });
    expect(submitBtn).toBeDisabled();

    await user.type(screen.getByPlaceholderText(/Enter reason/i), "Weekend restock");
    expect(submitBtn).toBeEnabled();
    await user.click(submitBtn);

    await waitFor(() => {
      expect(screen.getByText(/No actions awaiting approval/i)).toBeInTheDocument();
    });
  });

  it("orders equal-timestamp messages user-before-assistant and renders proposals inline", async () => {
    mockFetch((url) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(MANAGER_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.endsWith("/copilot/conversations") || url.includes("/copilot/conversations?")) {
        return jsonResponse([
          {
            id: "conv-2",
            organization_id: DEMO_STORE_1.organization_id,
            store_id: DEMO_STORE_1.id,
            user_id: MANAGER_USER.id,
            title: "Multi-turn Proposals",
            language: "en",
            status: "active",
            retention_expires_at: null,
            created_at: "2026-12-18T10:00:00Z",
            updated_at: "2026-12-18T10:05:00Z",
          },
        ]);
      }
      if (url.endsWith("/copilot/conversations/conv-2")) {
        return jsonResponse({
          conversation: { id: "conv-2", title: "Multi-turn Proposals" },
          // Deliberately return assistant before user with identical created_at
          messages: [
            {
              id: "m1-assistant",
              role: "assistant",
              content: "Prepared ticket proposal.",
              intent: "action",
              action_proposal_id: "prop-a",
              created_at: "2026-12-18T10:00:00Z",
            },
            {
              id: "m1-user",
              role: "user",
              content: "First query: create ticket",
              created_at: "2026-12-18T10:00:00Z",
            },
            {
              id: "m2-user",
              role: "user",
              content: "Second query: check sales",
              created_at: "2026-12-18T10:05:00Z",
            },
            {
              id: "m2-assistant",
              role: "assistant",
              content: "Sales are on track.",
              intent: "information_retrieval",
              action_proposal_id: null,
              created_at: "2026-12-18T10:05:00Z",
            },
          ],
          proposals: [
            {
              id: "prop-a",
              conversation_id: "conv-2",
              proposed_by_user_id: MANAGER_USER.id,
              tool_identifier: "sim.aut_22.create_ticket",
              status: "completed",
              impact_summary: "Create complaint ticket",
              requires_h_approval: false,
              expires_at: "2026-12-18T10:15:00Z",
              created_at: "2026-12-18T10:00:00Z",
            },
          ],
        });
      }
      return jsonResponse({});
    });

    renderApp(["/copilot"], MANAGER_USER);
    await screen.findByText(/Demo Supermarket #1/i);
    const convBtn = await screen.findByRole("button", { name: "Multi-turn Proposals" });
    fireEvent.click(convBtn);

    const q1 = await screen.findByText("First query: create ticket", {}, { timeout: 3000 });
    const r1 = screen.getByText("Prepared ticket proposal.");
    const propHeader = screen.getByText(/Proposed Action: Create Store Issue Follow-up/i);
    const q2 = screen.getByText("Second query: check sales");
    const r2 = screen.getByText("Sales are on track.");

    // Verify exact DOM order: q1 -> r1 -> propHeader -> q2 -> r2
    expect(q1.compareDocumentPosition(r1) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(r1.compareDocumentPosition(propHeader) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(propHeader.compareDocumentPosition(q2) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(q2.compareDocumentPosition(r2) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("renders optimistic user message, thinking indicator, and safe Markdown (UX-001, UX-003)", async () => {
    let resolvePost: ((r: Response) => void) | null = null;
    const messages: Array<Record<string, unknown>> = [];

    mockFetch((url, init) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(MANAGER_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.endsWith("/copilot/conversations") || url.includes("/copilot/conversations?")) {
        return jsonResponse([
          {
            id: "conv-ux",
            organization_id: DEMO_STORE_1.organization_id,
            store_id: DEMO_STORE_1.id,
            user_id: MANAGER_USER.id,
            title: "UX Check",
            language: "en",
            status: "active",
            retention_expires_at: null,
            created_at: "2026-12-18T10:00:00Z",
            updated_at: "2026-12-18T10:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/copilot/conversations/conv-ux")) {
        return jsonResponse({
          conversation: { id: "conv-ux", title: "UX Check" },
          messages,
          proposals: [],
        });
      }
      if (url.endsWith("/copilot/conversations/conv-ux/messages") && init?.method === "POST") {
        return new Promise<Response>((resolve) => {
          resolvePost = resolve;
        });
      }
      return jsonResponse({});
    });

    renderApp(["/copilot"], MANAGER_USER);
    await screen.findByText(/Demo Supermarket #1/i);
    fireEvent.click(await screen.findByRole("button", { name: "UX Check" }));

    const input = await screen.findByPlaceholderText(/Ask about sales/i);
    fireEvent.change(input, { target: { value: "Summarize sales" } });
    fireEvent.submit(input.closest("form")!);

    // UX-001: optimistic user message + thinking indicator appear immediately
    expect(await screen.findByText("Summarize sales")).toBeInTheDocument();
    expect(screen.getByText(/Copilot is thinking/i)).toBeInTheDocument();

    // Resolve with Markdown + untrusted HTML/javascript link
    messages.push(
      {
        id: "u1",
        role: "user",
        content: "Summarize sales",
        created_at: "2026-12-18T10:01:00Z",
      },
      {
        id: "a1",
        role: "assistant",
        content:
          "## Sales Summary\n\n- **Total**: `$120.00`\n- [Docs](https://example.com) and [Bad](javascript:alert(1))\n\n<script>alert(1)</script>",
        intent: "information_retrieval",
        action_proposal_id: null,
        created_at: "2026-12-18T10:01:00Z",
      }
    );
    resolvePost!(
      jsonResponse({
        user_message: messages[0],
        assistant_message: messages[1],
        action_proposal: null,
      })
    );

    await waitFor(() => {
      expect(screen.queryByText(/Copilot is thinking/i)).not.toBeInTheDocument();
    });

    // No duplicate user message
    expect(screen.getAllByText("Summarize sales")).toHaveLength(1);
    // UX-003: formatted Markdown + XSS sanitization
    expect(screen.getByRole("heading", { name: "Sales Summary" })).toBeInTheDocument();
    expect(screen.getByText("Total").tagName).toBe("STRONG");
    expect(screen.getByRole("link", { name: "Docs" })).toHaveAttribute(
      "href",
      "https://example.com"
    );
    expect(screen.queryByRole("link", { name: "Bad" })).not.toBeInTheDocument();
    expect(document.querySelector("script")).toBeNull();
  });

  it("renders Markdown tables and collapses non-empty metadata without showing empty {} (BUG-006, BUG-007)", async () => {
    mockFetch((url) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(MANAGER_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.endsWith("/copilot/conversations") || url.includes("/copilot/conversations?")) {
        return jsonResponse([
          {
            id: "conv-tbl",
            organization_id: DEMO_STORE_1.organization_id,
            store_id: DEMO_STORE_1.id,
            user_id: MANAGER_USER.id,
            title: "Table Check",
            language: "en",
            status: "active",
            retention_expires_at: null,
            created_at: "2026-12-22T10:00:00Z",
            updated_at: "2026-12-22T10:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/copilot/conversations/conv-tbl")) {
        return jsonResponse({
          conversation: { id: "conv-tbl", title: "Table Check" },
          messages: [
            {
              id: "m-tbl",
              role: "assistant",
              content:
                "| Product | Stock |\n| --- | --- |\n| Demo Product 03 | 0 |\n| Demo Product 04 | 0 |",
              intent: "information_retrieval",
              evidence_json: { tools_used: [], kpis: {} },
              action_proposal_id: null,
              created_at: "2026-12-22T10:01:00Z",
            },
          ],
          proposals: [],
        });
      }
      return jsonResponse({});
    });

    renderApp(["/copilot"], MANAGER_USER);
    await screen.findByText(/Demo Supermarket #1/i);
    fireEvent.click(await screen.findByRole("button", { name: "Table Check" }));

    const table = await screen.findByRole("table", {}, { timeout: 3000 });
    expect(table).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Product" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "Demo Product 03" })).toBeInTheDocument();
    expect(screen.queryByText(/Tools:/i)).not.toBeInTheDocument();
    expect(screen.queryByText("{}")).not.toBeInTheDocument();
    const detailsEl = screen.getByText("Technical details").closest("details");
    expect(detailsEl).not.toHaveAttribute("open");
  });

  it("sanitizes raw PostgreSQL IntegrityError messages on proposal cards (UI-002)", async () => {
    mockFetch((url) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(MANAGER_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.endsWith("/copilot/conversations") || url.includes("/copilot/conversations?")) {
        return jsonResponse([
          {
            id: "conv-sql",
            organization_id: DEMO_STORE_1.organization_id,
            store_id: DEMO_STORE_1.id,
            user_id: MANAGER_USER.id,
            title: "Historical Error",
            language: "en",
            status: "active",
            retention_expires_at: null,
            created_at: "2026-12-22T10:00:00Z",
            updated_at: "2026-12-22T10:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/copilot/conversations/conv-sql")) {
        return jsonResponse({
          conversation: { id: "conv-sql", title: "Historical Error" },
          messages: [],
          proposals: [
            {
              id: "prop-sql",
              conversation_id: "conv-sql",
              proposed_by_user_id: MANAGER_USER.id,
              tool_identifier: "sim.aut_22.create_ticket",
              status: "reconciliation_required",
              impact_summary: "Create customer service ticket",
              requires_h_approval: false,
              decision_reason:
                'IntegrityError: (psycopg.errors.CheckViolation) new row for relation "service_tickets" violates check constraint "ck_service_tickets_priority" DETAIL: Failing row contains (abc)',
              expires_at: "2026-12-22T13:00:00Z",
              created_at: "2026-12-22T10:00:00Z",
            },
          ],
        });
      }
      return jsonResponse({});
    });

    renderApp(["/copilot"], MANAGER_USER);
    await screen.findByText(/Demo Supermarket #1/i);
    fireEvent.click(await screen.findByRole("button", { name: "Historical Error" }));

    expect(
      await screen.findByText(/could not be completed because one or more details were invalid/i)
    ).toBeInTheDocument();
    expect(screen.queryByText(/IntegrityError/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/ck_service_tickets_priority/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/psycopg/i)).not.toBeInTheDocument();
  });
});
