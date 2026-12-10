import { createHmac } from "node:crypto";
import fs from "node:fs";

import { expect, test as setup } from "@playwright/test";

import { STATE } from "./state";

// Signs in once per test account through the real API (CSRF and two-step sign-in included) and saves the browser
// state for the spec files. The state holds session cookies: it is written under playwright/.auth (git-ignored).

/** RFC 6238 code for a base32 setup key, as in scripts/e2e-smoke.mjs. */
function totp(secret: string, offset = 0): string {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  const bits = [...secret.replace(/[\s=]/g, "").toUpperCase()].map((c) => alphabet.indexOf(c).toString(2).padStart(5, "0")).join("");
  const key = Buffer.from((bits.match(/.{8}/g) ?? []).map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000) + offset));
  const h = createHmac("sha1", key).update(counter).digest();
  const o = h[19] & 15;
  return String((h.readUInt32BE(o) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

const ACCOUNTS = [
  { role: "staff", email: process.env.E2E_STAFF_EMAIL, password: process.env.E2E_STAFF_PASSWORD, totp: process.env.E2E_STAFF_TOTP_SECRET },
  { role: "buyer", email: process.env.E2E_BUYER_EMAIL, password: process.env.E2E_BUYER_PASSWORD, totp: undefined },
] as const;

for (const account of ACCOUNTS) {
  setup(`sign in as ${account.role}`, async ({ page, baseURL }) => {
    fs.mkdirSync("playwright/.auth", { recursive: true });
    const file = STATE[account.role];
    if (!account.email || !account.password) {
      fs.writeFileSync(file, JSON.stringify({ cookies: [], origins: [] }));
      setup.skip(true, `E2E_${account.role.toUpperCase()}_EMAIL/PASSWORD not set: ${account.role} pages are skipped`);
      return;
    }
    const req = page.request;
    expect((await req.get("/api/auth/csrf")).ok()).toBe(true);
    const csrf = (await page.context().cookies()).find((c) => c.name.endsWith("pe_csrf"))?.value ?? "";
    const headers = { "content-type": "application/json", "x-csrf-token": decodeURIComponent(csrf), origin: baseURL ?? "" };
    const login = await req.post("/api/auth/login", { headers, data: { email: account.email, password: account.password } });
    expect(login.status(), "sign-in").toBe(200);
    if ((await login.json()).mfa_required) {
      expect(account.totp, "this account uses two-step sign-in: set its E2E_*_TOTP_SECRET").toBeTruthy();
      // The next step's code: never one that an earlier sign-in may already have used.
      const mfa = await req.post("/api/auth/login/mfa", { headers, data: { code: totp(account.totp ?? "", 1) } });
      expect(mfa.status(), "two-step sign-in").toBe(200);
    }
    expect((await req.get("/api/auth/me")).status()).toBe(200);
    await page.context().storageState({ path: file });
  });
}
