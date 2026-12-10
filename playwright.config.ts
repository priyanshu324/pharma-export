import { defineConfig } from "@playwright/test";

// P8: browser tests (accessibility with axe, layout at phone and desktop widths) against a running site.
// They sign in with the same E2E_* test accounts as scripts/e2e-smoke.mjs and only read data. See docs/TESTING.md.
//   $env:E2E_BASE_URL = "http://localhost:3000"   # plus the E2E_* account variables
//   npm run test:browser
// Uses the Microsoft Edge installed with Windows (channel "msedge"), so no browser download is needed; set
// E2E_BROWSER_CHANNEL=chrome (or empty for Playwright's own Chromium) elsewhere.
const channel = process.env.E2E_BROWSER_CHANNEL ?? "msedge";
const base = { baseURL: (process.env.E2E_BASE_URL ?? "http://localhost:3000").replace(/\/$/, ""), ...(channel ? { channel } : {}) };

export default defineConfig({
  testDir: "e2e",
  outputDir: "test-results/playwright",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  reporter: [["list"]],
  use: { ...base, trace: "retain-on-failure" },
  projects: [
    { name: "setup", testMatch: /auth\.setup\.ts/ },
    { name: "phone-375", testMatch: /\.spec\.ts/, dependencies: ["setup"], use: { ...base, viewport: { width: 375, height: 812 }, isMobile: false } },
    { name: "desktop-1280", testMatch: /\.spec\.ts/, dependencies: ["setup"], use: { ...base, viewport: { width: 1280, height: 800 } } },
  ],
});
