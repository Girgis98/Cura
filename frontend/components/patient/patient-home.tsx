"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, BookOpen, MessageSquare } from "lucide-react";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { PageHeader } from "@/components/ui/page-header";
import { StatusBadge } from "@/components/ui/status-badge";
import { apiRequest, isApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/presentation";
import type {
  Conversation,
  ConversationListResponse,
  KnowledgeBase,
  KnowledgeBaseListResponse
} from "@/lib/types";

export function PatientHome() {
  const { session } = useAuth();
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [spaces, setSpaces] = useState<KnowledgeBase[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const accessToken = session?.accessToken;

  const load = useCallback(async () => {
    if (!accessToken) return;
    const [conversationResponse, spaceResponse] = await Promise.all([
      apiRequest<ConversationListResponse>("/conversations", { accessToken }),
      apiRequest<KnowledgeBaseListResponse>("/knowledge-bases", { accessToken })
    ]);
    setConversations(conversationResponse.items.slice(0, 5));
    setSpaces(spaceResponse.items.filter((space) => space.status === "published").slice(0, 4));
  }, [accessToken]);

  useEffect(() => {
    setLoading(true);
    void load()
      .catch((requestError: unknown) => {
        setError(isApiError(requestError) ? requestError.message : "Unable to load your home.");
      })
      .finally(() => setLoading(false));
  }, [load]);

  return (
    <div className="space-y-6 pb-16 md:pb-0">
      <PageHeader
        eyebrow="Welcome back"
        title={`Hello${session ? `, ${session.user.display_name.split(" ")[0]}` : ""}`}
        description="Ask Cura from an approved knowledge space, continue a recent conversation, or browse trusted sources."
        actions={
          <Button asChild>
            <Link href="/chat">
              Ask Cura
              <ArrowRight className="ml-2 h-4 w-4" aria-hidden="true" />
            </Link>
          </Button>
        }
      />

      {error ? (
        <p role="alert" className="cura-alert-danger p-4 text-sm">
          {error}
        </p>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader className="flex-row items-center justify-between gap-3">
            <div>
              <p className="cura-eyebrow">Continue</p>
              <h2 className="font-display text-xl font-medium">Recent conversations</h2>
            </div>
            <Button asChild variant="ghost" size="small">
              <Link href="/chat">View all</Link>
            </Button>
          </CardHeader>
          <CardContent className="space-y-2">
            {loading ? <p className="text-sm text-ink-muted">Loading…</p> : null}
            {!loading && conversations.length === 0 ? (
              <EmptyState
                title="No conversations yet"
                description="Start with Ask Cura after choosing an approved knowledge space."
                action={
                  <Button asChild size="small">
                    <Link href="/chat">
                      <MessageSquare className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
                      Ask Cura
                    </Link>
                  </Button>
                }
                className="border-0 bg-mist/50 p-6 shadow-none"
              />
            ) : null}
            {conversations.map((conversation) => {
              const space = spaces.find((item) => item.id === conversation.knowledge_base_id);
              return (
                <Link
                  key={conversation.id}
                  href={`/chat?conversation=${encodeURIComponent(conversation.id)}`}
                  className="flex items-center justify-between gap-3 rounded-xl border border-line px-3 py-3 text-sm transition hover:border-teal/30 hover:bg-teal-soft/40"
                  onClick={() => {
                    window.sessionStorage.setItem(
                      "cura.selectedKnowledgeBaseId",
                      conversation.knowledge_base_id
                    );
                  }}
                >
                  <span className="min-w-0">
                    <span className="block truncate font-medium text-ink">
                      {space?.name ?? "Knowledge space"}
                    </span>
                    <span className="mt-0.5 block text-xs text-ink-soft">
                      Updated {formatDateTime(conversation.updated_at)}
                    </span>
                  </span>
                  <StatusBadge tone="info">{conversation.state.replaceAll("_", " ")}</StatusBadge>
                </Link>
              );
            })}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex-row items-center justify-between gap-3">
            <div>
              <p className="cura-eyebrow">Trusted spaces</p>
              <h2 className="font-display text-xl font-medium">Approved knowledge</h2>
            </div>
            <Button asChild variant="ghost" size="small">
              <Link href="/knowledge-bases">Browse</Link>
            </Button>
          </CardHeader>
          <CardContent className="space-y-2">
            {loading ? <p className="text-sm text-ink-muted">Loading…</p> : null}
            {!loading && spaces.length === 0 ? (
              <EmptyState
                title="No published spaces yet"
                description="Browse the catalog or request a private space for your documents."
                action={
                  <Button asChild variant="secondary" size="small">
                    <Link href="/knowledge-bases">
                      <BookOpen className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
                      Knowledge spaces
                    </Link>
                  </Button>
                }
                className="border-0 bg-mist/50 p-6 shadow-none"
              />
            ) : null}
            {spaces.map((space) => (
              <Link
                key={space.id}
                href="/chat"
                className="block rounded-xl border border-line px-3 py-3 text-sm transition hover:border-teal/30 hover:bg-teal-soft/40"
                onClick={() => {
                  window.sessionStorage.setItem("cura.selectedKnowledgeBaseId", space.id);
                }}
              >
                <span className="font-medium text-ink">{space.name}</span>
                <span className="mt-1 block text-xs text-ink-muted line-clamp-2">
                  {space.description || "Approved knowledge space"}
                </span>
              </Link>
            ))}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
