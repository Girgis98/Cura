"use client";

import { useCallback, useEffect, useState } from "react";
import { RefreshCw, Search, ShieldCheck } from "lucide-react";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { apiRequest, isApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/presentation";
import type { AuditEvent, AuditEventListResponse } from "@/lib/contracts/audit";

export function AuditWorkspace() {
  const { session } = useAuth();
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [resourceId, setResourceId] = useState("");
  const [resourceType, setResourceType] = useState("");
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const accessToken = session?.accessToken;

  const load = useCallback(async () => {
    if (!accessToken) return;
    setWorking(true);
    setError(null);
    try {
      const params = new URLSearchParams({ limit: "100" });
      if (resourceId.trim()) params.set("resource_id", resourceId.trim());
      if (resourceType.trim()) params.set("resource_type", resourceType.trim());
      const response = await apiRequest<AuditEventListResponse>(`/audit-events?${params.toString()}`, { accessToken });
      setEvents(response.items);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to load audit history.");
    } finally {
      setWorking(false);
    }
  }, [accessToken, resourceId, resourceType]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="cura-eyebrow">Administration</p>
          <h1 className="cura-title mt-2">Audit history</h1>
          <p className="cura-lede mt-3">
            Review redacted operational events. This view never exposes raw patient messages, documents, or provider credentials.
          </p>
        </div>
        <Button variant="secondary" onClick={() => void load()} disabled={working}>
          <RefreshCw className="mr-2 h-4 w-4" aria-hidden="true" /> Refresh
        </Button>
      </section>
      <Card>
        <CardHeader><h2 className="text-lg font-bold">Filter events</h2></CardHeader>
        <CardContent className="flex flex-wrap items-end gap-3">
          <label className="grid min-w-48 flex-1 gap-1 text-sm font-medium text-ink">
            Resource type
            <Input value={resourceType} onChange={(event) => setResourceType(event.target.value)} placeholder="knowledge_base_request" maxLength={120} />
          </label>
          <label className="grid min-w-48 flex-1 gap-1 text-sm font-medium text-ink">
            Resource ID
            <Input value={resourceId} onChange={(event) => setResourceId(event.target.value)} placeholder="Optional exact ID" maxLength={36} />
          </label>
          <Button onClick={() => void load()} disabled={working}>
            <Search className="mr-2 h-4 w-4" aria-hidden="true" /> Apply filters
          </Button>
        </CardContent>
      </Card>
      {error ? <p role="alert" className="cura-alert-danger p-4 text-sm">{error}</p> : null}
      <Card>
        <CardHeader><h2 className="text-lg font-bold">Events</h2></CardHeader>
        <CardContent className="space-y-3">
          {events.map((event) => (
            <article key={event.id} className="rounded-lg border border-line/20 p-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="font-semibold text-ink">{event.action}</p>
                  <p className="mt-1 text-sm text-ink-muted">
                    {event.resource_type}{event.resource_id ? ` · ${event.resource_id}` : ""}
                  </p>
                </div>
                <p className="text-xs text-ink-soft">{formatDateTime(event.created_at)}</p>
              </div>
              <p className="mt-2 text-xs text-ink-soft">Actor {event.actor_id ?? "system"}{event.trace_id ? ` · Trace ${event.trace_id}` : ""}</p>
              {Object.keys(event.metadata).length > 0 ? (
                <pre className="mt-3 overflow-auto rounded bg-mist p-3 text-xs text-ink-muted">{JSON.stringify(event.metadata, null, 2)}</pre>
              ) : null}
            </article>
          ))}
          {!working && events.length === 0 ? (
            <div className="rounded-lg border border-line/20 bg-mist p-6 text-center text-sm text-ink-muted">
              <ShieldCheck className="mx-auto mb-2 h-5 w-5 text-teal" aria-hidden="true" />
              No matching redacted audit events.
            </div>
          ) : null}
          {working ? <p className="text-sm text-ink-muted">Loading audit history…</p> : null}
        </CardContent>
      </Card>
    </div>
  );
}
