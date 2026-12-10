# Database reference

MongoDB 7 (Atlas in production), database `pharma_export`. `python -m app.cli init-db` (or startup
with `INIT_DB_ON_STARTUP=true`) creates every collection with a strict `$jsonSchema` validator
(`validationLevel: strict`, `validationAction: error`), extra rules (for example batch expiry after
manufacture, stock totals consistent with per-location stock, positive payment amounts) and all
indexes. Definitions: `backend/app/db.py`.

Money is stored as `Decimal128`, never floats. Timestamps are UTC `Date`s. References such as
`RFQ-2026-00001` come from the `counters` collection.

## Collections

| Collection | Holds | Notes |
|---|---|---|
| `users` | Staff and buyer accounts | Argon2id `password_hash`; unique `email`; `role`, `status` (active, disabled, invited), `organization_id` for buyers; staff `department`; `invitation` (status pending / accepted / revoked, invited by and at, `expires_at`, send count, accepted or revoked at and by). Invited accounts hold an unusable random password and cannot sign in |
| `organizations` | Buyer companies | Registration details, importer licence, verification status and history |
| `sessions` | Server-side sessions | Only the SHA-256 of the token is stored; idle and absolute expiry; TTL on `expires_at` |
| `auth_tokens` | Email verification, password reset, staff invite tokens | Hashed, single use, TTL |
| `rate_limits` | Fixed-window counters | Keys hold hashed identifiers only; TTL |
| `email_outbox` | Development email copies | Only with `EMAIL_BACKEND=console`; 7-day TTL |
| `notifications` | In-app notifications | 365-day TTL. Notices written by a follow-up carry `key` (follow-up id and recipient), unique, so a repeated run never adds a second copy |
| `payment_locks` | Order-level payment lock (P2) | `_id` = the order's id (one lock per order). `owner` (random token of the holder, null when free), `fence` (incremented on every acquisition; the document is never deleted), `expires_at` (server clock), `holder`, `previous` (the lock before the last acquisition), `intent` (a payment being recorded: payment, audit event, follow-ups). See *Payment concurrency* |
| `follow_ups` | Dependent actions of an audited change (stock release, RFQ close, notices, emails) | Stored with the change; `status` pending / running / done / skipped / failed, `attempts`, `next_attempt_at`, lease, `last_error`, `delivered` (email recipients already sent); see *Audit consistency* |
| `audit_logs` | Append-only record of security and business actions | Actor (id, role and name at the time), action, `module`, `outcome` (success, failure, denied), target, `request_id` (the request's X-Request-ID), IP, user agent, metadata, before/after state, reason, UTC `created_at`. Secrets are redacted before writing. Records written before Phase 2 lack module/outcome; the API derives them from the action |
| `counters` | Sequential references | Atomic `$inc` |
| `products` | Catalogue products | Managed dosage form and therapeutic category; `status` active / inactive / archived; `internal_*` fields never leave staff APIs |
| `catalogue_terms` | Managed vocabularies | Dosage forms and therapeutic categories |
| `manufacturers` | Manufacturer profiles | Licences/permissions, verification, disclosure to buyers; `status` active/archived with `archived_at` (soft delete) |
| `warehouses`, `locations` | Storage sites and locations | Location types decide what can be allocated (quarantine never) |
| `batches` | Batches with per-location stock | `ledger_seq`, `quantity_on_hand / reserved / available`; validator keeps totals consistent |
| `stock_movements` | Inventory ledger | One record per change (receive, transfer, adjust, reserve, release, dispatch); unique `(batch_id, seq)` so gaps are detectable |
| `stock_reservations` | Reservations of batch stock | active / released / dispatched; per order or manual |
| `batch_allocations` | Market restrictions of batches | Staff only |
| `rfqs` | Buyer requests for quotation | Lines, destination, documents, messages, history |
| `quotations` | Quotations (one per RFQ, revised in place) | Pricing in `Decimal128`, approval (four eyes), validity, buyer response; `withdrawn` status with a `withdrawal` record (`by`, `at`, `reason`, `revision`) when staff withdraw an unanswered quotation (the RFQ's `outcome` becomes `withdrawn`) |
| `orders` | Sales orders from accepted quotations | Five approvals (sales, compliance, inventory, finance, final), allocations, history; `payment_schedule` copied from the accepted quotation's `payment_plan` (P5-A; null on legacy orders) |
| `payments` | Reported and recorded payments | `pending_verification` / `verified` / `rejected` / `cancelled` (shown as "Voided", with a `void` record: `by`, `at`, `reason`); verifier and rejecter must differ from the recorder (P4; enforced in the update condition too, refused attempts audited as `payment.verify_refused` / `payment.reject_refused`); only a pending payment can be voided, and never by its recorder; nothing is deleted |
| `shipments` | Shipments and events | Status lifecycle; dispatch needs approvals, documents and verified prepayment |
| `country_profiles` | Regulatory profiles (IN, NP, KE) | Authority, requirements, required documents, restrictions, sources, verification, `rules_version` |
| `product_eligibility` | Product × destination decisions | Status, registration, reviewer, approval and review dates, evidence, `rules_version` |
| `controlled_documents` | Versioned document register | Owner (manufacturer, product, batch, buyer, order, shipment, payment), type, expiry, verification, `retention_until`, `buyer_visible`, SHA-256 |
| `export_documents` | Export checklist per shipment | Standard set plus destination rules; mandatory flag; not-applicable reason |
| `rbac_policies` | Saved per-role enquiry permission policies | `scope` (`enquiries`), `role`, `permissions`, `updated_by`, `updated_at`; applied on top of the role's built-in permissions on every request |
| `enquiries` | Website and back-office enquiries | `ENQ-YYYY-NNNNN` reference; contact details (name, contact person, email, phone, company, country, city, address), kind and enquiry type, subject, product interests, quantity, message, source page; status (new, pending, in progress, contacted, qualified, converted, rejected, closed) and priority; `assigned_to`; `follow_up_date`; internal `notes` and `communications` (channel, direction, date, summary); event `history`; archive, restore and soft-delete fields (`archived_at`/`_by`/`_reason`, `restored_*`, `deleted_*`); `created_by`, `updated_by`, `version`; `notification` outcome; `fingerprint` and optional unique `client_token` for duplicate detection; only a keyed hash of the sender's IP; kept as business records (no TTL) |

## Private files (GridFS buckets)

| Bucket | Contents | Served by |
|---|---|---|
| `buyer_documents` | Registration documents of buyer companies | `/api/buyer/documents/*`, `/api/admin/buyers/*/documents/*` |
| `rfq_documents` | RFQ attachments | RFQ endpoints (owning buyer, permitted staff) |
| `payment_documents`, `shipment_documents` | Payment proofs, shipping documents | Order, payment and shipment endpoints |
| `product_documents`, `manufacturer_documents` | Catalogue documents | Admin catalogue endpoints |
| `controlled_files` | Controlled document versions (Phase 8) | `/api/admin/documents/{id}/file`, `/api/portal/documents/{id}/file` (shared only) |

Every download checks permission, sets `Content-Disposition: attachment`, a sandboxing CSP and
`Cache-Control: private, no-store`, and writes an audit entry. File type is determined from the
content (PDF, JPEG, PNG only), names are sanitised and size is capped.

## Indexes (highlights)

- Unique: `users.email`, references on `rfqs/quotations/orders/shipments/payments`,
  `quotations.rfq_id`, `orders.quotation_id`, `(batch_id, seq)` in `stock_movements`,
  `(product_id, country_code)` in `product_eligibility`, `(lineage_id, version)` in `controlled_documents`.
- Lists: `(organization_id, status, updated_at)`, `(status, updated_at)`, `updated_at` and
  `(organization_id, created_at)` on RFQs, quotations, orders and shipments.
- Payment and shipment search (Batch 2): payments `(created_at, _id)`, `(payment_date, _id)` and
  `transaction_reference`; shipments `(created_at, _id)`, `(eta, _id)` and `tracking_reference`, beside the
  existing `(status, …)` and `order_id` indexes. Date ranges and sorts use these; free-text terms are
  case-insensitive substring matches (escaped), so they scan the matching index or collection.
- Audit consistency: a partial index `pending_audit` on `pending_audit.id` in `payments`, `quotations` and
  `orders`, holding only records that carry a marker (normally none). `follow_ups`: `due` on
  `(status, next_attempt_at)` and `source` on `(source.id, status)`. `notifications`: unique partial index
  `followup_key` on `key` (only notices written by a follow-up).
- Payment concurrency (P2): payments `client_token_unique`, unique on `(order_id, recorded_by, client_token)`.
  It is partial, so it covers only payments that carry a token. `payment_locks`: the unique `_id` (one lock per
  order) and a partial `intent_payment` index on `intent.payment._id`. There is no TTL index: an expired lock
  is taken over by the next acquirer.
- Inventory: `(product_id, status, expiry_date)` on batches (FEFO), reservations by batch and order.
- Audit log: by time, target, actor, action, module, outcome, actor role, `request_id` and `metadata.reference`.
- Staff: `(role, status)` and `(invitation.status, invitation.expires_at)` on users.
- TTL: `sessions`, `auth_tokens` (including staff invitation links), `rate_limits`, `email_outbox`, `notifications`.

## Audit consistency (`pending_audit`)

`payments`, `quotations` and `orders` accept an optional `pending_audit` object (validated: `id` objectId,
`action`, `at` date, `status`, `version`, `event`, optional `follow_ups`). It is written only on
**standalone** MongoDB. It goes in the same single-document update as a covered status change:
- payment verify, reject or void;
- quotation withdrawal;
- order review approval, inventory confirmation, or rejection.

It is removed as soon as the audit event with id `pending_audit.id` and the change's follow-ups are stored.
On a replica set or sharded cluster the change, the event and the follow-ups commit in one transaction
instead, and no marker is written.

**Follow-ups** (`follow_ups`, `backend/app/followups.py`) are what a change causes once it is recorded:
- releasing an order's reserved stock on rejection;
- closing the RFQ on a quotation withdrawal;
- buyer and staff notices and buyer emails.

Each follow-up has a fixed `_id` and keeps its source (`collection`, `id`, `action`, `audit_id`), the
original actor (`actor_id`) and the change time (`at`, also used as the notices' `created_at`).

They run after the change and its audit event are stored: in the request, at API startup, by
`maintenance` and by `recover-audits`. A runner claims one with a 5-minute lease. Each handler is idempotent:
- a reservation is released once (claimed in `stock_reservations`);
- a notice is unique by `key`;
- an email recipient is added to `delivered` after the send.

A `guard` (record status) skips a follow-up whose record has moved on, for example a stale review notice.
Failures are retried with backoff (2, 4, 8… up to 60 minutes). After 6 attempts the follow-up becomes
`failed`, is kept, and is alerted on. `recover-audits --retry-failed` makes it due again.

A marker that remains means an audit event still has to be written. Recovery runs at API startup, before
the next covered action on that record, and on demand with `python -m app.cli recover-audits`. It inserts the
marker's event under its fixed id (a repeat is a no-op) and removes the marker. It never writes business
fields. It refuses, keeps the marker and alerts audit viewers when the marker does not match the record:
an action not covered for that collection, an event for another record, a record version older than the
marker's, or no history entry for the change.

## Access and retention

- The application user needs `readWrite` on this database only (plus `dbAdmin` if it applies
  validators at startup). Nobody else needs routine access; use Atlas database auditing for
  administrative access if your plan includes it.
- Controlled documents are kept at least `DOCUMENT_RETENTION_YEARS` (default 8) after upload; there
  is deliberately no delete endpoint. Superseded and withdrawn versions remain for the audit trail.
- Audit logs are append-only from the application's point of view and are not expired. This is not
  cryptographic tamper-proofing: anyone with database write access can still change them, so restrict
  that access and, for stronger assurance, export them regularly to write-once storage.

## Payment concurrency (`payment_locks`, P2)

A payment is recorded only while the recorder holds the order's lock. The lock is acquired atomically: one
find-and-modify that matches a free lock or one whose `expires_at` has passed by the server's `$$NOW`. It
sets a new random `owner` token, `fence + 1` and a 30-second lease. Release, and every write through the lock,
match on `owner` and `fence`, so a holder whose lease expired can neither release nor write through a newer
holder's lock.

Capacity is taken by one fenced single-document write. The holder stores the new payment as the lock's
`intent` (payment, audit event, follow-ups). This works only while its lease holds and no other intent is
outstanding. The intent is then rolled forward and never discarded: the payment is inserted with its fixed
`_id`, then its follow-ups and audit event are stored (both idempotent), and the intent is cleared. Every
acquirer completes a leftover intent before it counts the order's payments. Recovery (`audited.recover_all`:
API startup, `maintenance`, `recover-audits`) completes intents whose lease expired. The protocol is the same
on standalone MongoDB and on a replica set, and needs no transaction.

Payments may carry `client_token` (optional, 16-64 characters), the form's idempotency key. Existing payments
have none and are unchanged.

## Payment terms (P5-A)

`quotations.content.payment_plan` (and the same field in `published.content`) holds the structured payment
terms (validated, optional, so quotations from before P5 stay valid without it):

- `policy`: `standard_70_30` or `custom`;
- `basis`: `percent` or `fixed`;
- `currency`;
- `advance_percent` and `balance_percent` (int 0-100, null for a fixed split);
- `advance_amount`, `balance_amount` and `basis_total` (Decimal128);
- `advance_due` (`before_dispatch`) and `balance_due` (`after_delivery`);
- `advance_description` and `balance_description` (up to 120 characters each);
- `terms`: the generated wording, which is also written to `content.payment_terms` (now up to 500 characters).

`orders.payment_schedule` is the order's own contractual copy, written once when the order is created:

- the plan's fields;
- `source: "quotation"`;
- `quotation_revision`;
- `set_at`;
- `set_by` (who created the order).

The validator now accepts `policy: custom`, null percentages and the new optional fields. Schedules written
before P5 (SO-2026-00001's, from its approved migration, has `source` `legacy-order-format-2026-12` and no
`basis` or `terms`) still validate and read the same; their wording comes from the policy.

No data migration was run. Existing quotations and orders were not rewritten. The validator change is applied
by `init_db` (`collMod`) at the next API start or `python -m app.cli init-db`. It only widens what is
accepted. No indexes were added.

## Dispatch, shelf life, bank transfers and shipments (P5-B to P5-E)

All changes are additive. The validators are widened, and the new indexes are built by `init_db`. No existing
document is rewritten.

- **`shipments`**:
  - `dispatch_intent`: a standalone-MongoDB dispatch in progress, holding `id`, `owner`, `fence`, `lease_until`,
    `phase` (`claiming` | `applying` | `reverting` | `finished`), the finishing update and one entry per line with
    fixed movement ids. It is removed when the dispatch is settled;
  - `pending_audit` (L4 marker), `dispatch_client_token`;
  - `open_order_id`: the order id while the shipment is not cancelled, null after cancellation. Shipments created
    before P5 have no `open_order_id`.
  - Indexes: `pending_audit`, `dispatch_intent`, and `one_open_shipment_per_order` (unique, partial on
    `open_order_id` being an ObjectId).
- **`stock_reservations`**: `status` adds `dispatching` (claimed by a dispatch intent), plus `dispatch_intent_id`
  and its index.
- **`batches`**: `pending_dispatch[]`, a movement being applied by a dispatch: `op`, `seq`, `movement_id`, `at`,
  `balance_after`. It is removed once its ledger movement is written. The ledger reconciliation reports a batch
  with an entry as "dispatch in progress".
- **`stock_movements`**: new type `dispatch_reversal` (a dispatch undone after a line failed).
- **`shelf_life_rules`** (new):
  - fields: `market`, `scope`, `product_id`, `product_name`, `therapeutic_category`, `min_remaining_days`, `basis`,
    `effective_from`, `status` (`proposed` | `approved` | `rejected` | `retired`), `proposed_by`/`at`,
    `decided_by`/`at`, `decision_note`, `history[]`, `version`, `pending_audit`;
  - no rule is seeded; the thresholds are Compliance's to enter.
- **`payments`**:
  - `transaction_reference_key` and `verification.bank_reference_key`: the normalised references (NFKC, upper
    case, white space and `- _ / . : #` removed);
  - index `transaction_reference_key`;
  - unique index `one_payment_per_bank_transfer` on `verification.bank_reference_key`, partial on
    `status: verified`;
  - payments verified before P5-D have no key; lookups normalise their stored text, so they still block a
    duplicate.
- **`follow_ups`**: kinds `record.transition` (a guarded status change with its history entry and audit event) and
  `record.insert` (a record with a fixed id and its audit event).

## Refunds and audit atomicity (P6)

- **`refunds`** (new): `reference` (RF-YYYY-NNNNN, unique), `order_id`, `organization_id`, `payment_id`,
  `payment_reference`, `amount` (Decimal128 > 0), `currency`, `reason`, `status` (requested, approved, rejected,
  cancelled, paid), `requested_by/at`, `decided_by/at`, `decision_note`, `paid` {by, at, bank_reference, paid_on, note},
  `cancelled`, `history[]`, `version`. Indexes: `reference_unique`, `payment_status`, `order`, `status_recent`. Written
  only by follow-ups of the payment change (`record.insert`, `record.transition`); never deleted.
- **`payments`**: `refund_committed` and `refunded` (Decimal128, absent until the first refund). Refund steps push a
  history entry `{status: "verified", refund_id, refund_status, note, actor_id, at}`; the payment's status, amount and
  verification never change. The guards (no more than the amount; four eyes; step order) are part of the update filter.
- **`pending_audit`** markers are now also possible on `organizations` (status in `verification.status`, history in
  `verification.history`), `product_eligibility` and `controlled_documents` (no history: recovery checks that
  `decided_at` / `verification.at` still carries the change's timestamp), `orders` at creation (inserted with the
  marker), and `batches` (stock adjustments: the marker also holds the precomputed ledger entry; recovery inserts the
  audit event and the ledger entry with their fixed ids). `controlled_documents` gains `updated_at`.
- **`follow_ups`**: new kinds `audit.event` (a second event of the same change), `rfq.quoted` (the RFQ follows a sent
  quotation) and `email.users` (named recipients, per-recipient delivery record). `source.collection` may now also be
  `organizations`, `product_eligibility`, `controlled_documents` or `batches`.
- **`stock_movements`**: adjustments carry `audit_id`.
- Rollback after a failed audit write removes counters the change created (it no longer leaves a `0` behind).

## Schedule amendments, receivables, privileged accounts and corrections (P7)

- **`schedule_amendments`** (new): `order_id`, `status` (requested, approving, approved, rejected, cancelled, failed),
  `proposed` and `previous` schedules, `base_set_at` (the `payment_schedule.set_at` the request was based on), `reason`,
  `buyer_agreement`, `requested_by/at`, `decided_by/at`, `decision_note`, `failure`, `history[]`. Unique partial index
  `one_open_per_order` (status requested or approving). Never deleted.
- **`orders`**: `payment_schedule.source` may be `amendment` (with `amendment_id`); `payment_schedule_history[]` keeps
  every replaced schedule with `replaced_at` and `replaced_by_amendment`; `balance_reminders[]` `{at, by, note}`.
  `order.payment_schedule_amended` is an L4-covered change (marker, rollback, recovery like the other order changes).
- **`privileged_requests`** (new): super-admin invitations and elevations awaiting a second super admin; `kind`, `key`
  (email or user id), `role`, `status` (pending, approved, rejected, cancelled, failed; a request older than `expires_at` can no longer be decided), requester, decision.
  Unique partial index `one_pending_per_account`. **`access_reviews`** (new): `reviewed_by`, `note`, `staff` and `flagged` counts, `snapshot` of the accounts reviewed, `created_at`.
- **`batch_corrections`** (new): `batch_id`, `product_id`, `status`, `before`, `after`, `reason`, requester, decision,
  `failure`, `history[]`. Unique partial index `one_open_per_batch`. The batch itself is changed by a guarded update
  matching the `before` values; an audit write failure restores them.
- **`organizations`**: `buyer.details_corrected` is L4-covered; a material correction sets `verification.status` back to
  `pending` and pushes a `verification.history` entry.
- **`maintenance_marks`** (new): `{_id: "<task>:<day>", at}`, so the daily receivables digest runs once per day.
- No migration is needed: every new field is optional and the new collections start empty.

## Monitoring, quarantine and database role (P8)

| Collection | Contents |
|---|---|
| `heartbeats` | `_id: "maintenance"`: last start, last finish, `last_ok_at`, `last_ok`, `detail`, host of the maintenance worker. `_id: "alerts"`: fingerprint and time of the last system-check notice (repeat suppression). Written only by `app.monitoring` |
| `quarantine.files` / `quarantine.chunks` | GridFS bucket of uploads the malware scanner flagged, once per SHA-256 (metadata: `sha256`, `signature`, `size`, `path`, `quarantined_at`). No endpoint serves it; the application role can only insert and read it |

**Database role.** `app/db_roles.py` builds the `pharmaApp` role from the code's own collection list
(`SCHEMAS`, `INDEXES`, GridFS buckets): `find`, `insert`, `update`, `remove`, `listIndexes` on business
collections; **`find`, `insert`, `listIndexes` only** on `audit_logs` and the quarantine; `createIndex` on GridFS
collections (GridFS checks its two indexes on first upload); `listCollections` on the database. No `collMod`,
`drop`, `dropIndex`, `dropDatabase` or access to other databases. Print it with `python -m app.cli db-role`.
A test fails if the application creates a collection the role does not cover.

**Backup manifest.** `python -m app.cli backup-manifest` and `verify-restore` (`app/backup_verify.py`) read every
non-system collection, GridFS included, in `_id` order and hash the exact BSON bytes; see DISASTER_RECOVERY.md.

**Topology.** With `ENVIRONMENT=production` the API and the maintenance command refuse to start unless
`hello` reports a replica set (`setName`) or a sharded cluster (`msg: "isdbgrid"`).
