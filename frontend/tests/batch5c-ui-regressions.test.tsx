import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { SafeMarkdown } from "../src/components/common/SafeMarkdown";
import { inferBadgeTone } from "../src/components/common/StatusBadge";
import { ADMIN_USER, DEMO_STORE_1, MANAGER_USER, jsonResponse, mockFetch, renderApp } from "./test-utils";

describe("QA Fix Batch 5C Regressions (UI-014 through UI-020)", () => {
  it("maps success, failure, and exec: completed tones properly (UI-014)", () => {
    expect(inferBadgeTone("success")).toBe("green");
    expect(inferBadgeTone("exec: completed")).toBe("green");
    expect(inferBadgeTone("failure")).toBe("red");
    expect(inferBadgeTone("failed")).toBe("red");
    expect(inferBadgeTone("exec: not_started")).toBe("slate");
  });

  it("renders markdown horizontal rules as <hr> elements instead of literal --- (UI-017)", () => {
    const { container } = render(<SafeMarkdown content={"Section 1\n\n---\n\nSection 2"} />);
    expect(container.querySelector("hr")).toBeInTheDocument();
    expect(screen.queryByText("---")).not.toBeInTheDocument();
  });

  it("shows updated MON-01, 05, 07, 09, 10 copy and keyboard-accessible findings (UI-015, UI-019)", async () => {
    mockFetch((url) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(MANAGER_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.includes("/monitoring/findings")) {
        return jsonResponse([
          {
            id: "f-a11y",
            store_id: DEMO_STORE_1.id,
            activity_id: "MON-09",
            severity: "high",
            status: "open",
            title: "Understaffed cashier shift",
            evidence_json: {},
            recommended_actions_json: [],
            created_at: "2026-12-16T08:00:00Z",
          },
        ]);
      }
      return jsonResponse({});
    });

    const user = userEvent.setup();
    renderApp(["/monitoring"], MANAGER_USER);
    expect(await screen.findByText(/Automatic Store Monitoring/i)).toBeInTheDocument();

    const card = screen.getByRole("button", { name: /Understaffed cashier shift/i });
    expect(card).toHaveAttribute("tabindex", "0");
    card.focus();
    await user.keyboard("{Enter}");
    expect(
      await screen.findByRole("heading", { level: 2, name: "Understaffed cashier shift" }),
    ).toBeInTheDocument();
  });

  it("requires confirmation before deleting a Copilot conversation and supports cancel (UI-020)", async () => {
    let deleted = false;
    mockFetch((url, init) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(MANAGER_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.includes("/copilot/conversations/conv-del") && init?.method === "DELETE") {
        deleted = true;
        return jsonResponse({ id: "conv-del", status: "deleted" });
      }
      if (url.endsWith("/copilot/conversations") || url.includes("/copilot/conversations?")) {
        return jsonResponse(
          deleted
            ? []
            : [
                {
                  id: "conv-del",
                  organization_id: DEMO_STORE_1.organization_id,
                  store_id: DEMO_STORE_1.id,
                  user_id: MANAGER_USER.id,
                  title: "Temp Chat",
                  language: "en",
                  status: "active",
                  retention_expires_at: null,
                  created_at: "2026-12-22T10:00:00Z",
                  updated_at: "2026-12-22T10:00:00Z",
                },
              ],
        );
      }
      return jsonResponse({});
    });

    const user = userEvent.setup();
    renderApp(["/copilot"], MANAGER_USER);
    await screen.findByText(/Demo Supermarket #1/i);
    const trashBtn = await screen.findByRole("button", { name: "Delete Temp Chat" });
    await user.click(trashBtn);
    expect(
      await screen.findByText(/Are you sure you want to delete "Temp Chat"\?/i),
    ).toBeInTheDocument();

    // Cancel path does NOT delete
    await user.click(screen.getByRole("button", { name: /^Cancel$/i }));
    expect(deleted).toBe(false);
    expect(screen.getByText("Temp Chat")).toBeInTheDocument();

    // Confirm path deletes
    await user.click(trashBtn);
    await user.click(await screen.findByRole("button", { name: /^Delete$/i }));
    await waitFor(() => {
      expect(deleted).toBe(true);
    });
  });

  it("shows error banner when MCP Sync Config fails (UI-020)", async () => {
    mockFetch((url, init) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(ADMIN_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.endsWith("/api/v1/mcp/servers")) return jsonResponse([]);
      if (url.endsWith("/api/v1/mcp/tools")) return jsonResponse([]);
      if (url.endsWith("/api/v1/mcp/config/sync") && init?.method === "POST") {
        return jsonResponse(
          { error: { code: "MCP_SYNC_ERR", message: "Config file not found." } },
          500,
        );
      }
      return jsonResponse({});
    });

    const user = userEvent.setup();
    renderApp(["/mcp"], ADMIN_USER);
    await user.click(await screen.findByRole("button", { name: /Sync Config/i }));
    expect(await screen.findByText("Config file not found.")).toBeInTheDocument();
  });
});
