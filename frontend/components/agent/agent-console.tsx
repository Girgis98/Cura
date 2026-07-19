"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { CheckCircle2, ClipboardPenLine, LockKeyhole, Send, UserCheck, XCircle } from "lucide-react";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { StatusBadge } from "@/components/ui/status-badge";
import { Textarea } from "@/components/ui/textarea";
import { apiRequest, isApiError } from "@/lib/api";
import {
  conversationStateLabel,
  evidenceLabelText,
  formatDateTime,
  responseKindLabel
} from "@/lib/presentation";
import type {
  AgentQueueItem,
  AgentQueueResponse,
  Conversation,
  ConversationMessage,
  ConversationMessagesResponse,
  ConversationWithEventResponse
} from "@/lib/types";
import { cn } from "@/lib/utils";

function mergeMessages(messages: ConversationMessage[], incoming: ConversationMessage[]) {
  const all = new Map(messages.map((message) => [message.id, message]));
  incoming.forEach((message) => all.set(message.id, message));
  return [...all.values()].sort((left, right) => left.created_at.localeCompare(right.created_at));
}

function messageStyle(message: ConversationMessage): string {
  if (message.visibility === "internal") {
    return "cura-alert-warning border";
  }
  if (message.sender_type === "patient") {
    return "border-teal/20 bg-teal-soft/80";
  }
  if (message.sender_type === "agent") {
    return "border-teal/25 bg-surface";
  }
  if (message.sender_type === "system") {
    return "border-line/15 bg-mist/90";
  }
  return "border-line/15 bg-surface/90";
}

function senderLabel(message: ConversationMessage): string {
  if (message.visibility === "internal") {
    return "Internal note";
  }
  if (message.sender_type === "patient") {
    return "Patient";
  }
  if (message.sender_type === "agent") {
    return message.sender_name ?? "Healthcare representative";
  }
  if (message.sender_type === "system") {
    return "System event";
  }
  return "Cura AI";
}

export function AgentConsole() {
  const { session } = useAuth();
  const [queue, setQueue] = useState<AgentQueueItem[]>([]);
  const [activeConversations, setActiveConversations] = useState<AgentQueueItem[]>([]);
  const [selected, setSelected] = useState<Conversation | null>(null);
  const [messages, setMessages] = useState<ConversationMessage[]>([]);
  const [reply, setReply] = useState("");
  const [note, setNote] = useState("");
  const [loading, setLoading] = useState(true);
  const [working, setWorking] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const accessToken = session?.accessToken;
  const canOpenProviderSetup = session?.user.role === "admin";

  const loadWork = useCallback(async () => {
    if (!accessToken) {
      return;
    }
    const [queueResponse, activeResponse] = await Promise.all([
      apiRequest<AgentQueueResponse>("/agent/queue", { accessToken }),
      apiRequest<AgentQueueResponse>("/agent/active", { accessToken })
    ]);
    setQueue(queueResponse.items);
    setActiveConversations(activeResponse.items);
  }, [accessToken]);

  const loadTranscript = useCallback(
    async (conversationId: string) => {
      if (!accessToken) {
        return;
      }
      const response = await apiRequest<ConversationMessagesResponse>(
        `/agent/conversations/${conversationId}/messages`,
        { accessToken }
      );
      setSelected(response.conversation);
      setMessages((current) => mergeMessages(current, response.items));
    },
    [accessToken]
  );

  useEffect(() => {
    if (!accessToken) {
      return;
    }
    setLoading(true);
    void loadWork()
      .catch((requestError: unknown) => {
        setError(isApiError(requestError) ? requestError.message : "Unable to load the escalation queue.");
      })
      .finally(() => setLoading(false));
  }, [accessToken, loadWork]);

  useEffect(() => {
    if (!accessToken) {
      return;
    }
    const intervalId = window.setInterval(() => {
      void loadWork().catch(() => undefined);
      if (selected) {
        void loadTranscript(selected.id).catch(() => undefined);
      }
    // Keep background refresh below the backend's default per-IP request
    // budget when a patient and representative are open in the same browser.
    // Manual actions still refresh immediately after mutations.
    }, 8_000);
    return () => window.clearInterval(intervalId);
  }, [accessToken, loadTranscript, loadWork, selected]);

  const selectedQueueItem = useMemo(
    () => [...queue, ...activeConversations].find((item) => item.conversation.id === selected?.id) ?? null,
    [activeConversations, queue, selected?.id]
  );
  const canReply =
    selected?.state === "HUMAN_ACTIVE" && selected.assigned_agent?.id === session?.user.id;
  const canClaim = selected?.state === "HUMAN_QUEUED";

  async function chooseConversation(item: AgentQueueItem) {
    setError(null);
    setSelected(item.conversation);
    setMessages([]);
    try {
      await loadTranscript(item.conversation.id);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to load the conversation.");
    }
  }

  async function claimConversation() {
    if (!selected || !accessToken) {
      return;
    }
    setWorking("claim");
    setError(null);
    try {
      const response = await apiRequest<ConversationWithEventResponse>(
        `/agent/conversations/${selected.id}/claim`,
        { method: "POST", accessToken, json: { expected_version: selected.version } }
      );
      setSelected(response.conversation);
      await Promise.all([loadWork(), loadTranscript(selected.id)]);
    } catch (requestError) {
      setError(
        isApiError(requestError) && requestError.code === "CONFLICT"
          ? "Another representative claimed this conversation or it changed. The queue has been refreshed."
          : isApiError(requestError)
            ? requestError.message
            : "Unable to claim the conversation."
      );
      void loadWork().catch(() => undefined);
    } finally {
      setWorking(null);
    }
  }

  async function sendAgentContent(
    event: FormEvent<HTMLFormElement>,
    kind: "messages" | "notes",
    content: string,
    reset: () => void
  ) {
    event.preventDefault();
    if (!selected || !accessToken || !content.trim() || !canReply) {
      return;
    }
    setWorking(kind);
    setError(null);
    try {
      await apiRequest(`/agent/conversations/${selected.id}/${kind}`, {
        method: "POST",
        accessToken,
        json: { content: content.trim() }
      });
      reset();
      await loadTranscript(selected.id);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to save that response.");
    } finally {
      setWorking(null);
    }
  }

  async function transition(action: "return-to-ai" | "close") {
    if (!selected || !accessToken || !canReply) {
      return;
    }
    setWorking(action);
    setError(null);
    try {
      const response = await apiRequest<ConversationWithEventResponse>(
        `/agent/conversations/${selected.id}/${action}`,
        { method: "POST", accessToken, json: { expected_version: selected.version } }
      );
      // The agent transcript endpoint intentionally stops exposing a
      // conversation once ownership returns to AI.  Clear the staff-side
      // selection instead of polling the now patient-owned conversation and
      // turning the expected 403 into a misleading permission error.
      if (action === "return-to-ai") {
        setSelected(null);
        setMessages([]);
        await loadWork();
      } else {
        setSelected(response.conversation);
        await Promise.all([loadWork(), loadTranscript(selected.id)]);
      }
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to update ownership.");
    } finally {
      setWorking(null);
    }
  }

  return (
    <div className="space-y-5">
      <div>
        <p className="cura-eyebrow">Human representative workspace</p>
        <h1 className="cura-title mt-2">Escalation console</h1>
        <p className="cura-lede mt-3">
          Claiming is server-controlled and atomic. Cura cannot reply while a representative owns a conversation.
        </p>
      </div>

      {error ? (
        <p role="alert" className="cura-alert-danger p-4 text-sm">
          {error}
        </p>
      ) : null}

      <div className="grid gap-5 xl:grid-cols-[18rem_minmax(0,1fr)_19rem]">
        <Card className="min-h-80">
          <CardHeader>
            <p className="cura-eyebrow">Queue</p>
            <h2 className="text-lg font-bold">Awaiting representative</h2>
          </CardHeader>
          <CardContent className="space-y-2">
            {loading ? <p className="text-sm text-ink-muted">Loading queue…</p> : null}
            {!loading && queue.length === 0 ? (
              <EmptyState
                title="No conversations are awaiting claim."
                description="When a patient requests a representative, escalations appear here sorted for claim."
                className="border-0 bg-transparent p-4 shadow-none"
              />
            ) : null}
            {queue.map((item) => (
              <button
                key={item.conversation.id}
                type="button"
                onClick={() => void chooseConversation(item)}
                className={cn(
                  "w-full rounded-lg border p-3 text-left text-sm transition focus:outline-none focus:ring-2 focus:ring-teal",
                  selected?.id === item.conversation.id
                    ? "border-teal bg-teal/5"
                    : "border-line/20 hover:border-teal/50"
                )}
              >
                <div className="flex items-start justify-between gap-2">
                  <p className="font-semibold text-ink">{item.user_display_name}</p>
                  <StatusBadge tone="warning">{item.risk_category ?? "handoff"}</StatusBadge>
                </div>
                <p className="mt-2 line-clamp-2 text-xs leading-5 text-ink-muted">
                  {item.last_message_preview ?? "No patient message preview available."}
                </p>
                <p className="mt-2 text-xs text-ink-soft">Waiting since {formatDateTime(item.waiting_since)}</p>
              </button>
            ))}
            <div className="border-t border-line/15 pt-4">
              <p className="cura-eyebrow">My active conversations</p>
              <p className="mt-1 text-xs leading-5 text-ink-muted">Claimed conversations stay here after a refresh until you return them to AI or close them.</p>
            </div>
            {activeConversations.map((item) => (
              <button
                key={item.conversation.id}
                type="button"
                onClick={() => void chooseConversation(item)}
                className={cn(
                  "w-full rounded-lg border p-3 text-left text-sm transition focus:outline-none focus:ring-2 focus:ring-teal",
                  selected?.id === item.conversation.id
                    ? "border-teal bg-teal/5"
                    : "border-line/20 hover:border-teal/50"
                )}
              >
                <div className="flex items-start justify-between gap-2">
                  <p className="font-semibold text-ink">{item.user_display_name}</p>
                  <StatusBadge tone="info">active</StatusBadge>
                </div>
                <p className="mt-2 line-clamp-2 text-xs leading-5 text-ink-muted">
                  {item.last_message_preview ?? "No patient message preview available."}
                </p>
                <p className="mt-2 text-xs text-ink-soft">Updated {formatDateTime(item.conversation.updated_at)}</p>
              </button>
            ))}
            {!loading && activeConversations.length === 0 ? <p className="text-sm text-ink-muted">No active conversations assigned to you.</p> : null}
          </CardContent>
        </Card>

        <Card className="min-h-80">
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <p className="cura-eyebrow">Transcript</p>
                <h2 className="text-lg font-bold">
                  {selectedQueueItem?.user_display_name ?? selected?.assigned_agent?.display_name ?? "Select a conversation"}
                </h2>
              </div>
              {selected ? <StatusBadge tone={selected.state === "HUMAN_ACTIVE" ? "info" : "warning"}>{conversationStateLabel(selected.state)}</StatusBadge> : null}
            </div>
          </CardHeader>
          <CardContent className="space-y-3">
            {!selected ? (
              <p className="text-sm leading-6 text-ink-muted">Choose an item in the queue to review its full permitted transcript.</p>
            ) : null}
            {selected ? (
              <div className="space-y-3">
                {messages.map((message) => (
                  <article key={message.id} className={cn("rounded-lg border p-3 text-sm", messageStyle(message))}>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="font-semibold text-ink">{senderLabel(message)}</p>
                      <time className="text-xs text-ink-soft">{formatDateTime(message.created_at)}</time>
                    </div>
                    <p className="mt-2 whitespace-pre-wrap leading-6 text-ink">{message.content}</p>
                    {responseKindLabel(message.response_kind) ? (
                      <div className="mt-2 space-y-2">
                        <p className="text-xs font-semibold text-ink-muted">
                          {responseKindLabel(message.response_kind)}
                        </p>
                        {message.response_kind === "provider_not_configured" && canOpenProviderSetup ? (
                          <Button asChild variant="secondary" size="small">
                            <Link href="/admin/setup/providers">Open provider setup</Link>
                          </Button>
                        ) : message.response_kind === "provider_not_configured" ? (
                          <p className="text-xs text-ink-muted">
                            Ask an administrator to complete provider setup.
                          </p>
                        ) : null}
                      </div>
                    ) : evidenceLabelText(message.evidence_label) ? (
                      <p className="mt-2 text-xs font-semibold text-ink-muted">
                        {evidenceLabelText(message.evidence_label)}
                      </p>
                    ) : null}
                    {message.citations.length > 0 ? (
                      <details className="mt-2 text-xs text-ink-muted">
                        <summary className="cursor-pointer font-semibold">Sources ({message.citations.length})</summary>
                        <ul className="mt-2 space-y-1">
                          {message.citations.map((citation) => (
                            <li key={citation.id}>
                              {citation.document_title}
                              {citation.page_number ? `, page ${citation.page_number}` : ""}
                            </li>
                          ))}
                        </ul>
                      </details>
                    ) : null}
                  </article>
                ))}
              </div>
            ) : null}
          </CardContent>
        </Card>

        <div className="space-y-5">
          <Card>
            <CardHeader>
              <p className="cura-eyebrow">Ownership</p>
              <h2 className="text-lg font-bold">Conversation controls</h2>
            </CardHeader>
            <CardContent className="space-y-3">
              <Button className="w-full" type="button" onClick={claimConversation} disabled={!canClaim || working !== null}>
                <UserCheck className="mr-2 h-4 w-4" aria-hidden="true" />
                {working === "claim" ? "Claiming…" : "Claim conversation"}
              </Button>
              <Button
                className="w-full"
                variant="secondary"
                type="button"
                onClick={() => void transition("return-to-ai")}
                disabled={!canReply || working !== null}
              >
                <CheckCircle2 className="mr-2 h-4 w-4" aria-hidden="true" />
                Return to AI
              </Button>
              <Button
                className="w-full"
                variant="secondary"
                type="button"
                onClick={() => void transition("close")}
                disabled={!canReply || working !== null}
              >
                <XCircle className="mr-2 h-4 w-4" aria-hidden="true" />
                Close conversation
              </Button>
              {!canReply && selected?.state === "HUMAN_ACTIVE" ? (
                <p className="flex gap-2 text-xs leading-5 text-ink-muted">
                  <LockKeyhole className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  Only the assigned representative may send patient-visible replies or transfer ownership.
                </p>
              ) : null}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <p className="cura-eyebrow">Reply</p>
              <h2 className="text-lg font-bold">Patient-visible message</h2>
            </CardHeader>
            <CardContent>
              <form
                className="space-y-3"
                onSubmit={(event) => void sendAgentContent(event, "messages", reply, () => setReply(""))}
              >
                <Textarea value={reply} onChange={(event) => setReply(event.target.value)} disabled={!canReply || working !== null} />
                <Button type="submit" className="w-full" disabled={!canReply || !reply.trim() || working !== null}>
                  <Send className="mr-2 h-4 w-4" aria-hidden="true" />
                  Send reply
                </Button>
              </form>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <p className="cura-eyebrow">Internal note</p>
              <h2 className="text-lg font-bold">Not visible to patient</h2>
            </CardHeader>
            <CardContent>
              <form
                className="space-y-3"
                onSubmit={(event) => void sendAgentContent(event, "notes", note, () => setNote(""))}
              >
                <Textarea value={note} onChange={(event) => setNote(event.target.value)} disabled={!canReply || working !== null} />
                <Button type="submit" variant="secondary" className="w-full" disabled={!canReply || !note.trim() || working !== null}>
                  <ClipboardPenLine className="mr-2 h-4 w-4" aria-hidden="true" />
                  Save internal note
                </Button>
              </form>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
