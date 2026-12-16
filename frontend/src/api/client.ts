import type { ApiErrorEnvelope, RefreshResponse } from "../types/api";

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "";

const ACCESS_TOKEN_KEY = "asm_access_token";
const REFRESH_TOKEN_KEY = "asm_refresh_token";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details?: unknown;

  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function getStoredTokens(): { accessToken: string | null; refreshToken: string | null } {
  return {
    accessToken: sessionStorage.getItem(ACCESS_TOKEN_KEY),
    refreshToken: sessionStorage.getItem(REFRESH_TOKEN_KEY),
  };
}

export function setStoredTokens(accessToken: string, refreshToken: string): void {
  sessionStorage.setItem(ACCESS_TOKEN_KEY, accessToken);
  sessionStorage.setItem(REFRESH_TOKEN_KEY, refreshToken);
}

export function clearStoredTokens(): void {
  sessionStorage.removeItem(ACCESS_TOKEN_KEY);
  sessionStorage.removeItem(REFRESH_TOKEN_KEY);
}

let onSessionExpiredCallback: (() => void) | null = null;
export function registerSessionExpiredHandler(cb: () => void): void {
  onSessionExpiredCallback = cb;
}

let activeRefreshPromise: Promise<string | null> | null = null;

async function performSingleFlightRefresh(): Promise<string | null> {
  if (activeRefreshPromise) {
    return activeRefreshPromise;
  }

  const { refreshToken } = getStoredTokens();
  if (!refreshToken) {
    return null;
  }

  activeRefreshPromise = (async () => {
    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/auth/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
      if (!response.ok) {
        clearStoredTokens();
        onSessionExpiredCallback?.();
        return null;
      }
      const data = (await response.json()) as RefreshResponse;
      setStoredTokens(data.access_token, data.refresh_token);
      return data.access_token;
    } catch {
      return null;
    } finally {
      activeRefreshPromise = null;
    }
  })();

  return activeRefreshPromise;
}

function parseErrorPayload(status: number, body: unknown): ApiError {
  if (body && typeof body === "object") {
    const env = body as ApiErrorEnvelope;
    if (env.error && typeof env.error === "object") {
      return new ApiError(
        status,
        env.error.code || `HTTP_${status}`,
        env.error.message || "Request failed.",
        env.error.details
      );
    }
    if (env.detail && typeof env.detail === "object") {
      return new ApiError(
        status,
        env.detail.code || `HTTP_${status}`,
        env.detail.message || "Request failed.",
        env.detail.details
      );
    }
    if (typeof env.detail === "string") {
      return new ApiError(status, `HTTP_${status}`, env.detail);
    }
  }
  return new ApiError(status, `HTTP_${status}`, `Request failed with status ${status}.`);
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  body?: unknown;
  skipAuth?: boolean;
  _retried?: boolean;
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, skipAuth = false, _retried = false } = options;
  const headers: Record<string, string> = {};

  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  if (!skipAuth) {
    const { accessToken } = getStoredTokens();
    if (accessToken) {
      headers["Authorization"] = `Bearer ${accessToken}`;
    }
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  if (response.status === 401 && !skipAuth && !_retried) {
    const newAccessToken = await performSingleFlightRefresh();
    if (newAccessToken) {
      return apiRequest<T>(path, { ...options, _retried: true });
    }
    clearStoredTokens();
    onSessionExpiredCallback?.();
  }

  if (response.status === 204) {
    return undefined as T;
  }

  let parsed: unknown = null;
  const contentType = response.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    parsed = await response.json().catch(() => null);
  }

  if (!response.ok) {
    throw parseErrorPayload(response.status, parsed);
  }

  return parsed as T;
}

