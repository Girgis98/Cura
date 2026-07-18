import type { IsoDateTime } from "@/lib/contracts/common";

export interface AuditEvent {
  id: string;
  actor_id: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  request_id: string | null;
  trace_id: string | null;
  metadata: Record<string, unknown>;
  created_at: IsoDateTime;
}

export interface AuditEventListResponse {
  items: AuditEvent[];
}
