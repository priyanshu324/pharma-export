// UI regression test for the payment void form: staff must be told that the void reason is shared with the buyer
// (notification and email). Run with `npm run test:ui` (Node's built-in test runner; Node strips the TypeScript types).
//
// The admin payment page is an async server component that needs a signed-in session and live data, so this test
// checks the form's wiring in the page source and the notice text itself. The backend test
// test_payment_management.py::test_void_reason_reaches_the_buyer_in_notification_and_email checks the delivery side.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { VOID_REASON_BUYER_NOTICE, voidConfirmText } from "../../lib/ops/notices.ts";

const page = readFileSync(new URL("../../app/admin/payments/[id]/page.tsx", import.meta.url), "utf8");
const start = page.indexOf("/void`}");
const voidForm = start < 0 ? "" : page.slice(start, page.indexOf("/>", start));

test("the notice says the buyer sees the reason in the notification and the email", () => {
  for (const words of ["buyer will see this reason", "notification", "email", "Do not include internal notes"]) {
    assert.ok(VOID_REASON_BUYER_NOTICE.includes(words), `notice is missing: ${words}`);
  }
});

test("the confirmation question repeats that the buyer is told the reason", () => {
  const text = voidConfirmText("PAY-2026-00001");
  assert.ok(text.startsWith("Void PAY-2026-00001?"));
  assert.match(text, /buyer is notified by notification and email, including your reason/);
  assert.match(text, /cannot be undone/);
});

test("the void form shows the notice under the reason field and asks the confirmation", () => {
  assert.ok(voidForm.length > 0, "void form not found on the payment page");
  assert.match(voidForm, /hint: `\$\{VOID_REASON_BUYER_NOTICE\}/, "the reason field's hint must start with the buyer notice");
  assert.match(voidForm, /confirm=\{voidConfirmText\(p\.reference\)\}/, "the form must confirm with voidConfirmText");
  assert.match(voidForm, /label: "Reason for voiding \(at least 10 characters, shared with the buyer\)"/);
});
