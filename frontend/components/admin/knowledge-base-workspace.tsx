"use client";

import { ChangeEvent, FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { FolderPlus, RefreshCw, Search, Trash2, Unlink, Upload, UserMinus, UserPlus, XCircle } from "lucide-react";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { StatusBadge } from "@/components/ui/status-badge";
import { Textarea } from "@/components/ui/textarea";
import { apiRequest, isApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/presentation";
import type {
  DocumentListResponse,
  DocumentPreview,
  DocumentResponse,
  KnowledgeBase,
  KnowledgeBaseListResponse,
  KnowledgeBaseMembership,
  KnowledgeBaseMembershipListResponse,
  KnowledgeBaseResponse,
  KnowledgeDocument,
  RetrievalTestResponse,
  SpaceIngestionSettings,
  KnowledgeBaseVisibility
} from "@/lib/contracts/knowledge-bases";
import { cn } from "@/lib/utils";

function statusTone(status: KnowledgeDocument["status"]): "positive" | "warning" | "danger" | "neutral" {
  if (status === "ready") {
    return "positive";
  }
  if (status === "failed") {
    return "danger";
  }
  if (status === "queued" || status === "processing") {
    return "warning";
  }
  return "neutral";
}

function scoreLabel(score: number | null): string {
  return score === null ? "—" : score.toFixed(4);
}

export function KnowledgeBaseWorkspace() {
  const { session } = useAuth();
  const [documents, setDocuments] = useState<KnowledgeDocument[]>([]);
  const [spaces, setSpaces] = useState<KnowledgeBase[]>([]);
  const [selectedKnowledgeBaseId, setSelectedKnowledgeBaseId] = useState("");
  const [newSpaceName, setNewSpaceName] = useState("");
  const [newSpaceDescription, setNewSpaceDescription] = useState("");
  const [newSpaceVisibility, setNewSpaceVisibility] = useState<KnowledgeBaseVisibility>("restricted");
  const [spaceName, setSpaceName] = useState("");
  const [spaceDescription, setSpaceDescription] = useState("");
  const [spaceVisibility, setSpaceVisibility] = useState<KnowledgeBaseVisibility>("restricted");
  const [chunkWindowTokens, setChunkWindowTokens] = useState("400");
  const [chunkOverlapPercent, setChunkOverlapPercent] = useState("15");
  const [minimumChunkTokens, setMinimumChunkTokens] = useState("40");
  const [selectedDocument, setSelectedDocument] = useState<KnowledgeDocument | null>(null);
  const [memberships, setMemberships] = useState<KnowledgeBaseMembership[]>([]);
  const [membershipEmail, setMembershipEmail] = useState("");
  const [preview, setPreview] = useState<DocumentPreview | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [collection, setCollection] = useState("default");
  const [language, setLanguage] = useState("");
  const [uploadTarget, setUploadTarget] = useState<"selected_space" | "library">("selected_space");
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<RetrievalTestResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [working, setWorking] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const accessToken = session?.accessToken;
  const selectedSpace = spaces.find((space) => space.id === selectedKnowledgeBaseId) ?? null;
  const scopedDocuments = useMemo(
    () => documents.filter((document) => document.knowledge_base_id === selectedKnowledgeBaseId),
    [documents, selectedKnowledgeBaseId]
  );
  const libraryDocuments = useMemo(
    () => documents.filter((document) => document.knowledge_base_id === null),
    [documents]
  );
  const assignedElsewhereDocuments = useMemo(
    () => documents.filter(
      (document) => document.knowledge_base_id !== null && document.knowledge_base_id !== selectedKnowledgeBaseId
    ),
    [documents, selectedKnowledgeBaseId]
  );
  const hasActiveIngestion = useMemo(
    () => documents.some((document) => document.status === "queued" || document.status === "processing"),
    [documents]
  );

  const effectiveOverlapTokens = useMemo(() => {
    const window = Number(chunkWindowTokens);
    const percent = Number(chunkOverlapPercent);
    return Number.isFinite(window) && Number.isFinite(percent)
      ? Math.round((window * percent) / 100)
      : 0;
  }, [chunkOverlapPercent, chunkWindowTokens]);

  const loadDocuments = useCallback(async () => {
    if (!accessToken) {
      return;
    }
    const response = await apiRequest<DocumentListResponse>("/documents", { accessToken });
    setDocuments(response.items);
    setSelectedDocument((current) =>
      current ? response.items.find((document) => document.id === current.id) ?? null : current
    );
  }, [accessToken]);

  const loadSpaces = useCallback(async () => {
    if (!accessToken) return;
    const response = await apiRequest<KnowledgeBaseListResponse>("/knowledge-bases", { accessToken });
    setSpaces(response.items);
    setSelectedKnowledgeBaseId((current) => current || response.items[0]?.id || "");
  }, [accessToken]);

  const loadMemberships = useCallback(async () => {
    if (!accessToken || !selectedKnowledgeBaseId) {
      setMemberships([]);
      return;
    }
    const response = await apiRequest<KnowledgeBaseMembershipListResponse>(
      `/knowledge-bases/${selectedKnowledgeBaseId}/memberships`,
      { accessToken }
    );
    setMemberships(response.items);
  }, [accessToken, selectedKnowledgeBaseId]);

  useEffect(() => {
    if (!accessToken) {
      return;
    }
    setLoading(true);
    void Promise.all([loadDocuments(), loadSpaces()])
      .catch((requestError: unknown) => {
        setError(isApiError(requestError) ? requestError.message : "Unable to load documents.");
      })
      .finally(() => setLoading(false));
  }, [accessToken, loadDocuments, loadSpaces]);

  useEffect(() => {
    if (!hasActiveIngestion) {
      return;
    }
    const intervalId = window.setInterval(() => {
      void loadDocuments().catch(() => undefined);
    }, 3_000);
    return () => window.clearInterval(intervalId);
  }, [hasActiveIngestion, loadDocuments]);

  useEffect(() => {
    if (!selectedSpace) return;
    const settings = selectedSpace.ingestion_settings;
    setSpaceName(selectedSpace.name);
    setSpaceDescription(selectedSpace.description);
    setSpaceVisibility(selectedSpace.visibility);
    setChunkWindowTokens(String(settings.chunk_size_tokens));
    setChunkOverlapPercent(
      String(Math.round((settings.chunk_overlap_tokens / settings.chunk_size_tokens) * 100))
    );
    setMinimumChunkTokens(String(settings.minimum_chunk_tokens));
  }, [selectedSpace]);

  useEffect(() => {
    void loadMemberships().catch((requestError: unknown) => {
      setError(isApiError(requestError) ? requestError.message : "Unable to load space members.");
    });
  }, [loadMemberships]);

  function requestedIngestionSettings(): SpaceIngestionSettings | null {
    const chunkSize = Number(chunkWindowTokens);
    const overlapPercent = Number(chunkOverlapPercent);
    const minimumChunk = Number(minimumChunkTokens);
    const overlapTokens = Math.round((chunkSize * overlapPercent) / 100);
    if (
      !Number.isInteger(chunkSize) ||
      chunkSize < 100 ||
      chunkSize > 1_600 ||
      !Number.isFinite(overlapPercent) ||
      overlapPercent < 0 ||
      !Number.isInteger(minimumChunk) ||
      minimumChunk < 20 ||
      minimumChunk > 400 ||
      overlapTokens < 0 ||
      overlapTokens > 400 ||
      overlapTokens >= chunkSize
    ) {
      setError(
        "Use a 100–1,600 token window, a 20–400 token minimum, and an overlap below both the window and 400 tokens."
      );
      return null;
    }
    return {
      chunk_size_tokens: chunkSize,
      chunk_overlap_tokens: overlapTokens,
      minimum_chunk_tokens: minimumChunk
    };
  }

  async function selectDocument(document: KnowledgeDocument) {
    if (!accessToken) {
      return;
    }
    setSelectedDocument(document);
    setPreview(null);
    setError(null);
    try {
      const response = await apiRequest<DocumentPreview>(`/documents/${document.id}/preview`, { accessToken });
      setPreview(response);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to load the document preview.");
    }
  }

  function chooseFile(event: ChangeEvent<HTMLInputElement>) {
    setFile(event.target.files?.[0] ?? null);
  }

  async function uploadDocument(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || !accessToken) {
      setError("Choose a document before uploading.");
      return;
    }

    setWorking("upload");
    setError(null);
    const formData = new FormData();
    formData.set("file", file);
    if (uploadTarget === "selected_space" && !selectedKnowledgeBaseId) {
      setError("Create or select a knowledge-base space before uploading documents.");
      setWorking(null);
      return;
    }
    if (uploadTarget === "selected_space") {
      formData.set("knowledge_base_id", selectedKnowledgeBaseId);
    }
    formData.set("title", title);
    formData.set("collection", collection || "default");
    if (language.trim()) {
      formData.set("language", language.trim());
    }

    try {
      const response = await apiRequest<DocumentResponse>("/documents", {
        method: "POST",
        accessToken,
        body: formData
      });
      setDocuments((current) => [response.document, ...current]);
      setFile(null);
      setTitle("");
      setLanguage("");
      await selectDocument(response.document);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to upload the document.");
    } finally {
      setWorking(null);
    }
  }

  async function updateDocumentAssignment(document: KnowledgeDocument, action: "assign" | "unassign") {
    if (!accessToken || !selectedKnowledgeBaseId) return;
    if (action === "unassign" && !window.confirm(`Remove ${document.title} from ${selectedSpace?.name ?? "this space"}?`)) {
      return;
    }
    setWorking(`${action}-${document.id}`);
    setError(null);
    try {
      const response = await apiRequest<DocumentResponse>(`/documents/${document.id}/${action}`, {
        method: "POST",
        accessToken,
        json: { knowledge_base_id: selectedKnowledgeBaseId }
      });
      setDocuments((current) => current.map((item) => item.id === response.document.id ? response.document : item));
      setSelectedDocument((current) => current?.id === response.document.id ? response.document : current);
      if (selectedDocument?.id === response.document.id) setPreview(null);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : `Unable to ${action} the document.`);
    } finally {
      setWorking(null);
    }
  }

  async function updateDocument(document: KnowledgeDocument, action: "reindex" | "disable") {
    if (!accessToken) {
      return;
    }
    setWorking(`${action}-${document.id}`);
    setError(null);
    try {
      const response = await apiRequest<DocumentResponse>(`/documents/${document.id}/${action}`, {
        method: "POST",
        accessToken
      });
      setDocuments((current) =>
        current.map((item) => (item.id === response.document.id ? response.document : item))
      );
      setSelectedDocument((current) =>
        current?.id === response.document.id ? response.document : current
      );
      if (action === "reindex") {
        setPreview(null);
      }
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to update the document.");
    } finally {
      setWorking(null);
    }
  }

  async function deleteDocument(document: KnowledgeDocument) {
    if (!accessToken || !window.confirm(`Delete ${document.title}? This cannot be undone.`)) {
      return;
    }
    setWorking(`delete-${document.id}`);
    setError(null);
    try {
      await apiRequest<void>(`/documents/${document.id}`, { method: "DELETE", accessToken });
      setDocuments((current) => current.filter((item) => item.id !== document.id));
      if (selectedDocument?.id === document.id) {
        setSelectedDocument(null);
        setPreview(null);
      }
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to delete the document.");
    } finally {
      setWorking(null);
    }
  }

  async function testRetrieval(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!accessToken || !query.trim()) {
      return;
    }
    setWorking("retrieval");
    setError(null);
    try {
      const response = await apiRequest<RetrievalTestResponse>("/retrieval/test", {
        method: "POST",
        accessToken,
        json: { knowledge_base_id: selectedKnowledgeBaseId, query: query.trim(), top_k: 5 }
      });
      setResults(response);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to test retrieval.");
    } finally {
      setWorking(null);
    }
  }

  async function createSpace(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!accessToken || !newSpaceName.trim()) return;
    const ingestionSettings = requestedIngestionSettings();
    if (!ingestionSettings) return;
    setWorking("create-space");
    setError(null);
    try {
      const response = await apiRequest<KnowledgeBaseResponse>("/knowledge-bases", {
        method: "POST",
        accessToken,
        json: {
          name: newSpaceName.trim(),
          description: newSpaceDescription.trim(),
          visibility: newSpaceVisibility,
          access_rules: {},
          ingestion_settings: ingestionSettings
        }
      });
      setSpaces((current) => [...current, response.knowledge_base].sort((a, b) => a.name.localeCompare(b.name)));
      setSelectedKnowledgeBaseId(response.knowledge_base.id);
      setNewSpaceName("");
      setNewSpaceDescription("");
      setNewSpaceVisibility("restricted");
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to create the knowledge base.");
    } finally {
      setWorking(null);
    }
  }

  async function saveIngestionSettings(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!accessToken || !selectedSpace) return;
    const ingestionSettings = requestedIngestionSettings();
    if (!ingestionSettings) return;
    setWorking("ingestion-settings");
    setError(null);
    try {
      const response = await apiRequest<KnowledgeBaseResponse>(
        `/knowledge-bases/${selectedSpace.id}`,
        {
          method: "PATCH",
          accessToken,
          json: { ingestion_settings: ingestionSettings }
        }
      );
      setSpaces((current) =>
        current.map((space) =>
          space.id === response.knowledge_base.id ? response.knowledge_base : space
        )
      );
    } catch (requestError) {
      setError(
        isApiError(requestError)
          ? requestError.message
          : "Unable to save the ingestion settings."
      );
    } finally {
      setWorking(null);
    }
  }

  async function saveSpaceDetails(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!accessToken || !selectedSpace || !spaceName.trim()) return;
    setWorking("space-details");
    setError(null);
    try {
      const response = await apiRequest<KnowledgeBaseResponse>(`/knowledge-bases/${selectedSpace.id}`, {
        method: "PATCH",
        accessToken,
        json: {
          name: spaceName.trim(),
          description: spaceDescription.trim(),
          visibility: spaceVisibility
        }
      });
      setSpaces((current) => current.map((space) => space.id === response.knowledge_base.id ? response.knowledge_base : space));
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to save space details.");
    } finally {
      setWorking(null);
    }
  }

  async function publishSpace() {
    if (!accessToken || !selectedSpace) return;
    setWorking("publish-space");
    setError(null);
    try {
      const response = await apiRequest<KnowledgeBaseResponse>(`/knowledge-bases/${selectedSpace.id}/publish`, {
        method: "POST",
        accessToken
      });
      setSpaces((current) => current.map((space) => space.id === response.knowledge_base.id ? response.knowledge_base : space));
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to publish the knowledge base.");
    } finally {
      setWorking(null);
    }
  }

  async function archiveSpace() {
    if (!accessToken || !selectedSpace || !window.confirm(`Archive ${selectedSpace.name}? It will no longer be available to patients.`)) return;
    setWorking("archive-space");
    setError(null);
    try {
      const response = await apiRequest<KnowledgeBaseResponse>(`/knowledge-bases/${selectedSpace.id}/archive`, {
        method: "POST",
        accessToken
      });
      setSpaces((current) => current.map((space) => space.id === response.knowledge_base.id ? response.knowledge_base : space));
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to archive the knowledge base.");
    } finally {
      setWorking(null);
    }
  }

  async function grantMember(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!accessToken || !selectedSpace || !membershipEmail.trim()) return;
    setWorking("grant-member");
    setError(null);
    try {
      await apiRequest<void>(`/knowledge-bases/${selectedSpace.id}/memberships`, {
        method: "POST",
        accessToken,
        json: { email: membershipEmail.trim() }
      });
      setMembershipEmail("");
      await loadMemberships();
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to grant access.");
    } finally {
      setWorking(null);
    }
  }

  async function revokeMember(membership: KnowledgeBaseMembership) {
    if (!accessToken || !selectedSpace || !window.confirm(`Remove ${membership.email} from this space?`)) return;
    setWorking(`revoke-member-${membership.id}`);
    setError(null);
    try {
      await apiRequest<void>(`/knowledge-bases/${selectedSpace.id}/memberships/${membership.id}`, {
        method: "DELETE",
        accessToken
      });
      setMemberships((current) => current.filter((item) => item.id !== membership.id));
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to revoke access.");
    } finally {
      setWorking(null);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <p className="cura-eyebrow">Knowledge base administration</p>
        <h1 className="cura-title mt-2">Private document ingestion</h1>
        <p className="cura-lede mt-3">
          Upload supported private documents, inspect provenance-preserving chunks, and test retrieval before using material in patient conversations.
        </p>
      </div>

      {error ? (
        <p role="alert" className="cura-alert-danger p-4 text-sm">
          {error}
        </p>
      ) : null}

      <Card>
        <CardHeader>
          <p className="cura-eyebrow">Knowledge-base space</p>
          <h2 className="text-lg font-bold">Create, prepare, and publish a space</h2>
        </CardHeader>
        <CardContent className="grid gap-5 lg:grid-cols-2">
          <form className="grid gap-3 sm:grid-cols-2" onSubmit={(event) => void createSpace(event)}>
            <label className="text-sm font-medium text-ink">Space name<Input value={newSpaceName} onChange={(event) => setNewSpaceName(event.target.value)} maxLength={200} required /></label>
            <label className="text-sm font-medium text-ink">Description<Input value={newSpaceDescription} onChange={(event) => setNewSpaceDescription(event.target.value)} maxLength={4000} /></label>
            <label className="text-sm font-medium text-ink">Visibility<select className="cura-field" value={newSpaceVisibility} onChange={(event) => setNewSpaceVisibility(event.target.value as KnowledgeBaseVisibility)}><option value="restricted">Restricted (explicit members)</option><option value="public">Public (all signed-in patients)</option><option value="private">Private (creating staff owner)</option></select></label>
            <fieldset className="grid gap-3 rounded-lg border border-line/20 p-3 sm:col-span-2 sm:grid-cols-3">
              <legend className="px-1 text-sm font-semibold text-ink">Initial chunking</legend>
              <label className="text-sm font-medium text-ink">
                Window (tokens)
                <Input type="number" min={100} max={1600} value={chunkWindowTokens} onChange={(event) => setChunkWindowTokens(event.target.value)} required />
              </label>
              <label className="text-sm font-medium text-ink">
                Overlap (% of window)
                <Input type="number" min={0} max={100} step={1} value={chunkOverlapPercent} onChange={(event) => setChunkOverlapPercent(event.target.value)} required />
              </label>
              <label className="text-sm font-medium text-ink">
                Minimum chunk (tokens)
                <Input type="number" min={20} max={400} value={minimumChunkTokens} onChange={(event) => setMinimumChunkTokens(event.target.value)} required />
              </label>
              <p className="text-xs leading-5 text-ink-muted sm:col-span-3">
                Current effective overlap: {effectiveOverlapTokens} tokens. The backend caps overlap at 400 tokens and requires it to stay below the window.
              </p>
            </fieldset>
            <div className="sm:col-span-2"><Button type="submit" disabled={working !== null}>Create draft space</Button></div>
          </form>
          <div className="space-y-3">
            <label className="block text-sm font-medium text-ink">Selected space<select className="cura-field mt-1" value={selectedKnowledgeBaseId} onChange={(event) => setSelectedKnowledgeBaseId(event.target.value)}><option value="">Choose a space</option>{spaces.map((space) => <option key={space.id} value={space.id}>{space.name} · {space.status}</option>)}</select></label>
            {selectedSpace ? <div className="flex flex-wrap items-center gap-3"><StatusBadge tone={selectedSpace.status === "published" ? "positive" : selectedSpace.status === "processing" ? "warning" : "neutral"}>{selectedSpace.status}</StatusBadge><Button type="button" variant="secondary" onClick={() => void publishSpace()} disabled={working !== null || selectedSpace.status === "published" || selectedSpace.status === "archived"}>Publish when documents are ready</Button><Button type="button" variant="ghost" onClick={() => void archiveSpace()} disabled={working !== null || selectedSpace.status === "archived"}>Archive space</Button></div> : null}
            {selectedSpace ? (
              <form className="space-y-3 rounded-lg border border-line/20 p-3" onSubmit={(event) => void saveSpaceDetails(event)}>
                <div>
                  <p className="text-sm font-semibold text-ink">Space details and visibility</p>
                  <p className="mt-1 text-xs leading-5 text-ink-muted">Restricted access is enforced through explicit member grants below. Provider and model configuration remains a system-wide runtime setting.</p>
                </div>
                <label className="block text-sm font-medium text-ink">Name<Input value={spaceName} onChange={(event) => setSpaceName(event.target.value)} maxLength={200} required disabled={working !== null || selectedSpace.status === "archived"} /></label>
                <label className="block text-sm font-medium text-ink">Description<Textarea value={spaceDescription} onChange={(event) => setSpaceDescription(event.target.value)} maxLength={4000} disabled={working !== null || selectedSpace.status === "archived"} /></label>
                <label className="block text-sm font-medium text-ink">Visibility<select className="cura-field" value={spaceVisibility} onChange={(event) => setSpaceVisibility(event.target.value as KnowledgeBaseVisibility)} disabled={working !== null || selectedSpace.status === "archived"}><option value="restricted">Restricted (explicit members)</option><option value="public">Public (all signed-in patients)</option><option value="private">Private (space owner)</option></select></label>
                <Button type="submit" size="small" disabled={working !== null || !spaceName.trim() || selectedSpace.status === "archived"}>{working === "space-details" ? "Saving…" : "Save space details"}</Button>
              </form>
            ) : null}
            {selectedSpace ? (
              <form className="space-y-3 rounded-lg border border-line/20 p-3" onSubmit={(event) => void saveIngestionSettings(event)}>
                <div>
                  <p className="text-sm font-semibold text-ink">Space ingestion settings</p>
                  <p className="mt-1 text-xs leading-5 text-ink-muted">
                    These settings apply to future uploads. Preserve citation history by uploading a new document version when changing the chunk layout of existing ready material.
                  </p>
                </div>
                <label className="block text-sm font-medium text-ink">
                  Chunk window (tokens)
                  <Input type="number" min={100} max={1600} value={chunkWindowTokens} onChange={(event) => setChunkWindowTokens(event.target.value)} required />
                </label>
                <label className="block text-sm font-medium text-ink">
                  Chunk overlap (% of window)
                  <Input type="number" min={0} max={100} step={1} value={chunkOverlapPercent} onChange={(event) => setChunkOverlapPercent(event.target.value)} required />
                </label>
                <label className="block text-sm font-medium text-ink">
                  Minimum chunk (tokens)
                  <Input type="number" min={20} max={400} value={minimumChunkTokens} onChange={(event) => setMinimumChunkTokens(event.target.value)} required />
                </label>
                <p className="text-xs text-ink-muted">Effective overlap: {effectiveOverlapTokens} tokens.</p>
                <Button type="submit" size="small" disabled={working !== null}>
                  {working === "ingestion-settings" ? "Saving…" : "Save ingestion settings"}
                </Button>
              </form>
            ) : null}
            {selectedSpace && selectedSpace.visibility !== "public" ? (
              <section className="space-y-3 rounded-lg border border-line/20 p-3">
                <div>
                  <p className="text-sm font-semibold text-ink">Authorized members</p>
                  <p className="mt-1 text-xs leading-5 text-ink-muted">
                    Restricted spaces are visible only to their owner and these explicit members. Private spaces remain available to their owner; grants are useful when staff policy permits shared access.
                  </p>
                </div>
                <form className="flex flex-wrap gap-2" onSubmit={(event) => void grantMember(event)}>
                  <Input
                    aria-label="Member email"
                    type="email"
                    value={membershipEmail}
                    onChange={(event) => setMembershipEmail(event.target.value)}
                    placeholder="member@example.com"
                    maxLength={320}
                    required
                    disabled={working !== null}
                  />
                  <Button type="submit" size="small" disabled={working !== null || !membershipEmail.trim()}>
                    <UserPlus className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                    {working === "grant-member" ? "Granting…" : "Grant access"}
                  </Button>
                </form>
                <ul className="space-y-2">
                  {memberships.map((membership) => (
                    <li key={membership.id} className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-mist px-3 py-2 text-sm">
                      <span><span className="font-medium text-ink">{membership.display_name}</span><span className="ml-1 text-ink-muted">{membership.email}</span></span>
                      <Button size="small" variant="ghost" onClick={() => void revokeMember(membership)} disabled={working !== null}>
                        <UserMinus className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                        {working === `revoke-member-${membership.id}` ? "Removing…" : "Remove"}
                      </Button>
                    </li>
                  ))}
                  {memberships.length === 0 ? <li className="text-sm text-ink-muted">No explicit members yet.</li> : null}
                </ul>
              </section>
            ) : null}
          </div>
        </CardContent>
      </Card>

      <div className="grid gap-6 xl:grid-cols-[22rem_minmax(0,1fr)]">
        <div className="space-y-6">
          <Card>
            <CardHeader>
              <p className="cura-eyebrow">Upload</p>
              <h2 className="text-lg font-bold">Add a source document</h2>
            </CardHeader>
            <CardContent>
              <form className="space-y-4" onSubmit={(event) => void uploadDocument(event)}>
                <label className="block space-y-1.5 text-sm font-medium text-ink">
                  Add to
                  <select className="cura-field" value={uploadTarget} onChange={(event) => setUploadTarget(event.target.value as "selected_space" | "library")} disabled={working !== null}>
                    <option value="selected_space">Selected space{selectedSpace ? ` · ${selectedSpace.name}` : ""}</option>
                    <option value="library">Ingested document library (unassigned)</option>
                  </select>
                  <span className="block text-xs font-normal leading-5 text-ink-muted">Library uploads are ingested and can be assigned to a space after they reach Ready.</span>
                </label>
                <label className="block space-y-1.5 text-sm font-medium text-ink">
                  File
                  <Input
                    type="file"
                    accept=".pdf,.docx,.md,.markdown,.html,.htm,.txt,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain,text/markdown,text/html"
                    onChange={chooseFile}
                    required
                  />
                </label>
                <label className="block space-y-1.5 text-sm font-medium text-ink">
                  Display title (optional)
                  <Input value={title} onChange={(event) => setTitle(event.target.value)} maxLength={500} />
                </label>
                <label className="block space-y-1.5 text-sm font-medium text-ink">
                  Collection
                  <Input value={collection} onChange={(event) => setCollection(event.target.value)} maxLength={120} required />
                </label>
                <label className="block space-y-1.5 text-sm font-medium text-ink">
                  Language (optional)
                  <Input value={language} onChange={(event) => setLanguage(event.target.value)} maxLength={32} placeholder="en" />
                </label>
                <Button type="submit" className="w-full" disabled={working !== null || (uploadTarget === "selected_space" && (!selectedKnowledgeBaseId || selectedSpace?.status === "archived"))}>
                  <Upload className="mr-2 h-4 w-4" aria-hidden="true" />
                  {working === "upload" ? "Uploading…" : uploadTarget === "library" ? "Ingest into library" : "Upload to selected space"}
                </Button>
              </form>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <p className="cura-eyebrow">Retrieval test</p>
              <h2 className="text-lg font-bold">Inspect ranked evidence</h2>
            </CardHeader>
            <CardContent>
              <form className="space-y-3" onSubmit={(event) => void testRetrieval(event)}>
                <Textarea value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Ask a known question about the documents…" />
                <Button type="submit" className="w-full" disabled={working !== null || !query.trim() || !selectedKnowledgeBaseId || selectedSpace?.status === "archived"}>
                  <Search className="mr-2 h-4 w-4" aria-hidden="true" />
                  Test retrieval
                </Button>
              </form>
            </CardContent>
          </Card>
          {results ? (
            <Card>
              <CardHeader>
                <p className="cura-eyebrow">Retrieval diagnostics</p>
                <h2 className="text-lg font-bold">Dense + exact search pipeline</h2>
                <p className="mt-1 text-xs leading-5 text-ink-muted">Index {results.index_version ?? "not available"}. Scores are provider/database diagnostics, not confidence.</p>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="grid gap-2 sm:grid-cols-2">
                  <div className="rounded-lg border border-line/20 p-3 text-xs"><p className="font-semibold text-ink">Semantic (dense)</p><p className="mt-1 text-ink-muted">{results.dense.enabled ? `${results.dense.returned_count} candidates` : "Disabled"} · top {results.dense.top_k ?? "—"}</p><p className="mt-1 text-ink-soft">{results.dense.provider ?? "—"}{results.dense.model ? ` · ${results.dense.model}` : ""}</p>{results.dense.skipped_reason ? <p className="mt-1 text-[rgb(var(--danger-fg))]">{results.dense.skipped_reason}</p> : null}</div>
                  <div className="rounded-lg border border-line/20 p-3 text-xs"><p className="font-semibold text-ink">Exact / lexical</p><p className="mt-1 text-ink-muted">{results.lexical.returned_count} candidates · top {results.lexical.top_k ?? "—"}</p><p className="mt-1 text-ink-soft">PostgreSQL full-text search</p></div>
                  <div className="rounded-lg border border-line/20 p-3 text-xs"><p className="font-semibold text-ink">RRF fusion</p><p className="mt-1 text-ink-muted">{results.fusion.candidate_count} inputs → {results.fusion.returned_count} deduplicated</p><p className="mt-1 text-ink-soft">Reciprocal rank fusion (k=60)</p></div>
                  <div className="rounded-lg border border-line/20 p-3 text-xs"><p className="font-semibold text-ink">Cross-encoder reranking</p><p className="mt-1 text-ink-muted">{results.reranking.enabled ? `${results.reranking.returned_count} ranked` : "Skipped"}</p><p className="mt-1 text-ink-soft">{results.reranking.provider ?? "Optional stage"}{results.reranking.model ? ` · ${results.reranking.model}` : ""}</p>{results.reranking.skipped_reason ? <p className="mt-1 text-ink-muted">{results.reranking.skipped_reason}</p> : null}</div>
                </div>
                {results.items.length === 0 ? <p className="text-sm text-ink-muted">No matching chunks were found.</p> : null}
                {results.items.map((result) => (
                  <article key={result.chunk_id} className="rounded-lg border border-line/20 p-4 text-sm">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <p className="font-semibold text-ink">#{result.rank} {result.document_title}</p>
                      <p className="text-xs text-ink-soft">Version {result.document_version}{result.page_number ? ` · page ${result.page_number}` : ""}{result.section_title ? ` · ${result.section_title}` : ""}</p>
                    </div>
                    <div className="mt-3 grid gap-2 text-xs text-ink-muted sm:grid-cols-2">
                      <p><span className="font-semibold text-ink">Dense:</span> rank {result.dense_rank ?? "—"} · score {scoreLabel(result.dense_score)}</p>
                      <p><span className="font-semibold text-ink">Exact:</span> rank {result.lexical_rank ?? "—"} · score {scoreLabel(result.lexical_score)}</p>
                      <p><span className="font-semibold text-ink">Fusion:</span> RRF score {scoreLabel(result.fusion_score)}</p>
                      <p><span className="font-semibold text-ink">Reranker:</span> rank {result.reranker_rank ?? "—"} · score {scoreLabel(result.reranker_score)}</p>
                    </div>
                    <p className="mt-2 leading-6 text-ink-muted">{result.excerpt}</p>
                  </article>
                ))}
              </CardContent>
            </Card>
          ) : null}
        </div>

        <div className="space-y-6">
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="cura-eyebrow">Assigned documents</p>
                  <h2 className="text-lg font-bold">{selectedSpace ? `${selectedSpace.name} sources` : "Select a space"}</h2>
                </div>
                {hasActiveIngestion ? <StatusBadge tone="warning">Polling active jobs</StatusBadge> : null}
              </div>
            </CardHeader>
            <CardContent className="overflow-x-auto">
              {loading ? <p className="text-sm text-ink-muted">Loading documents…</p> : null}
              {!loading && scopedDocuments.length === 0 ? (
                <p className="text-sm leading-6 text-ink-muted">No documents are assigned to this space. Add a Ready document from the ingested library below or upload directly here.</p>
              ) : null}
              {scopedDocuments.length > 0 ? (
                <table className="min-w-full text-left text-sm">
                  <thead className="border-b border-line/20 text-xs uppercase tracking-wide text-ink-soft">
                    <tr>
                      <th className="px-2 py-3 font-semibold">Document</th>
                      <th className="px-2 py-3 font-semibold">Status</th>
                      <th className="px-2 py-3 font-semibold">Provenance</th>
                      <th className="px-2 py-3 font-semibold">Indexed</th>
                      <th className="px-2 py-3 font-semibold">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {scopedDocuments.map((document) => (
                      <tr
                        key={document.id}
                        className={cn(
                          "border-b border-line/10 align-top",
                          selectedDocument?.id === document.id ? "bg-teal/5" : ""
                        )}
                      >
                        <td className="px-2 py-3">
                          <button type="button" onClick={() => void selectDocument(document)} className="text-left focus:outline-none focus:ring-2 focus:ring-teal">
                            <p className="font-semibold text-ink">{document.title}</p>
                            <p className="mt-1 text-xs text-ink-soft">{document.filename} · version {document.version}</p>
                            <p className="mt-1 text-xs text-ink-soft">Checksum {document.checksum.slice(0, 12)}…</p>
                          </button>
                        </td>
                        <td className="px-2 py-3">
                          <StatusBadge tone={statusTone(document.status)}>{document.status}</StatusBadge>
                          {document.failure_reason ? <p className="mt-2 max-w-48 text-xs leading-5 text-[rgb(var(--danger-fg))]">{document.failure_reason}</p> : null}
                        </td>
                        <td className="px-2 py-3 text-xs leading-5 text-ink-muted">
                          <p>{document.page_count ?? "—"} pages · {document.chunk_count ?? "—"} chunks</p>
                          <p>{document.parser_name ?? "Parser pending"}</p>
                          <p>Index {document.embedding_index_version ?? "—"}</p>
                        </td>
                        <td className="px-2 py-3 text-xs text-ink-muted">{formatDateTime(document.indexed_at)}</td>
                        <td className="px-2 py-3">
                          <div className="flex flex-wrap gap-2">
                            <Button type="button" size="small" variant="secondary" onClick={() => void updateDocument(document, "reindex")} disabled={working !== null || document.status === "disabled"}>
                              <RefreshCw className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                              Reindex
                            </Button>
                            <Button type="button" size="small" variant="ghost" onClick={() => void updateDocument(document, "disable")} disabled={working !== null || document.status === "disabled"}>
                              <XCircle className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                              Disable
                            </Button>
                            <Button type="button" size="small" variant="ghost" onClick={() => void updateDocumentAssignment(document, "unassign")} disabled={working !== null || selectedSpace?.status === "archived"}>
                              <Unlink className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                              {working === `unassign-${document.id}` ? "Removing…" : "Remove from space"}
                            </Button>
                            <Button type="button" size="small" variant="ghost" onClick={() => void deleteDocument(document)} disabled={working !== null}>
                              <Trash2 className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                              Delete
                            </Button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : null}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="cura-eyebrow">Ingested library</p>
                  <h2 className="text-lg font-bold">Unassigned ingested sources</h2>
                </div>
                <StatusBadge tone="neutral">{libraryDocuments.length} unassigned</StatusBadge>
              </div>
              <p className="mt-2 text-sm leading-6 text-ink-muted">These documents are stored and indexed but are excluded from patient retrieval until assigned to a published space. A document has one active space assignment at a time; assignment reuses its existing chunks, so reindex after changing space-specific chunk settings.</p>
            </CardHeader>
            <CardContent className="overflow-x-auto">
              {libraryDocuments.length === 0 ? <p className="text-sm text-ink-muted">No unassigned documents. Use “Ingested document library” when uploading a source.</p> : null}
              {libraryDocuments.length > 0 ? (
                <table className="min-w-full text-left text-sm">
                  <thead className="border-b border-line/20 text-xs uppercase tracking-wide text-ink-soft">
                    <tr><th className="px-2 py-3 font-semibold">Document</th><th className="px-2 py-3 font-semibold">Status</th><th className="px-2 py-3 font-semibold">Provenance</th><th className="px-2 py-3 font-semibold">Action</th></tr>
                  </thead>
                  <tbody>
                    {libraryDocuments.map((document) => (
                      <tr key={document.id} className={cn("border-b border-line/10 align-top", selectedDocument?.id === document.id ? "bg-teal/5" : "")}>
                        <td className="px-2 py-3"><button type="button" onClick={() => void selectDocument(document)} className="text-left focus:outline-none focus:ring-2 focus:ring-teal"><p className="font-semibold text-ink">{document.title}</p><p className="mt-1 text-xs text-ink-soft">{document.filename} · version {document.version}</p></button></td>
                        <td className="px-2 py-3"><StatusBadge tone={statusTone(document.status)}>{document.status}</StatusBadge>{document.failure_reason ? <p className="mt-2 max-w-48 text-xs leading-5 text-[rgb(var(--danger-fg))]">{document.failure_reason}</p> : null}</td>
                        <td className="px-2 py-3 text-xs leading-5 text-ink-muted"><p>{document.page_count ?? "—"} pages · {document.chunk_count ?? "—"} chunks</p><p>{document.parser_name ?? "Parser pending"}</p></td>
                        <td className="px-2 py-3"><Button type="button" size="small" variant="secondary" onClick={() => void updateDocumentAssignment(document, "assign")} disabled={working !== null || document.status !== "ready" || !selectedKnowledgeBaseId || selectedSpace?.status === "archived"}><FolderPlus className="mr-1 h-3.5 w-3.5" aria-hidden="true" />{working === `assign-${document.id}` ? "Adding…" : "Add to selected space"}</Button>{document.status !== "ready" ? <p className="mt-1 text-xs text-ink-muted">Available after ingestion is Ready.</p> : null}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : null}
            </CardContent>
          </Card>

          {assignedElsewhereDocuments.length > 0 ? (
            <Card>
              <CardHeader><p className="cura-eyebrow">Assigned elsewhere</p><h2 className="text-lg font-bold">Documents in other spaces</h2><p className="mt-2 text-sm leading-6 text-ink-muted">Remove a document from its current space before assigning it here.</p></CardHeader>
              <CardContent><ul className="space-y-2">{assignedElsewhereDocuments.map((document) => <li key={document.id} className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-mist px-3 py-2 text-sm"><span><span className="font-medium text-ink">{document.title}</span><span className="ml-2 text-xs text-ink-muted">{spaces.find((space) => space.id === document.knowledge_base_id)?.name ?? "Unknown space"}</span></span><StatusBadge tone={statusTone(document.status)}>{document.status}</StatusBadge></li>)}</ul></CardContent>
            </Card>
          ) : null}

          {selectedDocument ? (
            <Card>
              <CardHeader>
                <p className="cura-eyebrow">Document detail</p>
                <h2 className="text-lg font-bold">{selectedDocument.title}</h2>
              </CardHeader>
              <CardContent className="space-y-5">
                {!preview ? <p className="text-sm text-ink-muted">Loading extracted text and chunk previews…</p> : null}
                {preview ? (
                  <>
                    <details>
                      <summary className="cursor-pointer text-sm font-semibold text-ink">Extracted text preview</summary>
                      <pre className="mt-3 max-h-72 overflow-auto whitespace-pre-wrap rounded-lg bg-mist p-4 text-xs leading-5 text-ink-muted">{preview.extracted_text || "No extracted text is available yet."}</pre>
                    </details>
                    <section>
                      <h3 className="text-sm font-semibold text-ink">Chunk previews</h3>
                      <div className="mt-3 space-y-3">
                        {preview.chunks.map((chunk) => (
                          <article key={chunk.id} className="rounded-lg border border-line/20 p-3 text-sm">
                            <p className="font-semibold text-ink">
                              Chunk {chunk.chunk_index}
                              {chunk.page_number ? ` · page ${chunk.page_number}` : ""}
                              {chunk.section_title ? ` · ${chunk.section_title}` : ""}
                            </p>
                            <p className="mt-1 text-xs text-ink-soft">{chunk.token_count} tokens</p>
                            <p className="mt-2 whitespace-pre-wrap leading-6 text-ink-muted">{chunk.content}</p>
                          </article>
                        ))}
                      </div>
                    </section>
                  </>
                ) : null}
              </CardContent>
            </Card>
          ) : null}

        </div>
      </div>
    </div>
  );
}
