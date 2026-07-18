"use client";

import { ChangeEvent, FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FileUp, MessageSquarePlus, RefreshCw, Send } from "lucide-react";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { StatusBadge } from "@/components/ui/status-badge";
import { Textarea } from "@/components/ui/textarea";
import { apiRequest, isApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/presentation";
import type {
  KnowledgeBase,
  KnowledgeBaseListResponse,
  KnowledgeBaseRequest,
  KnowledgeBaseRequestListResponse,
  KnowledgeBaseRequestResponse,
  KnowledgeBaseVisibility
} from "@/lib/types";
import { cn } from "@/lib/utils";

type PortalMode = "available" | "mine" | "requests";

const portalTabs: Array<{ mode: PortalMode; href: string; label: string }> = [
  { mode: "available", href: "/knowledge-bases", label: "Available" },
  { mode: "mine", href: "/my-knowledge-bases", label: "Mine" },
  { mode: "requests", href: "/knowledge-base-requests", label: "Requests" }
];

function requestTone(
  state: KnowledgeBaseRequest["state"]
): "positive" | "warning" | "danger" | "info" | "neutral" {
  if (state === "ready") return "positive";
  if (state === "rejected" || state === "processing_failed") return "danger";
  if (state === "changes_requested") return "warning";
  if (state === "submitted" || state === "under_review" || state === "processing") return "info";
  return "neutral";
}

function spaceTone(status: KnowledgeBase["status"]): "positive" | "warning" | "neutral" {
  if (status === "published") return "positive";
  if (status === "processing") return "warning";
  return "neutral";
}

export function KnowledgeBasePortal({ mode }: { mode: PortalMode }) {
  const { session } = useAuth();
  const router = useRouter();
  const [spaces, setSpaces] = useState<KnowledgeBase[]>([]);
  const [requests, setRequests] = useState<KnowledgeBaseRequest[]>([]);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [visibility, setVisibility] = useState<KnowledgeBaseVisibility>("private");
  const [files, setFiles] = useState<File[]>([]);
  const [editingRequestId, setEditingRequestId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");
  const [editDescription, setEditDescription] = useState("");
  const [editVisibility, setEditVisibility] = useState<KnowledgeBaseVisibility>("private");
  const [working, setWorking] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const accessToken = session?.accessToken;
  const ownedSpaces = useMemo(
    () => spaces.filter((space) => space.owner_id === session?.user.id),
    [session?.user.id, spaces]
  );

  const load = useCallback(async () => {
    if (!accessToken) return;
    const [spaceResponse, requestResponse] = await Promise.all([
      apiRequest<KnowledgeBaseListResponse>("/knowledge-bases", { accessToken }),
      apiRequest<KnowledgeBaseRequestListResponse>("/knowledge-base-requests/mine", { accessToken })
    ]);
    setSpaces(spaceResponse.items);
    setRequests(requestResponse.items);
  }, [accessToken]);

  useEffect(() => {
    void load().catch((requestError: unknown) => {
      setError(isApiError(requestError) ? requestError.message : "Unable to load knowledge bases.");
    });
  }, [load]);

  function startConversation(space: KnowledgeBase) {
    window.sessionStorage.setItem("cura.selectedKnowledgeBaseId", space.id);
    router.push("/chat");
  }

  function chooseFiles(event: ChangeEvent<HTMLInputElement>) {
    setFiles(Array.from(event.target.files ?? []));
  }

  async function createRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!accessToken || !name.trim()) return;
    setWorking("create");
    setError(null);
    try {
      const created = await apiRequest<KnowledgeBaseRequestResponse>("/knowledge-base-requests", {
        method: "POST",
        accessToken,
        json: {
          name: name.trim(),
          description: description.trim(),
          requested_visibility: visibility,
          access_preferences: {}
        }
      });
      for (const file of files) {
        const formData = new FormData();
        formData.set("file", file);
        await apiRequest<KnowledgeBaseRequestResponse>(
          `/knowledge-base-requests/${created.request.id}/documents`,
          { method: "POST", accessToken, body: formData }
        );
      }
      setName("");
      setDescription("");
      setFiles([]);
      await load();
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to create the request.");
    } finally {
      setWorking(null);
    }
  }

  async function addRequestDocument(
    request: KnowledgeBaseRequest,
    event: ChangeEvent<HTMLInputElement>
  ) {
    const file = event.target.files?.[0];
    if (!accessToken || !file) return;
    setWorking(`upload-${request.id}`);
    setError(null);
    try {
      const formData = new FormData();
      formData.set("file", file);
      await apiRequest<KnowledgeBaseRequestResponse>(
        `/knowledge-base-requests/${request.id}/documents`,
        { method: "POST", accessToken, body: formData }
      );
      event.target.value = "";
      await load();
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to attach the document.");
    } finally {
      setWorking(null);
    }
  }

  async function submitRequest(request: KnowledgeBaseRequest) {
    if (!accessToken) return;
    setWorking(`submit-${request.id}`);
    setError(null);
    try {
      await apiRequest<KnowledgeBaseRequestResponse>(`/knowledge-base-requests/${request.id}/submit`, {
        method: "POST",
        accessToken
      });
      await load();
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to submit the request.");
    } finally {
      setWorking(null);
    }
  }

  function beginEditingRequest(request: KnowledgeBaseRequest) {
    setEditingRequestId(request.id);
    setEditName(request.name);
    setEditDescription(request.description);
    setEditVisibility(request.requested_visibility);
    setError(null);
  }

  async function saveRequestDetails(
    request: KnowledgeBaseRequest,
    event: FormEvent<HTMLFormElement>
  ) {
    event.preventDefault();
    if (!accessToken || !editName.trim()) return;
    setWorking(`edit-${request.id}`);
    setError(null);
    try {
      await apiRequest<KnowledgeBaseRequestResponse>(`/knowledge-base-requests/${request.id}`, {
        method: "PATCH",
        accessToken,
        json: {
          name: editName.trim(),
          description: editDescription.trim(),
          requested_visibility: editVisibility
        }
      });
      setEditingRequestId(null);
      await load();
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to update the request.");
    } finally {
      setWorking(null);
    }
  }

  const displayedSpaces = mode === "mine" ? ownedSpaces : spaces;
  const title =
    mode === "available"
      ? "Available knowledge bases"
      : mode === "mine"
        ? "My knowledge bases"
        : "Request a knowledge base";

  return (
    <div className="space-y-6">
      <section>
        <p className="text-sm font-semibold text-teal">Knowledge bases</p>
        <h1 className="mt-1 text-2xl font-bold text-ink">{title}</h1>
        <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-700">
          Spaces are selected before a new conversation begins. Your request attachments remain
          private and are never indexed until an authorized reviewer approves them.
        </p>
        <div
          role="tablist"
          aria-label="Knowledge base sections"
          className="mt-4 flex flex-wrap gap-1 rounded-lg border border-slate-200 bg-white p-1"
        >
          {portalTabs.map((tab) => {
            const selected = tab.mode === mode;
            return (
              <Link
                key={tab.mode}
                href={tab.href}
                role="tab"
                aria-selected={selected}
                className={cn(
                  "rounded-md px-3 py-1.5 text-sm font-medium",
                  selected ? "bg-teal text-white" : "text-slate-700 hover:bg-mist"
                )}
              >
                {tab.label}
              </Link>
            );
          })}
        </div>
      </section>

      {error ? <p role="alert" className="rounded-lg bg-red-50 p-4 text-sm text-red-800">{error}</p> : null}

      {mode === "requests" ? (
        <Card>
          <CardHeader>
            <p className="text-sm font-semibold text-teal">Private request</p>
            <h2 className="text-lg font-bold">Request a new knowledge base</h2>
          </CardHeader>
          <CardContent>
            <form className="grid gap-4 md:grid-cols-2" onSubmit={(event) => void createRequest(event)}>
              <label className="space-y-1.5 text-sm font-medium text-ink">
                Name
                <Input value={name} onChange={(event) => setName(event.target.value)} maxLength={200} required />
              </label>
              <label className="space-y-1.5 text-sm font-medium text-ink">
                Visibility
                <select
                  className="h-10 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
                  value={visibility}
                  onChange={(event) => setVisibility(event.target.value as KnowledgeBaseVisibility)}
                >
                  <option value="private">Private (only me)</option>
                  <option value="restricted">Restricted</option>
                </select>
              </label>
              <label className="space-y-1.5 text-sm font-medium text-ink md:col-span-2">
                Purpose and description
                <Textarea value={description} onChange={(event) => setDescription(event.target.value)} maxLength={4000} />
              </label>
              <label className="space-y-1.5 text-sm font-medium text-ink md:col-span-2">
                Initial documents (optional until submission)
                <Input
                  type="file"
                  multiple
                  onChange={chooseFiles}
                  accept=".pdf,.docx,.md,.markdown,.html,.htm,.txt"
                />
                {files.length > 0 ? <span className="block text-xs font-normal text-slate-600">{files.length} file{files.length === 1 ? "" : "s"} selected</span> : null}
              </label>
              <div className="md:col-span-2">
                <Button type="submit" disabled={working !== null || !name.trim()}>
                  <FileUp className="mr-2 h-4 w-4" aria-hidden="true" />
                  {working === "create" ? "Saving…" : "Save request draft"}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      ) : null}

      {mode !== "requests" ? (
        <div className="grid gap-4 md:grid-cols-2">
          {displayedSpaces.map((space) => (
            <Card key={space.id}>
              <CardHeader>
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <h2 className="text-lg font-bold">{space.name}</h2>
                    <p className="mt-1 text-sm text-slate-600">{space.description || "No description provided."}</p>
                  </div>
                  <StatusBadge tone={spaceTone(space.status)}>{space.status}</StatusBadge>
                </div>
              </CardHeader>
              <CardContent>
                <p className="text-xs text-slate-500">{space.visibility} · {space.ingestion_settings.chunk_size_tokens}-token chunks</p>
                <Button className="mt-4" onClick={() => startConversation(space)} disabled={space.status !== "published"}>
                  <MessageSquarePlus className="mr-2 h-4 w-4" aria-hidden="true" />
                  Start new conversation
                </Button>
              </CardContent>
            </Card>
          ))}
          {displayedSpaces.length === 0 ? <p className="text-sm text-slate-600">No approved spaces are available yet.</p> : null}
        </div>
      ) : (
        <Card>
          <CardHeader className="flex-row items-center justify-between">
            <div>
              <p className="text-sm font-semibold text-teal">My requests</p>
              <h2 className="text-lg font-bold">Approval and processing status</h2>
            </div>
            <Button variant="ghost" size="small" onClick={() => void load()} disabled={working !== null}>
              <RefreshCw className="mr-1 h-3.5 w-3.5" aria-hidden="true" /> Refresh
            </Button>
          </CardHeader>
          <CardContent className="space-y-3">
            {requests.map((request) => (
              <section key={request.id} className="rounded-lg border border-slate-200 p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  {editingRequestId === request.id ? (
                    <form className="w-full space-y-3" onSubmit={(event) => void saveRequestDetails(request, event)}>
                      <label className="block text-sm font-medium text-ink">
                        Name
                        <Input className="mt-1" value={editName} onChange={(event) => setEditName(event.target.value)} maxLength={200} required />
                      </label>
                      <label className="block text-sm font-medium text-ink">
                        Description or purpose
                        <Textarea className="mt-1" value={editDescription} onChange={(event) => setEditDescription(event.target.value)} maxLength={4000} />
                      </label>
                      <label className="block text-sm font-medium text-ink">
                        Visibility
                        <select className="mt-1 h-10 w-full rounded-md border border-slate-300 bg-white px-3 text-sm" value={editVisibility} onChange={(event) => setEditVisibility(event.target.value as KnowledgeBaseVisibility)}>
                          <option value="private">Private (only me)</option>
                          <option value="restricted">Restricted</option>
                        </select>
                      </label>
                      <div className="flex flex-wrap gap-2">
                        <Button type="submit" size="small" disabled={working !== null || !editName.trim()}>
                          {working === `edit-${request.id}` ? "Saving…" : "Save details"}
                        </Button>
                        <Button type="button" variant="ghost" size="small" onClick={() => setEditingRequestId(null)} disabled={working !== null}>
                          Cancel
                        </Button>
                      </div>
                    </form>
                  ) : (
                    <div>
                      <h3 className="font-semibold text-ink">{request.name}</h3>
                      <p className="mt-1 text-sm text-slate-600">{request.description || "No description provided."}</p>
                      {request.review_reason ? <p className="mt-2 text-sm text-amber-900">Reviewer feedback: {request.review_reason}</p> : null}
                      <p className="mt-2 text-xs text-slate-500">Updated {formatDateTime(request.updated_at)}</p>
                    </div>
                  )}
                  <StatusBadge tone={requestTone(request.state)}>{request.state.replaceAll("_", " ")}</StatusBadge>
                </div>
                {request.state === "draft" || request.state === "changes_requested" ? (
                  <div className="mt-3 flex flex-wrap items-center gap-3">
                    {editingRequestId !== request.id ? <Button size="small" variant="ghost" onClick={() => beginEditingRequest(request)} disabled={working !== null}>Edit details</Button> : null}
                    <label className="text-xs font-medium text-slate-700">
                      Add a document
                      <Input
                        className="mt-1 h-8 max-w-xs text-xs"
                        type="file"
                        onChange={(event) => void addRequestDocument(request, event)}
                        accept=".pdf,.docx,.md,.markdown,.html,.htm,.txt"
                        disabled={working !== null}
                      />
                    </label>
                    <Button size="small" onClick={() => void submitRequest(request)} disabled={working !== null}>
                      <Send className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                      {working === `submit-${request.id}` ? "Submitting…" : "Submit for review"}
                    </Button>
                  </div>
                ) : null}
              </section>
            ))}
            {requests.length === 0 ? <p className="text-sm text-slate-600">No requests yet.</p> : null}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
