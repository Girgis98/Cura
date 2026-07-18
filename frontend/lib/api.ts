import type { LoginResult } from "@/lib/contracts/auth";

const configuredApiBaseUrl =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";
const apiBaseUrl = configuredApiBaseUrl.replace(/\/$/, "");

/**
 * Browser-only signal consumed by AuthProvider. Keeping this at the API
 * boundary means an expired token is cleared regardless of which workspace
 * made the request, rather than only when chat happens to call /auth/me.
 */
export const AUTH_SESSION_INVALID_EVENT = "cura.auth.invalid";

export type ApiErrorCode =
  | "BAD_REQUEST"
  | "UNAUTHORIZED"
  | "FORBIDDEN"
  | "NOT_FOUND"
  | "CONFLICT"
  | "RATE_LIMITED"
  | "SERVICE_UNAVAILABLE"
  | "NETWORK_ERROR"
  | "UNEXPECTED_RESPONSE";

export class ApiError extends Error {
  readonly status: number | null;
  readonly code: ApiErrorCode | string;
  readonly requestId: string | null;
  readonly retryable: boolean;

  constructor({
    message,
    status,
    code,
    requestId,
    retryable
  }: {
    message: string;
    status: number | null;
    code: ApiErrorCode | string;
    requestId: string | null;
    retryable: boolean;
  }) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.retryable = retryable;
  }
}

export interface ApiRequestOptions extends Omit<RequestInit, "body" | "headers"> {
  accessToken?: string | null;
  body?: BodyInit | null;
  headers?: HeadersInit;
  json?: unknown;
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}

export function isAbortError(error: unknown): boolean {
  return error instanceof Error && error.name === "AbortError";
}

export function buildApiUrl(path: string): string {
  if (!path.startsWith("/")) {
    throw new TypeError("API paths must start with '/'.");
  }
  return `${apiBaseUrl}${path}`;
}

function apiErrorCodeForStatus(status: number): ApiErrorCode {
  if (status === 400 || status === 422) {
    return "BAD_REQUEST";
  }
  if (status === 401) {
    return "UNAUTHORIZED";
  }
  if (status === 403) {
    return "FORBIDDEN";
  }
  if (status === 404) {
    return "NOT_FOUND";
  }
  if (status === 409) {
    return "CONFLICT";
  }
  if (status === 429) {
    return "RATE_LIMITED";
  }
  if (status >= 500) {
    return "SERVICE_UNAVAILABLE";
  }
  return "UNEXPECTED_RESPONSE";
}

function safeMessageForStatus(status: number): string {
  if (status === 400 || status === 422) {
    return "The request could not be processed. Please review the information and try again.";
  }
  if (status === 401) {
    return "Your session has expired. Please sign in again.";
  }
  if (status === 403) {
    return "You do not have permission to perform this action.";
  }
  if (status === 404) {
    return "The requested resource is unavailable.";
  }
  if (status === 409) {
    return "This item changed before the action could be completed. Please refresh and try again.";
  }
  if (status === 429) {
    return "The service is busy. Please wait a moment and try again.";
  }
  if (status >= 500) {
    return "The service is temporarily unavailable. Please try again.";
  }
  return "The service returned an unexpected response.";
}

async function responseError(response: Response): Promise<ApiError> {
  const requestId = response.headers.get("x-request-id");
  return new ApiError({
    message: safeMessageForStatus(response.status),
    status: response.status,
    code: apiErrorCodeForStatus(response.status),
    requestId,
    retryable: response.status === 429 || response.status >= 500
  });
}

function requestHeaders({
  accessToken,
  headers,
  json
}: Pick<ApiRequestOptions, "accessToken" | "headers" | "json">): Headers {
  const requestHeaders = new Headers(headers);
  requestHeaders.set("Accept", requestHeaders.get("Accept") ?? "application/json");

  if (accessToken) {
    requestHeaders.set("Authorization", `Bearer ${accessToken}`);
  }
  if (json !== undefined) {
    requestHeaders.set("Content-Type", "application/json");
  }
  return requestHeaders;
}

export async function apiFetch(
  path: string,
  { accessToken, headers, body, json, ...init }: ApiRequestOptions = {}
): Promise<Response> {
  if (body !== undefined && json !== undefined) {
    throw new TypeError("Use either 'body' or 'json' for an API request, not both.");
  }

  try {
    const response = await fetch(buildApiUrl(path), {
      ...init,
      body: json === undefined ? body : JSON.stringify(json),
      headers: requestHeaders({ accessToken, headers, json })
    });

    if (!response.ok) {
      if (response.status === 401 && typeof window !== "undefined") {
        window.dispatchEvent(new Event(AUTH_SESSION_INVALID_EVENT));
      }
      throw await responseError(response);
    }
    return response;
  } catch (error) {
    if (isApiError(error) || isAbortError(error)) {
      throw error;
    }
    throw new ApiError({
      message: "Unable to reach the service. Please check your connection and try again.",
      status: null,
      code: "NETWORK_ERROR",
      requestId: null,
      retryable: true
    });
  }
}

export async function apiRequest<T>(
  path: string,
  options: ApiRequestOptions = {}
): Promise<T> {
  const response = await apiFetch(path, options);

  if (response.status === 204 || response.headers.get("content-length") === "0") {
    return undefined as T;
  }

  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("application/json")) {
    throw new ApiError({
      message: "The service returned an unexpected response.",
      status: response.status,
      code: "UNEXPECTED_RESPONSE",
      requestId: response.headers.get("x-request-id"),
      retryable: false
    });
  }

  try {
    return (await response.json()) as T;
  } catch {
    throw new ApiError({
      message: "The service returned an unexpected response.",
      status: response.status,
      code: "UNEXPECTED_RESPONSE",
      requestId: response.headers.get("x-request-id"),
      retryable: false
    });
  }
}

export function login(email: string, password: string): Promise<LoginResult> {
  return apiRequest<LoginResult>("/auth/login", {
    method: "POST",
    json: { email, password }
  });
}
