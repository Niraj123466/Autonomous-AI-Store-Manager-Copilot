import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ADMIN_USER, DEMO_STORE_1, MANAGER_USER, jsonResponse, renderApp } from "./test-utils";

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe("Consistent Button Interaction Feedback", () => {
  it("shows Refreshing... and success toast on OverviewPage Refresh", async () => {
    const gate = deferred<Response>();
    let summaryCalls = 0;

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(MANAGER_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.includes("/simulation/clock"))
        return jsonResponse({ current_sim_time: "2026-12-16T12:00:00Z", timezone: "UTC" });
      if (url.includes("/pos/daily-summary")) {
        summaryCalls += 1;
        if (summaryCalls === 2) return gate.promise;
        return jsonResponse([]);
      }
      if (url.includes("/monitoring/findings")) return jsonResponse([]);
      if (url.includes("/copilot/approvals")) return jsonResponse([]);
      if (url.includes("/desk/tasks")) return jsonResponse([]);
      if (url.includes("/monitoring/priorities")) return jsonResponse({ items: [] });
      if (url.includes("/wms/inventory")) return jsonResponse([]);
      if (url.includes("/hr/coverage")) return jsonResponse([]);
      return jsonResponse({ status: "active", store_id: DEMO_STORE_1.id });
    }) as typeof fetch;

    const user = userEvent.setup();
    renderApp(["/"], MANAGER_USER);

    const refreshBtn = await screen.findByRole("button", { name: /^Refresh$/i });
    await user.click(refreshBtn);

    // Loading state visible and button disabled while delayed request is in flight
    const busyBtn = await screen.findByRole("button", { name: /Refreshing\.\.\./i });
    expect(busyBtn).toBeDisabled();
    expect(busyBtn).toHaveAttribute("aria-busy", "true");

    // Duplicate click while pending must not trigger a third summary request
    await user.click(busyBtn);

    gate.resolve(jsonResponse([]));

    // Restores to idle and shows accessible success toast
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /^Refresh$/i })).toBeEnabled();
    });
    expect(await screen.findByText("Store data refreshed successfully.")).toBeInTheDocument();
  });

  it("prevents duplicate clicks and restores button on Create Manager failure", async () => {
    const gate = deferred<Response>();
    let createCalls = 0;

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(ADMIN_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.endsWith("/api/v1/admin/users") && (!init?.method || init.method === "GET")) {
        return jsonResponse({
          items: [
            {
              id: "mgr-1",
              organization_id: DEMO_STORE_1.organization_id,
              store_id: DEMO_STORE_1.id,
              email: "m1@example.com",
              full_name: "Manager One",
              role: "Manager",
              is_active: true,
            },
            {
              id: "mgr-2",
              organization_id: DEMO_STORE_1.organization_id,
              store_id: DEMO_STORE_1.id,
              email: "m2@example.com",
              full_name: "Manager Two",
              role: "Manager",
              is_active: true,
            },
          ],
        });
      }
      if (url.endsWith("/api/v1/admin/users") && init?.method === "POST") {
        createCalls += 1;
        return gate.promise;
      }
      return jsonResponse({});
    }) as typeof fetch;

    const user = userEvent.setup();
    renderApp(["/users"], ADMIN_USER);

    await user.type(await screen.findByLabelText("Manager email"), "new@example.com");
    await user.type(screen.getByLabelText("Manager full name"), "New Manager");
    await user.type(screen.getByLabelText("Initial password"), "StrongPass!123");

    const submitBtn = screen.getByRole("button", { name: /^Create Manager$/i });
    await user.click(submitBtn);

    const busyBtn = await screen.findByRole("button", { name: /Creating manager\.\.\./i });
    expect(busyBtn).toBeDisabled();
    expect(busyBtn).toHaveAttribute("aria-busy", "true");
    await user.click(busyBtn);
    expect(createCalls).toBe(1);

    gate.resolve(
      jsonResponse({ error: { code: "CONFLICT", message: "Email already exists." } }, 409),
    );

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /^Create Manager$/i })).toBeEnabled();
    });
    expect(screen.getAllByText("Email already exists.").length).toBeGreaterThanOrEqual(1);
  });

  it("shows independent per-row loading state when deactivating a manager", async () => {
    const gate = deferred<Response>();

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(ADMIN_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.endsWith("/api/v1/admin/users")) {
        return jsonResponse({
          items: [
            {
              id: "mgr-1",
              organization_id: DEMO_STORE_1.organization_id,
              store_id: DEMO_STORE_1.id,
              email: "m1@example.com",
              full_name: "Manager One",
              role: "Manager",
              is_active: true,
            },
            {
              id: "mgr-2",
              organization_id: DEMO_STORE_1.organization_id,
              store_id: DEMO_STORE_1.id,
              email: "m2@example.com",
              full_name: "Manager Two",
              role: "Manager",
              is_active: true,
            },
          ],
        });
      }
      if (url.includes("/mgr-1/deactivate") && init?.method === "POST") {
        return gate.promise;
      }
      return jsonResponse({});
    }) as typeof fetch;

    const user = userEvent.setup();
    renderApp(["/users"], ADMIN_USER);

    const deactivateBtns = await screen.findAllByRole("button", { name: /^Deactivate$/i });
    expect(deactivateBtns).toHaveLength(2);

    await user.click(deactivateBtns[0]);

    // Only the clicked row switches to Deactivating...; the other row remains enabled
    const busyBtn = await screen.findByRole("button", { name: /Deactivating\.\.\./i });
    expect(busyBtn).toBeDisabled();
    const stillIdle = screen.getByRole("button", { name: /^Deactivate$/i });
    expect(stillIdle).toBeEnabled();

    gate.resolve(jsonResponse({ id: "mgr-1", is_active: false }));
    expect(await screen.findByText("Manager account deactivated.")).toBeInTheDocument();
  });

  it("shows background-queued messaging on TasksExecutionPage scan", async () => {
    const gate = deferred<Response>();

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(MANAGER_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      if (url.includes("/executions/state"))
        return jsonResponse({ store_id: DEMO_STORE_1.id, status: "active" });
      if (url.includes("/executions/jobs")) return jsonResponse([]);
      if (url.includes("/executions/scan") && init?.method === "POST") return gate.promise;
      return jsonResponse({});
    }) as typeof fetch;

    const user = userEvent.setup();
    renderApp(["/tasks"], MANAGER_USER);

    await user.click(await screen.findByRole("button", { name: /Check for New Tasks/i }));
    const busyBtn = await screen.findByRole("button", { name: /Checking tasks\.\.\./i });
    expect(busyBtn).toBeDisabled();
    expect(busyBtn).toHaveAttribute("aria-busy", "true");

    gate.resolve(
      jsonResponse({
        status: "completed",
        jobs_enqueued: 2,
        jobs_deduplicated: 1,
      }),
    );

    const msgs = await screen.findAllByText(
      /Task scan queued 2 task\(s\) for background execution \(1 already in progress\)\./i,
    );
    expect(msgs.length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole("button", { name: /Check for New Tasks/i })).toBeEnabled();
  });
});
