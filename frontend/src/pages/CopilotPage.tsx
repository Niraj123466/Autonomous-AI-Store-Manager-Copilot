import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Send, Trash2 } from "lucide-react";
import * as copilotApi from "../api/copilot";
import { ApiError } from "../api/client";
import { EmptyState } from "../components/common/EmptyState";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { StatusBadge } from "../components/common/StatusBadge";
import { useAuth } from "../context/AuthContext";
import { useStore } from "../context/StoreContext";

export function CopilotPage() {
  const { user } = useAuth();
  const { activeStoreId } = useStore();
  const queryClient = useQueryClient();
  const [selectedConvId, setSelectedConvId] = useState<string | null>(null);
  const [messageInput, setMessageInput] = useState("");
  const [newTitle, setNewTitle] = useState("");
  const [actionError, setActionError] = useState<string | null>(null);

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
      if (selectedConvId === id) setSelectedConvId(null);
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
    },
  });

  const sendMutation = useMutation({
    mutationFn: (content: string) => copilotApi.sendMessage(selectedConvId!, content),
    onSuccess: () => {
      setMessageInput("");
      setActionError(null);
      queryClient.invalidateQueries({ queryKey: ["conversation", selectedConvId] });
    },
    onError: (err) => {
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
    if (!selectedConvId || !messageInput.trim()) return;
    sendMutation.mutate(messageInput.trim());
  }

  return (
    <div className="grid h-[calc(100vh-8rem)] gap-6 lg:grid-cols-4">
      {/* Conversation List */}
      <div className="flex flex-col rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex items-center justify-between">
          <h1 className="text-sm font-semibold text-slate-900">Conversations</h1>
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
          <button
            type="submit"
            disabled={createMutation.isPending}
            aria-label="New Conversation"
            className="inline-flex items-center rounded-lg bg-indigo-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-700"
          >
            <Plus className="h-3.5 w-3.5" />
          </button>
        </form>

        <div className="mt-4 flex-1 space-y-1.5 overflow-y-auto">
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
                onClick={() => deleteMutation.mutate(conv.id)}
                className="ml-2 text-slate-400 hover:text-rose-600"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      </div>

      {/* Chat Thread */}
      <div className="flex flex-col rounded-xl border border-slate-200 bg-white lg:col-span-3">
        {!selectedConvId ? (
          <div className="flex flex-1 items-center justify-center p-6">
            <EmptyState
              title="Select or start a conversation"
              description="Ask the AI Store Operations Copilot about sales, inventory, shifts, or propose store actions."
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

            <div className="flex-1 space-y-4 overflow-y-auto p-5">
              {detailQuery.data?.messages.map((msg) => (
                <div
                  key={msg.id}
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
                    <p className="whitespace-pre-wrap">{msg.content}</p>
                    {msg.intent && (
                      <div className="mt-1.5 text-[11px] opacity-75">Intent: {msg.intent}</div>
                    )}
                    {msg.evidence && (
                      <div className="mt-2 rounded-lg bg-white/90 p-2 text-xs text-slate-700">
                        {msg.evidence.tools_used && (
                          <div>Tools: {msg.evidence.tools_used.join(", ")}</div>
                        )}
                        {msg.evidence.kpis && (
                          <pre className="mt-1 overflow-auto text-[11px]">
                            {JSON.stringify(msg.evidence.kpis, null, 2)}
                          </pre>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              ))}

              {/* Action Proposals */}
              {detailQuery.data?.proposals.map((prop) => {
                const isOwner = prop.proposed_by_user_id === user?.id;
                const canReject = isOwner || user?.role === "Administrator";
                return (
                  <div
                    key={prop.id}
                    className="rounded-xl border border-amber-200 bg-amber-50/70 p-4"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="text-sm font-semibold text-slate-900">
                        Action Proposal: {prop.tool_name}
                      </div>
                      <StatusBadge label={prop.status} />
                    </div>
                    <p className="mt-1 text-xs text-slate-700">{prop.impact_summary}</p>
                    <div className="mt-1 text-[11px] text-slate-500">
                      Requires H-Approval: {prop.requires_h_approval ? "Yes" : "No"} • Expires:{" "}
                      {prop.expires_at}
                    </div>

                    {prop.status === "pending_confirmation" && (
                      <div className="mt-3 flex gap-2">
                        {isOwner && (
                          <button
                            type="button"
                            disabled={proposalMutation.isPending}
                            onClick={() =>
                              proposalMutation.mutate({ proposalId: prop.id, action: "confirm" })
                            }
                            className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                          >
                            Confirm Action
                          </button>
                        )}
                        {canReject && (
                          <button
                            type="button"
                            disabled={proposalMutation.isPending}
                            onClick={() =>
                              proposalMutation.mutate({ proposalId: prop.id, action: "reject" })
                            }
                            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                          >
                            Reject
                          </button>
                        )}
                      </div>
                    )}

                    {(prop.status === "reconciliation_required" || prop.status === "executing") && (
                      <div className="mt-3">
                        <button
                          type="button"
                          disabled={proposalMutation.isPending}
                          onClick={() =>
                            proposalMutation.mutate({ proposalId: prop.id, action: "reconcile" })
                          }
                          className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700"
                        >
                          Reconcile Outcome
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}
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
              <button
                type="submit"
                disabled={sendMutation.isPending || !messageInput.trim()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                <Send className="h-4 w-4" />
                Send
              </button>
            </form>
          </>
        )}
      </div>
    </div>
  );
}
