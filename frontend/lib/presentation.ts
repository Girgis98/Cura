import type {
  ConversationState,
  EvidenceLabel,
  MessageResponseKind
} from "@/lib/contracts/conversations";
import type { IsoDateTime } from "@/lib/contracts/common";

const dateTimeFormatter = new Intl.DateTimeFormat("en", {
  dateStyle: "medium",
  timeStyle: "short"
});

export function formatDateTime(value: IsoDateTime | null | undefined): string {
  if (!value) {
    return "Not available";
  }

  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Not available" : dateTimeFormatter.format(date);
}

export function titleize(value: string): string {
  return value.replaceAll("_", " ");
}

export function conversationStateLabel(state: ConversationState): string {
  const labels: Record<ConversationState, string> = {
    AI_ACTIVE: "AI assistant active",
    ESCALATION_REQUESTED: "Escalation requested",
    HUMAN_QUEUED: "Representative requested",
    HUMAN_ACTIVE: "Representative active",
    RETURN_TO_AI_REQUESTED: "Returning to AI",
    CLOSED: "Conversation closed"
  };
  return labels[state];
}

export function evidenceLabelText(label: EvidenceLabel | null): string | null {
  if (!label) {
    return null;
  }
  return `${label[0].toUpperCase()}${label.slice(1)} evidence`;
}

export function responseKindLabel(kind: MessageResponseKind | null): string | null {
  if (!kind) {
    return null;
  }
  const labels: Record<MessageResponseKind, string> = {
    provider_not_configured: "Setup required",
    provider_unavailable: "Provider unavailable",
    safety_refusal: "Safety review",
    insufficient_evidence: "Insufficient evidence",
    topic_rejection: "Out of scope"
  };
  return labels[kind];
}

export function isSystemBlockResponse(kind: MessageResponseKind | null | undefined): boolean {
  return (
    kind === "provider_not_configured" ||
    kind === "provider_unavailable" ||
    kind === "safety_refusal" ||
    kind === "insufficient_evidence" ||
    kind === "topic_rejection"
  );
}
