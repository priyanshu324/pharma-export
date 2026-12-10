/**
 * Browser-side API client. Requests go to the same origin (`/api/*`), which
 * Next.js rewrites to the FastAPI backend, so session cookies stay first-party
 * and HttpOnly. Unsafe methods carry the CSRF token from the `pe_csrf` cookie.
 */

import type { ApiErrorBody } from "./types";

const SAFE = new Set(["GET", "HEAD", "OPTIONS"]);

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly fields: Record<string, string> = {},
    /** Every reason an action is blocked (compliance and approval gates), in plain language. */
    readonly reasons: string[] = [],
  ) {
    super(message);
  }
}

function readCsrfCookie(): string | null {
  const match = document.cookie.match(/(?:^|;\s*)(?:__Host-)?pe_csrf=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : null;
}

async function fetchCsrfToken(): Promise<string> {
  const response = await fetch("/api/auth/csrf", { credentials: "same-origin", cache: "no-store" });
  if (!response.ok) throw new ApiError(response.status, "csrf_unavailable", "Could not start a secure session. Please reload the page.");
  return ((await response.json()) as { csrf_token: string }).csrf_token;
}

type Options = { method?: string; json?: unknown; form?: FormData; signal?: AbortSignal };

export async function api<T = unknown>(path: string, { method = "GET", json, form, signal }: Options = {}): Promise<T> {
  const send = async (fresh: boolean): Promise<Response> => {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (!SAFE.has(method)) headers["X-CSRF-Token"] = (!fresh && readCsrfCookie()) || (await fetchCsrfToken());
    if (json !== undefined) headers["Content-Type"] = "application/json";
    return fetch(path, {
      method,
      headers,
      body: form ?? (json !== undefined ? JSON.stringify(json) : undefined),
      credentials: "same-origin",
      cache: "no-store",
      signal,
    });
  };

  let response: Response;
  try {
    response = await send(false);
    // A token bound to an expired session is refreshed once.
    if (response.status === 403 && !SAFE.has(method)) {
      const body = (await response.clone().json().catch(() => null)) as ApiErrorBody | null;
      if (body?.error.code === "csrf_invalid") response = await send(true);
    }
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if ((error as Error).name === "AbortError") throw error;
    throw new ApiError(0, "network_error", "We could not reach the server. Check your connection and try again.");
  }

  if (response.status === 204) return undefined as T;
  const body = (await response.json().catch(() => null)) as (T & Partial<ApiErrorBody>) | null;
  if (!response.ok) {
    const error = body?.error;
    if (response.status >= 500 || !error) {
      throw new ApiError(response.status, "server_error", "Something went wrong on our side. Please try again shortly.");
    }
    throw new ApiError(response.status, error.code, error.message, error.fields ?? {}, error.reasons ?? []);
  }
  return body as T;
}

/** Reads a one-time token from the URL fragment (never sent to servers or in Referer headers). */
export function tokenFromHash(): string | null {
  if (typeof window === "undefined") return null;
  const params = new URLSearchParams(window.location.hash.slice(1));
  return params.get("token");
}
