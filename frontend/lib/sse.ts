import { apiFetch, type ApiRequestOptions } from "@/lib/api";

export interface ServerSentEvent {
  event: string;
  data: string;
  id: string | null;
  retry: number | null;
}

export class SseProtocolError extends Error {
  constructor(message = "The service returned an invalid streaming response.") {
    super(message);
    this.name = "SseProtocolError";
  }
}

function parseEvent(frame: string): ServerSentEvent | null {
  let event = "message";
  let id: string | null = null;
  let retry: number | null = null;
  const data: string[] = [];

  for (const line of frame.split(/\r?\n/)) {
    if (!line || line.startsWith(":")) {
      continue;
    }

    const separatorIndex = line.indexOf(":");
    const field = separatorIndex === -1 ? line : line.slice(0, separatorIndex);
    const value = separatorIndex === -1 ? "" : line.slice(separatorIndex + 1).replace(/^ /, "");

    if (field === "event") {
      event = value;
    } else if (field === "data") {
      data.push(value);
    } else if (field === "id") {
      id = value;
    } else if (field === "retry" && /^\d+$/.test(value)) {
      retry = Number(value);
    }
  }

  if (data.length === 0) {
    return null;
  }

  return { event, data: data.join("\n"), id, retry };
}

function takeCompleteFrames(buffer: string): { frames: string[]; remainder: string } {
  const frames = buffer.split(/\r?\n\r?\n/);
  return {
    frames: frames.slice(0, -1),
    remainder: frames.at(-1) ?? ""
  };
}

/**
 * Opens an authenticated, one-shot SSE response. The caller controls cancellation
 * through the request signal; this helper deliberately does not reconnect because
 * chat message POSTs are not safe to repeat automatically.
 */
export async function* streamSse(
  path: string,
  options: ApiRequestOptions
): AsyncGenerator<ServerSentEvent, void, undefined> {
  const headers = new Headers(options.headers);
  headers.set("Accept", "text/event-stream");

  const response = await apiFetch(path, { ...options, headers });
  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("text/event-stream")) {
    throw new SseProtocolError();
  }
  if (!response.body) {
    throw new SseProtocolError();
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        break;
      }

      buffer += decoder.decode(value, { stream: true });
      const { frames, remainder } = takeCompleteFrames(buffer);
      buffer = remainder;

      for (const frame of frames) {
        const event = parseEvent(frame);
        if (event) {
          yield event;
        }
      }
    }

    buffer += decoder.decode();
    if (buffer) {
      const event = parseEvent(buffer);
      if (event) {
        yield event;
      }
    }
  } finally {
    reader.releaseLock();
  }
}

export function parseSseJson<T>(event: ServerSentEvent): T {
  try {
    return JSON.parse(event.data) as T;
  } catch {
    throw new SseProtocolError();
  }
}
