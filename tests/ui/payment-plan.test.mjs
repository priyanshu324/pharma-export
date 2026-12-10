// UI regression test for P5-A structured payment terms. Run with `npm run test:ui` (Node's built-in test runner;
// Node strips the TypeScript types).
//
// The quotation editor previews the advance/balance split in the browser. It must round exactly as the server does
// (backend/app/payment_terms.py: total x percent / 100, half up to the cent; the balance is the remainder), and it must
// send structured terms, never free text. The backend test tests/test_payment_policy.py checks the authoritative side.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { advanceMinor, minorToString, toScaled } from "../../lib/rfq/money.ts";

const split = (total, percent) => {
  const t = toScaled(total, 2);
  const a = advanceMinor(t, percent);
  return [minorToString(a), minorToString(t - a)];
};

test("the default 70/30 split matches the server to the cent", () => {
  assert.deepEqual(split("373.46", 70), ["261.42", "112.04"]); // the order fixture
  assert.deepEqual(split("3644.12", 70), ["2550.88", "1093.24"]); // SO-2026-00001's schedule
  assert.deepEqual(split("0.01", 70), ["0.01", "0.00"]); // 0.007 rounds half up
  assert.deepEqual(split("0.03", 50), ["0.02", "0.01"]); // 0.015 rounds half up
});

test("advance and balance always add up to the total", () => {
  for (const total of ["0.00", "0.01", "33.33", "99.99", "1000000.01", "9999999.99"]) {
    for (const percent of [0, 1, 30, 33, 50, 67, 70, 99, 100]) {
      const [a, b] = split(total, percent);
      assert.equal(toScaled(a, 2) + toScaled(b, 2), toScaled(total, 2), `${total} @ ${percent}%`);
    }
  }
});

test("percentages outside 0-100 are refused", () => {
  assert.throws(() => advanceMinor(BigInt(100), 101), RangeError);
  assert.throws(() => advanceMinor(BigInt(100), -1), RangeError);
  assert.throws(() => advanceMinor(BigInt(100), 12.5), RangeError);
});

test("the editor sends a structured payment plan and no free-text payment terms", () => {
  const editor = readFileSync(new URL("../../components/admin/QuotationEditor.tsx", import.meta.url), "utf8");
  assert.match(editor, /payment_plan: \{/);
  assert.match(editor, /policy: "standard_70_30"/);
  assert.match(editor, /basis: "percent", advance_percent:/);
  assert.match(editor, /basis: "fixed", advance_amount:/);
  assert.doesNotMatch(editor, /payment_terms:/);
});

test("finance is asked for a figure only on legacy orders without a schedule", () => {
  const page = readFileSync(new URL("../../app/admin/orders/[id]/page.tsx", import.meta.url), "utf8");
  assert.match(page, /review === "finance" && !o\.payments\?\.schedule \? \[\{ name: "prepayment_required"/);
});
