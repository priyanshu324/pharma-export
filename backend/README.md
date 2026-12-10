# Pharma Export Platform API

FastAPI + MongoDB backend for authentication, buyer registration and buyer
verification. The Next.js site forwards every `/api/*` request here (see
`next.config.ts`), so the browser only ever talks to the website's own origin.

## Run locally

Requires Python 3.11+ and MongoDB 7 (local `mongod`, or an Atlas cluster).

```powershell
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env   # then set SECRET_KEY
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --port 8000
```

Then run the website (`npm run dev` in the project root) and open http://localhost:3000.
API docs (development only): http://127.0.0.1:8000/api/docs

Create the first administrator (the password is prompted, never passed as an argument):

```powershell
.\.venv\Scripts\python.exe -m app.cli create-staff --email you@yourcompany.example --name "Your Name" --role super_admin
```

With `EMAIL_BACKEND=console`, emails (verification and reset links) are printed
in the API log and kept for 7 days in the `email_outbox` collection.

Load the demonstration catalogue (development only; refuses to run in production):

```powershell
.\.venv\Scripts\python.exe -m app.cli seed-demo-catalogue
```

It replaces earlier demo records (`is_demo: true`) with the 12 demonstration
products from `lib/products.ts`, two placeholder manufacturers and test batches
(released, quarantined, expired, sold out and market-restricted).

## Private buyer portal (Phase 4)

`/api/portal/*` serves approved buyers (and staff with `catalogue:view`):
dashboard, notifications, catalogue facets, product search with filters and
pagination, product detail and batch detail.

- **Access**: buyers need an approved company and a confirmed email; suspended,
  rejected or pending companies get `403 buyer_not_approved`.
- **Manufacturers** are named only when their disclosure is `buyers`; others show as
  "disclosed on request" and cannot be used as a filter.
- **Batches** are shown only when released, unexpired, in stock, the product is
  eligible for the buyer's market and the batch is not restricted to other markets.
  Anything else returns 404, exactly like an unknown id.
- **Never returned**: `internal_*` fields (purchase costs, supplier agreements,
  notes), `batch_allocations` and other companies' data. Queries use explicit
  projections and responses use allow-listed serializers.
- **Dashboard** figures come from `rfqs`, `quotations`, `orders`, `shipments` and
  `notifications`, always filtered by the session's company. The RFQ, order and
  logistics workflows that write them arrive in later phases, so they start empty.
  Verification decisions already create notifications.

## RFQs and quotations (Phase 5)

**Buyer** (`/api/portal/rfq-form`, `/api/portal/rfqs*`, `/api/portal/quotations*`; approved buyers only, always
scoped to the session's company): submit an RFQ (products eligible for the chosen destination, quantity, unit,
packaging, delivery point and date, preferred Incoterms® rule, requirements, up to 6 PDF/JPEG/PNG documents),
follow its status, answer information requests, cancel it, and review, accept, reject or negotiate quotations.

**Staff** (`/api/admin/rfqs*`, `/api/admin/quotations*`, `/api/admin/notifications*`): RFQ queue with filters,
buyer information (full file only with `buyers:view`), eligibility and inventory checks recalculated live
(released, in-date, in-stock batches for the destination), assignment to sales staff, internal notes,
approve / reject / request information, then quotation drafting, approval and sending.

Statuses:

- RFQ: `submitted -> under_review -> (info_requested <-> under_review) -> approved -> quoted -> closed`,
  or `rejected` / `cancelled`. `closed` carries an `outcome`: accepted, rejected or expired.
- Quotation: `draft -> pending_approval -> sent -> viewed -> negotiation -> accepted | rejected | expired`.
  An approver can return a quotation to `draft`; sales can start a new revision of an open quotation
  (`sent`, `viewed`, `negotiation` -> `draft`, revision + 1).

Rules enforced on the server:

- **Buyers only ever see `published`**, the last approved and sent revision. Drafts, approval notes, preparer
  and approver names, batch ids and internal notes never appear in buyer responses. While a revision is being
  prepared the buyer sees the previous one as "negotiation" and cannot accept it.
- **Four eyes**: whoever prepared or submitted a quotation cannot approve it. Approval sends it.
- **Acceptance** needs `quotations:respond` (the buyer administrator), an explicit confirmation, the revision the
  buyer reviewed, and a validity date that has not passed (checked in the same atomic update).
- **Concurrency**: every transition matches the current status; edits carry the document `version`, so a stale
  copy cannot overwrite newer work (`409 stale_version`).
- **Expiry**: open quotations past `valid_until` (end of day UTC, counted from sending) expire lazily on reads and
  with `python -m app.cli expire-quotations`, which can also run daily from a scheduler.

**Money** (`app/money.py`): `Decimal` in Python, `Decimal128` in MongoDB (the validator rejects anything else),
decimal strings in the API; floats are refused. Unit prices keep up to 4 decimal places; each line total and
charge is rounded half-up to the currency's minor unit and totals are exact sums. Only USD is enabled; adding a
currency is one entry in `CURRENCIES`. The website's live preview (`lib/rfq/money.ts`) uses BigInt with the
same rules, and the server recomputes every amount on save.

**Audit and notifications**: every action is recorded in `audit_logs` (`rfq.*`, `quotation.*`). Buyers get
in-portal notifications and email for RFQ decisions, information requests, sent and updated quotations, staff
messages and expiry; staff get in-portal notifications for new RFQs, assignments, buyer replies, approvals
waiting, returns, negotiation requests, acceptances, rejections and expiry.

Order and shipment operations are not part of this phase: an accepted quotation closes the RFQ and the team
confirms the order outside the platform.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

The suite runs against a throwaway database on the local `mongod`
(override with `TEST_MONGODB_URI`) and drops it afterwards.

## MongoDB Atlas

1. Create a database user with `readWrite` on the app database, and allow the
   API server's IP in Network Access.
2. Set `MONGODB_URI` to the `mongodb+srv://…` string and `MONGODB_DB`.
3. Collections, `$jsonSchema` validators and indexes are created at startup. If the
   app user has no `dbAdmin` rights, set `INIT_DB_ON_STARTUP=false` and run
   `python -m app.cli init-db` once per deploy with an admin user.

## Roles (least privilege)

| Role | Can do |
| --- | --- |
| Public visitor | Public pages, website enquiries, register, sign in, accept a staff invitation |
| Registered buyer (`buyer`) | Own company status; private catalogue once approved; submit RFQs; read quotations |
| Buyer administrator (`buyer_admin`) | As above, plus upload documents, resubmit, accept/reject/negotiate quotations, report payments |
| Sales administrator | Enquiries; buyer companies (not documents); catalogue; RFQs; prepare quotations; create orders and the sales review |
| Compliance administrator | Buyer verification and documents; suspend/reinstate; compliance reviews; batch release; manufacturers; country rules; eligibility; audit log |
| Inventory administrator | Products, batches, warehouses, stock movements and adjustments; reservations and inventory confirmation (no shipments) |
| Finance administrator | Approve or return quotations (never their own); finance review; record and verify payments |
| Operations administrator | Shipments: creation, documents, export checklist, dispatch, tracking and delivery; read-only orders, stock and payments |
| Super administrator | All staff permissions, plus staff accounts and roles (still subject to four-eyes approval) |

Permissions live in `app/security/rbac.py` and are checked on every request; the full matrix is in
`docs/RBAC.md`. Private catalogue access additionally needs an approved company and a confirmed email.
There is no invite flow for additional buyer users yet; the `buyer` role is ready for it. Staff are
invited from the back office (single-use links); `python -m app.cli create-staff` remains for the first
super administrator.

## Security design

- **Passwords**: Argon2id; 12–128 characters, common/personal passwords rejected.
  The `users` validator rejects anything that is not an Argon2id hash.
- **Sessions**: random 256-bit token in an HttpOnly, SameSite=Lax cookie
  (`__Host-` + Secure in production); only its SHA-256 is stored. Idle and
  absolute expiry (shorter for staff); rotated at sign-in; revoked on sign-out,
  password reset, suspension and role change. Users can list and revoke devices.
- **CSRF**: Origin check plus a signed double-submit token bound to the session.
- **Rate limits** (MongoDB, shared across instances): sign-in per IP and per
  email, registration, password reset, verification and uploads.
- **No account enumeration**: registration, resend and forgot-password give the
  same answer whether or not the email exists.
- **One-time links** (verification, reset, staff invite): single use, expiring,
  stored hashed, and carried in the URL fragment so they never reach server logs.
- **Uploads**: PDF/JPEG/PNG verified by file signature, 10 MB each, stored in
  GridFS, downloaded as attachments only, and every download is audited.
- **Audit trail**: `audit_logs` records sign-ins, failures, uploads, downloads,
  decisions and staff changes. There is no API to edit or delete it.

## Collections

`users`, `organizations` (buyer companies with verification status and history),
`sessions`, `auth_tokens`, `audit_logs`, `rate_limits`, `email_outbox` (dev only),
`manufacturers`, `products`, `batches`, `batch_allocations`, `rfqs`, `quotations`, `counters`
(yearly RFQ/quotation numbers), `orders`, `shipments`, `notifications`, and the GridFS buckets
`buyer_documents` and `rfq_documents`. Schemas and indexes: `app/db.py`.

## Production checklist

`ENVIRONMENT=production` refuses to start unless `COOKIE_SECURE=true`,
`EMAIL_BACKEND=smtp`, `EMAIL_FROM` is set and `FRONTEND_ORIGIN` is https.
Serve the site over HTTPS, run the API behind it on a private network, set
`TRUSTED_PROXIES` to the Next.js server's address, and set `BACKEND_URL` for Next.js.
