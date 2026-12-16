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
    expect(await screen.findByText(/Autonomous execution is paused for this store/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Trigger Scan/i }));
    await waitFor(() => {
      expect(screen.getByText(/Scan skipped: autonomous execution is currently paused/i)).toBeInTheDocument();
    });
  });
});

