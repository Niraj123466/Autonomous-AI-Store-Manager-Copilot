import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DEMO_STORE_1, MANAGER_USER, jsonResponse, mockFetch, renderApp } from "./test-utils";

describe("Documents Coming Soon Placeholder (Feature 008 Boundary)", () => {
  it("renders Coming Soon placeholder without calling unimplemented Feature 008 endpoints", async () => {
    const fetchSpy = mockFetch((url) => {
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(MANAGER_USER);
      if (url.endsWith("/api/v1/stores")) return jsonResponse({ items: [DEMO_STORE_1] });
      return jsonResponse({});
    });

    renderApp(["/documents"], MANAGER_USER);
    expect(await screen.findByText(/Coming Soon — Feature 008/i)).toBeInTheDocument();
    const calledUrls = fetchSpy.mock.calls.map((c) => String(c[0]));
    expect(calledUrls.some((u) => u.includes("/documents") || u.includes("/rag"))).toBe(false);
  });
});

