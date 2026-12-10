#!/usr/bin/env node
/**
 * End-to-end smoke test through the real website (Next.js) and API (FastAPI), as a browser would use them.
 * Read-only apart from signing in and out, so it is safe against staging and, after a deploy, production.
 *
 *   E2E_BASE_URL=https://staging.example.com \
 *   E2E_STAFF_EMAIL=... E2E_STAFF_PASSWORD=... \        (a super_admin test account)
 *   E2E_STAFF_TOTP_SECRET=... \                         (its authenticator setup key, when two-step sign-in is on)
 *   E2E_BUYER_EMAIL=... E2E_BUYER_PASSWORD=... \        (an approved buyer_admin test account)
 *   E2E_INVENTORY_EMAIL=... E2E_INVENTORY_PASSWORD=... (optional: an inventory_admin test account for the limited-role checks)
 *   npm run test:e2e
 *
 * Credentials come only from the environment; never commit them or pass them on the command line in shared logs.
 */

import { createHmac } from "node:crypto";

/** RFC 6238 code for a base32 setup key (what an authenticator app shows). */
function totp(secret, offset = 0) {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  const bits = [...secret.replace(/[\s=]/g, "").toUpperCase()].map((c) => alphabet.indexOf(c).toString(2).padStart(5, "0")).join("");
  const key = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000) + offset));
  const h = createHmac("sha1", key).update(counter).digest();
  const o = h[19] & 15;
  return String((h.readUInt32BE(o) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

const BASE = (process.env.E2E_BASE_URL ?? "http://localhost:3000").replace(/\/$/, "");
const results = [];

function record(ok, name, detail = "") {
  results.push({ ok, name });
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? `  (${detail})` : ""}`);
}

class Browser {
  jar = new Map();
  cookieHeader() {
    return [...this.jar].map(([k, v]) => `${k}=${v}`).join("; ");
  }
  async fetch(path, init = {}) {
    const headers = { ...(init.headers ?? {}), cookie: this.cookieHeader() };
    const res = await fetch(BASE + path, { redirect: "manual", ...init, headers });
    for (const line of res.headers.getSetCookie?.() ?? []) {
      const [pair, ...attrs] = line.split(";");
      const [name, ...rest] = pair.split("=");
      const expired = attrs.some((a) => /max-age=0/i.test(a) || /expires=thu, 01 jan 1970/i.test(a));
      if (expired) this.jar.delete(name.trim());
      else this.jar.set(name.trim(), rest.join("=").trim());
    }
    return res;
  }
  async write(path, method, body) {
    const csrf = [...this.jar].find(([k]) => k.endsWith("pe_csrf"))?.[1] ?? (await (await this.fetch("/api/auth/csrf")).json()).csrf_token;
    return this.fetch(path, {
      method, body: body === undefined ? undefined : JSON.stringify(body),
      headers: { "content-type": "application/json", "x-csrf-token": decodeURIComponent(csrf), origin: BASE },
    });
  }
  async login(email, password, totpSecret) {
    await this.fetch("/api/auth/csrf");
    const res = await this.write("/api/auth/login", "POST", { email, password });
    if (res.status !== 200) return res;
    const body = await res.clone().json();
    if (!body.mfa_required) return res;
    if (!totpSecret) throw new Error("This account uses two-step sign-in: set E2E_STAFF_TOTP_SECRET to its setup key.");
    // The next step's code: never one that an earlier sign-in may already have used.
    return this.write("/api/auth/login/mfa", "POST", { code: totp(totpSecret, 1) });
  }
}

async function page(b, path, needles = [], expect = 200) {
  try {
    const res = await b.fetch(path);
    const body = expect === 200 ? await res.text() : "";
    const missing = needles.filter((n) => !body.includes(n));
    record(res.status === expect && missing.length === 0, `GET ${path} -> ${expect}`, res.status !== expect ? `got ${res.status}` : missing.length ? `missing ${missing.join(", ")}` : "");
    return res;
  } catch (error) {
    record(false, `GET ${path}`, String(error));
  }
}

async function main() {
  console.log(`E2E smoke test against ${BASE}\n`);
  const visitor = new Browser();

  // Public website, SEO files and security headers.
  const home = await page(visitor, "/", ["Request a Quote"]);
  if (home) {
    record(Boolean(home.headers.get("content-security-policy")), "Content-Security-Policy header present");
    record(home.headers.get("x-powered-by") === null, "No X-Powered-By header");
    record(home.headers.get("x-frame-options") === "DENY", "X-Frame-Options DENY");
    if (BASE.startsWith("https://")) record(Boolean(home.headers.get("strict-transport-security")), "HSTS header present over HTTPS");
  }
  for (const path of ["/about", "/products", "/quality-compliance", "/markets", "/contact", "/request-quote", "/login", "/register"]) await page(visitor, path);
  await page(visitor, "/robots.txt", ["Sitemap"]);
  await page(visitor, "/sitemap.xml", ["<urlset"]);
  await page(visitor, "/this-page-does-not-exist", [], 404);
  const health = await visitor.fetch("/api/health");
  record(health.status === 200, "API health check through the website origin");

  // Private areas need a session.
  const locked = await visitor.fetch("/portal/dashboard");
  record([302, 303, 307, 308].includes(locked.status) && (locked.headers.get("location") ?? "").includes("/login"), "Portal redirects visitors to sign in");
  const api = await visitor.fetch("/api/admin/orders");
  record(api.status === 401, "Admin API refuses anonymous requests", `got ${api.status}`);
  const forged = await visitor.fetch("/api/auth/login", { method: "POST", body: "{}", headers: { "content-type": "application/json", origin: "https://evil.example" } });
  record(forged.status === 403, "Cross-origin write is rejected", `got ${forged.status}`);

  // Staff journey.
  if (process.env.E2E_STAFF_EMAIL && process.env.E2E_STAFF_PASSWORD) {
    const staff = new Browser();
    const login = await staff.login(process.env.E2E_STAFF_EMAIL, process.env.E2E_STAFF_PASSWORD, process.env.E2E_STAFF_TOTP_SECRET);
    record(login.status === 200, "Staff sign-in", `got ${login.status}`);
    for (const [path, text] of [
      ["/admin/dashboard", "Dashboard"], ["/admin/rfqs", "RFQ"], ["/admin/quotations", "Quotation"], ["/admin/orders", "order"],
      ["/admin/payments", "Payment"], ["/admin/shipments", "Shipment"], ["/admin/inventory", "Inventory"], ["/admin/products", "Product"],
      ["/admin/manufacturers", "Manufacturer"], ["/admin/warehouses", "Warehouse"], ["/admin/buyers", "Buyer"],
      ["/admin/compliance", "Country profiles"], ["/admin/compliance/eligibility", "eligibility"], ["/admin/documents", "Document register"],
      ["/admin/enquiries", "Enquiry management"], ["/admin/staff", "Staff"], ["/admin/staff/invitations", "Staff invitations"],
      ["/admin/audit-logs", "Audit log"],
    ]) await page(staff, path, [text]);
    // Detail pages and CSV exports (the super administrator may use every export).
    const warehouses = await (await staff.fetch("/api/admin/warehouses")).json();
    if (warehouses.items?.length) await page(staff, `/admin/warehouses/${warehouses.items[0].id}`, ["Storage locations"]);
    const manufacturers = await (await staff.fetch("/api/admin/manufacturers")).json();
    if (manufacturers.items?.length) await page(staff, `/admin/manufacturers/${manufacturers.items[0].id}`, ["Supply history"]);
    for (const name of ["orders", "payments", "shipments", "inventory", "products", "manufacturers", "buyers"]) {
      const res = await staff.fetch(`/api/admin/exports/${name}`);
      record(res.status === 200 && (res.headers.get("content-type") ?? "").startsWith("text/csv"), `Staff export of ${name} is a CSV download`, `got ${res.status}`);
    }
    const logout = await staff.write("/api/auth/logout", "POST");
    record([200, 204].includes(logout.status), "Staff sign-out");
    const after = await staff.fetch("/api/auth/me");
    record(after.status === 401, "Session is revoked after sign-out", `got ${after.status}`);
  } else {
    console.log("SKIP  staff journey (set E2E_STAFF_EMAIL and E2E_STAFF_PASSWORD)");
  }

  // A limited staff role (inventory administrator): only its modules and actions are shown, and the API refuses the rest.
  if (process.env.E2E_INVENTORY_EMAIL && process.env.E2E_INVENTORY_PASSWORD) {
    const inv = new Browser();
    const login = await inv.login(process.env.E2E_INVENTORY_EMAIL, process.env.E2E_INVENTORY_PASSWORD);
    record(login.status === 200, "Inventory administrator sign-in", `got ${login.status}`);
    const dash = await (await inv.fetch("/admin/dashboard")).text();
    record(!dash.includes('href="/admin/shipments"') && dash.includes('href="/admin/warehouses"'), "Inventory administrator sees stock tabs but no Shipments tab");
    const mfr = await (await inv.fetch("/admin/manufacturers")).text();
    record(mfr.includes("Add manufacturer") && mfr.includes("Export CSV"), "Inventory administrator is offered create and export on manufacturers");
    for (const path of ["/api/admin/shipments", "/api/admin/exports/shipments", "/api/admin/exports/payments", "/api/admin/exports/buyers", "/api/admin/staff"]) {
      const res = await inv.fetch(path);
      record(res.status === 403, `Inventory administrator is refused ${path}`, `got ${res.status}`);
    }
    const denied = await inv.fetch("/admin/staff");
    record([200, 307].includes(denied.status) && !(await denied.text()).includes("Invite a staff member"), "Inventory administrator cannot open staff management");
    await inv.write("/api/auth/logout", "POST");
  } else {
    console.log("SKIP  limited staff journey (set E2E_INVENTORY_EMAIL and E2E_INVENTORY_PASSWORD)");
  }

  // Buyer journey and isolation from staff routes.
  if (process.env.E2E_BUYER_EMAIL && process.env.E2E_BUYER_PASSWORD) {
    const buyer = new Browser();
    const login = await buyer.login(process.env.E2E_BUYER_EMAIL, process.env.E2E_BUYER_PASSWORD);
    record(login.status === 200, "Buyer sign-in", `got ${login.status}`);
    for (const path of ["/portal/dashboard", "/portal/catalogue", "/portal/rfqs", "/portal/rfq/new", "/portal/quotations", "/portal/orders",
      "/portal/shipments", "/portal/payments", "/portal/documents", "/account"]) await page(buyer, path);
    for (const path of ["/api/admin/orders", "/api/admin/documents", "/api/admin/compliance/countries", "/api/admin/buyers", "/api/admin/enquiries", "/api/admin/staff", "/api/admin/audit-logs",
      "/api/admin/exports/orders", "/api/admin/exports/buyers"]) {
      const res = await buyer.fetch(path);
      record(res.status === 403, `Buyer is refused ${path}`, `got ${res.status}`);
    }
    await buyer.write("/api/auth/logout", "POST");
  } else {
    console.log("SKIP  buyer journey (set E2E_BUYER_EMAIL and E2E_BUYER_PASSWORD)");
  }

  const failed = results.filter((r) => !r.ok);
  console.log(`\n${results.length - failed.length} passed, ${failed.length} failed`);
  process.exit(failed.length ? 1 : 0);
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
