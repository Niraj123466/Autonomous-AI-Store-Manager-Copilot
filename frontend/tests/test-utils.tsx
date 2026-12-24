import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";
import { setStoredTokens } from "../src/api/client";
import { AuthProvider } from "../src/context/AuthContext";
import { StoreProvider } from "../src/context/StoreContext";
import { ToastProvider } from "../src/context/ToastContext";
import { AppRoutes } from "../src/App";
import type { StoreDetail, UserSummary } from "../src/types/api";

export const DEMO_STORE_1: StoreDetail = {
  id: "11111111-1111-1111-1111-111111111111",
  organization_id: "00000000-0000-0000-0000-000000000001",
  code: "STORE-001",
  name: "Demo Supermarket #1",
  timezone: "UTC",
  is_active: true,
};

export const DEMO_STORE_2: StoreDetail = {
  id: "22222222-2222-2222-2222-222222222222",
  organization_id: "00000000-0000-0000-0000-000000000001",
  code: "STORE-002",
  name: "Demo Supermarket #2",
  timezone: "UTC",
  is_active: true,
};

export const MANAGER_USER: UserSummary = {
  id: "aaaa1111-1111-1111-1111-111111111111",
  email: "manager@store.example.com",
  full_name: "Alice Manager",
  role: "Manager",
  organization_id: DEMO_STORE_1.organization_id,
  store_id: DEMO_STORE_1.id,
  is_active: true,
};

export const ADMIN_USER: UserSummary = {
  id: "bbbb2222-2222-2222-2222-222222222222",
  email: "admin@store.example.com",
  full_name: "Bob Admin",
  role: "Administrator",
  organization_id: DEMO_STORE_1.organization_id,
  store_id: null,
  is_active: true,
};

export type MockHandler = (url: string, init?: RequestInit) => Response | Promise<Response>;

export function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

export function mockFetch(handler: MockHandler) {
  const spy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString();
    return handler(url, init);
  });
  globalThis.fetch = spy as unknown as typeof fetch;
  return spy;
}

export function renderApp(
  initialEntries: string[] = ["/"],
  authenticatedUser?: UserSummary
) {
  if (authenticatedUser) {
    setStoredTokens("test-access", "test-refresh");
  }
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <MemoryRouter initialEntries={initialEntries}>
            <AuthProvider>
              <StoreProvider>{children}</StoreProvider>
            </AuthProvider>
          </MemoryRouter>
        </ToastProvider>
      </QueryClientProvider>
    );
  }
  return render(
    <Wrapper>
      <AppRoutes />
    </Wrapper>
  );
}

