# Testing

## API tests (pytest)

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

Needs a reachable MongoDB (`TEST_MONGODB_URI`, default `mongodb://127.0.0.1:27017`). Each run uses
a throwaway database `pharma_test_<random>` and drops it at the end; every test starts from an empty
database with only the reference data (catalogue terms, starter country profiles).

| File | Covers |
|---|---|
| `test_units.py` | Pure units: upload content sniffing, safe file names, Argon2id hashing, password policy, CSRF token signing and binding, session token digests, rate-limit keys, trusted proxy ranges |
| `test_money.py` | Decimal money arithmetic and storage |
| `test_auth.py` | Sign-in, uniform errors, session cookie flags, hashed tokens, rotation, idle/absolute expiry, sign-out, sign-out everywhere, password reset, disabled accounts |
| `test_security.py` | CSRF, Origin checks, rate limits, security headers, request size limits, `X-Forwarded-For` trust |
| `test_mfa.py` | Staff two-step sign-in: RFC 6238 test vectors, drift and replay, enforcement until set up, enrolment with password and code, secrets encrypted and recovery codes hashed, code step after the password (expiry, brute-force limit), single-use recovery codes, regeneration, sessions without the second factor rejected, disabling rules, super-admin reset, production refuses optional MFA |
| `test_production.py` | Generic 500s with request ids, request id header, per-session write limit, production configuration guards, API docs hidden in production, private document delivery and access, compliance API access |
| `test_registration.py`, `test_admin_workflow.py` | Buyer registration with documents, email verification, review queue, request-info / resubmit / approve / reject / suspend, staff invitations, audit log |
| `test_rbac.py` | Least-privilege permission matrix (including: only operations and super administrators manage shipments; inventory has no shipment permissions), buyer isolation between companies, role changes take effect immediately |
| `test_portal.py` | Private catalogue visibility rules, no internal fields, market restrictions |
| `test_rfqs.py` | RFQs, quotations, pricing validation, four-eyes approval, negotiation, revisions, acceptance, expiry |
| `test_orders.py` | Orders from accepted quotations, five-step approval with segregation of duties, allocation, payments, shipments, full fulfilment flow |
| `test_admin_crud.py` | Module/action matrix and `/api/auth/me` capabilities; manufacturer, product and warehouse archive/deactivation with reasons and dependency checks (in use, stock on hand, open orders); deactivated warehouses refuse stock; CSV export permissions per role, formula escaping and audit records; no edit/delete routes for the audit log or the stock ledger |
| `test_inventory.py` | Ledger on every change, quarantine and release, transfers, adjustments, reservations, **concurrent reservations never oversell**, FEFO, discrepancy detection, alerts |
| `test_staff.py` | Staff management (23 tests): invitation lifecycle (account cannot sign in until accepted, single use, weak password refused), invalid and expired links, resend and revoke, resend rate limit, role assignment with permission sets in the audit, unauthorized role changes by every non-super role, self-change refusal, no granting of permissions the caller lacks, last active super administrator protection, deactivation and reactivation, profile edits, list filters, sorting and pagination, profile detail, RBAC of staff endpoints and of the Operations Admin role |
| `test_audit_log.py` | Audit log (13 tests): consistent event structure and request correlation id, UTC timestamps, sign-in success/failure and sign-out events, every filter (module, outcome including older records, action prefix, actor, role, date range, event id, email, business reference), pagination and order, detail with before/after and related events, access restricted to compliance and super administrators, no API can create, edit or delete records, redaction of secrets, CSV export (formula-injection safe, audited, rate limited), a staff change is undone when its audit record cannot be written, stock operations audited |
| `test_enquiries.py` | Enquiries (48 tests): each kind and every spec field, required fields per kind, invalid and unsafe input (control characters, header injection, bad phone), honeypot, CSRF and origin checks, per-IP and per-email limits, duplicates by idempotency key and by answers (and that they use no rate limit), notifications to enquiry staff in the back office and by email, team inbox copy, email and total notification failures keep the enquiry and are recorded, staff list, filters and literal search, detail, versioned status changes, assignment rules, internal notes, audit records, access refused to visitors, buyers and other staff roles, back-office create and versioned edit, priority and validated transitions, archive/restore, retention-protected soft delete and restore after deletion, communication log, filters, sorting, attachments, CSV export, per-role permission policies (view-only staff are refused every change by the API, escalation guard, protected super admin role) |
| `test_compliance.py` | Country profiles and versioned rules, eligibility decisions, gates on quotations, orders and dispatch, expired documents and approvals, document permissions, versions, sharing and access log |
| `test_payment_management.py` | Payment detail and void (8 tests): order, buyer, history, documents and audit on the detail; voiding a pending payment with a reason (status, `void` record, audit, no longer counted) and refusal for sales, operations, inventory and compliance; verified and not-confirmed payments cannot be voided and there is no delete route (`405`); the recorder cannot void; a payment verified meanwhile is not voided; position against a 70/30 schedule, ignoring rejected and voided payments; the void reason reaches the buyer word for word in the notification and the email and on their payment record |
| `test_payment_policy.py` | Structured payment policy, P5-A (83 tests, 72 of them one parametrised reconciliation test; same results on standalone and on a replica set): a new quotation gets the default 70/30 plan, stored as structured data, and the default is configuration (unknown keys refused); custom percentage and fixed-advance plans are validated (named policies take no overrides, 0-100, no floats, no sub-cent, no negatives) and kept when a draft is saved again without a plan, each change audited; a fixed advance above the total blocks submission; a draft from before P5 cannot be approved until it has a plan; acceptance transfers the exact plan to the order's schedule, audited, and the buyer sees it; custom and fixed plans reach the order; finance cannot approve 0, less, more or anything but the scheduled advance, and the order is untouched by refused attempts; dispatch stays blocked by pending, rejected and one-cent-short verified payments, with no stock moved, and passes once the advance is verified; a plan that does not reconcile creates no order; advance + balance equals the total exactly for 8 totals × 9 percentages, and the standard split matches the pre-P5 calculation used for SO-2026-00001; an accepted quotation from before P5 is not rewritten and its order follows the legacy policy; an order scheduled before P5 (the SO-2026-00001 shape) reads the same and is never rewritten |
| `test_payment_four_eyes.py` | Four-eyes payment review, P4 (14 tests; same results on standalone and on a replica set): the recorder cannot verify or reject their own payment (`403 four_eyes`; payment, audit and follow-ups unchanged), and each refused attempt is audited (`payment.verify_refused` / `payment.reject_refused`, outcome `denied`, actor, request id); a different finance user verifies and rejects successfully; payments a buyer reported are verified by finance as before; sales, operations, inventory, compliance and buyers stay refused; a super administrator who recorded a payment is refused like anyone else and can review payments others recorded; the detail and list expose `can_verify`, `can_reject` and `review_blocked`; extra body fields cannot name a reviewer; with the route check removed the database update still refuses the recorder, also when called directly; repeated recorder attempts never block the reviewer; a refusal stands when its audit record cannot be written; void rules unchanged; P2 idempotency and capacity unchanged |
| `test_payment_concurrency.py` | Payment concurrency and idempotency, P2 (17 tests, `backend/app/payment_locks.py`; same results on standalone and on a replica set): two simultaneous full-amount submissions record one payment; eight simultaneous 100.00 submissions record exactly three, and the remainder fits to the cent; four different keys competing for the same amount record one, and a losing key is not treated as a repeat; the same key sent repeatedly over HTTP returns the stored payment (`200`, `duplicate`) with one payment, one audit event, one staff notice and no extra documents, a reused key with other details gets `409 idempotency_conflict`, and the same key sent five times at once records one; keys belong to their recorder; one lock document per order even on simultaneous first use; an expired lock is taken over with a higher fence, and the old owner can neither release it nor write an intent through it; a holder that crashed blocks the order only until its lease expires (`409 payment_in_progress`); a crash after the intent is completed once, by the next submission or by recovery, and always counted, and repeated recovery adds nothing; a stale owner that paused past its lease writes nothing (`409 payment_conflict`) while the new owner's payment stands; an audit failure after the intent keeps the payment counted (`503 audit_pending`, alert) and recovery audits it once; a refused upload leaves no documents; rejected and voided payments free capacity, verified ones keep counting; dispatch stays blocked until the 70% advance is verified, and the 70/30 schedule is unchanged; an order cancelled meanwhile is refused under the lock; a submission without a key works as before |
| `test_quotation_withdrawal.py` | Quotation withdrawal (9 tests): reason and version required; revisions, published copy, content and history kept; RFQ closed; audit with reason; buyer notified without the reason and can no longer accept; final afterwards (no revise, message or second withdrawal); only sales and super administrators; negotiation can be withdrawn; drafts and revisions in progress refused; accepted quotations and orders untouched (`order_exists` guard); validity checked first: a quotation past its validity is marked expired (audit, notices, RFQ outcome) and `409 quotation_expired`, nothing withdrawn; still withdrawable on its last valid day; one second past the end is expired; the inclusive boundary itself |
| `test_ops_search.py` | Payment and shipment search (5 tests): free text over references, transaction, bank and tracking references, carrier, order and buyer; literal matching (regex input inert); order and buyer filters; inclusive date ranges on each date field; `422` for reversed ranges, unknown sorts and date fields, oversized terms and pages; whitelisted sorts and pagination with totals; per-status counts within the search; search never widens access (inventory and buyers still `403`); CSV exports apply the same search and record it in the audit; invalid export requests (reversed, malformed or impossible dates, unknown sort, date field or status, oversized term) on the payment, shipment and enquiry exports return `422` without using export quota, valid ones are counted |

`test_audit_atomicity.py` covers audited actions and their follow-ups (35 tests, `backend/app/audited.py`, `backend/app/followups.py`) for payment verify, reject and void, quotation withdrawal, order approval, inventory confirmation and rejection:
- A failed audit write leaves the record byte-for-byte unchanged, with no event, notification, email or follow-up, and no net stock change (both modes).
- Inventory confirmation:
  - a failed audit write releases every reservation it made, with ledger entries and no discrepancy;
  - with a pending audit, the reservations stay with the stored confirmation until recovery;
  - three concurrent confirmations produce one winner, one event and only the winner's reservations.
- Order rejection follow-ups:
  - after a crash before the audit event, stock stays reserved and nobody is told;
  - recovery then stores the follow-ups, which run once with the original actor, note and time;
  - repeated recovery and forced re-runs add nothing;
  - four concurrent runners do each follow-up once.
- A refused email is retried alone with backoff and does not repeat the rejection or the release. After 6 attempts it is `failed` with a `FOLLOW-UP FAILED` log line and a *Follow-up failed* notice. `retry_failed` resumes it, and a recipient already emailed is not emailed again.
- Follow-ups that cannot be stored after the audit event stay in the marker (with an alert), and recovery runs them once. On a replica set, a failed follow-up store aborts the whole change.
- A stale review notice is skipped once the order has moved on.
- A failed or impossible rollback keeps the `pending_audit` marker and alerts audit viewers; recovery writes the event exactly once.
- A newer decision is never overwritten.
- Recovery failure keeps the marker, and recovery refuses markers that do not match the record (version, history, action, target).
- Concurrent and repeated recovery writes one event.
- If the marker cannot be cleared, the action still succeeds and the event is not duplicated.
- The next action recovers first or is refused.
- Stock is released only after an order rejection is recorded.
- On a replica set, the change is invisible until its audit event commits.

Tests that need one topology skip on the other: 21 marker-path tests skip on a replica set, and 2 transaction tests skip on standalone.

Run the suite once against each topology. To start a throwaway single-node replica set:

```powershell
mkdir $env:TEMP\rs0-data
& "C:\Program Files\MongoDB\Server\7.0\bin\mongod.exe" --replSet rs0 --port 27118 --bind_ip 127.0.0.1 --dbpath $env:TEMP\rs0-data
# once, in another terminal (MongoDB Shell):
mongosh --port 27118 --eval "rs.initiate({_id:'rs0',members:[{_id:0,host:'127.0.0.1:27118'}]})"
$env:TEST_MONGODB_URI = "mongodb://127.0.0.1:27118/?replicaSet=rs0&directConnection=true"
.\.venv\Scripts\python.exe -m pytest -q -rs
```

Each run creates and drops its own `pharma_test_<random>` database, so nothing needs cleaning between runs.
Afterwards, stop the throwaway server and remove its data directory. It holds only test data; never point
`--dbpath` at a real data directory.

```powershell
mongosh --port 27118 --quiet --eval "db.getSiblingDB('admin').shutdownServer()"
Remove-Item -Recurse -Force $env:TEMP\rs0-data
Remove-Item Env:TEST_MONGODB_URI
```

On standalone MongoDB the marker-path tests exercise rollback and recovery directly. They make the audit
insert, the rollback, the marker clear or the recovery insert fail on purpose, and then check the record,
the marker, the alert, and that exactly one event exists after recovery.

**Date boundary.** The server uses the UTC date. Some tests (`test_compliance`, `test_enquiries`, `test_ops_search`) use the machine's local date, and `TODAY` is fixed when the module loads. The 5 date checks fail if the local and UTC dates differ (00:00–05:30 in India), or if a run crosses midnight UTC (for example, the machine sleeps mid-run). Run outside that window, or set `$env:TZ = "UTC0"` for a run that does not cross midnight UTC.

Realistic data: companies in Nepal and Kenya with importer licences, products with strengths and
dosage forms, batches with expiry dates in several locations, priced multi-line quotations, partial
payments and multi-batch shipments.

## Website checks

```powershell
npm run lint
npm run typecheck
npm run build
```

## UI regression tests

`tests/ui/*.test.mjs` run with Node's built-in test runner (no extra packages; Node strips the TypeScript types):

```powershell
npm run test:ui
```

`payment-plan.test.mjs` (P5-A, 5 tests) checks:

- the editor's preview splits a total exactly as the server does (373.46 gives 261.42 + 112.04, and 3,644.12 gives 2,550.88 + 1,093.24), half up to the cent;
- advance and balance always add up, and percentages outside 0-100 are refused;
- the editor sends a structured `payment_plan` and no free-text `payment_terms`;
- finance is asked for a figure only on legacy orders.

`payment-void-notice.test.mjs` checks that the payment void form warns staff that the reason is shared with
the buyer (notification and email): the notice text, the confirmation question and the form's wiring on the
payment page. The delivery side is covered by `test_payment_management.py`.

## End-to-end smoke test

`scripts/e2e-smoke.mjs` drives the real website and API like a browser (cookies, CSRF, redirects):
public pages, robots and sitemap, 404 handling, security headers, the health check, anonymous
redirects and refusals, a cross-origin write refusal, every admin page for a staff account, every
portal page for a buyer, buyer refusal on admin APIs, and sign-out revocation.

```powershell
$env:E2E_BASE_URL = "http://localhost:3000"
$env:E2E_STAFF_EMAIL = "<super admin test account>"; $env:E2E_STAFF_PASSWORD = "<its password>"
$env:E2E_STAFF_TOTP_SECRET = "<its authenticator setup key, if two-step sign-in is on>"
$env:E2E_BUYER_EMAIL = "<approved buyer test account>"; $env:E2E_BUYER_PASSWORD = "<its password>"
$env:E2E_INVENTORY_EMAIL = "<inventory admin test account>"; $env:E2E_INVENTORY_PASSWORD = "<its password>"  # optional limited-role checks
npm run test:e2e
```

It only reads data (plus sign-in and sign-out), so it is safe to run against staging and against
production after each deploy. It does not drive a real browser engine: layout and JavaScript
behaviour are covered by manual checks (see PRODUCTION_READINESS.md).

## Browser tests: accessibility and layout (P8)

`e2e/a11y.spec.ts` (Playwright with `@axe-core/playwright`) opens 10 public, 16 staff and 9 buyer pages at
**375 px** and **1280 px** (`playwright.config.ts` projects `phone-375` and `desktop-1280`) and requires, for each:
no WCAG 2.1 A/AA violations reported by axe, no sideways scrolling of the page, a 2xx/3xx answer without a
redirect away, and a visible main heading. `e2e/auth.setup.ts` signs in once per account through the real API
(CSRF and two-step sign-in included) and saves the browser state in `playwright/.auth/` (git-ignored: it
holds session cookies). Pages are only opened; nothing is submitted.

```powershell
$env:E2E_BASE_URL = "http://localhost:3000"   # plus the E2E_* account variables of the smoke test
npm run test:browser
```

It uses the Microsoft Edge that ships with Windows (`channel: "msedge"`), so no browser download is
needed; set `E2E_BROWSER_CHANNEL=chrome`, or empty for Playwright's own Chromium, elsewhere. Without account
variables the staff and buyer pages are reported as skipped, never as passed.

## P8 backend tests

| File | Covers |
|---|---|
| `tests/test_production.py` | production refuses a standalone server (checked against the real topology of the run: standalone proves the refusal, the replica set proves production may start) |
| `tests/test_malware.py` | clean upload scanned and stored; EICAR inside a PDF and as a bare file refused, quarantined once per hash, audited with the uploader; scanner down or erroring → 503 and nothing stored; production refuses `MALWARE_SCAN=off`. Uses a fake clamd that speaks the real INSTREAM protocol (ClamAV is not installed here) |
| `tests/test_backup_verify.py` | manifest and restore verification (match, changed document, missing document, missing index, live database refused, missing database refused); the database role covers every collection the application creates, `audit_logs` is insert-only, and no application code mutates audit records |
| `tests/test_monitoring.py` | liveness, readiness (scanner down → 503) and worker freshness; system check finds a failed follow-up and a pending audit, alerts audit viewers once, is staff-only |
