"use client";

import { ChangeEvent, FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FileUp, History, MessageSquarePlus, RefreshCw, Send, Trash2 } from "lucide-react";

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
  KnowledgeBaseRequestDetail,
  KnowledgeBaseRequestListResponse,
  KnowledgeBaseRequestResponse,
  KnowledgeBaseVisibility
} from "@/lib/contracts/knowledge-bases";
import { cn } from "@/lib/utils";

type PortalMode = "available" | "mine" | "requests";

const portalTabs: Array<{ mode: PortalMode; href: string; label: string }> = [
  { mode: "available", href: "/knowledge-bases?filter=available", label: "Available" },
  { mode: "mine", href: "/knowledge-bases?filter=mine", label: "Mine" },
  { mode: "requests", href: "/knowledge-bases?filter=requests", label: "Requests" }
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

function requestStatusGuidance(state: KnowledgeBaseRequest["state"]): string {
  const guidance: Record<KnowledgeBaseRequest["state"], string> = {
    draft: "This draft is private. Add at least one document, then submit it for human review.",
    submitted: "Your request is waiting for a reviewer. Attachments are not indexed or used for chat.",
    under_review: "A reviewer is checking the request and its files. You cannot edit it until they respond.",
    changes_requested: "Review the feedback, update the details or files, then resubmit for review.",
    approved: "The request was approved and is waiting to enter processing. Refresh for the latest status.",
    processing: "Your approved files are being processed. This space stays unavailable until every file is ready.",
    ready: "Your private knowledge space is ready. You can open it in a new grounded conversation.",
    rejected: "This request was not approved. Review the feedback and create a revised request if appropriate.",
    processing_failed: "Processing did not finish. Your files remain unavailable; a staff member must investigate or retry it.",
    archived: "This request has been archived and is read-only. Create a new request if you still need a space."
  };
  return guidance[state];
}

function RequestDetail({
  detail,
  editable,
  working,
  onRemove
}: {
  detail: KnowledgeBaseRequestDetail | undefined;
  editable: boolean;
  working: string | null;
  onRemove: (documentId: string) => void;
}) {
  if (!detail) {
    return <p className="mt-3 text-sm text-ink-muted">Loading files and request history…</p>;
  }
  const activeDocuments = detail.documents.filter((document) => document.status !== "deleted");
  return (
    <div className="mt-4 grid gap-4 rounded-lg border border-line/20 bg-mist/45 p-4 lg:grid-cols-2">
      <section>
        <h4 className="text-sm font-semibold text-ink">Attached files</h4>
        <p className="mt-1 text-xs text-ink-muted">
          Files are private and unavailable to chat until the request is approved and processing succeeds.
        </p>
        <ul className="mt-3 space-y-2">
          {activeDocuments.map((document) => (
            <li key={document.id} className="rounded-md border border-line/20 bg-surface p-3 text-sm">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <p className="font-medium text-ink">{document.title}</p>
                  <p className="mt-0.5 text-xs text-ink-muted">{document.filename} · {document.mime_type}</p>
                  <p className="mt-1 text-xs text-ink-soft">{document.status.replaceAll("_", " ")}</p>
                  {document.failure_reason ? (
                    <p className="mt-1 text-xs text-[rgb(var(--danger-fg))]">{document.failure_reason}</p>
                  ) : null}
                </div>
                {editable ? (
                  <Button
                    size="small"
                    variant="ghost"
                    onClick={() => onRemove(document.id)}
                    disabled={working !== null}
                  >
                    <Trash2 className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                    {working === `remove-${document.id}` ? "Removing…" : "Remove"}
                  </Button>
                ) : null}
              </div>
            </li>
          ))}
          {activeDocuments.length === 0 ? (
            <li className="text-sm text-ink-muted">No active files are attached yet.</li>
          ) : null}
        </ul>
      </section>
      <section>
        <h4 className="text-sm font-semibold text-ink">Request history</h4>
        <ol className="mt-3 space-y-2">
          {detail.events.map((event) => (
            <li key={event.id} className="rounded-md border border-line/20 bg-surface p-3 text-xs text-ink-muted">
              <span className="font-medium text-ink">{event.new_state.replaceAll("_", " ")}</span>
              {event.reason ? ` · ${event.reason}` : ""}
              <span className="mt-1 block text-ink-soft">
                {event.actor_type.replaceAll("_", " ")} · {formatDateTime(event.created_at)}
              </span>
            </li>
          ))}
          {detail.events.length === 0 ? <li className="text-sm text-ink-muted">No history yet.</li> : null}
        </ol>
      </section>
    </div>
  );
}

export function KnowledgeBasePortal({ mode }: { mode: PortalMode }) {
  const { session } = useAuth();
  const router = useRouter();
  const [spaces, setSpaces] = useState<KnowledgeBase[]>([]);
  const [requests, setRequests] = useState<KnowledgeBaseRequest[]>([]);
  const [requestDetails, setRequestDetails] = useState<Record<string, KnowledgeBaseRequestDetail>>({});
  const [expandedRequestId, setExpandedRequestId] = useState<string | null>(null);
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
  const [notice, setNotice] = useState<string | null>(null);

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
    // The list response intentionally stays compact, but the request cards
    // need document state to avoid telling a user to add a file that was
    // already attached during draft creation.  Hydrate the bounded request
    // set so attachment counts and submit guidance remain truthful after a
    // refresh or a partial upload.
    const details = await Promise.all(
      requestResponse.items.map(async (request) => {
        try {
          const response = await apiRequest<KnowledgeBaseRequestResponse>(
            `/knowledge-base-requests/${request.id}`,
            { accessToken }
          );
          return [request.id, response.request] as const;
        } catch {
          return null;
        }
      })
    );
    setRequestDetails((current) => {
      const next = { ...current };
      for (const detail of details) {
        if (detail) next[detail[0]] = detail[1];
      }
      return next;
    });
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

  function startConversationById(knowledgeBaseId: string) {
    const space = spaces.find((candidate) => candidate.id === knowledgeBaseId);
    if (!space || space.status !== "published") {
      setError("This knowledge space is not currently available. Please refresh or contact support.");
      return;
    }
    startConversation(space);
  }

  function chooseFiles(event: ChangeEvent<HTMLInputElement>) {
    setFiles(Array.from(event.target.files ?? []));
  }

  async function createRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!accessToken || !name.trim()) return;
    setWorking("create");
    setError(null);
    setNotice(null);
    let requestId: string | null = null;
    const failedFiles: string[] = [];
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
      requestId = created.request.id;
      for (const file of files) {
        const formData = new FormData();
        formData.set("file", file);
        try {
          await apiRequest<KnowledgeBaseRequestResponse>(
            `/knowledge-base-requests/${created.request.id}/documents`,
            { method: "POST", accessToken, body: formData }
          );
        } catch {
          failedFiles.push(file.name);
        }
      }
      setName("");
      setDescription("");
      setFiles([]);
      await load();
      if (failedFiles.length > 0) {
        setError(
          `Your draft was saved, but ${failedFiles.join(", ")} could not be attached. Open the draft below to try those files again.`
        );
      } else {
        setNotice(
          requestId
            ? "Draft saved. Review its files below, then submit it when you are ready."
            : "Draft saved."
        );
      }
    } catch (requestError) {
      if (requestId) {
        await load().catch(() => undefined);
        setError("Your draft was saved. Some files could not be attached; open the draft below to recover.");
        return;
      }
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
    setNotice(null);
    try {
      const formData = new FormData();
      formData.set("file", file);
      await apiRequest<KnowledgeBaseRequestResponse>(
        `/knowledge-base-requests/${request.id}/documents`,
        { method: "POST", accessToken, body: formData }
      );
      event.target.value = "";
      await load();
      setNotice("Document attached to the draft.");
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
    setNotice(null);
    try {
      const detail = await loadRequestDetail(request.id);
      if (detail.documents.filter((document) => document.status !== "deleted").length === 0) {
        setError("Add at least one document before submitting this request for review.");
        return;
      }
      await apiRequest<KnowledgeBaseRequestResponse>(`/knowledge-base-requests/${request.id}/submit`, {
        method: "POST",
        accessToken
      });
      await load();
      setNotice("Request submitted for human review. Its attachments remain unavailable for chat until approval and processing finish.");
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
    setNotice(null);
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
      setNotice("Request details saved.");
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to update the request.");
    } finally {
      setWorking(null);
    }
  }

  async function loadRequestDetail(requestId: string): Promise<KnowledgeBaseRequestDetail> {
    if (!accessToken) {
      throw new Error("Sign in to view this request.");
    }
    const response = await apiRequest<KnowledgeBaseRequestResponse>(
      `/knowledge-base-requests/${requestId}`,
      { accessToken }
    );
    setRequestDetails((current) => ({ ...current, [requestId]: response.request }));
    return response.request;
  }

  async function toggleRequestDetails(request: KnowledgeBaseRequest) {
    if (expandedRequestId === request.id) {
      setExpandedRequestId(null);
      return;
    }
    setWorking(`details-${request.id}`);
    setError(null);
    try {
      await loadRequestDetail(request.id);
      setExpandedRequestId(request.id);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to load this request.");
    } finally {
      setWorking(null);
    }
  }

  async function removeRequestDocument(request: KnowledgeBaseRequest, documentId: string) {
    if (!accessToken || !window.confirm("Remove this document from the editable request?")) return;
    setWorking(`remove-${documentId}`);
    setError(null);
    setNotice(null);
    try {
      const response = await apiRequest<KnowledgeBaseRequestResponse>(
        `/knowledge-base-requests/${request.id}/documents/${documentId}`,
        { method: "DELETE", accessToken }
      );
      setRequestDetails((current) => ({ ...current, [request.id]: response.request }));
      await load();
      setNotice("Document removed. You can attach a replacement before resubmitting.");
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to remove the document.");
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
        <p className="cura-eyebrow">Knowledge bases</p>
        <h1 className="cura-title mt-2">{title}</h1>
        <p className="cura-lede mt-3">
          Spaces are selected before a new conversation begins. Your request attachments remain
          private and are never indexed until an authorized reviewer approves them.
        </p>
        <div
          role="tablist"
          aria-label="Knowledge base sections"
          className="cura-panel mt-5 flex flex-wrap gap-1 p-1.5"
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
                  "rounded-xl px-3.5 py-2 text-sm font-medium transition",
                  selected
                    ? "bg-teal text-white shadow-soft"
                    : "text-ink-muted hover:bg-teal-soft/70 hover:text-ink"
                )}
              >
                {tab.label}
              </Link>
            );
          })}
        </div>
      </section>

      {error ? <p role="alert" className="cura-alert-danger p-4 text-sm">{error}</p> : null}
      {notice ? <p role="status" className="cura-alert-success p-4 text-sm">{notice}</p> : null}

      {mode === "requests" ? (
        <Card>
          <CardHeader>
            <p className="cura-eyebrow">Private request</p>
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
                  className="cura-field"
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
                {files.length > 0 ? <span className="block text-xs font-normal text-ink-muted">{files.length} file{files.length === 1 ? "" : "s"} selected</span> : null}
                {files.length > 0 ? <span className="block text-xs font-normal text-ink-soft">{files.map((file) => file.name).join(", ")}</span> : null}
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
                    <p className="mt-1 text-sm text-ink-muted">{space.description || "No description provided."}</p>
                  </div>
                  <StatusBadge tone={spaceTone(space.status)}>{space.status}</StatusBadge>
                </div>
              </CardHeader>
              <CardContent>
                <p className="text-xs text-ink-soft">{space.visibility} · {space.ingestion_settings.chunk_size_tokens}-token chunks</p>
                <Button className="mt-4" onClick={() => startConversation(space)} disabled={space.status !== "published"}>
                  <MessageSquarePlus className="mr-2 h-4 w-4" aria-hidden="true" />
                  Start new conversation
                </Button>
              </CardContent>
            </Card>
          ))}
          {displayedSpaces.length === 0 ? <p className="text-sm text-ink-muted">No approved spaces are available yet.</p> : null}
        </div>
      ) : (
        <Card>
          <CardHeader className="flex-row items-center justify-between">
            <div>
              <p className="cura-eyebrow">My requests</p>
              <h2 className="text-lg font-bold">Approval and processing status</h2>
            </div>
            <Button variant="ghost" size="small" onClick={() => void load()} disabled={working !== null}>
              <RefreshCw className="mr-1 h-3.5 w-3.5" aria-hidden="true" /> Refresh
            </Button>
          </CardHeader>
          <CardContent className="space-y-3">
            {requests.map((request) => (
              <section key={request.id} className="rounded-lg border border-line/20 p-4">
                {(() => {
                  const activeDocumentCount =
                    requestDetails[request.id]?.documents.filter((document) => document.status !== "deleted").length ?? 0;
                  const guidance =
                    request.state === "draft" && activeDocumentCount > 0
                      ? `${activeDocumentCount} document${activeDocumentCount === 1 ? " is" : "s are"} attached. Review the files, then submit for human review.`
                      : requestStatusGuidance(request.state);
                  return (
                    <div>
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
                        <select className="cura-field" value={editVisibility} onChange={(event) => setEditVisibility(event.target.value as KnowledgeBaseVisibility)}>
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
                      <p className="mt-1 text-sm text-ink-muted">{request.description || "No description provided."}</p>
                      {request.review_reason ? <p className="mt-2 text-sm text-[rgb(var(--warning-fg))]">Reviewer feedback: {request.review_reason}</p> : null}
                      <p className="mt-2 max-w-3xl text-sm text-ink-muted">{guidance}</p>
                      <p className="mt-2 text-xs text-ink-soft">Updated {formatDateTime(request.updated_at)}</p>
                    </div>
                  )}
                  <StatusBadge tone={requestTone(request.state)}>{request.state.replaceAll("_", " ")}</StatusBadge>
                </div>
                {request.state === "draft" || request.state === "changes_requested" ? (
                  <div className="mt-3 flex flex-wrap items-center gap-3">
                    {editingRequestId !== request.id ? <Button size="small" variant="ghost" onClick={() => beginEditingRequest(request)} disabled={working !== null}>Edit details</Button> : null}
                    <label className="text-xs font-medium text-ink-muted">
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
                <div className="mt-3 flex flex-wrap gap-2">
                  <Button
                    size="small"
                    variant="ghost"
                    onClick={() => void toggleRequestDetails(request)}
                    disabled={working !== null}
                  >
                    <History className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                    {expandedRequestId === request.id ? "Hide files and history" : working === `details-${request.id}` ? "Loading…" : "View files and history"}
                  </Button>
                  {request.state === "ready" && request.knowledge_base_id ? (
                    <Button size="small" onClick={() => startConversationById(request.knowledge_base_id!)} disabled={working !== null}>
                      <MessageSquarePlus className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                      Open knowledge space
                    </Button>
                  ) : null}
                </div>
                {expandedRequestId === request.id ? (
                  <RequestDetail
                    detail={requestDetails[request.id]}
                    editable={request.state === "draft" || request.state === "changes_requested"}
                    working={working}
                    onRemove={(documentId) => void removeRequestDocument(request, documentId)}
                  />
                ) : null}
                    </div>
                  );
                })()}
              </section>
            ))}
            {requests.length === 0 ? <p className="text-sm text-ink-muted">No requests yet.</p> : null}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
