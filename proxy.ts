import { NextResponse, type NextRequest } from "next/server";

/**
 * Optimistic route protection: visitors without a session cookie are sent to
 * sign-in before any protected page renders. This only checks that a cookie
 * exists; the real checks (session validity, role, buyer approval) happen on
 * the server, in the page (lib/auth/server.ts) and in every FastAPI endpoint.
 */
export function proxy(request: NextRequest) {
  const hasSession = request.cookies.has("pe_session") || request.cookies.has("__Host-pe_session");
  if (hasSession) return NextResponse.next();

  const { pathname, search } = request.nextUrl;
  const login = new URL("/login", request.url);
  login.searchParams.set("next", `${pathname}${search}`);
  return NextResponse.redirect(login);
}

export const config = {
  // API requests are excluded: the backend enforces its own authorization, and
  // proxying uploads through here would buffer them in memory.
  matcher: ["/account/:path*", "/portal/:path*", "/admin/:path*"],
};
