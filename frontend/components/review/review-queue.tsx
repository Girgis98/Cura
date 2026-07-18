"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { Check, FileSearch, RefreshCw, RotateCcw, X } from "lucide-react";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { StatusBadge } from "@/components/ui/status-badge";
import { Textarea } from "@/components/ui/textarea";
import { apiRequest, isApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/presentation";
import type {
  KnowledgeBaseRequest,
  KnowledgeBaseRequestDetail,
  KnowledgeBaseRequestListResponse,
  KnowledgeBaseRequestResponse,
  KnowledgeBaseReviewCapabilities,
  PendingRequestDocument,
  PendingRequestDocumentPreview
} from "@/lib/types";

function tone(state: KnowledgeBaseRequest["state"]): "positive" | "warning" | "danger" | "info" | "neutral" {
  if (state === "ready") return "positive";
  if (state === "processing_failed") return "danger";
  if (state === "submitted" || state === "under_review" || state === "processing") return "info";
  return "warning";
}

function formatValidationLabel(key: string): string {
  return key
    .replaceAll("_", " ")
    .replace(/([a-z])([A-Z])/g, "$1 $2")
    .replace(/^\w/, (char) => char.toUpperCase());
}

function formatValidationValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number" || typeof value === "string") return String(value);
  if (Array.isArray(value)) {
    return value.length === 0
      ? "None"
      : value.map((item) => (typeof item === "string" ? item : JSON.stringify(item))).join(", ");
  }
  return JSON.stringify(value);
}

export function ReviewQueue() {
  const { session } = useAuth();
  const [requests, setRequests] = useState<KnowledgeBaseRequest[]>([]);
  const [selected, setSelected] = useState<KnowledgeBaseRequestDetail | null>(null);
  const [preview, setPreview] = useState<PendingRequestDocumentPreview | null>(null);
  const [canApprove, setCanApprove] = useState(false);
  const [canRetryProcessing, setCanRetryProcessing] = useState(false);
  const [reason, setReason] = useState("");
  const [working, setWorking] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const accessToken = session?.accessToken;

  const loadQueue = useCallback(async () => {
    if (!accessToken) return;
    const response = await apiRequest<KnowledgeBaseRequestListResponse>("/knowledge-base-requests/review-queue", { accessToken });
    setRequests(response.items);
  }, [accessToken]);

  const loadCapabilities = useCallback(async () => {
    if (!accessToken) return;
    const response = await apiRequest<KnowledgeBaseReviewCapabilities>(
      "/knowledge-base-requests/review-capabilities",
      { accessToken }
    );
    setCanApprove(response.can_approve);
    setCanRetryProcessing(response.can_retry_processing);
  }, [accessToken]);

  useEffect(() => {
    void loadQueue().catch((requestError: unknown) => {
      setError(isApiError(requestError) ? requestError.message : "Unable to load the review queue.");
    });
    void loadCapabilities().catch((requestError: unknown) => {
      setError(isApiError(requestError) ? requestError.message : "Unable to load review permissions.");
    });
  }, [loadCapabilities, loadQueue]);

  async function openRequest(request: KnowledgeBaseRequest) {
    if (!accessToken) return;
    setWorking(`open-${request.id}`);
    setError(null);
    try {
      const response = await apiRequest<KnowledgeBaseRequestResponse>(`/knowledge-base-requests/${request.id}`, { accessToken });
      setSelected(response.request);
      setPreview(null);
      setReason("");
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to load the request.");
    } finally {
      setWorking(null);
    }
  }

  async function previewDocument(document: PendingRequestDocument) {
    if (!accessToken || !selected) return;
    setWorking(`preview-${document.id}`);
    setError(null);
    try {
      const response = await apiRequest<PendingRequestDocumentPreview>(
        `/knowledge-base-requests/${selected.id}/documents/${document.id}/preview`,
        { accessToken }
      );
      setPreview(response);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to render the document preview.");
    } finally {
      setWorking(null);
    }
  }

  async function startReview() {
    if (!accessToken || !selected) return;
    setWorking("start");
    setError(null);
    try {
      const response = await apiRequest<KnowledgeBaseRequestResponse>(
        `/knowledge-base-requests/${selected.id}/review/start`,
        { method: "POST", accessToken }
      );
      setSelected(response.request);
      await loadQueue();
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to start review.");
    } finally {
      setWorking(null);
    }
  }

  async function decide(action: "approve" | "reject" | "request-changes", event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    if (!accessToken || !selected) return;
    setWorking(action);
    setError(null);
    try {
      const response = await apiRequest<KnowledgeBaseRequestResponse>(
        `/knowledge-base-requests/${selected.id}/review/${action}`,
        {
          method: "POST",
          accessToken,
          ...(action === "approve" ? {} : { json: { reason: reason.trim() } })
        }
      );
      setSelected(response.request);
      setReason("");
      await loadQueue();
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to record the review decision.");
    } finally {
      setWorking(null);
    }
  }

  async function retryProcessing() {
    if (!accessToken || !selected) return;
    setWorking("retry-processing");
    setError(null);
    try {
      const response = await apiRequest<KnowledgeBaseRequestResponse>(
        `/knowledge-base-requests/${selected.id}/retry-processing`,
        { method: "POST", accessToken }
      );
      setSelected(response.request);
      await loadQueue();
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to retry processing.");
    } finally {
      setWorking(null);
    }
  }

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="cura-eyebrow">Moderation</p>
          <h1 className="cura-title mt-2">Knowledge-base review queue</h1>
          <p className="cura-lede mt-3">Reviewers validate pending files before approval can create an indexable space.</p>
        </div>
        <Button variant="secondary" onClick={() => void loadQueue()} disabled={working !== null}>
          <RefreshCw className="mr-2 h-4 w-4" aria-hidden="true" /> Refresh queue
        </Button>
      </section>
      {error ? <p role="alert" className="cura-alert-danger p-4 text-sm">{error}</p> : null}
      <div className="grid gap-6 xl:grid-cols-[20rem_minmax(0,1fr)]">
        <Card>
          <CardHeader><h2 className="text-lg font-bold">Submissions</h2></CardHeader>
          <CardContent className="space-y-2">
            {requests.map((request) => (
              <button key={request.id} type="button" onClick={() => void openRequest(request)} className="w-full rounded-lg border border-line/20 p-3 text-left hover:bg-mist">
                <div className="flex items-center justify-between gap-2"><span className="font-semibold">{request.name}</span><StatusBadge tone={tone(request.state)}>{request.state.replaceAll("_", " ")}</StatusBadge></div>
                <p className="mt-1 text-xs text-ink-soft">Updated {formatDateTime(request.updated_at)}</p>
              </button>
            ))}
            {requests.length === 0 ? <p className="text-sm text-ink-muted">No active submissions.</p> : null}
          </CardContent>
        </Card>
        <Card>
          <CardHeader><h2 className="text-lg font-bold">{selected ? selected.name : "Select a submission"}</h2></CardHeader>
          <CardContent className="space-y-5">
            {selected ? <>
              <p className="text-sm leading-6 text-ink-muted">{selected.description || "No description provided."}</p>
              <section>
                <h3 className="text-sm font-semibold">Pending files</h3>
                <div className="mt-2 space-y-2">
                  {selected.documents.map((document) => (
                    <div key={document.id} className="rounded-md border border-line/20 p-3 text-sm">
                      <p className="font-medium">{document.title}</p>
                      <p className="text-xs text-ink-muted">
                        {document.filename} · {document.mime_type} · risk score {document.injection_risk_score}
                      </p>
                      {document.failure_reason ? <p className="mt-1 text-xs text-[rgb(var(--danger-fg))]">{document.failure_reason}</p> : null}
                      <Button
                        className="mt-2"
                        size="small"
                        variant="ghost"
                        onClick={() => void previewDocument(document)}
                        disabled={working !== null}
                      >
                        <FileSearch className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                        {working === `preview-${document.id}` ? "Rendering…" : "Preview extracted text"}
                      </Button>
                    </div>
                  ))}
                </div>
                {preview ? (
                  <details className="mt-3 rounded-md border border-line/20 bg-mist p-3" open>
                    <summary className="cursor-pointer text-sm font-semibold">
                      {preview.document.filename} · {preview.page_count} page{preview.page_count === 1 ? "" : "s"}
                    </summary>
                    <p className="mt-2 text-xs text-ink-muted">
                      {preview.parser_name}{preview.parser_version ? ` ${preview.parser_version}` : ""} · first 20,000 characters
                    </p>
                    <pre className="mt-3 max-h-80 overflow-auto whitespace-pre-wrap rounded bg-surface p-3 text-xs leading-5 text-ink">
                      {preview.extracted_text || "The parser did not extract readable text."}
                    </pre>
                  </details>
                ) : null}
              </section>
              <section>
                <h3 className="text-sm font-semibold">Automated validation</h3>
                {Object.keys(selected.validation).length === 0 ? (
                  <p className="mt-2 text-sm text-ink-muted">No validation results yet.</p>
                ) : (
                  <ul className="mt-2 divide-y divide-line/10 rounded-md border border-line/20">
                    {Object.entries(selected.validation).map(([key, value]) => (
                      <li
                        key={key}
                        className="flex flex-wrap items-baseline justify-between gap-2 px-3 py-2 text-sm"
                      >
                        <span className="font-medium text-ink">{formatValidationLabel(key)}</span>
                        <span className="text-ink-muted">{formatValidationValue(value)}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
              {selected.state === "submitted" ? <Button onClick={() => void startReview()} disabled={working !== null}><FileSearch className="mr-2 h-4 w-4" aria-hidden="true" />{working === "start" ? "Checking files…" : "Start review and validate files"}</Button> : null}
              {selected.state === "under_review" ? <>
                {canApprove ? (
                  <Button onClick={() => void decide("approve")} disabled={working !== null}><Check className="mr-2 h-4 w-4" aria-hidden="true" />{working === "approve" ? "Approving…" : "Approve and queue indexing"}</Button>
                ) : (
                  <p className="rounded-lg border border-line/20 bg-mist px-3 py-2 text-sm text-ink-muted">
                    This role can validate, request changes, or reject. Approval requires an administrator or moderator under the current governance policy.
                  </p>
                )}
                <form className="space-y-3 rounded-lg border border-line/20 p-4" onSubmit={(event) => void decide("request-changes", event)}><label className="block text-sm font-semibold">Feedback or rejection reason</label><Textarea value={reason} onChange={(event) => setReason(event.target.value)} required maxLength={2000} /><div className="flex gap-2"><Button type="submit" variant="secondary" disabled={working !== null || !reason.trim()}>Request changes</Button><Button type="button" variant="ghost" onClick={() => void decide("reject")} disabled={working !== null || !reason.trim()}><X className="mr-1 h-3.5 w-3.5" aria-hidden="true" />Reject</Button></div></form>
              </> : null}
              {selected.state === "processing_failed" ? (
                canRetryProcessing ? (
                  <section className="rounded-lg border border-[rgb(var(--danger-fg))]/20 bg-[rgb(var(--danger-bg))]/30 p-4">
                    <h3 className="text-sm font-semibold text-ink">Processing failed</h3>
                    <p className="mt-1 text-sm text-ink-muted">
                      Review the document failure above before retrying. Retrying requeues only failed approved files and keeps the request unavailable to patients until all files are ready.
                    </p>
                    <Button className="mt-3" onClick={() => void retryProcessing()} disabled={working !== null}>
                      <RotateCcw className="mr-2 h-4 w-4" aria-hidden="true" />
                      {working === "retry-processing" ? "Retrying…" : "Retry processing"}
                    </Button>
                  </section>
                ) : (
                  <p className="rounded-lg border border-line/20 bg-mist px-3 py-2 text-sm text-ink-muted">
                    Processing failed. An administrator or moderator must investigate and retry the approved files.
                  </p>
                )
              ) : null}
              <section><h3 className="text-sm font-semibold">Review history</h3><ol className="mt-2 space-y-2">{selected.events.map((item) => <li key={item.id} className="text-xs text-ink-muted"><span className="font-medium">{item.actor_type}</span> → {item.new_state.replaceAll("_", " ")} · {formatDateTime(item.created_at)}{item.reason ? ` · ${item.reason}` : ""}</li>)}</ol></section>
            </> : <p className="text-sm text-ink-muted">Choose a submission to inspect its metadata, validation results, and state history.</p>}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
