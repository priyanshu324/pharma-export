# API reference

FastAPI service under `/api`, reached by browsers only through the website's origin (the website
forwards `/api/*`). Interactive OpenAPI docs are served at `/api/docs` in development and are
disabled in production. The endpoint list below is generated from the application's OpenAPI schema.

## Conventions

- **JSON** request and response bodies, except uploads: `multipart/form-data` with a `payload` field
  (JSON) and files (`documents` + `document_types`, or a single `document` for the document register).
- **Identifiers** are 24-character hex strings. Unknown ids and records the caller may not see both
  return `404` (no existence leaks).
- **Lists** are paginated: `page` (from 1) and `page_size` (capped, usually 20–100); responses carry
  `items`, `total`, `page`, `page_size`, `pages`.
- **Money** is a decimal string (`"1250.00"`) with a `currency`; never a float.
- **Dates** are ISO 8601 (`2027-01-31` for days, UTC timestamps with offset for times).
- **Optimistic concurrency**: editable records carry `version`; send it back with changes, and a
  stale version returns `409 conflict`.
- **Request id**: every response has `X-Request-ID` (an incoming valid id is reused); quote it when
  reporting a problem.

## Authentication and sessions

- `POST /api/auth/login` sets an `HttpOnly`, `SameSite=Lax` session cookie (`__Host-pe_session` in
  production) holding a random token; only its hash is stored. Sessions have idle and absolute
  expiry (staff shorter than buyers), rotate at sign-in and are revoked at sign-out, password reset,
  suspension and "sign out everywhere".
- `GET /api/auth/me` returns the user, role, permissions and two-step sign-in state (`mfa`).
- **Two-step sign-in (staff)**: for an account with MFA on, `POST /api/auth/login` answers
  `{"mfa_required": true}` and sets a 5-minute `HttpOnly` challenge cookie instead of a session;
  `POST /api/auth/login/mfa {"code"}` (authenticator or recovery code) then creates the session.
  Enrolment: `POST /api/auth/mfa/setup {"password"}` → `{secret, otpauth_uri}`, then
  `POST /api/auth/mfa/enable {"code"}` → ten recovery codes (shown once). Also
  `POST /api/auth/mfa/recovery-codes` and `POST /api/auth/mfa/disable` (`{"password", "code"}`;
  disabling is refused while MFA is required), and `POST /api/admin/staff/{id}/mfa/reset {"note"}`
  for super administrators. While a staff member must still set it up, every permission-checked
  endpoint answers `403 mfa_setup_required`.

## CSRF and origin checks

Every `POST`/`PUT`/`PATCH`/`DELETE` must:

1. come from an allowed `Origin` (`FRONTEND_ORIGIN`), and
2. send the `X-CSRF-Token` header equal to the `pe_csrf` cookie, whose value is an HMAC-signed
   token bound to the current session (`GET /api/auth/csrf` issues one).

Failures return `403 origin_rejected` or `403 csrf_invalid` (the website retries once with a fresh token).

## Authorization

Role-based permissions (`backend/app/security/rbac.py`), checked on every endpoint:

| Role | Scope |
|---|---|
| `buyer` | Read the company's portal data; RFQs and quotations per company rules |
| `buyer_admin` | As buyer, plus manage the company file and report payments |
| `sales_admin` | RFQs, quotations, orders (create, cancel, sales review), read-only payments/shipments/compliance |
| `compliance_admin` | Buyer verification, compliance order review, batch release, manufacturer directory and verification, country rules, eligibility, document verification |
| `inventory_admin` | Inventory, warehouses, products, manufacturer directory (not verification), stock reservations and inventory confirmation (no shipment access) |
| `finance_admin` | Quotation pricing approval, finance review, payment recording and verification |
| `operations_admin` | The only staff role besides super admin that manages shipments: creation, documents, export checklist, dispatch, tracking, delivery; read-only orders, stock, payments |
| `super_admin` | Everything staff can do, staff management and the audit log |

The full permission matrix, the module/action matrix and the staff management rules are in [RBAC.md](RBAC.md).
`GET /api/auth/me` returns `user.capabilities` (module → allowed actions) for staff; `GET /api/admin/staff/roles` returns it per role.

Buyers are always limited to their own company; staff routes return `403` to buyers. Segregation of
duties: quotation approvers cannot approve their own pricing; one person cannot give two order
approvals; the order creator cannot give the final approval; payment and document verifiers must
differ from the person who recorded or uploaded them.

## Errors

```json
{ "error": { "code": "validation_error", "message": "Some fields need attention.",
             "fields": { "lines.0.quantity": "Enter a whole number." },
             "reasons": ["Only for blocked actions: every reason, in plain language"] } }
```

| Status | Codes (examples) |
|---|---|
| 400/422 | `validation_error` |
| 401 | `unauthenticated` |
| 403 | `forbidden`, `csrf_invalid`, `origin_rejected`, `buyer_not_approved`, `four_eyes` |
| 404 | `not_found` |
| 409 | `conflict`, `invalid_transition`, `approval_blocked`, `compliance_blocked`, `duplicate_document` |
| 413/415 | `payload_too_large`, `file_too_large`, `unsupported_file` |
| 429 | `rate_limited` (with `Retry-After`) |
| 500 | `server_error` with `request_id` (details are only in the server log) |
| 503 | `audit_unavailable`, `audit_pending`, `audit_recovery_pending` (audited financial actions, below) |

### Audited financial actions

Payment verify, reject and void (`POST /api/admin/payments/{id}/verify|reject|void`), quotation withdrawal
(`POST /api/admin/quotations/{id}/withdraw`) and the order review steps
(`POST /api/admin/orders/{id}/review/{sales|compliance|finance|final}`, approve or reject) never leave a status
change without its audit event (`backend/app/audited.py`). The event is built first with a fixed id.

- **Replica set or sharded cluster (MongoDB Atlas):** the status change and the audit insert run in one
  transaction. If the insert fails, nothing is saved: `503 audit_unavailable`.
- **Standalone MongoDB (local development):** the status change is saved together with a `pending_audit`
  marker in one single-document write, then the audit event is inserted and the marker removed. If the
  insert fails, the change is undone (only if the record is still exactly as this change left it):
  `503 audit_unavailable`. If it cannot be undone: `503 audit_pending`. The change stands with its marker,
  audit viewers get an alert, and recovery writes the event later. **Do not repeat the action.**
- A covered action on a record that still has a marker first recovers it; if that recovery fails:
  `503 audit_recovery_pending`, and nothing changes.

Inventory confirmation (`POST /api/admin/orders/{id}/allocate`) is covered too. Its reservations are made
first. If the confirmation then cannot be recorded with its audit event (`503 audit_unavailable`, `409`
because the order changed, `503 audit_recovery_pending`), every reservation it made is released again and the
order is unlocked. On `503 audit_pending` the confirmation is stored, so its reservations stay with it.

**Follow-ups.** The dependent actions are stored with the change as durable follow-ups (collection
`follow_ups`):
- an order rejection releases reserved stock;
- a quotation withdrawal closes the RFQ;
- the buyer's in-app notice and email;
- staff notices.

They run only after the change and its audit event are both stored. On a replica set they are stored in
the same transaction. On standalone they are stored in the marker first, then in the collection. A `503`
response sends nothing. After an `audit_pending` response, recovery stores the follow-ups and they run
then, once, with the original actor, note and time:
- each follow-up has a fixed id;
- a stock release is claimed per reservation;
- a notice is stored once per follow-up and recipient (`notifications.key`, unique);
- an email is recorded per recipient once sent.

A follow-up that fails is retried with backoff and does not repeat the change. After 6 attempts it is
marked `failed` and an alert goes out (a critical log line and an in-app notice *Follow-up failed* to audit
viewers). `python -m app.cli recover-audits --retry-failed` makes failed follow-ups due again. A follow-up
whose record has moved on (for example a stale "needs review" notice) is skipped, never applied against
the newer decision.

## Recording and reporting payments (P2: concurrency and idempotency)

`POST /api/admin/orders/{order_id}/payments` (staff) and `POST /api/portal/orders/{order_id}/payments` (buyer)
both record a payment under the order's **payment lock** (`backend/app/payment_locks.py`). Under the lock the
order is read again (rejected or cancelled: `409 invalid_state`). The verified and pending totals are also
counted again immediately before the payment is accepted. An amount above what is still unreported gets
`422 validation_error` (`fields.amount`). Payments sent at the same moment can therefore never take the reported
total (pending + verified) beyond the order total. Rejected and voided payments count towards nothing, and
only verified payments count towards dispatch.

The JSON `payload` may carry `client_token` (16-64 letters, digits or hyphens). Both payment forms generate
one per payment and keep it across retries. Repeating a submission with the same token (same recorder and
order) returns the stored payment with `200` and `"duplicate": true`. Nothing is stored, audited or announced
again, and repeated documents are not kept. A new payment returns `201` with `"duplicate": false`. A token
reused with different details (amount, payment date, method or transaction reference) gets
`409 idempotency_conflict`. Without a token every submission is a new payment, as before, and the lock still
caps the total.

Other responses:
- `409 payment_in_progress`: another payment for the same order held the lock for more than 5 seconds. Try
  again.
- `409 payment_conflict`: this request lost the lock while it was paused past its 30-second lease, and someone
  else recorded meanwhile. Nothing was stored. Reload and try again.
- `503 audit_pending`: the payment is stored and counted, but its audit record is not written yet. It is
  completed automatically. Do not repeat it; a repeat with the same token returns it.

## Structured payment terms (P5-A)

Quotations carry structured payment terms in `content.payment_plan`. Orders created from an accepted
quotation keep their own copy in `payment_schedule`, shown in `order.payments.schedule`.

- **Quotation draft** (`PUT /api/admin/quotations/{id}`):
  - The body takes `payment_plan`:
    - `{"policy": "standard_70_30"}`;
    - `{"policy": "custom", "basis": "percent", "advance_percent": 0-100}`;
    - `{"policy": "custom", "basis": "fixed", "advance_amount": "<decimal string>"}`.
    - Optional `advance_description` and `balance_description` (up to 120 characters each).
  - A named policy fixes the split and takes no percentage or amount. Floats are refused.
  - Omitted, the draft keeps its current plan. A draft prepared before P5 takes the default.
  - **`payment_terms` is no longer accepted** (`422`). The server writes `content.payment_terms` as the
    wording of the plan.
- **New quotations** (`POST /api/admin/rfqs/{id}/quotation`) start with the default policy,
  `DEFAULT_PAYMENT_POLICY`. The default is `standard_70_30`: 70% advance before dispatch, 30% balance after
  successful delivery.
- **Amounts.** The server computes them on every save. The advance is total × percent / 100, rounded half up
  to the cent (or the fixed amount). The balance is the total minus the advance, so they always add up to
  the total.
- **Submit and approve** fail with `422 incomplete_quotation` while the plan is missing or does not add up:
  - `fields.payment_plan`;
  - `fields["payment_plan.advance_amount"]`: the advance is above the total.
- **Views.** Quotation views (staff and buyer) include `payment_plan`:
  - `policy`, `basis`, `currency`;
  - `advance_percent` and `balance_percent` (null for a fixed split);
  - `advance_amount`, `balance_amount`;
  - `advance_due` (`before_dispatch`) and `balance_due` (`after_delivery`);
  - the descriptions and `terms`.
- **Order creation** (`POST /api/admin/orders`) copies the accepted plan into `payment_schedule`. The schedule
  has the plan's fields plus `source: "quotation"`, `quotation_revision`, `set_at` and `set_by`. It is
  recalculated against the order total and must match to the cent; otherwise `409 payment_terms_invalid`
  and no order is created. A quotation accepted before P5 has no plan: its order has no schedule (legacy).
- **Finance review** (`POST /api/admin/orders/{id}/review/finance`):
  - With a schedule, `prepayment_required` may be omitted or must equal the scheduled advance. Any other
    figure, `0` included, gets `422 validation_error`.
  - Without a schedule (legacy), `prepayment_required` is required, from 0 to the order total, as before.
  - The `order.finance_approved` audit event records `payment_policy: "schedule" | "legacy"`.
- **Audit.**
  - `order.created` records `payment_policy`, `payment_terms`, `advance_amount` and `balance_amount`.
  - `quotation.updated` records `payment_policy`, `payment_terms` and `payment_terms_changed`.
  - `quotation.approved` records `payment_policy` and `payment_terms`.
- **Dispatch** (`POST /api/admin/shipments/{id}/status`, `dispatched`) needs verified payments of at least
  the scheduled advance. Otherwise `409 payment_required`. Pending, rejected and voided payments never count.
- **No amendment path.** No endpoint changes an order's schedule.

## Dispatch, shelf life, bank transfers and shipment creation (P5-B to P5-E)

- **Dispatch** (`POST /api/admin/shipments/{id}/status` with `status: "dispatched"`).
  - Optional `client_token` (16-64 letters, digits, hyphens): repeating a dispatch that succeeded with the same
    token returns `200` with `replayed: true` and moves nothing.
  - Before anything moves, every line is checked again:
    - the reservation is active, belongs to the order, and matches the batch and quantity;
    - the batch holds it, is released, has quality approval, and has not expired on the dispatch date;
    - the batch meets the approved minimum shelf life for the destination;
    - country restrictions;
    - shipped quantity equals the ordered quantity.
    Any failure: `409 dispatch_blocked` with `reasons` (one line per problem). The attempt is audited as
    `shipment.dispatch_refused`, and nothing moves.
  - The dispatch moves all lines or none:
    - on a replica set, one transaction;
    - on standalone MongoDB, a durable dispatch intent on the shipment (owner, fence, lease), completed or undone
      by recovery.
  - Responses while another dispatch of the same shipment is running:
    - `409 dispatch_in_progress`;
    - `409 reservation_changed` when a reservation changed while being claimed (nothing moved);
    - `409 stock_discrepancy` when a batch no longer holds the stock (any moved line is reversed with a
      `dispatch_reversal` movement);
    - `503 dispatch_pending` when the dispatch was interrupted and recovery will finish it.
  - `PATCH /api/admin/shipments/{id}` and other status changes get `409 dispatch_in_progress` while an intent
    exists.
- **Every shipment status change** is now stored together with its audit event (`shipment.<status>`). The order's
  own change (`order.shipped`, `order.delivered`, back to `order.approved` on cancellation) and the buyer's notice
  are durable follow-ups.
- **Shipment creation** (`POST /api/admin/orders/{id}/shipments`).
  - Stored as the audited `order.in_fulfilment` change plus a follow-up that inserts the shipment with a fixed id
    and audits `shipment.created`.
  - `409 shipment_exists` when the order already has an open shipment; a unique index enforces this.
  - `503 shipment_pending` if the shipment is still being created (do not retry with a new request; it appears
    shortly).
  - Cancelling a shipment frees the order for a new one.
- **Shelf-life rules** (compliance):
  - `GET /api/admin/compliance/shelf-life-rules` (`compliance:view`, filters `market`, `status`) lists the rules,
    `market_rule_in_place` per market, and the product and category choices;
  - `POST /api/admin/compliance/shelf-life-rules` (`compliance:manage`) proposes a rule; its body is `market`,
    `scope` (`market` | `category` | `product`), `product_id` or `therapeutic_category`, `min_remaining_days`
    (0-3650), `basis` (10-2000 characters) and `effective_from`;
  - `POST .../{id}/decision` (`compliance:manage`) takes `version`, `decision` (`approve` | `reject`) and `note`.
    The proposer gets `403 four_eyes`, audited as `shelf_life.decision_refused`;
  - `POST .../{id}/retire` (`compliance:manage`) takes `version` and `reason`.
  - Audit: `shelf_life.proposed`, `shelf_life.approved`, `shelf_life.rejected`, `shelf_life.retired`.
  - The allocation plan (`GET /api/admin/orders/{id}/allocation-plan`) now returns `shelf_life` per line
    (`configured`, `min_remaining_days`, `rule`). Manual allocation of a batch below the approved minimum gets
    `409 shelf_life`.
- **Duplicate bank transfers** (`POST /api/admin/payments/{id}/verify`).
  - A bank reference that already verified another payment is refused with `409 duplicate_bank_transfer`, whatever
    its spacing, case or separators (`FT 24-001/A` = `ft24001a`). The attempt is audited as
    `payment.verify_refused` with `reason: duplicate_bank_reference`. A unique index makes racing verifications end
    with one.
  - There is no override.
  - `GET /api/admin/payments/{id}` returns `duplicate_warnings` for a pending payment: other pending or verified
    payments quoting the same transaction reference. This is a warning only.

## Refunds, cancellation and audit atomicity (P6)

**Refunds of verified payments** (`payments:refund`: finance admin and super admin). A refund is money paid back
against one verified payment. The payment is never changed or deleted: it keeps its amount, verification and history,
and two counters track refunds (`refund_committed`: requested, approved or paid; `refunded`: paid out). Verified totals
(dispatch readiness, the order's payment summary, the overpayment check) are net of refunds paid out.

| Method | Path | Body | Notes |
|---|---|---|---|
| POST | `/api/admin/payments/{id}/refunds` | `{amount, reason}` (amount a decimal string; reason ≥ 10 chars) | `201 {refund}`. `409 not_refundable` unless the payment is verified (a pending payment is voided instead); `409 refund_exceeds_eligible` above what the payment still holds (audited `payment.refund_refused`), also when two requests race. |
| POST | `/api/admin/refunds/{id}/decision` | `{decision: approve\|reject, note}` | Never by the requester: `403 four_eyes` (audited `refund.decision_refused`). Rejecting releases the amount. |
| POST | `/api/admin/refunds/{id}/cancel` | `{reason}` | Only while requested. Releases the amount. |
| POST | `/api/admin/refunds/{id}/paid` | `{bank_reference, paid_on, note?}` | Only once approved; never by the requester. The buyer is told (durable notice and email). |
| GET | `/api/admin/refunds?status=&order_id=` | | `payments:view`. |
| GET | `/api/admin/refunds/{id}` | | |

`GET /api/admin/payments/{id}` adds `refunds[]`, `refund_eligible`, `refunded`, `can_refund`, and each history entry's
`refund_status` (a refund step recorded on the payment).

**Cancelling an order** (`POST /api/admin/orders/{id}/cancel`, `{reason}`) is now an audited change (`order.cancelled`,
stored with its event; the stock release and the buyer notice are durable follow-ups). It is refused with
`409 payments_pending` (audited `order.cancel_refused`) while a payment awaits verification: verify, reject or void it
first. Verified payments are not touched; the answer carries `refund_due` and finance is notified to refund through the
workflow above. **Verifying a payment of a cancelled or rejected order** is refused: `409 order_closed`, audited
`payment.verify_refused` (reason `order_closed`).

**Audit atomicity (L4) now also covers** quotation approval (with its `quotation.sent` event), buyer acceptance and
rejection, order creation and cancellation, refund steps, buyer verification decisions, eligibility decisions, document
verification and rejection, and stock adjustments (besides payments, order approvals, quotation withdrawal and shipments).
Each is stored together with its audit event; if the event cannot be written the change is not made (`503
audit_unavailable`) or, if it can no longer be undone, it is kept for recovery (`503 audit_pending`). Their emails and
in-app notices are durable follow-ups that run only after both are stored (at-least-once with per-recipient
deduplication; never claimed as exactly-once). Remaining direct emails: sign-up verification and password reset (sent
in the request by design), RFQ receipt and RFQ decisions, and quotation chat messages (informational).

**Refused privileged actions** (`403 forbidden` on POST, PUT, PATCH or DELETE) are audited as `access.denied` (outcome
`denied`, with the path and the missing permissions). After 30 refusals in 10 minutes the same account receives `429
rate_limited` (bounding the audit volume one account can cause). Refused reads are not recorded.

## Schedule amendments, receivables, privileged accounts and corrections (P7)

The endpoints below are listed here and not repeated in the per-router tables further down.

**Payment-schedule amendments** (finance: `orders:view` + `orders:review_finance`). An order's accepted payment
schedule changes only through an amendment: a finance user proposes the new plan with the reason and the buyer's
written agreement; a *different* finance user approves or rejects it. Only before dispatch (pending approval,
approved, in fulfilment) and only for orders that carry a structured schedule (legacy orders: `409 legacy_order`). One
open amendment per order (`409 amendment_pending`). On approval the order's `payment_schedule` is replaced in one
audited change (`order.payment_schedule_amended`) guarded by the schedule's `set_at`; the previous schedule is pushed to
`payment_schedule_history`. If the order changed meanwhile the amendment ends as `failed` (`409 amendment_stale`) and
nothing changes. The buyer receives a notice.

| Method | Path | Body | Notes |
|---|---|---|---|
| GET | `/api/admin/orders/{id}/schedule-amendments` | | `{items, revisions, can_request, can_decide, me}` |
| POST | `/api/admin/orders/{id}/schedule-amendments` | `{plan: {policy, basis, advance_percent?, advance_amount?}, reason, buyer_agreement}` | `201`. `422` for the same plan or an invalid one. |
| POST | `/api/admin/schedule-amendments/{id}/decision` | `{decision: approve\|reject, note}` | `403 four_eyes` for the requester (audited `order.payment_schedule_amendment_refused`). |
| POST | `/api/admin/schedule-amendments/{id}/cancel` | `{reason}` | Requester only, while requested. |

**Receivables after delivery** (`payments:view`). The balance still owed on delivered orders, from verified payments
net of refunds paid out; pending payments do not count. Statuses: `outstanding`, `partial`, `paid`, and `overdue` only
when `RECEIVABLE_DUE_DAYS` is configured (no default: the due period is a business decision; unset, nothing is ever
shown as overdue and the response says `due_period_configured: false`).

| Method | Path | Notes |
|---|---|---|
| GET | `/api/admin/receivables?status=&q=&format=csv` | `{items, counts, totals (per currency), due_days, due_period_configured, can_remind}`; CSV with formula escaping. |
| POST | `/api/admin/orders/{id}/balance-reminder` | `payments:verify`; `{note?}`. Delivered orders with a balance only; one reminder per order per 24 hours (`429 reminder_recent`, atomic). Audited `order.balance_reminder_sent`; the buyer gets a durable notice and email. |

`python -m app.cli maintenance` also sends finance a daily digest of overdue balances when a due period is configured.

**Privileged staff accounts** (super admins). Inviting a super admin, or changing a staff member's role to super admin,
no longer takes effect at once: it creates a request (`202 {approval_required: true, request}`) that a *second* super
admin approves or rejects within 7 days. Other roles are unaffected.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/admin/staff/privileged-requests?status=` | `{items, can_decide, me}` |
| POST | `/api/admin/staff/privileged-requests/{id}/decision` | `{decision, note}`. `403 four_eyes` for the requester (audited); `409 request_expired` after 7 days. Approval creates the invitation or applies the role change; audited `staff.privileged_approved` / `staff.privileged_rejected`. |
| POST | `/api/admin/staff/privileged-requests/{id}/cancel` | Requester only. |
| GET | `/api/admin/staff/access-review?format=csv` | Every staff account with its role, MFA, last sign-in and flags (no MFA; no sign-in for 90 days; expired invitation). |
| POST | `/api/admin/staff/access-review` | `{note}`: records that the periodic review was done (`staff.access_reviewed`). |

**Batch detail correction** (`inventory:manage` asks, `inventory:release` decides, never the requester). Corrects the
batch number, manufacturing date or expiry date, only while the batch is in quarantine, nothing is reserved and it has
never been allocated to an order or a shipment (`409 not_quarantined`, `reserved_stock`, `batch_in_use`). Quantities are
never corrected here. Approval applies the change guarded by the values the request was based on (`409
correction_stale` otherwise) and audits `batch.details_corrected` with before and after.

| Method | Path | Body |
|---|---|---|
| GET | `/api/admin/batches/{id}/corrections` | `{items, me, can_request, can_decide}` |
| POST | `/api/admin/batches/{id}/corrections` | `{batch_number?, manufacturing_date?, expiry_date?, reason}` → `201` |
| POST | `/api/admin/batch-corrections/{id}/decision` | `{decision: approve\|reject, note}` |
| POST | `/api/admin/batch-corrections/{id}/cancel` | `{reason}` (requester only) |

**Buyer company correction** (`buyers:verify`): `POST /api/admin/buyers/{id}/correct` with any of `legal_name`,
`address`, `registration_number`, `tax_id`, `importer_licence_number`, `importer_licence_authority`,
`importer_licence_expiry`, `clear: ["tax_id" | "importer_licence"]` and a `reason`. Empty (`null`) fields are left
unchanged; removing a tax ID or licence must be asked for in `clear`. Pending, information-requested and approved
companies only (`409 not_correctable`). A change to the legal name, registration number or importer licence sends an
approved company back to `pending` review (`returned_to_review: true`). Audited `buyer.details_corrected` with before
and after, together with the buyer's notice. Orders and quotations keep the snapshot they were made with.

**List search.** `GET /api/admin/buyers`, `/rfqs`, `/quotations` and `/orders` accept `date_field`, `from`, `to` (whole
UTC days, inclusive; a reversed range is `422`) and `sort`:

| List | `date_field` (first is the default) | `sort` (first is the default) |
|---|---|---|
| buyers | `submitted`, `created` | `submitted`, `oldest`, `name` |
| rfqs | `submitted`, `updated` | `submitted`, `oldest`, `updated` |
| quotations | `updated`, `created`, `valid_until` | `updated`, `created`, `valid_until` |
| orders | `created`, `updated` | `updated`, `created`, `oldest` |

## Health, system check and upload scanning (P8)

| Method | Path | Access | Answer |
|---|---|---|---|
| GET | `/api/health` | public | `{"status": "ok"}` when the API and database answer (liveness) |
| GET | `/api/health/ready` | public | 200 `{"status": "ok", "database": true, "malware_scanner": true}`; 503 with `"status": "unavailable"` when the database or (with scanning on) clamd is down |
| GET | `/api/health/worker` | public | 200 `{"status": "ok", "minutes_since_last_run": n}`; 503 `"stale"` after `WORKER_STALE_MINUTES` without a completed maintenance run |
| GET | `/api/admin/system/status` | `audit:view` | the system check: `status` (`ok` or `attention`), `problems` (plain sentences), `checks` (database topology, worker, follow-ups failed/overdue/stuck, pending audits per collection, incomplete payment/dispatch intents, malware scanner) |

Every upload endpoint now scans the file first. New errors on any upload:

| Status | Code | Meaning |
|---|---|---|
| 422 | `malware_detected` | the scanner flagged the file; it was not stored (kept in quarantine and audited as `document.malware_detected`) |
| 503 | `scan_unavailable` | the scanner could not be reached or answered with an error; nothing was stored. `Retry-After: 120` |

## Rate limits

Sign-in (per IP and per email), registration, email resend, password reset and token use have
fixed-window limits stored in MongoDB (so they hold across instances). Every signed-in session may
make `WRITE_RATE_LIMIT` writes per 5 minutes (default 300).

## Files

Uploads: PDF, JPEG or PNG identified by content, up to `MAX_UPLOAD_BYTES` each. Downloads are
attachments with `Content-Security-Policy: default-src 'none'; sandbox` and `Cache-Control:
private, no-store`, after a permission check, and each one is written to the audit log.

## Endpoints

### auth (20)
| Method | Path | Summary |
|---|---|---|
| GET | `/api/auth/csrf` | Csrf Token |
| POST | `/api/auth/register` | Register |
| POST | `/api/auth/verify-email` | Verify Email |
| POST | `/api/auth/resend-verification` | Resend Verification |
| POST | `/api/auth/login` | Login |
| POST | `/api/auth/login/mfa` | Login Mfa |
| GET | `/api/auth/mfa` | Mfa Status |
| POST | `/api/auth/mfa/setup` | Mfa Setup |
| POST | `/api/auth/mfa/enable` | Mfa Enable |
| POST | `/api/auth/mfa/recovery-codes` | Mfa Recovery Codes |
| POST | `/api/auth/mfa/disable` | Mfa Disable |
| POST | `/api/auth/logout` | Logout |
| POST | `/api/auth/logout-all` | Logout All |
| GET | `/api/auth/me` | Me |
| GET | `/api/auth/sessions` | List Sessions |
| DELETE | `/api/auth/sessions/{session_id}` | Revoke Session |
| POST | `/api/auth/forgot-password` | Forgot Password |
| POST | `/api/auth/reset-password` | Reset Password |
| POST | `/api/auth/invitation` | Invitation Details (who was invited; does not use up the link) |
| POST | `/api/auth/accept-invitation` | Accept Invitation (choose a password; activates the account) |

### buyer (4)
| Method | Path | Summary |
|---|---|---|
| GET | `/api/buyer/organization` | Get Organization |
| POST | `/api/buyer/organization/documents` | Upload Documents |
| GET | `/api/buyer/organization/documents/{document_id}` | Download Document |
| POST | `/api/buyer/organization/resubmit` | Resubmit |

### catalogue (1)
| Method | Path | Summary |
|---|---|---|
| GET | `/api/catalogue/access` | Catalogue Access |

### portal (8)
| Method | Path | Summary |
|---|---|---|
| GET | `/api/portal/dashboard` | Dashboard |
| GET | `/api/portal/notifications` | List Notifications |
| POST | `/api/portal/notifications/read-all` | Read All Notifications |
| POST | `/api/portal/notifications/{notification_id}/read` | Read Notification |
| GET | `/api/portal/catalogue/facets` | Catalogue Facets |
| GET | `/api/portal/products` | List Products |
| GET | `/api/portal/products/{product_id}` | Get Product |
| GET | `/api/portal/batches/{batch_id}` | Get Batch |

### rfqs (12)
| Method | Path | Summary |
|---|---|---|
| GET | `/api/portal/rfq-form` | Rfq Form |
| POST | `/api/portal/rfqs` | Submit Rfq |
| GET | `/api/portal/rfqs` | List Rfqs |
| GET | `/api/portal/rfqs/{rfq_id}` | Get Rfq |
| GET | `/api/portal/rfqs/{rfq_id}/documents/{document_id}` | Download Rfq Document |
| POST | `/api/portal/rfqs/{rfq_id}/respond` | Respond To Rfq |
| POST | `/api/portal/rfqs/{rfq_id}/cancel` | Cancel Rfq |
| GET | `/api/portal/quotations` | List Quotations |
| GET | `/api/portal/quotations/{quotation_id}` | Get Quotation |
| POST | `/api/portal/quotations/{quotation_id}/accept` | Accept Quotation |
| POST | `/api/portal/quotations/{quotation_id}/reject` | Reject Quotation |
| POST | `/api/portal/quotations/{quotation_id}/negotiate` | Negotiate Quotation |

### portal-orders (10)
| Method | Path | Summary |
|---|---|---|
| GET | `/api/portal/orders` | List Orders |
| GET | `/api/portal/orders/{order_id}` | Get Order |
| POST | `/api/portal/orders/{order_id}/payments` | Report Payment |
| GET | `/api/portal/payments` | List Payments |
| GET | `/api/portal/payments/{payment_id}/documents/{document_id}` | Payment Document |
| GET | `/api/portal/shipments` | List Shipments |
| GET | `/api/portal/shipments/{shipment_id}` | Get Shipment |
| GET | `/api/portal/shipments/{shipment_id}/documents/{document_id}` | Shipment Document |
| GET | `/api/portal/documents` | Shared Documents |
| GET | `/api/portal/documents/{document_id}/file` | Shared Document File |

### admin (7)
| Method | Path | Summary |
|---|---|---|
| GET | `/api/admin/buyers` | List Buyers |
| GET | `/api/admin/buyers/{org_id}` | Get Buyer |
| GET | `/api/admin/buyers/{org_id}/documents/{document_id}` | Download Buyer Document |
| POST | `/api/admin/buyers/{org_id}/decision` | Decide |
| POST | `/api/admin/buyers/{org_id}/suspend` | Suspend |
| POST | `/api/admin/buyers/{org_id}/reinstate` | Reinstate |
| GET | `/api/admin/buyers/{org_id}/audit` | Buyer Audit |

### admin-staff (10)
Requires `staff:manage`. Responses use `{"user": {...}}`.
| Method | Path | Summary |
|---|---|---|
| GET | `/api/admin/staff` | List staff: `q`, `role`, `department`, `status` (active, disabled, invited), `invitation` (pending, expired, accepted, revoked), `sort`, `order`, `page`, `page_size`; returns `status_counts` |
| GET | `/api/admin/staff/roles` | Role and permission matrix, which roles the caller may grant, departments |
| GET | `/api/admin/staff/{user_id}` | Profile with permissions and the latest 50 audit events by or about the person |
| POST | `/api/admin/staff` | Invite (`email`, `full_name`, `phone`, `department`, `role`); 30 per hour per administrator |
| PATCH | `/api/admin/staff/{user_id}` | Update details (`full_name`, `phone`, `department`); also accepts `role` and `status` with the same checks as below |
| POST | `/api/admin/staff/{user_id}/role` | Change role (`role`, `reason`); signs the person out |
| POST | `/api/admin/staff/{user_id}/status` | Activate or deactivate (`status`: active or disabled, `reason`); deactivation signs out |
| POST | `/api/admin/staff/{user_id}/invitation/resend` | New single-use link (the old one stops working); 5 per hour per invitee |
| POST | `/api/admin/staff/{user_id}/invitation/revoke` | Revoke an open invitation (`reason`) |
| POST | `/api/admin/staff/{user_id}/mfa/reset` | Reset two-step sign-in (`note`) |

Errors: `409 self_change`, `409 last_super_admin`, `403 escalation` (granting permissions the caller does
not hold), `403 forbidden`, `409 invitation_pending`, `409 no_open_invitation`, `409 stale_version`,
`503 audit_unavailable` (the change could not be audited and was undone).

### admin-audit (3)
Requires `audit:view` (compliance and super administrators). There are no create, update or delete endpoints.
| Method | Path | Summary |
|---|---|---|
| GET | `/api/admin/audit-logs` | List events, newest first. Filters: `from`, `to` (dates, inclusive, UTC), `actor` (user id), `role`, `module`, `action` (exact, or a prefix such as `staff`), `outcome` (success, failure, denied), `q` (event id, record id, request id, email, or a reference such as `SO-2026-00001`), `target_type`, `target_id`; `order`, `page`, `page_size` |
| GET | `/api/admin/audit-logs/export` | CSV of up to 5,000 matching events; the export is itself audited; 10 per hour per user |
| GET | `/api/admin/audit-logs/{event_id}` | One event with before/after values, metadata, reason, user agent, affected-record label and other events of the same request |

### admin-exports (9)
| Method | Path | Summary |
|---|---|---|
| GET | `/api/admin/exports/buyers` | Buyers CSV (`buyers:verify`; the list's search: `status`, `q`, `date_field`, `from`, `to`, `sort`) |
| GET | `/api/admin/exports/rfqs` | RFQs CSV (`rfqs:manage`; `status`, `assigned`, `q`, `date_field`, `from`, `to`, `sort`) (P7) |
| GET | `/api/admin/exports/quotations` | Quotations CSV (`quotations:prepare`; `status`, `q`, `date_field`, `from`, `to`, `sort`) (P7) |
| GET | `/api/admin/exports/products` | Products CSV (`products:manage` or `inventory:view`; `status`, `q`) |
| GET | `/api/admin/exports/manufacturers` | Manufacturers CSV (`manufacturers:view` or `products:manage`; `status`, `verification`, `q`) |
| GET | `/api/admin/exports/inventory` | Batches CSV (`inventory:view`; `status`, `quality`, `q`, `in_stock`) |
| GET | `/api/admin/exports/orders` | Orders CSV (`orders:view`; `status`, `q`, `date_field`, `from`, `to`, `sort`) |
| GET | `/api/admin/exports/payments` | Payments CSV (`payments:record`; the payment list's search: `status`, `q`, `order`, `buyer`, `date_field`, `from`, `to`, `sort`) |
| GET | `/api/admin/exports/shipments` | Shipments CSV (`shipments:view`; the shipment list's search: `status`, `q`, `order`, `buyer`, `date_field`, `from`, `to`, `sort`) |

Each export returns exactly the rows and fields of the matching list endpoint (up to 5,000 rows), with the same
filters, as `text/csv` with spreadsheet formula escaping. Exports are rate limited (30 per hour per user) and
recorded in the audit log as `<record>.exported` with the row count and filters. Every parameter is validated
before the request is counted against that limit: a malformed or reversed date range, an unknown status, sort or
date field, or an oversized term returns `422` and uses no export quota.

### admin-rfqs (19)
| Method | Path | Summary |
|---|---|---|
| GET | `/api/admin/rfqs` | List Rfqs |
| GET | `/api/admin/rfqs/{rfq_id}` | Get Rfq |
| GET | `/api/admin/rfqs/{rfq_id}/documents/{document_id}` | Download Rfq Document |
| POST | `/api/admin/rfqs/{rfq_id}/assign` | Assign Rfq |
| POST | `/api/admin/rfqs/{rfq_id}/notes` | Add Note |
| POST | `/api/admin/rfqs/{rfq_id}/decision` | Decide Rfq |
| POST | `/api/admin/rfqs/{rfq_id}/quotation` | Create Quotation |
| GET | `/api/admin/quotations` | List Quotations |
| GET | `/api/admin/quotations/{quotation_id}` | Get Quotation |
| PUT | `/api/admin/quotations/{quotation_id}` | Update Quotation |
| POST | `/api/admin/quotations/{quotation_id}/submit` | Submit Quotation |
| POST | `/api/admin/quotations/{quotation_id}/approve` | Approve Quotation |
| POST | `/api/admin/quotations/{quotation_id}/return` | Return Quotation |
| POST | `/api/admin/quotations/{quotation_id}/revise` | Revise Quotation |
| POST | `/api/admin/quotations/{quotation_id}/messages` | Message Buyer (refused once the quotation is accepted, rejected, expired or withdrawn) |
| POST | `/api/admin/quotations/{quotation_id}/withdraw` | Withdraw Quotation (`quotations:withdraw`; body `version`, `reason` 10–1000 chars). Only a sent, viewed or in-negotiation quotation with no order: `409 invalid_transition`, `409 order_exists`, `409` on a stale `version`, `409 quotation_expired` when its validity has already ended (it is then marked expired, with the usual `quotation.expired` audit record and notices, and nothing is withdrawn; a quotation is valid through the end of its last valid day, UTC). Keeps every revision, the published copy and history; closes the RFQ (`outcome: withdrawn`); audit `quotation.withdrawn` with the reason; buyer notified (without the reason) |
| GET | `/api/admin/notifications` | List Notifications |
| POST | `/api/admin/notifications/read-all` | Read All |
| POST | `/api/admin/notifications/{notification_id}/read` | Read One |

### admin-orders (21)
| Method | Path | Summary |
|---|---|---|
| GET | `/api/admin/orders` | List Orders |
| POST | `/api/admin/orders` | Create Order |
| GET | `/api/admin/orders/{order_id}` | Get Order |
| GET | `/api/admin/orders/{order_id}/allocation-plan` | Allocation Plan |
| POST | `/api/admin/orders/{order_id}/review/{step}` | Review Order |
| POST | `/api/admin/orders/{order_id}/allocate` | Allocate Order |
| POST | `/api/admin/orders/{order_id}/cancel` | Cancel Order |
| POST | `/api/admin/orders/{order_id}/payments` | Staff Record Payment |
| GET | `/api/admin/payments` | List Payments (`payments:view`). Search below |
| GET | `/api/admin/payments/{payment_id}/documents/{document_id}` | Payment Document |
| GET | `/api/admin/payments/{payment_id}` | Get Payment: the payment, its `history` (with actor names), `buyer`, `order` (reference, status, total), `order_payments` (the order's verified/pending/balance and schedule), `schedule_position` (how this payment sits against the advance and balance; `null` without a schedule), `can_verify`, `can_reject`, `review_blocked` (why this user cannot verify or reject a pending payment, e.g. they recorded it; `null` otherwise, and for users without `payments:verify`), `can_void`, `void_blocked`, documents, and `audit` (only with `audit:view`) |
| POST | `/api/admin/payments/{payment_id}/verify` | Verify Payment (`payments:verify`; body `bank_reference`, `received_on`, optional `note`). Four-eyes (P4): the person who recorded the payment gets `403 four_eyes` (whatever their role, super administrators included), and the refused attempt is audited as `payment.verify_refused` with outcome `denied`; another finance user, or a super administrator who did not record it, decides it. `409 invalid_transition` once the payment is decided. Audit `payment.verified`; buyer notified |
| POST | `/api/admin/payments/{payment_id}/reject` | Reject Payment (shown as "Not received"; `payments:verify`; body `reason`). Four-eyes (P4): the person who recorded the payment gets `403 four_eyes` (whatever their role, super administrators included), and the refused attempt is audited as `payment.reject_refused` with outcome `denied`; another finance user, or a super administrator who did not record it, decides it. `409 invalid_transition` once the payment is decided. Audit `payment.rejected`; buyer notified |
| POST | `/api/admin/payments/{payment_id}/void` | Void Payment (`payments:void`; body `reason` 10–1000 chars). Only a payment awaiting verification: `409 invalid_transition` for verified, not-confirmed or voided payments; `403 four_eyes` for the person who recorded it. Status becomes `cancelled` (shown as "Voided") with a `void` record; nothing is deleted; audit `payment.voided`; buyer notified. The reason is shared with the buyer: it is sent word for word in the notification and email and returned as `void_reason` on the buyer's payment record |
| POST | `/api/admin/orders/{order_id}/shipments` | Create Shipment |
| GET | `/api/admin/shipments` | List Shipments (`shipments:view`). Search below |
| GET | `/api/admin/shipments/{shipment_id}` | Get Shipment |
| PATCH | `/api/admin/shipments/{shipment_id}` | Update Shipment |
| POST | `/api/admin/shipments/{shipment_id}/status` | Shipment Status |
| POST | `/api/admin/shipments/{shipment_id}/documents` | Upload Shipment Documents |
| GET | `/api/admin/shipments/{shipment_id}/documents/{document_id}` | Shipment Document |

**Payment and shipment search.** Both lists accept the same query parameters, all applied in the database
(one query, indexed sort, `skip`/`limit`); nothing loads the whole collection.

| Parameter | Payments | Shipments |
|---|---|---|
| `status` | payment status | shipment status |
| `q` (≤100) | payment reference, transaction reference, bank reference recorded at verification, order reference, buyer legal name | shipment reference, tracking reference, carrier, order reference, buyer legal name |
| `order` (≤40) | order reference (part of it) | order reference (part of it) |
| `buyer` (≤100) | buyer company legal name (part of it) | buyer company legal name (part of it) |
| `date_field` | `paid` (payment date, default) or `recorded` | `created` (default), `dispatched`, `eta`, `delivered` |
| `from`, `to` | ISO dates, whole UTC days, both inclusive; `422` if `to` is before `from` | same |
| `sort` | `recent` (default), `oldest`, `paid_desc`, `paid_asc` | `updated` (default), `created`, `eta` |
| `page`, `page_size` | 1–1000, 1–100 | 1–1000, 1–100 |

Text is matched case-insensitively as a literal substring (regular-expression characters are escaped). Unknown
`sort` or `date_field` values return `422`. `status_counts` counts per status within the current search (the
status filter itself aside). The order and buyer lookups match at most 500 orders or companies per term. The
search does not change who may call the list: payments need `payments:view`, shipments `shipments:view`.

### admin-inventory (20)
| Method | Path | Summary |
|---|---|---|
| GET | `/api/admin/warehouses` | List Warehouses |
| POST | `/api/admin/warehouses` | Create Warehouse |
| GET | `/api/admin/warehouses/{warehouse_id}` | Get Warehouse (locations, stock per location, activity) |
| PUT | `/api/admin/warehouses/{warehouse_id}` | Update Warehouse (status changes are refused here: use deactivate/reactivate) |
| POST | `/api/admin/warehouses/{warehouse_id}/deactivate` | Deactivate Warehouse (`reason`; `409 stock_on_hand` while it holds stock) |
| POST | `/api/admin/warehouses/{warehouse_id}/reactivate` | Reactivate Warehouse (`reason`) |
| POST | `/api/admin/warehouses/{warehouse_id}/locations` | Create Location |
| PUT | `/api/admin/locations/{location_id}` | Update Location |
| GET | `/api/admin/batches` | List Batches |
| POST | `/api/admin/batches` | Create Batch |
| GET | `/api/admin/batches/{batch_id}` | Get Batch |
| POST | `/api/admin/batches/{batch_id}/receive` | Receive Stock |
| POST | `/api/admin/batches/{batch_id}/transfer` | Transfer Stock |
| POST | `/api/admin/batches/{batch_id}/adjust` | Adjust Stock |
| POST | `/api/admin/batches/{batch_id}/reservations` | Reserve Stock |
| POST | `/api/admin/reservations/{reservation_id}/release` | Release Manual Reservation |
| POST | `/api/admin/batches/{batch_id}/quality` | Quality Decision |
| POST | `/api/admin/batches/{batch_id}/release` | Release Decision |
| GET | `/api/admin/stock-movements` | List Movements |
| GET | `/api/admin/inventory/alerts` | Inventory Alerts |

### admin-catalogue (22)
| Method | Path | Summary |
|---|---|---|
| GET | `/api/admin/catalogue-terms` | List Terms |
| POST | `/api/admin/catalogue-terms` | Add Term |
| POST | `/api/admin/catalogue-terms/{term_id}/{action}` | Set Term Status |
| GET | `/api/admin/products` | List Products |
| POST | `/api/admin/products` | Create Product |
| GET | `/api/admin/products/{product_id}` | Get Product |
| PUT | `/api/admin/products/{product_id}` | Update Product |
| POST | `/api/admin/products/{product_id}/archive` | Archive Product (`reason`; `409 reserved_stock` / `open_orders`) |
| POST | `/api/admin/products/{product_id}/restore` | Restore Product (`reason`) |
| POST | `/api/admin/products/{product_id}/documents` | Upload Product Documents |
| GET | `/api/admin/products/{product_id}/documents/{document_id}` | Product Document |
| GET | `/api/admin/manufacturers` | List Manufacturers |
| POST | `/api/admin/manufacturers` | Create Manufacturer |
| GET | `/api/admin/manufacturers/{manufacturer_id}` | Get Manufacturer |
| PUT | `/api/admin/manufacturers/{manufacturer_id}` | Update Manufacturer |
| POST | `/api/admin/manufacturers/{manufacturer_id}/permissions` | Add Manufacturer Permission |
| POST | `/api/admin/manufacturers/{manufacturer_id}/archive` | Archive Manufacturer (`reason`; `409 in_use` / `stock_on_hand`) |
| POST | `/api/admin/manufacturers/{manufacturer_id}/restore` | Restore Manufacturer (`reason`) |
| POST | `/api/admin/manufacturers/{manufacturer_id}/verification` | Verify Manufacturer (`manufacturers:verify`) |
| POST | `/api/admin/manufacturers/{manufacturer_id}/documents` | Upload Manufacturer Documents |
| GET | `/api/admin/manufacturers/{manufacturer_id}/documents/{document_id}` | Manufacturer Document |
| GET | `/api/admin/dashboard` | Dashboard |

### admin-compliance (17)
| Method | Path | Summary |
|---|---|---|
| GET | `/api/admin/compliance/countries` | List Countries |
| POST | `/api/admin/compliance/countries` | Create Country |
| GET | `/api/admin/compliance/countries/{code}` | Get Country |
| PUT | `/api/admin/compliance/countries/{code}` | Update Country |
| POST | `/api/admin/compliance/countries/{code}/requirements` | Add Requirement |
| POST | `/api/admin/compliance/countries/{code}/requirements/{item_id}/remove` | Remove Requirement |
| POST | `/api/admin/compliance/countries/{code}/restrictions` | Add Restriction |
| POST | `/api/admin/compliance/countries/{code}/restrictions/{item_id}/remove` | Remove Restriction |
| POST | `/api/admin/compliance/countries/{code}/sources` | Add Source |
| POST | `/api/admin/compliance/countries/{code}/sources/{item_id}/remove` | Remove Source |
| POST | `/api/admin/compliance/countries/{code}/review` | Review Country |
| GET | `/api/admin/compliance/eligibility` | Eligibility Matrix |
| POST | `/api/admin/compliance/eligibility` | Open Eligibility |
| GET | `/api/admin/compliance/eligibility/{record_id}` | Get Eligibility |
| POST | `/api/admin/compliance/eligibility/{record_id}/decision` | Decide Eligibility |
| GET | `/api/admin/compliance/shipments/{shipment_id}/export-documents` | Export Documents |
| POST | `/api/admin/compliance/export-documents/{row_id}` | Set Export Document |

### admin-documents (7)
| Method | Path | Summary |
|---|---|---|
| GET | `/api/admin/documents` | List Documents |
| POST | `/api/admin/documents` | Upload Document |
| GET | `/api/admin/documents/owners` | Owner Options |
| GET | `/api/admin/documents/{document_id}` | Get Document |
| GET | `/api/admin/documents/{document_id}/file` | Download Document |
| POST | `/api/admin/documents/{document_id}/verify` | Verify Document |
| POST | `/api/admin/documents/{document_id}/withdraw` | Withdraw Document |

### enquiries (1)
| Method | Path | Summary |
|---|---|---|
| POST | `/api/enquiries` | Submit Enquiry |

### admin-enquiries (20)
| Method | Path | Summary (permission) |
|---|---|---|
| GET | `/api/admin/enquiries` | List with summary counts (`enquiries:view`). Filters `status`, `kind`, `priority`, `country`, `assigned` (`me`, `unassigned`, staff id), `from`/`to` (submission date), `archived` (`active`, `archived`, `all`, or `deleted` with `enquiries:restore`), `q`; `sort`, `order`, `page`, `page_size` |
| GET | `/api/admin/enquiries/export` | CSV of the filtered list (`enquiries:view` + `enquiries:export`); also at `/api/admin/exports/enquiries` |
| GET | `/api/admin/enquiries/assignees` | Active staff who can handle enquiries (`enquiries:view`) |
| GET | `/api/admin/enquiries/permissions` | Enquiry permission matrix per role (`enquiries:manage_permissions`) |
| PUT | `/api/admin/enquiries/permissions/{role}` | Set a role's enquiry permissions (`enquiries:manage_permissions`; only permissions you hold yourself; only a super admin changes the super admin role) |
| POST | `/api/admin/enquiries` | Create an enquiry from the back office (`enquiries:create`; assigning, a non-default status or priority need those permissions too) |
| GET | `/api/admin/enquiries/{enquiry_id}` | Full detail; notes and communications only with `enquiries:view_notes` (`enquiries:view`) |
| PATCH | `/api/admin/enquiries/{enquiry_id}` | Edit details and follow-up date, with `version` (`enquiries:edit`) |
| POST | `/api/admin/enquiries/{enquiry_id}/status` | Validated status transition, with `version` (`enquiries:change_status`) |
| POST | `/api/admin/enquiries/{enquiry_id}/priority` | Priority, with `version` (`enquiries:change_priority`) |
| POST | `/api/admin/enquiries/{enquiry_id}/assign` | Assign, reassign or unassign, with `version` (`enquiries:assign`) |
| POST | `/api/admin/enquiries/{enquiry_id}/notes` | Internal note (`enquiries:add_notes`) |
| POST | `/api/admin/enquiries/{enquiry_id}/communications` | Log a call, email or meeting: `channel`, `direction`, optional `occurred_on` (not in the future), `summary` (`enquiries:add_notes`) |
| POST | `/api/admin/enquiries/{enquiry_id}/archive` | Archive with `reason` and `version` (`enquiries:archive`) |
| POST | `/api/admin/enquiries/{enquiry_id}/restore` | Restore from the archive with `reason` and `version` (`enquiries:restore`) |
| DELETE | `/api/admin/enquiries/{enquiry_id}` | Soft delete with `reason` and `version` (`enquiries:delete`); only archived, rejected or closed enquiries, never qualified or converted (`409 retention_protected`) |
| POST | `/api/admin/enquiries/{enquiry_id}/undelete` | Bring a soft-deleted enquiry back, with `reason` (`enquiries:restore`) |
| POST | `/api/admin/enquiries/{enquiry_id}/attachments` | Upload attachments (`enquiries:edit`) |
| GET | `/api/admin/enquiries/{enquiry_id}/attachments/{document_id}` | Download an attachment, audited (`enquiries:view`) |

`POST /api/enquiries` (public, CSRF-protected) answers `201 {reference, duplicate: false, message}` once the
enquiry is stored, or `200 {reference, duplicate: true, message}` when the same answers were already received
(same `client_token`, or the same answers within 24 hours). It never returns staff fields. Errors: `422
validation_error` with `fields`, `422 submission_rejected` (honeypot), `429 rate_limited` (5 per hour per IP,
3 per hour per email).

Every staff endpoint checks its own `enquiries:*` permission and answers `403` without it. The permissions
come from the role, with any saved per-role enquiry policy (`rbac_policies`) applied on every request.
Changes carry the enquiry `version` (`409 stale_version` on a conflict); archived enquiries are read-only
(`409 archived`). Every change, export, attachment download and permission change is written to the audit log.

### health (1)
| Method | Path | Summary |
|---|---|---|
| GET | `/api/health` | Health |
