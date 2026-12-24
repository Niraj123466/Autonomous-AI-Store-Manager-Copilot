import { useEffect, useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Plus, Send, Trash2 } from "lucide-react";
import * as copilotApi from "../api/copilot";
import { ApiError } from "../api/client";
import { Button } from "../components/common/Button";
import { ConfirmModal } from "../components/common/ConfirmModal";
import { EmptyState } from "../components/common/EmptyState";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { SafeMarkdown } from "../components/common/SafeMarkdown";
import { StatusBadge, inferBadgeTone } from "../components/common/StatusBadge";
import { useAuth } from "../context/AuthContext";
import { useStore } from "../context/StoreContext";
import { formatDateTime, formatStatusLabel, formatToolLabel } from "../utils/displayLabels";

const _RAW_DB_ERROR_PATTERN =
  /integrityerror|psycopg|checkviolation|violates check constraint|detail:\s*failing row|sqlalchemy/i;

function formatProposalNote(reason: string): string {
  if (_RAW_DB_ERROR_PATTERN.test(reason)) {
    return "This action could not be completed because one or more details were invalid. Please review the action and try again.";
  }
  return reason;
}

export function CopilotPage() {
  const { user } = useAuth();
  const { activeStoreId } = useStore();
  const queryClient = useQueryClient();
  const [selectedConvId, setSelectedConvId] = useState<string | null>(null);
  const [messageInput, setMessageInput] = useState("");
  const [newTitle, setNewTitle] = useState("");
  const [actionError, setActionError] = useState<string | null>(null);
  const [pendingTurn, setPendingTurn] = useState<{ convId: string; content: string } | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<{ id: string; title: string } | null>(null);
  const threadContainerRef = useRef<HTMLDivElement | null>(null);
  const threadEndRef = useRef<HTMLDivElement | null>(null);

  const convsQuery = useQuery({
    queryKey: ["conversations", activeStoreId],
    queryFn: () =>
      copilotApi.listConversations(
        user?.role === "Administrator" ? (activeStoreId ?? undefined) : undefined
      ),
    enabled: !!user && (user.role === "Manager" || !!activeStoreId),
  });

  const detailQuery = useQuery({
    queryKey: ["conversation", selectedConvId],
    queryFn: () => copilotApi.getConversation(selectedConvId!),
    enabled: !!selectedConvId,
  });

  const createMutation = useMutation({
    mutationFn: (title: string) =>
      copilotApi.createConversation(title || "Store Operations Chat", activeStoreId ?? undefined),
    onSuccess: (conv) => {
      setNewTitle("");
      setSelectedConvId(conv.id);
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => copilotApi.deleteConversation(id),
    onSuccess: (_data, id) => {
      setDeleteTarget(null);
      if (selectedConvId === id) setSelectedConvId(null);
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
    },
    onError: (err) => {
      setDeleteTarget(null);
      setActionError(err instanceof ApiError ? err.message : "Failed to delete conversation.");
    },
  });

  const sendMutation = useMutation({
    mutationFn: ({ convId, content }: { convId: string; content: string }) =>
      copilotApi.sendMessage(convId, content),
    onSuccess: async (_data, vars) => {
      setActionError(null);
      await queryClient.invalidateQueries({ queryKey: ["conversation", vars.convId] });
      setPendingTurn(null);
    },
    onError: (err, vars) => {
      setPendingTurn(null);
      setMessageInput(vars.content);
      setActionError(err instanceof ApiError ? err.message : "Failed to send message.");
    },
  });

  const proposalMutation = useMutation({
    mutationFn: async ({
      proposalId,
      action,
    }: {
      proposalId: string;
      action: "confirm" | "reject" | "reconcile";
    }) => {
      if (action === "confirm") return copilotApi.confirmProposal(proposalId);
      if (action === "reject") return copilotApi.rejectProposal(proposalId);
      return copilotApi.reconcileProposal(proposalId);
    },
    onSuccess: () => {
      setActionError(null);
      queryClient.invalidateQueries({ queryKey: ["conversation", selectedConvId] });
      queryClient.invalidateQueries({ queryKey: ["approvals"] });
    },
    onError: (err) => {
      setActionError(err instanceof ApiError ? err.message : "Proposal action failed.");
    },
  });

  function handleSend(e: FormEvent) {
    e.preventDefault();
    const trimmed = messageInput.trim();
    if (!selectedConvId || !trimmed || sendMutation.isPending) return;
    setActionError(null);
    setMessageInput("");
    setPendingTurn({ convId: selectedConvId, content: trimmed });
    sendMutation.mutate({ convId: selectedConvId, content: trimmed });
  }

  useEffect(() => {
    const container = threadContainerRef.current;
    if (container) {
      container.scrollTop = container.scrollHeight;
    } else {
      threadEndRef.current?.scrollIntoView?.({ behavior: "smooth" });
    }
  }, [selectedConvId, detailQuery.data?.messages.length, pendingTurn]);

  return (
    <div className="grid h-[calc(100vh-8rem)] min-h-0 gap-6 lg:grid-cols-4">
      {/* Conversation List */}
      <div className="flex min-h-0 flex-col overflow-hidden rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex items-center justify-between">
          <h1 className="card-title">Conversations</h1>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            createMutation.mutate(newTitle.trim());
          }}
          className="mt-3 flex gap-1.5"
        >
          <input
            type="text"
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
            placeholder="New conversation title..."
            className="min-w-0 flex-1 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
          />
          <Button
            type="submit"
            size="sm"
            loading={createMutation.isPending}
            aria-label="New Conversation"
            icon={<Plus className="h-3.5 w-3.5" aria-hidden="true" />}
          />
        </form>

        <div className="mt-4 min-h-0 flex-1 space-y-1.5 overflow-y-auto">
          {convsQuery.data?.map((conv) => (
            <div
              key={conv.id}
              className={`flex items-center justify-between rounded-lg px-3 py-2 text-xs ${
                selectedConvId === conv.id
                  ? "bg-indigo-50 text-indigo-700"
                  : "text-slate-700 hover:bg-slate-100"
              }`}
            >
              <button
                type="button"
                onClick={() => setSelectedConvId(conv.id)}
                className="flex-1 truncate text-left font-medium"
              >
                {conv.title || "Untitled Conversation"}
              </button>
              <button
                type="button"
                aria-label={`Delete ${conv.title || "conversation"}`}
                onClick={() =>
                  setDeleteTarget({ id: conv.id, title: conv.title || "Untitled Conversation" })
                }
                className="ml-2 text-slate-400 hover:text-rose-600"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      </div>

      {/* Chat Thread */}
      <div className="flex min-h-0 flex-col overflow-hidden rounded-xl border border-slate-200 bg-white lg:col-span-3">
        {!selectedConvId ? (
          <div className="flex flex-1 items-center justify-center p-6">
            <EmptyState
              title="Select or start a conversation"
              description="Ask your Store Assistant about sales, stock levels, staff shifts, or request a store action."
            />
          </div>
        ) : (
          <>
            <div className="border-b border-slate-200 px-5 py-3">
              <div className="text-sm font-semibold text-slate-900">
                {detailQuery.data?.conversation.title || "Conversation"}
              </div>
            </div>

            {actionError && (
              <div className="px-5 pt-3">
                <ErrorBanner message={actionError} />
              </div>
            )}

            <div
              ref={threadContainerRef}
              className="min-h-0 flex-1 space-y-4 overflow-y-auto p-5"
            >
              {(() => {
                const roleRank: Record<string, number> = { user: 0, system: 1, assistant: 2 };
                const sortedMessages = [...(detailQuery.data?.messages ?? [])].sort((a, b) => {
                  const tDiff = Date.parse(a.created_at) - Date.parse(b.created_at);
                  if (!Number.isNaN(tDiff) && tDiff !== 0) return tDiff;
                  const rDiff = (roleRank[a.role] ?? 9) - (roleRank[b.role] ?? 9);
                  if (rDiff !== 0) return rDiff;
                  return a.id.localeCompare(b.id);
                });
                const proposals = detailQuery.data?.proposals ?? [];
                const proposalById = new Map(proposals.map((p) => [p.id, p]));
                const renderedProposalIds = new Set<string>();

                const renderProposalCard = (prop: (typeof proposals)[number]) => {
                  const isOwner = prop.proposed_by_user_id === user?.id;
                  const canReject = isOwner || user?.role === "Administrator";
                  const rawToolId = prop.tool_identifier ?? prop.tool_name;
                  const toolLabel = formatToolLabel(rawToolId);
                  return (
                    <div
                      key={prop.id}
                      data-testid={`proposal-card-${prop.id}`}
                      className="rounded-xl border border-amber-200 bg-amber-50/70 p-4"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="text-sm font-semibold text-slate-900">
                          Proposed Action: {toolLabel}
                        </div>
                        <StatusBadge
                          label={formatStatusLabel(prop.status)}
                          tone={inferBadgeTone(prop.status)}
                        />
                      </div>
                      <p className="mt-1 text-sm text-slate-700">{prop.impact_summary}</p>
                      <div className="mt-1 text-xs text-slate-500">
                        Needs Manager Approval: {prop.requires_h_approval ? "Yes" : "No"} • Expires:{" "}
                        {formatDateTime(prop.expires_at)}
                      </div>
                      <p className="mt-1 text-xs text-slate-600">
                        {prop.requires_h_approval
                          ? "Submitting sends this request to the Approvals page. It will not run until a manager formally approves it."
                          : "Confirming starts this routine action right away within store rules."}
                      </p>
                      {prop.decision_reason && (
                        <div className="mt-1 text-xs text-slate-600">
                          Note: {formatProposalNote(prop.decision_reason)}
                        </div>
                      )}
                      {rawToolId && (
                        <details className="mt-2 rounded-lg border border-amber-200/80 bg-white/70 px-2.5 py-1 text-xs text-slate-600">
                          <summary className="cursor-pointer select-none font-medium text-slate-500 hover:text-slate-700">
                            Technical details
                          </summary>
                          <div className="mt-1 font-mono text-xs text-slate-500">
                            Action ID: {rawToolId}
                          </div>
                        </details>
                      )}

                      {prop.status === "pending_confirmation" && (
                        <div className="mt-3 flex gap-2">
                          {isOwner && (
                            <Button
                              variant="primary"
                              size="sm"
                              loading={
                                proposalMutation.isPending &&
                                proposalMutation.variables?.proposalId === prop.id &&
                                proposalMutation.variables?.action === "confirm"
                              }
                              loadingText={prop.requires_h_approval ? "Submitting..." : "Confirming..."}
                              disabled={
                                proposalMutation.isPending &&
                                proposalMutation.variables?.proposalId === prop.id
                              }
                              onClick={() => {
                                if (proposalMutation.isPending) return;
                                proposalMutation.mutate({ proposalId: prop.id, action: "confirm" });
                              }}
                            >
                              {prop.requires_h_approval ? "Submit for Approval" : "Confirm Action"}
                            </Button>
                          )}
                          {canReject && (
                            <Button
                              variant="secondary"
                              size="sm"
                              loading={
                                proposalMutation.isPending &&
                                proposalMutation.variables?.proposalId === prop.id &&
                                proposalMutation.variables?.action === "reject"
                              }
                              loadingText="Rejecting..."
                              disabled={
                                proposalMutation.isPending &&
                                proposalMutation.variables?.proposalId === prop.id
                              }
                              onClick={() => {
                                if (proposalMutation.isPending) return;
                                proposalMutation.mutate({ proposalId: prop.id, action: "reject" });
                              }}
                            >
                              Reject
                            </Button>
                          )}
                        </div>
                      )}

                      {(prop.status === "reconciliation_required" || prop.status === "executing") && (
                        <div className="mt-3">
                          <Button
                            variant="warning"
                            size="sm"
                            loading={
                              proposalMutation.isPending &&
                              proposalMutation.variables?.proposalId === prop.id &&
                              proposalMutation.variables?.action === "reconcile"
                            }
                            loadingText="Verifying..."
                            onClick={() => {
                              if (proposalMutation.isPending) return;
                              proposalMutation.mutate({ proposalId: prop.id, action: "reconcile" });
                            }}
                          >
                            Verify Outcome
                          </Button>
                        </div>
                      )}
                    </div>
                  );
                };

                return (
                  <>
                    {sortedMessages.map((msg) => {
                      const evidence = msg.evidence_json ?? msg.evidence;
                      const linkedProp = msg.action_proposal_id
                        ? proposalById.get(msg.action_proposal_id)
                        : undefined;
                      if (linkedProp) {
                        renderedProposalIds.add(linkedProp.id);
                      }
                      return (
                        <div key={msg.id} className="space-y-3">
                          <div
                            className={`flex flex-col ${
                              msg.role === "user" ? "items-end" : "items-start"
                            }`}
                          >
                            <div
                              className={`max-w-2xl rounded-xl px-4 py-2.5 text-sm ${
                                msg.role === "user"
                                  ? "bg-indigo-600 text-white"
                                  : "border border-slate-200 bg-slate-50 text-slate-900"
                              }`}
                            >
                              {msg.role === "assistant" ? (
                                <SafeMarkdown content={msg.content} />
                              ) : (
                                <p className="whitespace-pre-wrap">{msg.content}</p>
                              )}
                              {(() => {
                                const toolsUsed = Array.isArray(evidence?.tools_used)
                                  ? evidence.tools_used.filter(Boolean)
                                  : [];
                                const hasKpis =
                                  evidence?.kpis !== undefined &&
                                  evidence?.kpis !== null &&
                                  typeof evidence.kpis === "object" &&
                                  Object.keys(evidence.kpis).length > 0;
                                if (!msg.intent && toolsUsed.length === 0 && !hasKpis) {
                                  return null;
                                }
                                return (
                                  <details className="mt-2 rounded-lg border border-slate-200/80 bg-white/70 px-2.5 py-1.5 text-xs text-slate-600">
                                    <summary className="cursor-pointer select-none font-medium text-slate-500 hover:text-slate-700">
                                      Technical details
                                    </summary>
                                    <div className="mt-1.5 space-y-1">
                                      {msg.intent && <div>Intent: {msg.intent}</div>}
                                      {toolsUsed.length > 0 && (
                                        <div>Tools: {toolsUsed.join(", ")}</div>
                                      )}
                                      {hasKpis && (
                                        <pre className="mt-1 max-h-48 overflow-auto rounded bg-slate-50 p-1.5 text-xs">
                                          {JSON.stringify(evidence!.kpis, null, 2)}
                                        </pre>
                                      )}
                                    </div>
                                  </details>
                                );
                              })()}
                            </div>
                          </div>
                          {linkedProp && renderProposalCard(linkedProp)}
                        </div>
                      );
                    })}
                    {proposals
                      .filter((p) => !renderedProposalIds.has(p.id))
                      .sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at))
                      .map((prop) => renderProposalCard(prop))}
                    {pendingTurn && pendingTurn.convId === selectedConvId && (
                      <>
                        <div className="flex flex-col items-end">
                          <div className="max-w-2xl rounded-xl bg-indigo-600 px-4 py-2.5 text-sm text-white">
                            <p className="whitespace-pre-wrap">{pendingTurn.content}</p>
                          </div>
                        </div>
                        <div className="flex flex-col items-start">
                          <div
                            role="status"
                            className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5 text-sm text-slate-600"
                          >
                            <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
                            <span>Copilot is thinking...</span>
                          </div>
                        </div>
                      </>
                    )}
                    <div ref={threadEndRef} />
                  </>
                );
              })()}
            </div>

            <form
              onSubmit={handleSend}
              className="flex gap-2 border-t border-slate-200 p-4"
            >
              <input
                type="text"
                value={messageInput}
                onChange={(e) => setMessageInput(e.target.value)}
                placeholder="Ask about sales, inventory, shifts, or request an action..."
                maxLength={4000}
                className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
              <Button
                type="submit"
                loading={sendMutation.isPending}
                loadingText="Sending..."
                disabled={!messageInput.trim()}
                icon={<Send className="h-4 w-4" aria-hidden="true" />}
              >
                Send
              </Button>
            </form>
          </>
        )}
      </div>

      <ConfirmModal
        open={deleteTarget !== null}
        title="Delete Conversation"
        description={`Are you sure you want to delete "${deleteTarget?.title ?? ""}"? This action cannot be undone.`}
        confirmLabel="Delete"
        loadingText="Deleting..."
        requireReason={false}
        isPending={deleteMutation.isPending}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => {
          if (deleteTarget) {
            deleteMutation.mutate(deleteTarget.id);
          }
        }}
      />
    </div>
  );
}
