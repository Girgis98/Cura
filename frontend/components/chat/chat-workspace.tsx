"use client";

import { FormEvent, KeyboardEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Copy, MessageCircleMore, Send, Square, ThumbsDown, ThumbsUp } from "lucide-react";
import { useSearchParams } from "next/navigation";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { StatusBadge } from "@/components/ui/status-badge";
import { Textarea } from "@/components/ui/textarea";
import { apiRequest, isAbortError, isApiError } from "@/lib/api";
import {
  conversationStateLabel,
  evidenceLabelText,
  formatDateTime,
  isSystemBlockResponse,
  responseKindLabel
} from "@/lib/presentation";
import { parseSseJson, streamSse } from "@/lib/sse";
import type {
  Citation,
  Conversation,
  ConversationListResponse,
  ConversationMessage,
  ConversationMessagesResponse,
  ConversationResponse,
  ConversationState,
  ConversationWithEventResponse,
  KnowledgeBase,
  KnowledgeBaseListResponse,
  MessageResponseKind,
  PublicUser,
  SafetyOutcome,
  ServiceStatus
} from "@/lib/types";
import { cn } from "@/lib/utils";

const handoffStates = new Set<ConversationState>([
  "ESCALATION_REQUESTED",
  "HUMAN_QUEUED",
  "HUMAN_ACTIVE",
  "RETURN_TO_AI_REQUESTED"
]);

const conversationStates = new Set<ConversationState>([
  "AI_ACTIVE",
  "ESCALATION_REQUESTED",
  "HUMAN_QUEUED",
  "HUMAN_ACTIVE",
  "RETURN_TO_AI_REQUESTED",
  "CLOSED"
]);

const senderTypes = new Set<ConversationMessage["sender_type"]>([
  "patient",
  "assistant",
  "agent",
  "system"
]);

const messageStatuses = new Set<ConversationMessage["status"]>([
  "pending",
  "streaming",
  "completed",
  "cancelled",
  "failed"
]);

const responseKinds = new Set<MessageResponseKind>([
  "provider_not_configured",
  "provider_unavailable",
  "safety_refusal",
  "insufficient_evidence",
  "topic_rejection"
]);

function mergeMessages(
  current: ConversationMessage[],
  incoming: ConversationMessage[]
): ConversationMessage[] {
  const byId = new Map(current.map((message) => [message.id, message]));
  for (const message of incoming) {
    const existing = byId.get(message.id);
    byId.set(
      message.id,
      existing && message.citations.length === 0 && existing.citations.length > 0
        ? { ...message, citations: existing.citations }
        : message
    );
  }
  return [...byId.values()].sort((left, right) => left.created_at.localeCompare(right.created_at));
}

function createOptimisticMessage(conversationId: string, content: string): ConversationMessage {
  return {
    id: `local-${Date.now()}`,
    conversation_id: conversationId,
    sender_type: "patient",
    sender_name: null,
    content,
    status: "pending",
    citations: [],
    evidence_label: null,
    response_kind: null,
    insufficient_evidence: false,
    safety: null,
    provider: null,
    requested_model: null,
    actual_model: null,
    runtime_configuration_version: null,
    retrieval_index_version: null,
    trace_id: null,
    created_at: new Date().toISOString()
  };
}

function createStreamingMessage(conversationId: string, id: string): ConversationMessage {
  return {
    ...createOptimisticMessage(conversationId, ""),
    id,
    sender_type: "assistant",
    status: "streaming"
  };
}

function stateTone(state: ConversationState): "positive" | "warning" | "danger" | "info" {
  if (state === "AI_ACTIVE") {
    return "positive";
  }
  if (state === "HUMAN_ACTIVE") {
    return "info";
  }
  if (state === "CLOSED") {
    return "danger";
  }
  return "warning";
}

function handoffBanner(state: ConversationState): string | null {
  if (state === "HUMAN_QUEUED" || state === "ESCALATION_REQUESTED") {
    return "A healthcare representative has been requested. You can keep chatting with the AI, or wait for the assigned representative.";
  }
  if (state === "HUMAN_ACTIVE") {
    return "You are now speaking with a healthcare representative.";
  }
  if (state === "RETURN_TO_AI_REQUESTED") {
    return "The healthcare representative has returned this conversation to the AI assistant.";
  }
  if (state === "CLOSED") {
    return "This conversation is closed and is now read-only.";
  }
  return null;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function streamMessageId(value: unknown): string | null {
  const payload = asRecord(value);
  if (!payload) {
    return null;
  }
  const candidate = payload.id ?? payload.assistant_message_id ?? payload.message_id;
  return typeof candidate === "string" ? candidate : null;
}

function normalizeSafety(value: unknown): SafetyOutcome | null {
  const payload = asRecord(value);
  if (!payload) {
    return null;
  }
  const urgency = payload.urgency;
  const normalizedUrgency =
    urgency === "routine" ||
    urgency === "elevated" ||
    urgency === "urgent" ||
    urgency === "emergency"
      ? urgency
      : "none";
  return {
    category: typeof payload.category === "string" ? payload.category : null,
    urgency: normalizedUrgency,
    escalation_recommended: Boolean(payload.escalation_recommended),
    user_message: typeof payload.user_message === "string" ? payload.user_message : null
  };
}

function normalizeStreamMessage(
  value: unknown,
  conversationId: string,
  fallbackSender: ConversationMessage["sender_type"]
): ConversationMessage | null {
  const payload = asRecord(value);
  if (!payload || typeof payload.id !== "string") {
    return null;
  }

  const sender = senderTypes.has(payload.sender_type as ConversationMessage["sender_type"])
    ? (payload.sender_type as ConversationMessage["sender_type"])
    : fallbackSender;
  const status = messageStatuses.has(payload.status as ConversationMessage["status"])
    ? (payload.status as ConversationMessage["status"])
    : "completed";
  const citations = Array.isArray(payload.citations)
    ? payload.citations.filter(isCitation)
    : [];
  const safety = normalizeSafety(payload.safety) ??
    (typeof payload.safety_category === "string" || Boolean(payload.escalation_recommended)
      ? {
          category: typeof payload.safety_category === "string" ? payload.safety_category : null,
          urgency: "none" as const,
          escalation_recommended: Boolean(payload.escalation_recommended),
          user_message: null
        }
      : null);

  return {
    id: payload.id,
    conversation_id:
      typeof payload.conversation_id === "string" ? payload.conversation_id : conversationId,
    sender_type: sender,
    sender_name: typeof payload.sender_name === "string" ? payload.sender_name : null,
    content: typeof payload.content === "string" ? payload.content : "",
    status,
    citations,
    evidence_label:
      payload.evidence_label === "strong" ||
      payload.evidence_label === "limited" ||
      payload.evidence_label === "insufficient"
        ? payload.evidence_label
        : null,
    response_kind: responseKinds.has(payload.response_kind as MessageResponseKind)
      ? (payload.response_kind as MessageResponseKind)
      : null,
    insufficient_evidence: Boolean(payload.insufficient_evidence),
    safety,
    provider: typeof payload.provider === "string" ? payload.provider : null,
    requested_model: typeof payload.requested_model === "string" ? payload.requested_model : null,
    actual_model: typeof payload.actual_model === "string" ? payload.actual_model : null,
    runtime_configuration_version:
      typeof payload.runtime_configuration_version === "number"
        ? payload.runtime_configuration_version
        : null,
    retrieval_index_version:
      typeof payload.retrieval_index_version === "number" ? payload.retrieval_index_version : null,
    trace_id: typeof payload.trace_id === "string" ? payload.trace_id : null,
    created_at: typeof payload.created_at === "string" ? payload.created_at : new Date().toISOString()
  };
}

function isCitation(value: unknown): value is Citation {
  const payload = asRecord(value);
  return (
    payload !== null &&
    typeof payload.id === "string" &&
    typeof payload.chunk_id === "string" &&
    typeof payload.document_id === "string" &&
    typeof payload.document_title === "string" &&
    typeof payload.document_version === "number" &&
    typeof payload.excerpt === "string"
  );
}

function asStreamCitation(value: unknown): Citation | null {
  const payload = asRecord(value);
  if (
    !payload ||
    typeof payload.id !== "string" ||
    typeof payload.chunk_id !== "string" ||
    typeof payload.document_title !== "string" ||
    typeof payload.document_version !== "number" ||
    typeof payload.excerpt !== "string"
  ) {
    return null;
  }

  return {
    id: payload.id,
    chunk_id: payload.chunk_id,
    document_id: typeof payload.document_id === "string" ? payload.document_id : "",
    document_title: payload.document_title,
    document_version: payload.document_version,
    page_number: typeof payload.page_number === "number" ? payload.page_number : null,
    page_end: typeof payload.page_end === "number" ? payload.page_end : null,
    section_title: typeof payload.section_title === "string" ? payload.section_title : null,
    excerpt: payload.excerpt
  };
}

function yieldToBrowser(): Promise<void> {
  return new Promise((resolve) => {
    if (typeof window !== "undefined" && typeof window.requestAnimationFrame === "function") {
      window.requestAnimationFrame(() => resolve());
      return;
    }
    globalThis.setTimeout(resolve, 0);
  });
}

function updateConversationFromHandoff(
  conversation: Conversation | null,
  value: unknown
): Conversation | null {
  const payload = asRecord(value);
  if (!conversation || !payload || !conversationStates.has(payload.state as ConversationState)) {
    return conversation;
  }
  return {
    ...conversation,
    state: payload.state as ConversationState,
    handoff_reason:
      payload.reason === null
        ? null
        : typeof payload.reason === "string"
          ? payload.reason
          : conversation.handoff_reason,
    version: typeof payload.version === "number" ? payload.version : conversation.version,
    updated_at: new Date().toISOString()
  };
}

function evidenceTone(label: ConversationMessage["evidence_label"]): "positive" | "warning" | "danger" {
  if (label === "strong") {
    return "positive";
  }
  if (label === "limited") {
    return "warning";
  }
  return "danger";
}

function allowsAnswerFeedback(message: ConversationMessage): boolean {
  if (isSystemBlockResponse(message.response_kind)) {
    return false;
  }
  if (message.insufficient_evidence) {
    return false;
  }
  if (message.safety?.category || message.safety?.escalation_recommended) {
    return false;
  }
  return true;
}

function MessageBubble({
  message,
  feedback,
  onFeedback
}: {
  message: ConversationMessage;
  feedback?: "helpful" | "not_helpful";
  onFeedback: (value: "helpful" | "not_helpful") => void;
}) {
  const isPatient = message.sender_type === "patient";
  const isHuman = message.sender_type === "agent";
  const kindLabel = responseKindLabel(message.response_kind);
  const evidence = kindLabel ? null : evidenceLabelText(message.evidence_label);
  const showFeedback = !isPatient && !isHuman && message.status === "completed" && allowsAnswerFeedback(message);
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">("idle");

  async function copyAnswer() {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopyState("copied");
      window.setTimeout(() => setCopyState("idle"), 2_000);
    } catch {
      setCopyState("failed");
    }
  }

  return (
    <article
      className={cn(
        "rounded-2xl border p-4 text-sm shadow-soft",
        isPatient
          ? "ml-auto max-w-[88%] border-teal/30 bg-teal text-white"
          : isHuman
            ? "mr-auto max-w-[88%] border-teal/20 bg-teal-soft"
            : "mr-auto max-w-[88%] border-line/15 bg-surface/95"
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className={cn("font-semibold", isPatient ? "text-white" : "text-ink")}>
          {isPatient ? "You" : isHuman ? message.sender_name ?? "Healthcare representative" : "Cura AI"}
        </p>
        <time className={cn("text-xs", isPatient ? "text-white/70" : "text-ink-soft")}>
          {formatDateTime(message.created_at)}
        </time>
      </div>
      <p className={cn("mt-2 whitespace-pre-wrap leading-6", isPatient ? "text-white" : "text-ink")}>
        {message.content || (message.status === "streaming" ? "Thinking…" : "")}
      </p>

      {!isPatient && !isHuman && kindLabel ? (
        <div className="mt-3">
          <StatusBadge tone="warning">{kindLabel}</StatusBadge>
        </div>
      ) : null}

      {!isPatient && !isHuman && evidence ? (
        <div className="mt-3">
          <StatusBadge tone={evidenceTone(message.evidence_label)}>{evidence}</StatusBadge>
        </div>
      ) : null}

      {message.citations.length > 0 ? (
        <details className="mt-3 rounded-xl border border-line/15 bg-mist/80 p-3 text-ink">
          <summary className="cursor-pointer text-xs font-semibold">Sources ({message.citations.length})</summary>
          <div className="mt-3 space-y-3">
            {message.citations.map((citation) => (
              <section key={citation.id} className="rounded-lg bg-surface/90 p-3 text-xs">
                <p className="font-semibold">
                  [{citation.document_title}, version {citation.document_version}]
                </p>
                <p className="mt-1 text-ink-muted">
                  {citation.page_number ? `Page ${citation.page_number}` : "Page unavailable"}
                  {citation.section_title ? ` · ${citation.section_title}` : ""}
                </p>
                <p className="mt-2 leading-5 text-ink">{citation.excerpt}</p>
              </section>
            ))}
          </div>
        </details>
      ) : null}

      {!isPatient && !isHuman && message.status === "completed" ? (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button variant="ghost" size="small" type="button" onClick={copyAnswer}>
            <Copy className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
            {copyState === "copied" ? "Copied" : copyState === "failed" ? "Copy failed" : "Copy"}
          </Button>
          {showFeedback ? (
            <>
              <Button
                variant="ghost"
                size="small"
                type="button"
                className={cn(
                  feedback === "helpful" && "bg-teal/15 text-teal ring-1 ring-teal/30"
                )}
                aria-pressed={feedback === "helpful"}
                onClick={() => onFeedback("helpful")}
              >
                <ThumbsUp className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                Helpful
              </Button>
              <Button
                variant="ghost"
                size="small"
                type="button"
                className={cn(
                  feedback === "not_helpful" && "bg-safety/10 text-safety ring-1 ring-safety/30"
                )}
                aria-pressed={feedback === "not_helpful"}
                onClick={() => onFeedback("not_helpful")}
              >
                <ThumbsDown className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                Not helpful
              </Button>
            </>
          ) : null}
        </div>
      ) : null}
      {feedback && showFeedback ? (
        <p className="mt-2 text-xs text-ink-muted" role="status" aria-live="polite">
          {feedback === "helpful"
            ? "Thanks — you marked this answer helpful."
            : "Thanks — your feedback helps us improve this answer."}
        </p>
      ) : null}
      {copyState === "failed" ? (
        <p className="mt-2 text-xs text-safety" role="alert">
          Copying is unavailable in this browser. Select the answer text to copy it manually.
        </p>
      ) : null}
    </article>
  );
}

export function ChatWorkspace() {
  const { session, signOut } = useAuth();
  const searchParams = useSearchParams();
  const [conversation, setConversation] = useState<Conversation | null>(null);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [spaces, setSpaces] = useState<KnowledgeBase[]>([]);
  const [selectedKnowledgeBaseId, setSelectedKnowledgeBaseId] = useState<string>("");
  const [messages, setMessages] = useState<ConversationMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [unavailableKnowledgeBaseMessage, setUnavailableKnowledgeBaseMessage] = useState<string | null>(null);
  const [serviceStatus, setServiceStatus] = useState<"checking" | "available" | "unavailable">(
    "checking"
  );
  const [assistantStatus, setAssistantStatus] = useState<ServiceStatus | null>(null);
  const [assistantStatusLoading, setAssistantStatusLoading] = useState(true);
  const [streamingMessageId, setStreamingMessageId] = useState<string | null>(null);
  const [isSending, setIsSending] = useState(false);
  const [latestSafety, setLatestSafety] = useState<SafetyOutcome | null>(null);
  const [feedback, setFeedback] = useState<Record<string, "helpful" | "not_helpful">>({});
  const abortControllerRef = useRef<AbortController | null>(null);

  const accessToken = session?.accessToken;
  const requestedConversationId = searchParams.get("conversation");
  const selectedKnowledgeBase = spaces.find((space) => space.id === selectedKnowledgeBaseId) ?? null;
  const isReadOnly = conversation?.state === "CLOSED";
  const banner = conversation ? handoffBanner(conversation.state) : null;
  const isHumanOwned = conversation?.state === "HUMAN_ACTIVE";
  const handoffAlreadyRequested = conversation ? handoffStates.has(conversation.state) : false;
  const canContinueWithAi =
    conversation?.state === "HUMAN_QUEUED" || conversation?.state === "ESCALATION_REQUESTED";
  const assistantReady = assistantStatus?.ready === true;
  const composerBlockedForSetup = !isHumanOwned && !assistantReady;

  const loadConversation = useCallback(
    async (conversationId: string) => {
      if (!accessToken) {
        return;
      }
      const response = await apiRequest<ConversationResponse>(`/conversations/${conversationId}`, {
        accessToken
      });
      setConversation(response.conversation);
    },
    [accessToken]
  );

  const loadMessages = useCallback(
    async (conversationId: string) => {
      if (!accessToken) {
        return;
      }
      const response = await apiRequest<ConversationMessagesResponse>(
        `/conversations/${conversationId}/messages`,
        { accessToken }
      );
      setConversation(response.conversation);
      setMessages((current) => mergeMessages(current, response.items));
    },
    [accessToken]
  );

  const loadConversationHistory = useCallback(async () => {
    if (!accessToken) {
      return;
    }
    const response = await apiRequest<ConversationListResponse>("/conversations", { accessToken });
    setConversations(response.items);
  }, [accessToken]);

  useEffect(() => {
    if (!accessToken) {
      return;
    }

    let active = true;
    void apiRequest<PublicUser>("/auth/me", { accessToken })
      .then(() => {
        if (active) {
          setServiceStatus("available");
        }
      })
      .catch((requestError: unknown) => {
        if (!active) {
          return;
        }
        if (isApiError(requestError) && requestError.status === 401) {
          signOut();
          return;
        }
        setServiceStatus("unavailable");
      });

    void apiRequest<ServiceStatus>("/assistant/status", { accessToken })
      .then((status) => {
        if (active) {
          setAssistantStatus(status);
          setAssistantStatusLoading(false);
        }
      })
      .catch(() => {
        if (active) {
          setAssistantStatus({
            ready: false,
            deployment_mode: null,
            context_leaves_private_environment: false,
            sensitive_data_policy: null
          });
          setAssistantStatusLoading(false);
        }
      });

    return () => {
      active = false;
    };
  }, [accessToken, signOut]);

  useEffect(() => {
    if (!accessToken) {
      return;
    }
    let active = true;
    void Promise.all([
      apiRequest<KnowledgeBaseListResponse>("/knowledge-bases", { accessToken }),
      apiRequest<ConversationListResponse>("/conversations", { accessToken })
    ])
      .then(async ([spaceResponse, conversationResponse]) => {
        if (!active) return;
        setSpaces(spaceResponse.items);
        setConversations(conversationResponse.items);
        const savedId = window.sessionStorage.getItem("cura.selectedKnowledgeBaseId");
        if (savedId && spaceResponse.items.some((space) => space.id === savedId)) {
          setSelectedKnowledgeBaseId(savedId);
          setUnavailableKnowledgeBaseMessage(null);
        } else if (savedId) {
          window.sessionStorage.removeItem("cura.selectedKnowledgeBaseId");
          setUnavailableKnowledgeBaseMessage(
            "The knowledge space you previously selected is no longer available. Choose an approved space to begin a new conversation."
          );
        }
        if (requestedConversationId) {
          const requestedConversation = conversationResponse.items.find(
            (item) => item.id === requestedConversationId
          );
          if (!requestedConversation) {
            setUnavailableKnowledgeBaseMessage(
              "That conversation is unavailable. Choose an approved knowledge space to start a new one."
            );
            return;
          }
          setConversation(requestedConversation);
          setSelectedKnowledgeBaseId(requestedConversation.knowledge_base_id);
          window.sessionStorage.setItem(
            "cura.selectedKnowledgeBaseId",
            requestedConversation.knowledge_base_id
          );
          if (!spaceResponse.items.some((space) => space.id === requestedConversation.knowledge_base_id)) {
            setUnavailableKnowledgeBaseMessage(
              "This historical conversation uses a knowledge space that is no longer available, so its transcript cannot be opened. Choose another approved space for a new conversation."
            );
            return;
          }
          try {
            const messageResponse = await apiRequest<ConversationMessagesResponse>(
              `/conversations/${requestedConversation.id}/messages`,
              { accessToken }
            );
            if (active) {
              setConversation(messageResponse.conversation);
              setMessages((current) => mergeMessages(current, messageResponse.items));
            }
          } catch (requestError) {
            if (active) {
              setError(
                isApiError(requestError)
                  ? requestError.message
                  : "Unable to load that conversation."
              );
            }
          }
        }
      })
      .catch((requestError: unknown) => {
        if (active) {
          setError(isApiError(requestError) ? requestError.message : "Unable to load knowledge bases.");
        }
      });
    return () => {
      active = false;
    };
  }, [accessToken, requestedConversationId]);

  useEffect(() => {
    if (!conversation || !accessToken || !handoffStates.has(conversation.state)) {
      return;
    }

    const intervalId = window.setInterval(() => {
      void Promise.all([loadConversation(conversation.id), loadMessages(conversation.id)]).catch(
        () => undefined
      );
    // Handoff polling is deliberately conservative so multiple open sessions
    // do not exhaust the shared development rate limit.
    }, 8_000);

    return () => window.clearInterval(intervalId);
  }, [accessToken, conversation, loadConversation, loadMessages]);

  useEffect(
    () => () => {
      abortControllerRef.current?.abort();
    },
    []
  );

  async function ensureConversation(): Promise<Conversation> {
    if (conversation) {
      return conversation;
    }
    if (!accessToken) {
      throw new Error("Sign in to start a conversation.");
    }
    if (!selectedKnowledgeBaseId) {
      throw new Error("Select an approved knowledge base before starting a conversation.");
    }

    const response = await apiRequest<ConversationResponse>("/conversations", {
      method: "POST",
      accessToken,
      json: { knowledge_base_id: selectedKnowledgeBaseId }
    });
    setConversation(response.conversation);
    setConversations((current) => [response.conversation, ...current]);
    return response.conversation;
  }

  async function selectConversation(item: Conversation) {
    setConversation(item);
    setSelectedKnowledgeBaseId(item.knowledge_base_id);
    window.sessionStorage.setItem("cura.selectedKnowledgeBaseId", item.knowledge_base_id);
    const currentSpaceIsAvailable = spaces.some((space) => space.id === item.knowledge_base_id);
    setUnavailableKnowledgeBaseMessage(
      currentSpaceIsAvailable
        ? null
        : "This historical conversation uses a knowledge space that is no longer available, so its transcript cannot be opened. Choose another approved space for a new conversation."
    );
    setMessages([]);
    setLatestSafety(null);
    setError(null);
    if (!currentSpaceIsAvailable) {
      return;
    }
    try {
      await loadMessages(item.id);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to load that conversation.");
    }
  }

  function selectKnowledgeBase(knowledgeBaseId: string) {
    setSelectedKnowledgeBaseId(knowledgeBaseId);
    window.sessionStorage.setItem("cura.selectedKnowledgeBaseId", knowledgeBaseId);
    setConversation(null);
    setMessages([]);
    setLatestSafety(null);
    setUnavailableKnowledgeBaseMessage(null);
  }

  function startNewConversation() {
    setConversation(null);
    setMessages([]);
    setLatestSafety(null);
    setError(null);
  }

  function appendToken(conversationId: string, messageId: string, delta: string) {
    setMessages((current) => {
      const exists = current.some((message) => message.id === messageId);
      const base = exists ? current : [...current, createStreamingMessage(conversationId, messageId)];
      return base.map((message) =>
        message.id === messageId
          ? { ...message, status: "streaming", content: `${message.content}${delta}` }
          : message
      );
    });
  }

  function appendCitation(messageId: string, citation: Citation) {
    setMessages((current) =>
      current.map((message) => {
        if (message.id !== messageId || message.citations.some((item) => item.id === citation.id)) {
          return message;
        }
        return { ...message, citations: [...message.citations, citation] };
      })
    );
  }

  async function submitMessage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const content = draft.trim();
    if (!content || !accessToken || isSending || isReadOnly || composerBlockedForSetup) {
      return;
    }

    setError(null);
    setDraft("");
    let activeConversation: Conversation;
    try {
      activeConversation = await ensureConversation();
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to start a conversation.");
      setDraft(content);
      return;
    }

    const optimisticMessage = createOptimisticMessage(activeConversation.id, content);
    setMessages((current) => mergeMessages(current, [optimisticMessage]));
    const controller = new AbortController();
    abortControllerRef.current = controller;
    setIsSending(true);
    let activeAssistantMessageId: string | null = null;

    try {
      for await (const event of streamSse(`/conversations/${activeConversation.id}/messages`, {
        method: "POST",
        accessToken,
        signal: controller.signal,
        json: { content }
      })) {
        const payload = parseSseJson<unknown>(event);

        if (event.event === "message.accepted") {
          const accepted = normalizeStreamMessage(payload, activeConversation.id, "patient");
          if (accepted) {
            setMessages((current) =>
              mergeMessages(
                current.filter((message) => message.id !== optimisticMessage.id),
                [accepted]
              )
            );
          }
          continue;
        }

        if (event.event === "message.started") {
          const started = normalizeStreamMessage(payload, activeConversation.id, "assistant");
          if (started) {
            activeAssistantMessageId = started.id;
            setStreamingMessageId(started.id);
            setMessages((current) =>
              mergeMessages(current, [
                {
                  ...started,
                  content: "",
                  citations: [],
                  status: "streaming"
                }
              ])
            );
          }
          continue;
        }

        if (event.event === "safety.completed") {
          setLatestSafety(normalizeSafety(payload));
          continue;
        }

        if (event.event === "token.delta") {
          const token = asRecord(payload);
          const id = streamMessageId(token) ?? activeAssistantMessageId;
          if (id && typeof token?.delta === "string") {
            activeAssistantMessageId = id;
            setStreamingMessageId(id);
            appendToken(activeConversation.id, id, token.delta);
            // A provider can deliver several SSE frames in one network read.
            // Yield once per frame so React paints the partial answer instead
            // of batching the whole response into a single final render.
            await yieldToBrowser();
          }
          continue;
        }

        if (event.event === "citation") {
          const citationEvent = asRecord(payload);
          const id = streamMessageId(citationEvent) ?? activeAssistantMessageId;
          const citation = asStreamCitation(citationEvent);
          if (id && citation) {
            appendCitation(id, citation);
          }
          continue;
        }

        if (event.event === "message.completed") {
          const completed = normalizeStreamMessage(payload, activeConversation.id, "assistant");
          if (completed) {
            setMessages((current) => mergeMessages(current, [completed]));
            setLatestSafety(completed.safety ?? null);
          }
          continue;
        }

        if (event.event === "handoff.requested") {
          setConversation((current) => updateConversationFromHandoff(current, payload));
          continue;
        }

        if (event.event === "handoff.continued_with_ai") {
          setConversation((current) => updateConversationFromHandoff(current, payload));
          continue;
        }

        if (event.event === "human.awaiting_reply") {
          setConversation((current) => updateConversationFromHandoff(current, payload));
          continue;
        }

        if (event.event === "error") {
          const streamError = asRecord(payload);
          setError(
            typeof streamError?.message === "string"
              ? streamError.message
              : "The assistant could not complete that response."
          );
        }
      }
    } catch (requestError) {
      if (!isAbortError(requestError)) {
        setError(isApiError(requestError) ? requestError.message : "Unable to send that message.");
      }
    } finally {
      abortControllerRef.current = null;
      setStreamingMessageId(null);
      setIsSending(false);
      void loadConversation(activeConversation.id).catch(() => undefined);
      void loadMessages(activeConversation.id).catch(() => undefined);
    }
  }

  async function stopGeneration() {
    const controller = abortControllerRef.current;
    const assistantMessageIdToStop = streamingMessageId;
    if (!controller) {
      return;
    }

    if (assistantMessageIdToStop && conversation && accessToken) {
      void apiRequest(`/conversations/${conversation.id}/stop`, {
        method: "POST",
        accessToken,
        json: { assistant_message_id: assistantMessageIdToStop }
      }).catch(() => undefined);
    }
    controller.abort();
  }

  async function requestHuman() {
    if (
      !accessToken ||
      isSending ||
      isReadOnly ||
      !selectedKnowledgeBase ||
      handoffAlreadyRequested
    ) {
      return;
    }
    setError(null);
    try {
      const activeConversation = await ensureConversation();
      const response = await apiRequest<ConversationWithEventResponse>(
        `/conversations/${activeConversation.id}/handoff/request`,
        {
          method: "POST",
          accessToken,
          json: { reason: "Patient requested a healthcare representative" }
        }
      );
      setConversation(response.conversation);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to request a representative.");
    }
  }

  async function continueWithAi() {
    if (!accessToken || !conversation || isSending || !canContinueWithAi) {
      return;
    }
    setError(null);
    try {
      const response = await apiRequest<ConversationWithEventResponse>(
        `/conversations/${conversation.id}/handoff/continue-with-ai`,
        {
          method: "POST",
          accessToken
        }
      );
      setConversation(response.conversation);
    } catch (requestError) {
      setError(
        isApiError(requestError) ? requestError.message : "Unable to continue with the AI assistant."
      );
    }
  }

  function handleComposerKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== "Enter" || event.nativeEvent.isComposing) {
      return;
    }
    // Preserve the normal textarea affordance for deliberate multiline input.
    if (event.shiftKey) {
      return;
    }
    event.preventDefault();
    if (event.ctrlKey) {
      void requestHuman();
      return;
    }
    event.currentTarget.form?.requestSubmit();
  }

  const composerPlaceholder = useMemo(() => {
    if (!selectedKnowledgeBase) {
      return "Select an approved knowledge base before asking a question.";
    }
    if (isReadOnly) {
      return "This conversation is closed.";
    }
    if (isHumanOwned) {
      return "Send a message to the healthcare representative…";
    }
    if (assistantStatusLoading) {
      return "Checking whether the assistant is ready…";
    }
    if (!assistantReady) {
      return "The assistant is not ready yet. Ask an administrator to complete provider setup, or talk to a representative.";
    }
    return "Ask a question about the approved knowledge base…";
  }, [
    assistantReady,
    assistantStatusLoading,
    isHumanOwned,
    isReadOnly,
    selectedKnowledgeBase
  ]);

  return (
    <div className="flex min-h-[calc(100vh-9rem)] flex-col gap-4 lg:flex-row lg:gap-5">
      <aside className="shrink-0 lg:w-64">
        <div className="cura-panel p-3">
          <div className="mb-2 flex items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-ink">Conversations</h2>
            <Button
              type="button"
              variant="ghost"
              size="small"
              onClick={() => void loadConversationHistory()}
              disabled={isSending}
            >
              Refresh
            </Button>
          </div>
          <div className="flex gap-2 overflow-x-auto pb-1 lg:max-h-[calc(100vh-14rem)] lg:flex-col lg:overflow-y-auto lg:overflow-x-hidden lg:pb-0">
            {conversations.map((item) => {
              const space = spaces.find((candidate) => candidate.id === item.knowledge_base_id);
              const selected = conversation?.id === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => void selectConversation(item)}
                  disabled={isSending}
                  className={cn(
                    "min-w-[12rem] shrink-0 rounded-xl border px-3 py-2.5 text-left text-sm transition lg:min-w-0 lg:w-full",
                    selected
                      ? "border-teal/40 bg-teal text-white shadow-soft"
                      : "border-line/15 bg-surface/70 text-ink hover:border-teal/25 hover:bg-teal-soft/50"
                  )}
                >
                  <span className="block truncate font-medium">
                    {space?.name ?? "Knowledge base"}
                  </span>
                  <span className={cn("mt-0.5 block text-xs", selected ? "text-white/70" : "text-ink-soft")}>
                    {formatDateTime(item.updated_at)}
                  </span>
                </button>
              );
            })}
            {conversations.length === 0 ? (
              <p className="px-1 text-sm text-ink-muted">No previous conversations yet.</p>
            ) : null}
          </div>
        </div>
      </aside>

      <section className="cura-panel flex min-h-[32rem] min-w-0 flex-1 flex-col overflow-hidden">
        <header className="shrink-0 space-y-3 border-b border-line/15 px-4 py-4 sm:px-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h1 className="font-display text-2xl font-semibold tracking-tight text-ink sm:text-[1.7rem]">
                Cura health information assistant
              </h1>
              <p className="mt-1 text-sm text-ink-muted">
                General health information from an approved knowledge base — not a diagnosis.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <StatusBadge tone={conversation ? stateTone(conversation.state) : "info"}>
                {conversation ? conversationStateLabel(conversation.state) : "Ready to begin"}
              </StatusBadge>
              <StatusBadge
                tone={
                  assistantStatusLoading
                    ? "warning"
                    : assistantReady
                      ? "positive"
                      : "danger"
                }
              >
                {assistantStatusLoading
                  ? "Assistant checking"
                  : assistantReady
                    ? "Assistant ready"
                    : "Assistant not ready"}
              </StatusBadge>
              <StatusBadge
                tone={
                  serviceStatus === "available"
                    ? "positive"
                    : serviceStatus === "unavailable"
                      ? "danger"
                      : "warning"
                }
              >
                Service {serviceStatus}
              </StatusBadge>
            </div>
          </div>
          <div className="flex flex-wrap items-end gap-3">
            <label className="grid min-w-0 flex-1 gap-1 text-sm font-medium text-ink sm:max-w-sm">
              Knowledge base
              <select
                className="cura-field"
                value={selectedKnowledgeBaseId}
                onChange={(event) => selectKnowledgeBase(event.target.value)}
                disabled={isSending}
              >
                <option value="">Choose an approved knowledge base</option>
                {spaces
                  .filter((space) => space.status === "published")
                  .map((space) => (
                    <option key={space.id} value={space.id}>
                      {space.name}
                    </option>
                  ))}
              </select>
            </label>
            <Button
              type="button"
              variant="secondary"
              onClick={startNewConversation}
              disabled={!selectedKnowledgeBase || isSending}
            >
              New conversation
            </Button>
          </div>
          {selectedKnowledgeBase ? (
            <p className="text-xs text-ink-muted">
              Active space: <span className="font-semibold text-ink">{selectedKnowledgeBase.name}</span> · {selectedKnowledgeBase.visibility === "private" ? "private to you" : selectedKnowledgeBase.visibility === "restricted" ? "shared with authorized members" : "shared public education"}
            </p>
          ) : null}
        </header>

        {composerBlockedForSetup && !assistantStatusLoading ? (
          <div className="cura-alert-warning shrink-0 border-b px-4 py-3 text-sm leading-6 sm:px-5" role="status">
            The AI assistant is not ready to answer questions. An administrator still needs to
            complete provider setup. You can still talk to a representative.
          </div>
        ) : null}

        {banner ? (
          <div
            className="cura-alert-warning shrink-0 border-b px-4 py-3 text-sm leading-6 sm:px-5"
            aria-live="polite"
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p>{banner}</p>
              {canContinueWithAi ? (
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => void continueWithAi()}
                  disabled={isSending}
                >
                  Continue with AI
                </Button>
              ) : null}
            </div>
          </div>
        ) : null}

        {latestSafety?.urgency === "urgent" || latestSafety?.urgency === "emergency" ? (
          <div
            role="alert"
            className="cura-alert-warning shrink-0 border-b-2 border-safety px-4 py-4 sm:px-5"
          >
            <div className="flex items-start gap-3">
              <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
              <div>
                <h2 className="font-bold">Please seek urgent professional help</h2>
                <p className="mt-1 text-sm leading-6">
                  {latestSafety.user_message ??
                    "If this may be an emergency, contact local emergency services or a qualified healthcare professional now."}
                </p>
              </div>
            </div>
          </div>
        ) : null}

        {error ? (
          <p role="alert" className="cura-alert-danger shrink-0 border-b px-4 py-3 text-sm sm:px-5">
            {error}
          </p>
        ) : null}
        {unavailableKnowledgeBaseMessage ? (
          <div className="cura-alert-warning shrink-0 border-b px-4 py-3 text-sm sm:px-5" role="status">
            {unavailableKnowledgeBaseMessage}
          </div>
        ) : null}

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-4 sm:px-5">
          {messages.length === 0 ? (
            <EmptyState
              title="Start when you are ready"
              description="Cura will cite approved sources when evidence is available. Choose a knowledge base above to begin."
            />
          ) : (
            <div className="space-y-4" aria-live="polite">
              {messages.map((message) => (
                <MessageBubble
                  key={message.id}
                  message={message}
                  feedback={feedback[message.id]}
                  onFeedback={(value) =>
                    setFeedback((current) => ({ ...current, [message.id]: value }))
                  }
                />
              ))}
            </div>
          )}
        </div>

        <form
          className="shrink-0 space-y-3 border-t border-line/15 bg-surface/50 px-4 py-4 sm:px-5"
          onSubmit={submitMessage}
        >
          <label className="block text-sm font-semibold text-ink" htmlFor="chat-message">
            Your message
          </label>
          <Textarea
            id="chat-message"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={handleComposerKeyDown}
            placeholder={composerPlaceholder}
            disabled={isReadOnly || isSending || !selectedKnowledgeBase || composerBlockedForSetup}
            maxLength={12_000}
            required
          />
          <p className="text-xs text-muted" aria-label="Keyboard shortcuts">
            Enter to send · Shift+Enter for a new line · Ctrl+Enter to request a representative
          </p>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <Button
              type="button"
              variant="secondary"
              onClick={requestHuman}
              disabled={
                !selectedKnowledgeBase ||
                isReadOnly ||
                isSending ||
                handoffAlreadyRequested
              }
            >
              <MessageCircleMore className="mr-2 h-4 w-4" aria-hidden="true" />
              Talk to a representative
            </Button>
            <div className="flex gap-2">
              {isSending ? (
                <Button type="button" variant="secondary" onClick={stopGeneration}>
                  <Square className="mr-2 h-3.5 w-3.5" aria-hidden="true" />
                  Stop generation
                </Button>
              ) : null}
              <Button
                type="submit"
                disabled={
                  !draft.trim() ||
                  !selectedKnowledgeBase ||
                  isReadOnly ||
                  isSending ||
                  composerBlockedForSetup
                }
              >
                <Send className="mr-2 h-4 w-4" aria-hidden="true" />
                Send
              </Button>
            </div>
          </div>
        </form>
      </section>
    </div>
  );
}
