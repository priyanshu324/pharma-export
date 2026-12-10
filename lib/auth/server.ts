/**
 * Server-side session access (Server Components only — imports next/headers).
 *
 * The browser's session cookie is forwarded to the FastAPI backend, which is
 * the single source of truth for authentication and authorization. Pages call
 * these helpers inside a <Suspense> boundary because they read the request.
 */

import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { can, type AdminModule } from "./capabilities";
import { authRoutes } from "./options";
import type { Me } from "./types";

export const backendUrl = process.env.BACKEND_URL ?? "http://127.0.0.1:8000";

/**
 * Origin lock (docs/VERCEL_DEPLOYMENT.md): when the API is hosted apart from this website it refuses requests
 * that lack this shared secret. Server-only: no NEXT_PUBLIC_ prefix, so it never reaches the browser bundle.
 */
const proxySecret = process.env.BACKEND_PROXY_SECRET;

export class BackendError extends Error {
  constructor(readonly status: number, readonly code: string, message: string) {
    super(message);
  }
}

async function cookieHeader(): Promise<string> {
  return (await cookies())
    .getAll()
    .filter((c) => c.name.endsWith("pe_session") || c.name.endsWith("pe_csrf"))
    .map((c) => `${c.name}=${encodeURIComponent(c.value)}`)
    .join("; ");
}

/** GET a backend resource as the signed-in user. Returns null on 401. */
export async function backendGet<T>(path: string): Promise<T | null> {
  let response: Response;
  try {
    response = await fetch(`${backendUrl}${path}`, {
      headers: {
        cookie: await cookieHeader(),
        accept: "application/json",
        ...(proxySecret ? { "x-origin-secret": proxySecret } : {}),
      },
      cache: "no-store",
    });
  } catch {
    throw new BackendError(503, "backend_unavailable", "The account service is not reachable right now.");
  }
  if (response.status === 401) return null;
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { error?: { code: string; message: string } } | null;
    throw new BackendError(response.status, body?.error?.code ?? "error", body?.error?.message ?? "Request failed.");
  }
  return (await response.json()) as T;
}

export function getMe(): Promise<Me | null> {
  return backendGet<Me>("/api/auth/me");
}

type Requirement = {
  /** Path to come back to after signing in. */
  next: string;
  /** Every listed permission is required (checked again by the backend on each API call). */
  permissions?: string[];
  staff?: boolean;
  /** Admin module the page belongs to: staff without its "view" capability are sent to the dashboard with a notice. */
  module?: AdminModule;
};

/** Redirects to sign-in when there is no session, and to /account when the role does not fit. */
export async function requireUser({ next, permissions = [], staff, module }: Requirement): Promise<Me> {
  const me = await getMe();
  if (!me) redirect(`${authRoutes.login}?next=${encodeURIComponent(next)}`);
  if (staff !== undefined && me.user.is_staff !== staff) redirect(staff ? authRoutes.account : authRoutes.admin);
  // Staff who must set up two-step sign-in are refused by every back-office API; send them to the setup.
  if (staff && me.mfa?.setup_required) redirect(`${authRoutes.account}?mfa=setup#mfa`);
  const denied = !permissions.every((p) => me.user.permissions.includes(p)) || (module !== undefined && !can(me, module, "view"));
  if (denied) redirect(me.user.is_staff ? `${authRoutes.adminDashboard}?denied=${module ?? "page"}` : authRoutes.account);
  return me;
}
