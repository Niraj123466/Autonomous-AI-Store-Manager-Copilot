import type { LoginResponse, UserSummary } from "../types/api";
import { apiRequest } from "./client";

export async function login(email: string, password: string): Promise<LoginResponse> {
  return apiRequest<LoginResponse>("/api/v1/auth/login", {
    method: "POST",
    body: { email, password },
    skipAuth: true,
  });
}

export async function logout(allSessions = false): Promise<void> {
  await apiRequest<void>("/api/v1/auth/logout", {
    method: "POST",
    body: { all_sessions: allSessions },
  });
}

export async function getMe(): Promise<UserSummary> {
  return apiRequest<UserSummary>("/api/v1/auth/me");
}

