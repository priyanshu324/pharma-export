# Admin panel gap analysis (7 Dec 2026)

Audit of all 17 admin modules against the "complete management system" brief. Nothing was changed while
preparing it. Every status below comes from reading the code and from probes against the running app
(development accounts: super, sales, compliance, inventory and finance admin; there is no development
operations admin account, so that role is covered by the automated tests only).

How it was checked:

- **Routes and permissions**: every `/api/admin` route was listed from the running FastAPI app together with the
  permission dependencies it enforces (148 routes; all require `admin:access` plus a module permission, except
  controlled documents and notifications, which check per record in the handler).
- **API probe**: as each role, every module list and its first record were fetched, and 31 protected writes
  were sent against a record id that does not exist (so nothing changed). A role without the permission must
  get `403 forbidden`; a role with it gets `404`/`409`/`422`.
- **Page probe**: every admin list and detail page was rendered as each role.
- **Data check**: every collection was validated against its own `$jsonSchema`.
- **Audit coverage**: every write endpoint was checked for an audit record (directly or through its helper).

Statuses: **C** complete, **P** partially complete, **M** missing, **B** broken, **N/A** not applicable
(deliberately not offered because it would break a business or compliance rule).

### Status after Batches 1 and 2 (7 Dec 2026)

The tables below are the audit as found, updated in place where a batch closed a gap (marked "Batch 1" or
"Batch 2").

- **Batch 1 (done):** SO-2026-00001 converted to the current order format under decision 6.1(a), with a
  dry run, fingerprint approval, backup and an `order.migrated` audit record; its order page opens for every
  role that may see it (2.1).
- **Batch 2 (done):**
  - payment detail page (3.3);
  - payment void (3.4);
  - quotation withdrawal (3.2);
  - server-side payment and shipment search, with search-aware CSV exports (list table).

  Two new permissions: `payments:void` (finance) and `quotations:withdraw` (sales); super administrators hold
  both. Neither deletes anything; both need a reason and are audited.
- **Still open:**
  - buyer correction (3.1, decision 6.4: approved, not built);
  - batch detail correction (3.5);
  - sorting and date ranges on the other lists (Batch 3);
  - per-module permissions (decision 6.2: not now).

## 1. Module matrix

| Module | List | Detail | Create | Edit | Archive | Restore | Delete | Search/Filters | Permissions | Audit |
|---|---|---|---|---|---|---|---|---|---|---|
| Dashboard | C | N/A | N/A | N/A | N/A | N/A | N/A | N/A | C | N/A (read only) |
| Enquiries | C | C | C | C | C | C | C (soft, retention-protected, restorable) | C | C (configurable per role) | C |
| Buyers | C | C | N/A (buyers register themselves) | M (see 3.1) | C (suspend) | C (reinstate) | N/A | P | C | C |
| RFQs | C | C | N/A (buyer submits) | N/A (buyer's request; staff decide or ask for information) | N/A (closed by status) | N/A | N/A | P | C | C |
| Quotations | C | C | C (from approved RFQ) | C (draft edit, revisions) | C (withdraw, Batch 2) | N/A | N/A | P | C (four-eyes) | C |
| Orders | C | C (fixed in Batch 1) | C (from accepted quotation) | N/A (approval steps only) | C (cancel) | N/A | N/A | P | C | C |
| Payments | C | C (Batch 2) | C (recorded on the order) | N/A (financial record) | C (void a pending entry, Batch 2) | N/A | N/A | C (Batch 2) | C (recorder cannot verify or void) | C |
| Shipments | C | C | C (Operations only) | C | C (cancel status) | N/A | N/A | C (Batch 2) | C | C |
| Inventory (batches, ledger) | C | C | C | P (no controlled correction of batch details) | C (block, quality reject) | C (release) | N/A (ledger is append-only) | C | C | C |
| Products | C | C | C | C | C | C | N/A | P | C | C |
| Manufacturers | C | C | C | C | C (dependency checks) | C | N/A | P | C | C |
| Warehouses (and locations) | C | C | C | C | C (deactivate) | C (reactivate) | N/A | P | C | C |
| Compliance (country rules) | C | C | C | C | N/A (rules removed item by item, with reason) | N/A | N/A | M (no search; 3 records) | C | C |
| Product eligibility | C | C | C (open a review) | C (new decision) | N/A (rejected/expired status) | N/A | N/A | C | C | C |
| Controlled documents | C | C | C (upload, new version) | N/A (versioned) | C (withdraw) | N/A | N/A | C | C (per owner type) | C |
| Staff management | C | C | C (invite) | C | C (deactivate) | C (reactivate) | N/A | C | C (no escalation) | C |
| Audit logs | C | C | N/A | N/A | N/A | N/A | N/A | C | C | C (immutable; exports audited) |

What "P" means in the Search/Filters column:

| Module | Has | Missing |
|---|---|---|
| Buyers | search, status, pages, CSV | sorting, date range |
| RFQs | search, status, assigned, pages | sorting, date range, CSV |
| Quotations | search, status, pages | sorting, date range, CSV |
| Orders | search, status, pages, CSV | sorting, date range |
| Payments | search (reference, transaction and bank reference, order, buyer), order and buyer filters, status, date range (paid or recorded), sorting, pages, CSV (Batch 2) | — |
| Shipments | search (reference, tracking, carrier, order, buyer), order and buyer filters, status, date range (created, dispatched, ETA, delivered), sorting, pages, CSV (Batch 2) | — |
| Products | search, status, pages, CSV | sorting |
| Manufacturers | search, status, verification, CSV | pages, sorting |
| Warehouses | search, status | CSV (small list) |

Sorting by column and date ranges exist only on Enquiries, Staff and Audit logs. Stock ledger, eligibility,
staff and controlled documents have no CSV export.

## 2. Broken

**2.1 Order detail fails for SO-2026-00001 (HTTP 500 for every role).** The order list works; opening the
order crashes `admin_orders._order_detail` (`'list' object has no attribute 'values'`). The record was saved in
an earlier format: status `pending_approval` (no longer a valid status), approvals stored as a list with
different step names (`sales_review`, `compliance_review`, ...), and no audit trail at all. It is the only
record in the database that fails its collection schema (all other 400+ records pass). The current code and
its tests create and open orders correctly; this is a data problem, not a code regression. It needs a
decision (see 6.1) because it is business data.

## 3. Missing or partial, and what each needs

1. **Buyers: staff cannot correct company details.** Today only the buyer resubmits. If staff should be able
   to correct a typo (address, phone), it needs a controlled edit: `buyers:verify` only, reason required,
   before/after audit, and a material change (legal name, registration, licence) sends the company back to
   verification. Needs a decision (6.4).
2. **Done in Batch 2** (as `quotations:withdraw`, held by sales and super administrators rather than the
   approvers' `quotations:approve`, because withdrawing is a sales decision). **Quotations: no staff withdrawal.** A sent quotation can only expire. A "withdraw" action (sent, viewed or
   negotiation to `withdrawn`, reason required, buyer notified, `quotations:approve`) would cover a pricing
   error found after sending. Needs a new status value.
3. **Done in Batch 2.** **Payments: no detail page.** `GET /api/admin/payments/{id}` exists but the admin panel only shows the list
   and links to the order. A detail page would show the proof documents, history and verify/reject actions.
4. **Done in Batch 2** (finance or super administrators, never the recorder). **Payments: no void.** A pending payment recorded in error can only be rejected (which reads as "the bank
   says no"). The `cancelled` status already exists in the schema but nothing sets it. A void action for
   pending, never-verified payments (by the recorder or finance, reason required, audited) closes this.
5. **Inventory: no controlled correction of batch details.** Lot number, manufacturing and expiry dates cannot
   be corrected after a typo at creation. FEFO depends on the expiry date, so a correction must be narrow:
   only while the batch is quarantined and unreserved, `inventory:release` (quality) approval, reason, and a
   before/after audit record. Quantities stay ledger-only.
6. **List usability:** sorting, date ranges, search and CSV export listed in the table above.
7. **Per-module configurable permissions.** Only Enquiries has role permissions editable in the panel
   (`rbac_policies`). Every other module's permissions are fixed in `rbac.py`. Extending the same
   `rbac_policies` mechanism per module is possible, but segregation of duties (four-eyes quotation approval,
   payment verifier not the recorder, one order approval step per person) must stay enforced in code no matter
   what a policy grants. Needs a decision (6.2).

## 4. Where unrestricted CRUD would break the rules (kept as N/A on purpose)

- **Audit logs**: append-only; no edit or delete endpoint exists, and none should.
- **Stock ledger**: quantities change only through receipt, transfer, adjustment (with reason), reservation and
  release movements; entries are never edited or deleted.
- **Payments**: never edited or deleted; verification by a second person only.
- **Orders**: no free edit; five approval steps, each by its own role and never twice by the same person;
  cancellation releases reservations.
- **Quotations**: changed only through new revisions; approval is four-eyes.
- **RFQs, buyer submissions**: belong to the buyer; staff decide, assign and ask for information.
- **Eligibility and compliance**: human decisions with reasons; nothing is declared eligible automatically;
  eligibility expires.
- **Controlled documents**: versioned and withdrawn, never deleted.
- **Products, manufacturers, warehouses, buyers, staff**: archive, deactivate or suspend instead of delete;
  archiving checks dependencies (for example, a manufacturer with active products or stock cannot be archived).

## 5. Role permissions as enforced

| Module | Super | Sales | Compliance | Inventory | Finance | Operations |
|---|---|---|---|---|---|---|
| Enquiries | all 13 | all but delete, manage permissions | - | - | - | - |
| Buyers | all | view | view, verify, suspend, export | - | - | - |
| RFQs | all | view, assign, decide | - | view | view | - |
| Quotations | all (never own approval) | view, prepare, withdraw | - | view | view, approve | - |
| Orders | all, final approval | view, create, cancel, sales review | view, compliance review | view, allocate (inventory step) | view, finance review | view |
| Payments | all (never own verification or void) | view | - | - | view, record, verify, void, export | view |
| Shipments | all | view | - | **none** | view | view, create, edit, status, documents |
| Inventory | all | - | view, quality release | view, create, receive, transfer, adjust, reserve, release reservations | - | view |
| Products | all | - | view | view, create, edit, archive | - | - |
| Manufacturers | all | - | view, create, edit, archive, verify | view, create, edit, archive (no verify) | - | - |
| Warehouses | all | - | view | view, create, edit, deactivate | - | view |
| Compliance and eligibility | all | view | view, edit, decide | view | view | view |
| Controlled documents | all | per owner type | per owner type, verify | per owner type | per owner type, verify payment documents | per owner type |
| Staff | all (no escalation) | - | - | - | - | - |
| Audit logs | all | - | view, export | - | - | - |

**Inventory versus Operations separation: enforced.** Inventory admin holds no shipment permission: every
shipment write returned `403` for the inventory account in the API probe, and the page probe result is in
section 7. Operations holds no stock, pricing or approval permission. Inventory confirms orders by allocating
batches (stock readiness); Operations creates and executes shipments.

One point to confirm: **quality release** of a batch (quarantine to released, or blocked) sits with Compliance
(`inventory:release`), not Inventory. That keeps quality assurance separate from the people who receive stock.
Inventory releases *reservations*. See 6.3.

## 6. Decisions needed before implementation

1. **SO-2026-00001**: (a) convert it to the current order format (status, approvals, history) with an audit
   record of the migration and a dry run first, or (b) leave the data and make the order page tolerate the old
   format read-only. Recommendation: (a), because the record also fails its schema and has no audit trail.
2. **Per-module configurable permissions** (Batch F): build it now, later, or keep code-defined role permissions.
3. **Quality release**: keep with Compliance (recommended) or move to Inventory.
4. **Buyer details**: allow controlled staff corrections, or keep buyer-only resubmission.

## 7. Page rendering by role

Every admin list page and the first record of every detail page, rendered as each development account.
"Denied" means the page redirected to the dashboard with the "no access" notice; the menu hides those links.

| Page | Super | Sales | Compliance | Inventory | Finance |
|---|---|---|---|---|---|
| Dashboard | ok | ok | ok | ok | ok |
| Enquiries (and permissions) | ok | ok (permissions page denied) | denied | denied | denied |
| Buyers | ok | ok | ok | denied | denied |
| RFQs, Quotations | ok | ok | denied | ok | ok |
| Orders list | ok | ok | ok | ok | ok |
| **Order detail (SO-2026-00001)** | **error** | **error** | **error** | **error** | **error** |
| Payments | ok | ok | denied | denied | ok |
| Shipments (and menu link) | ok (shown) | ok (shown) | denied (hidden) | **denied (hidden)** | ok (shown) |
| Inventory, ledger, products, manufacturers, warehouses | ok | denied | ok | ok | denied |
| Compliance, eligibility, documents | ok | ok | ok | ok | ok |
| Staff, invitations | ok | denied | denied | denied | denied |
| Audit logs | ok | denied | ok | denied | denied |

Screens and API agree for every role: each page a role cannot open also refuses its API calls with `403`.

**Not verifiable with the local data:** the development database has no payments, shipments, eligibility
records or controlled documents, so those detail pages and their actions were checked only by the automated
backend tests (test_orders, test_compliance, test_admin_crud), not by hand. Batch 2 testing should create
real records for them. There is also no development operations admin account; its permissions are covered by
the automated tests only.

## 8. Proposed implementation batches (ordered by the gaps found, not by the original list)

| Batch | Scope | Size |
|---|---|---|
| 1. Fix broken (done) | SO-2026-00001 per decision 6.1; a test that order detail survives every stored order shape | Small |
| 2. Transactions (done) | Payment detail page; payment void; payment and shipment search; quotation withdrawal | Medium |
| 3. List usability | Sorting and date ranges on buyers, RFQs, quotations, orders, payments, shipments, products; manufacturer pages; CSV for RFQs, quotations, eligibility, stock ledger | Medium |
| 4. Inventory correction | Controlled batch detail correction with quality approval | Small to medium |
| 5. Buyers | Controlled company detail correction (if decision 6.4 is yes) | Small |
| 6. Permissions | Per-module role policies on `rbac_policies`, with segregation rules kept in code (if decision 6.2 is yes) | Large |

Recommended next: Batches 1 and 2.

## 9. Test baseline

From the last full run today (7 Dec 2026), before this audit: 361 backend tests passed, TypeScript and ESLint
clean, end-to-end smoke 78/78. The audit itself changed no code.
