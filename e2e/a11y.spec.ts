import fs from "node:fs";

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { STATE } from "./state";

// P8: every listed page, at 375 px and 1280 px (the two projects in playwright.config.ts):
// * no WCAG 2.1 A/AA violations reported by axe-core;
// * no horizontal scrolling of the page itself (wide tables scroll inside their own container);
// * the page answers without an error, is not redirected, and shows its main heading.
// Read-only: pages are opened, nothing is submitted.
const PUBLIC = ["/", "/products", "/about", "/quality-compliance", "/markets", "/contact", "/request-quote", "/login", "/register",
  "/forgot-password"];
const STAFF = ["/admin/dashboard", "/admin/orders", "/admin/payments", "/admin/receivables", "/admin/shipments", "/admin/inventory",
  "/admin/products", "/admin/buyers", "/admin/rfqs", "/admin/quotations", "/admin/compliance", "/admin/documents", "/admin/staff",
  "/admin/audit-logs", "/admin/system", "/admin/enquiries"];
const BUYER = ["/portal/dashboard", "/portal/catalogue", "/portal/rfqs", "/portal/quotations", "/portal/orders", "/portal/shipments",
  "/portal/payments", "/portal/documents", "/account"];

async function check(page: Page, path: string) {
  const res = await page.goto(path, { waitUntil: "networkidle" });
  expect(res?.status(), `${path} status`).toBeLessThan(400);
  expect(new URL(page.url()).pathname, `${path} was not redirected`).toBe(path);
  await expect(page.locator("h1").first(), `${path} heading`).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow, `${path} scrolls sideways by ${overflow}px`).toBeLessThanOrEqual(1);
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  const summary = result.violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.length} node(s), e.g. ${v.nodes[0]?.target.join(" ")}`);
  expect(summary, `${path} accessibility violations`).toEqual([]);
}

function signedIn(file: string) {
  return fs.existsSync(file) && JSON.parse(fs.readFileSync(file, "utf8")).cookies.length > 0;
}

test.describe("public pages", () => {
  for (const path of PUBLIC) test(path, async ({ page }) => check(page, path));
});

test.describe("staff pages", () => {
  test.use({ storageState: STATE.staff });
  test.beforeEach(() => test.skip(!signedIn(STATE.staff), "no staff test account configured"));
  for (const path of STAFF) test(path, async ({ page }) => check(page, path));
});

test.describe("buyer pages", () => {
  test.use({ storageState: STATE.buyer });
  test.beforeEach(() => test.skip(!signedIn(STATE.buyer), "no buyer test account configured"));
  for (const path of BUYER) test(path, async ({ page }) => check(page, path));
});
