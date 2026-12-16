import type {
  ActionProposalOut,
  ChatTurnResponse,
  ConversationDetailOut,
  ConversationOut,
  HApprovalDecisionOut,
  HApprovalRequestOut,
  ReconcileProposalResponse,
} from "../types/api";
import { apiRequest } from "./client";

export async function listConversations(storeId?: string): Promise<ConversationOut[]> {
  const qs = storeId ? `?store_id=${encodeURIComponent(storeId)}` : "";
  return apiRequest<ConversationOut[]>(`/api/v1/copilot/conversations${qs}`);
}

export async function createConversation(
  title: string,
  storeId?: string
): Promise<ConversationOut> {
  return apiRequest<ConversationOut>("/api/v1/copilot/conversations", {
    method: "POST",
    body: {
      title,
      ...(storeId ? { store_id: storeId } : {}),
      language: "en",
    },
  });
}

export async function getConversation(
  conversationId: string
): Promise<ConversationDetailOut> {
  return apiRequest<ConversationDetailOut>(
    `/api/v1/copilot/conversations/${conversationId}`
  );
}

export async function deleteConversation(conversationId: string): Promise<void> {
  await apiRequest<{ id: string; status: string }>(
    `/api/v1/copilot/conversations/${conversationId}`,
    { method: "DELETE" }
  );
}

export async function sendMessage(
  conversationId: string,
  content: string,
  idempotencyKey?: string
): Promise<ChatTurnResponse> {
  return apiRequest<ChatTurnResponse>(
    `/api/v1/copilot/conversations/${conversationId}/messages`,
    {
      method: "POST",
      body: { content, ...(idempotencyKey ? { idempotency_key: idempotencyKey } : {}) },
    }
  );
}

export async function confirmProposal(proposalId: string): Promise<ActionProposalOut> {
  return apiRequest<ActionProposalOut>(
    `/api/v1/copilot/proposals/${proposalId}/confirm`,
    { method: "POST", body: {} }
  );
}

export async function rejectProposal(
  proposalId: string,
  reason?: string
): Promise<ActionProposalOut> {
  return apiRequest<ActionProposalOut>(
    `/api/v1/copilot/proposals/${proposalId}/reject`,
    { method: "POST", body: reason ? { reason } : {} }
  );
}

export async function reconcileProposal(
  proposalId: string
): Promise<ReconcileProposalResponse> {
  return apiRequest<ReconcileProposalResponse>(
    `/api/v1/copilot/proposals/${proposalId}/reconcile`,
    { method: "POST", body: { force_check: true } }
  );
}

export async function listApprovals(params?: {
  approval_status?: string;
  execution_status?: string;
  activity_code?: string;
  store_id?: string;
}): Promise<HApprovalRequestOut[]> {
  const qs = new URLSearchParams();
  if (params?.approval_status) qs.set("approval_status", params.approval_status);
  if (params?.execution_status) qs.set("execution_status", params.execution_status);
  if (params?.activity_code) qs.set("activity_code", params.activity_code);
  if (params?.store_id) qs.set("store_id", params.store_id);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest<HApprovalRequestOut[]>(`/api/v1/copilot/approvals${suffix}`);
}

export async function approveRequest(
  approvalId: string,
  reason: string
): Promise<HApprovalDecisionOut> {
  return apiRequest<HApprovalDecisionOut>(
    `/api/v1/copilot/approvals/${approvalId}/approve`,
    { method: "POST", body: { reason } }
  );
}

export async function rejectRequest(
  approvalId: string,
  reason: string
): Promise<HApprovalRequestOut> {
  return apiRequest<HApprovalRequestOut>(
    `/api/v1/copilot/approvals/${approvalId}/reject`,
    { method: "POST", body: { reason } }
  );
}

