"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Eraser, LoaderCircle, Play, RefreshCw } from "lucide-react";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { apiRequest, isApiError } from "@/lib/api";
import type {
  ModelProfileListResponse,
  ProviderConnection,
  ProviderModel,
  ProviderModelsResponse,
  RuntimeConfigurationResponse
} from "@/lib/contracts/providers";
import type {
  PlaygroundConversation,
  PlaygroundConversationResponse,
  PlaygroundMessage,
  PlaygroundMessagesResponse,
  PlaygroundPreviewResponse,
  PlaygroundRequestContext
} from "@/lib/contracts/playground";
import { streamSse } from "@/lib/sse";
import { cn } from "@/lib/utils";

function roleLabel(role: string): string {
  if (role === "system") return "System";
  if (role === "assistant") return "Assistant";
  if (role === "user" || role === "patient") return "User";
  return role;
}

export function LlmPlaygroundWorkspace() {
  const { session } = useAuth();
  const accessToken = session?.accessToken;

  const [conversation, setConversation] = useState<PlaygroundConversation | null>(null);
  const [messages, setMessages] = useState<PlaygroundMessage[]>([]);
  const [systemPrompt, setSystemPrompt] = useState("");
  const [userPrompt, setUserPrompt] = useState("");
  const [connections, setConnections] = useState<ProviderConnection[]>([]);
  const [models, setModels] = useState<ProviderModel[]>([]);
  const [connectionId, setConnectionId] = useState("");
  const [modelId, setModelId] = useState("");
  const [requestContext, setRequestContext] = useState<PlaygroundRequestContext | null>(null);
  const [contextOpen, setContextOpen] = useState(true);
  const [working, setWorking] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [streamBuffer, setStreamBuffer] = useState("");

  const selectedModel = useMemo(
    () => models.find((model) => model.provider_model_id === modelId) ?? null,
    [modelId, models]
  );

  const loadModels = useCallback(
    async (selectedConnectionId: string) => {
      if (!accessToken || !selectedConnectionId) {
        setModels([]);
        return;
      }
      const response = await apiRequest<ProviderModelsResponse>(
        `/provider-connections/${selectedConnectionId}/models`,
        { accessToken }
      );
      setModels(response.items);
    },
    [accessToken]
  );

  const loadWorkspace = useCallback(async () => {
    if (!accessToken) return;
    setWorking(true);
    setError(null);
    try {
      const [active, connectionResponse, runtime, profiles] = await Promise.all([
        apiRequest<PlaygroundConversationResponse>("/admin/playground/conversations/active", {
          accessToken
        }),
        apiRequest<{ items: ProviderConnection[] }>("/provider-connections", { accessToken }),
        apiRequest<RuntimeConfigurationResponse>("/runtime-configurations/current", {
          accessToken
        }).catch(() => null),
        apiRequest<ModelProfileListResponse>("/model-profiles", { accessToken }).catch(() => null)
      ]);

      setConversation(active.conversation);
      setSystemPrompt(active.conversation.system_prompt ?? "");
      setConnections(connectionResponse.items);

      let nextConnectionId = active.conversation.provider_connection_id ?? "";
      let nextModelId = active.conversation.provider_model_id ?? "";
      if ((!nextConnectionId || !nextModelId) && runtime?.configuration?.generation_profile_id && profiles) {
        const generation = profiles.items.find(
          (profile) => profile.id === runtime.configuration?.generation_profile_id
        );
        if (generation) {
          nextConnectionId = generation.provider_connection_id;
          nextModelId = generation.provider_model_id;
        }
      }
      setConnectionId(nextConnectionId);
      setModelId(nextModelId);
      if (nextConnectionId) {
        await loadModels(nextConnectionId);
      }

      const history = await apiRequest<PlaygroundMessagesResponse>(
        `/admin/playground/conversations/${active.conversation.id}/messages`,
        { accessToken }
      );
      setMessages(history.items);
      setRequestContext(null);
      setStreamBuffer("");
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to load the LLM playground.");
    } finally {
      setWorking(false);
    }
  }, [accessToken, loadModels]);

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace]);

  const saveSettings = useCallback(async () => {
    if (!accessToken || !conversation) return;
    setWorking(true);
    setError(null);
    try {
      const response = await apiRequest<PlaygroundConversationResponse>(
        `/admin/playground/conversations/${conversation.id}`,
        {
          accessToken,
          method: "PATCH",
          json: {
            system_prompt: systemPrompt,
            provider_connection_id: connectionId || null,
            provider_model_id: modelId || null
          }
        }
      );
      setConversation(response.conversation);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to save playground settings.");
    } finally {
      setWorking(false);
    }
  }, [accessToken, connectionId, conversation, modelId, systemPrompt]);

  const previewContext = useCallback(async () => {
    if (!accessToken || !conversation || !userPrompt.trim()) return;
    setWorking(true);
    setError(null);
    try {
      await saveSettings();
      const response = await apiRequest<PlaygroundPreviewResponse>(
        `/admin/playground/conversations/${conversation.id}/preview`,
        {
          accessToken,
          method: "POST",
          json: { content: userPrompt.trim() }
        }
      );
      setRequestContext(response.request_context);
      setContextOpen(true);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to preview request context.");
    } finally {
      setWorking(false);
    }
  }, [accessToken, conversation, saveSettings, userPrompt]);

  const resetConversation = useCallback(async () => {
    if (!accessToken || !conversation) return;
    setWorking(true);
    setError(null);
    try {
      const response = await apiRequest<PlaygroundConversationResponse>(
        `/admin/playground/conversations/${conversation.id}/reset`,
        { accessToken, method: "POST" }
      );
      setConversation(response.conversation);
      setSystemPrompt(response.conversation.system_prompt ?? systemPrompt);
      setMessages([]);
      setRequestContext(null);
      setStreamBuffer("");
      setUserPrompt("");
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to reset the playground conversation.");
    } finally {
      setWorking(false);
    }
  }, [accessToken, conversation, systemPrompt]);

  const sendMessage = useCallback(async () => {
    if (!accessToken || !conversation || !userPrompt.trim()) return;
    setStreaming(true);
    setError(null);
    setStreamBuffer("");
    try {
      await saveSettings();
      const content = userPrompt.trim();
      setUserPrompt("");
      setMessages((current) => [
        ...current,
        {
          id: `local-user-${Date.now()}`,
          conversation_id: conversation.id,
          sender_type: "patient",
          content,
          status: "completed",
          provider: null,
          requested_model: null,
          actual_model: null,
          created_at: new Date().toISOString()
        }
      ]);

      let assistantId: string | null = null;
      for await (const event of streamSse(
        `/admin/playground/conversations/${conversation.id}/messages`,
        {
          accessToken,
          method: "POST",
          json: { content, continue_conversation: true }
        }
      )) {
        const payload = JSON.parse(event.data) as Record<string, unknown>;
        if (event.event === "request.context") {
          setRequestContext(payload as unknown as PlaygroundRequestContext);
          setContextOpen(true);
        } else if (event.event === "message.started") {
          assistantId = String(payload.id);
          setMessages((current) => [
            ...current,
            {
              id: assistantId!,
              conversation_id: conversation.id,
              sender_type: "assistant",
              content: "",
              status: "streaming",
              provider: null,
              requested_model: null,
              actual_model: null,
              created_at: new Date().toISOString()
            }
          ]);
        } else if (event.event === "token.delta") {
          const delta = String(payload.delta ?? "");
          setStreamBuffer((value) => value + delta);
          if (assistantId) {
            const targetId = assistantId;
            setMessages((current) =>
              current.map((message) =>
                message.id === targetId
                  ? { ...message, content: `${message.content}${delta}` }
                  : message
              )
            );
          }
        } else if (event.event === "message.completed") {
          const completed = payload as unknown as PlaygroundMessage & {
            request_context?: PlaygroundRequestContext;
            input_tokens?: number;
            output_tokens?: number;
          };
          if (completed.request_context) {
            setRequestContext(completed.request_context);
          }
          setMessages((current) =>
            current.map((message) =>
              message.id === completed.id
                ? {
                    ...message,
                    content: completed.content,
                    status: completed.status,
                    provider: completed.provider,
                    requested_model: completed.requested_model,
                    actual_model: completed.actual_model
                  }
                : message
            )
          );
          setStreamBuffer("");
          const refreshed = await apiRequest<PlaygroundConversationResponse>(
            `/admin/playground/conversations/${conversation.id}`,
            { accessToken }
          );
          setConversation(refreshed.conversation);
        } else if (event.event === "error") {
          setError(String(payload.message ?? "Playground generation failed."));
        }
      }
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to send the playground message.");
    } finally {
      setStreaming(false);
    }
  }, [accessToken, conversation, saveSettings, userPrompt]);

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="cura-eyebrow">Administration</p>
          <h1 className="cura-title mt-2">LLM playground</h1>
          <p className="cura-lede mt-3 max-w-3xl">
            Test the configured chat model directly. This path skips RAG retrieval, patient
            orchestration prompts, and application formatting so you can inspect raw model behavior
            with shared conversation memory.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" onClick={() => void loadWorkspace()} disabled={working || streaming}>
            <RefreshCw className="mr-2 h-4 w-4" aria-hidden="true" /> Refresh
          </Button>
          <Button variant="secondary" onClick={() => void resetConversation()} disabled={working || streaming}>
            <Eraser className="mr-2 h-4 w-4" aria-hidden="true" /> Reset conversation
          </Button>
        </div>
      </section>

      {error ? <p role="alert" className="cura-alert-danger p-4 text-sm">{error}</p> : null}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)]">
        <Card>
          <CardHeader>
            <h2 className="text-lg font-bold">Controls</h2>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="grid gap-1 text-sm font-medium text-ink">
                Provider connection
                <select
                  className="h-10 rounded-lg border border-line/30 bg-panel px-3 text-sm"
                  value={connectionId}
                  onChange={(event) => {
                    const next = event.target.value;
                    setConnectionId(next);
                    setModelId("");
                    void loadModels(next);
                  }}
                >
                  <option value="">Select connection</option>
                  {connections.map((connection) => (
                    <option key={connection.id} value={connection.id}>
                      {connection.name} ({connection.provider_type})
                    </option>
                  ))}
                </select>
              </label>
              <label className="grid gap-1 text-sm font-medium text-ink">
                Model
                <select
                  className="h-10 rounded-lg border border-line/30 bg-panel px-3 text-sm"
                  value={modelId}
                  onChange={(event) => setModelId(event.target.value)}
                >
                  <option value="">Select model</option>
                  {models.map((model) => (
                    <option key={model.id} value={model.provider_model_id}>
                      {model.display_name}
                      {model.context_window ? ` · ${model.context_window} ctx` : ""}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <label className="grid gap-1 text-sm font-medium text-ink">
              System prompt
              <Textarea
                value={systemPrompt}
                onChange={(event) => setSystemPrompt(event.target.value)}
                rows={8}
                className="font-mono text-xs leading-5"
              />
            </label>
            <label className="grid gap-1 text-sm font-medium text-ink">
              User prompt
              <Textarea
                value={userPrompt}
                onChange={(event) => setUserPrompt(event.target.value)}
                rows={5}
                placeholder="Enter a user message to send to the model"
              />
            </label>
            <div className="flex flex-wrap gap-2">
              <Button onClick={() => void sendMessage()} disabled={working || streaming || !userPrompt.trim()}>
                {streaming ? (
                  <LoaderCircle className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <Play className="mr-2 h-4 w-4" aria-hidden="true" />
                )}
                Send
              </Button>
              <Button
                variant="secondary"
                onClick={() => void previewContext()}
                disabled={working || streaming || !userPrompt.trim()}
              >
                Preview request context
              </Button>
              <Button variant="secondary" onClick={() => void saveSettings()} disabled={working || streaming}>
                Save settings
              </Button>
            </div>
            {selectedModel ? (
              <p className="text-sm text-ink-muted">
                Selected context window: {selectedModel.context_window ?? "unknown"} tokens
              </p>
            ) : null}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <h2 className="text-lg font-bold">Conversation</h2>
          </CardHeader>
          <CardContent className="space-y-3">
            {messages.length === 0 && !streamBuffer ? (
              <p className="text-sm text-ink-muted">No messages yet. Send a prompt to start.</p>
            ) : null}
            {messages.map((message) => (
              <article
                key={message.id}
                className={cn(
                  "rounded-lg border p-3 text-sm leading-6",
                  message.sender_type === "assistant"
                    ? "border-teal/30 bg-teal-soft/40"
                    : "border-line/20 bg-panel"
                )}
              >
                <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-ink-muted">
                  {roleLabel(message.sender_type)}
                </p>
                <pre className="whitespace-pre-wrap font-sans text-sm text-ink">{message.content}</pre>
              </article>
            ))}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-3">
          <h2 className="text-lg font-bold">Request context</h2>
          <Button variant="secondary" onClick={() => setContextOpen((value) => !value)}>
            {contextOpen ? "Collapse" : "Expand"}
          </Button>
        </CardHeader>
        {contextOpen ? (
          <CardContent className="space-y-4">
            {!requestContext ? (
              <p className="text-sm text-ink-muted">
                Preview or send a message to inspect the exact messages and token budget sent to the model.
              </p>
            ) : (
              <>
                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                  <Metric label="Estimated input tokens" value={String(requestContext.estimated_input_tokens)} />
                  <Metric label="Reserved output tokens" value={String(requestContext.reserved_output_tokens)} />
                  <Metric label="Context window" value={String(requestContext.context_window_tokens)} />
                  <Metric
                    label="Utilization"
                    value={`${Math.round(requestContext.context_utilization * 100)}%`}
                  />
                  <Metric
                    label="Summarization"
                    value={requestContext.summarization_performed ? "Triggered" : "Not needed"}
                  />
                  <Metric label="Messages summarized" value={String(requestContext.summarized_message_count)} />
                  <Metric label="Summary version" value={String(requestContext.summary_version)} />
                  <Metric
                    label="Token counts"
                    value={requestContext.tokens_are_estimated ? "Estimated" : "Exact"}
                  />
                </div>
                <div>
                  <h3 className="mb-2 text-sm font-semibold text-ink">Conversation summary</h3>
                  <pre className="whitespace-pre-wrap rounded-lg border border-line/20 bg-panel p-3 text-xs leading-5 text-ink">
                    {requestContext.conversation_summary || conversation?.memory_summary || "(none)"}
                  </pre>
                </div>
                <div className="space-y-2">
                  <h3 className="text-sm font-semibold text-ink">Final messages</h3>
                  {requestContext.messages.map((message, index) => (
                    <article
                      key={`${message.role}-${index}`}
                      className={cn(
                        "rounded-lg border p-3",
                        message.role === "system"
                          ? "border-amber-500/30 bg-amber-500/10"
                          : message.role === "assistant"
                            ? "border-teal/30 bg-teal-soft/30"
                            : "border-line/20 bg-panel"
                      )}
                    >
                      <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-ink-muted">
                        {roleLabel(message.role)}
                        {message.role === "system" &&
                        message.content.startsWith("Summary of the earlier conversation:")
                          ? " · historical summary"
                          : message.role === "system"
                            ? " · instructions"
                            : ""}
                      </p>
                      <pre className="whitespace-pre-wrap font-mono text-xs leading-5 text-ink">
                        {message.content}
                      </pre>
                    </article>
                  ))}
                </div>
              </>
            )}
          </CardContent>
        ) : null}
      </Card>

      {/* Keep a hidden input so forms remain keyboard-friendly for future filters. */}
      <Input className="hidden" aria-hidden="true" tabIndex={-1} readOnly value={conversation?.id ?? ""} />
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-line/20 p-3">
      <p className="text-xs uppercase tracking-wide text-ink-muted">{label}</p>
      <p className="mt-1 text-sm font-semibold text-ink">{value}</p>
    </div>
  );
}
