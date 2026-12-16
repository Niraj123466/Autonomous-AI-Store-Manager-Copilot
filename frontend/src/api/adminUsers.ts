import type {
  AdminUserCreateRequest,
  AdminUserListResponse,
  AdminUserUpdateRequest,
  UserSummary,
} from "../types/api";
import { apiRequest } from "./client";

export async function listUsers(): Promise<AdminUserListResponse> {
  return apiRequest<AdminUserListResponse>("/api/v1/admin/users");
}

export async function createManager(
  payload: AdminUserCreateRequest
): Promise<UserSummary> {
  return apiRequest<UserSummary>("/api/v1/admin/users", {
    method: "POST",
    body: payload,
  });
}

export async function updateUser(
  userId: string,
  payload: AdminUserUpdateRequest
): Promise<UserSummary> {
  return apiRequest<UserSummary>(`/api/v1/admin/users/${userId}`, {
    method: "PATCH",
    body: payload,
  });
}

export async function deactivateUser(userId: string): Promise<UserSummary> {
  return apiRequest<UserSummary>(`/api/v1/admin/users/${userId}/deactivate`, {
    method: "POST",
    body: {},
  });
}

