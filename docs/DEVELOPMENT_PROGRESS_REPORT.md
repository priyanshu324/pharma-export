# Development Progress Report

Report date: 29 November 2026
Project: Pharmaceutical Export Procurement Platform (`pharma-export-website`)
Location: `E:\workspace\health`

## How this report was produced

- The project is **not a git repository**, so there is no commit history or diff to read. "Work
  completed" was established from the source code, the existing documentation in `docs/`, file
  modification dates, and checks run while writing this report.
- No feature work was done in the session that produced this report. It is a snapshot of the
  project as it stands, re-verified where possible.
- Statements marked **Verified** were checked in this session. Statements marked **Per docs** come
  from the project's own documentation (`docs/PRODUCTION_READINESS.md` and others) and were not
  re-checked here.
- No completion percentages are given.

> **Updates, 29 November 2026 (later the same day):** the public contact and request-a-quote forms
> are connected to the API, and the enquiry system was then completed: phone and product interests,
> spam and duplicate protection, the contacted / qualified / converted / closed pipeline, staff
> assignment, internal notes, history, staff email notifications with recorded failures, and
> `/admin/enquiries/[id]`. Sections below reflect this; the changes are listed under "Enquiries
> wiring" and "Enquiry system completed" in section 8.

### Checks run for this report (29 Nov 2026)

| Check | Command | Result |
|---|---|---|
| API unit and integration tests | `pytest -q -p no:cacheprovider` (throwaway DB on local MongoDB) | **297 passed, 0 failed** (257 existing + 40 enquiry tests), 1 deprecation warning |
| TypeScript | `tsc --noEmit --incremental false` | **0 errors** |
| ESLint | `eslint` | **0 problems** |
| End-to-end smoke test (dev servers: Next.js on :3000, FastAPI on :8000) | `node scripts/e2e-smoke.mjs` with the local dev test accounts | **53 passed, 0 failed** (51 before the enquiries work, plus the admin enquiries page and a buyer refusal) |
| Enquiry forms in the browser | Browser pane against the dev servers | Quote and contact enquiries sent (with phone); repeat answers shown as "already received"; a double click sends one request; an invalid phone is flagged before sending; failure panel shown with the API stopped; on `/admin/enquiries/[id]` the sales test account assigned, noted and qualified an enquiry; no horizontal scroll at 375 px on both forms |
| Mobile width check (375 px) | Browser pane, `/`, `/products`, `/request-quote`, `/register` | No horizontal scroll on those four pages |

Not run in this session: `next build` (production build), `npm audit`, Docker image builds.

---

## 1. Project status

**Current phase:** Phase 9 (production hardening) is complete, and staff two-step sign-in was added
after it. The project is in a **pre-launch / staging-ready** state: the code is feature-complete for
the planned scope, but it has not been deployed and several launch blockers are business or
infrastructure tasks, not code.

**Overall status:** Feature development for Phases 1–8 is done and covered by automated tests.
Remaining work is launch preparation (real data, legal pages, deployment) plus a few development
gaps listed in sections 7 and 9.

### Features completed (backed by code and passing tests)

- Public marketing website: home, about, products, product detail, markets, market detail,
  quality and compliance, contact, request a quote; SEO metadata, sitemap, robots, Open Graph image.
- Website enquiries: contact, business enquiry and quote forms send to `POST /api/enquiries`
  (honeypot, rate limits, duplicate detection); sales staff are notified in the back office and by
  email and work enquiries on **Admin → Enquiries** and `/admin/enquiries/[id]` (assign, status
  pipeline, internal notes, history); optional copy to a team inbox.
- Authentication: sign-in, sign-out, sign-out everywhere, session list and revocation, email
  verification, forgot/reset password, server-side sessions, CSRF protection, rate limits.
- Staff two-step sign-in (TOTP authenticator app, recovery codes, super-admin reset, CLI reset).
- Buyer registration wizard (4 steps, document upload) and staff verification workflow
  (approve, reject, request information, suspend, reinstate).
- Private buyer portal: dashboard, notifications, catalogue with filters, product and batch detail,
  RFQ submission, RFQ list/detail, quotations (accept / reject / negotiate), orders, payments
  (report payment), shipments, shared documents, account page.
- Staff back office: dashboard, buyers, RFQs, quotations (four-eyes approval), orders (five-step
  approval), payments (verification by a second person), shipments, inventory (FEFO allocation,
  ledger, reservations, quality/release decisions), products, manufacturers, warehouses,
  compliance (country profiles, eligibility matrix, gates), controlled documents register.
- Audit log of security and business actions; in-app and email notifications.
- Deployment files: Dockerfiles, docker-compose with Caddy, backup script, environment examples.
- Documentation set in `docs/`.

### Features in progress

None are partially written in the code. The items below are known gaps, not work in progress:

- Language selector is a visual placeholder (English only).

### Features not started

- Privacy policy and terms & conditions pages (footer shows "Coming soon").
- Malware scanning of uploaded files.
- Invite flow for additional buyer users within a company (the `buyer` role exists for it).
- Payment gateway or bank integration (out of scope by design: payments are reconciled manually).
- Additional languages.
- QR code display for MFA setup (staff type the key or use the `otpauth://` link).

---

## 2. Pages developed

66 `page.tsx` routes plus `robots.ts`, `sitemap.ts`, `opengraph-image.tsx`, `error.tsx`,
`global-error.tsx` and `not-found.tsx`.

"E2E" means the page returned 200 in the end-to-end smoke test run for this report. Detail pages
(`[id]`) were not in the smoke test.

### Public website

| Page | Route | Implemented functionality | Frontend | Backend integration |
|---|---|---|---|---|
| Home | `/` | Hero, trust features, product categories, markets, about, CTA | Done, E2E | None needed (static) |
| About | `/about` | Company story, process, imagery | Done, E2E | None (static) |
| Products | `/products` | Searchable/filterable product explorer | Done, E2E | **None: static demo data** from `lib/products.ts` |
| Product detail | `/products/[slug]` | Product info, demo notice, CTA | Done | **None: static demo data** |
| Markets | `/markets` | Nepal and Kenya overview | Done, E2E | None (static `lib/markets.ts`) |
| Market detail | `/markets/[market]` | Per-market page | Done | None (static) |
| Quality & compliance | `/quality-compliance` | Quality process content | Done, E2E | None (static) |
| Contact | `/contact` | General contact and business enquiry form with validation and accessible errors | Done, E2E, browser-tested | Real (`POST /api/enquiries`) |
| Request a quote | `/request-quote` | Quote form with validation | Done, E2E, browser-tested | Real (`POST /api/enquiries`); product list is still demo data |
| Not found | any unknown route | 404 page | Done, E2E (404) | n/a |

### Authentication and account

| Page | Route | Implemented functionality | Frontend | Backend integration |
|---|---|---|---|---|
| Sign in | `/login` | Password sign-in, staff MFA code step | Done | Real (`/api/auth/login`, `/login/mfa`); staff and buyer sign-in verified by E2E |
| Register | `/register` | 4-step buyer registration with document upload | Done, 375 px checked | Real (`/api/auth/register`); covered by API tests |
| Verify email | `/verify-email` | One-time link handling | Done | Real; API tests |
| Forgot password | `/forgot-password` | Request reset email | Done | Real; API tests |
| Reset password | `/reset-password` | Set new password from link | Done | Real; API tests |
| Account | `/account` | Profile, sessions/devices, sign-out everywhere, staff MFA setup | Done, E2E | Real |

### Buyer portal (`/portal/*`, approved buyers only)

| Page | Route | Frontend | Backend integration |
|---|---|---|---|
| Portal index | `/portal` | Redirects to dashboard | n/a |
| Dashboard | `/portal/dashboard` | Done, E2E | Real (`/api/portal/dashboard`) |
| Catalogue | `/portal/catalogue` | Done, E2E | Real API; **data is the demo seed** (`is_demo`) |
| Product detail | `/portal/products/[id]` | Done | Real API |
| Batch detail | `/portal/batches/[id]` | Done | Real API |
| New RFQ | `/portal/rfq/new` | Done, E2E | Real (`POST /api/portal/rfqs`) |
| RFQs / RFQ detail | `/portal/rfqs`, `/portal/rfqs/[id]` | Done (list E2E) | Real |
| Quotations / detail | `/portal/quotations`, `/portal/quotations/[id]` | Done (list E2E) | Real (accept, reject, negotiate) |
| Orders / detail | `/portal/orders`, `/portal/orders/[id]` | Done (list E2E) | Real (report payment) |
| Payments | `/portal/payments` | Done, E2E | Real |
| Shipments / detail | `/portal/shipments`, `/portal/shipments/[id]` | Done (list E2E) | Real |
| Documents | `/portal/documents` | Done, E2E | Real (shared controlled documents) |

### Staff back office (`/admin/*`)

| Page | Route | Frontend | Backend integration |
|---|---|---|---|
| Admin index | `/admin` | Redirects to dashboard | n/a |
| Dashboard | `/admin/dashboard` | Done, E2E | Real |
| Enquiries | `/admin/enquiries` | Done, E2E, browser-tested | Real (list, filters by status, type and assignee, search) |
| Enquiry detail | `/admin/enquiries/[id]` | Done, browser-tested (not in E2E) | Real (details, assign, status, internal notes, history, notification outcome) |
| Buyers / detail | `/admin/buyers`, `/admin/buyers/[id]` | Done (list E2E) | Real (decisions, suspend, documents, audit) |
| RFQs / detail | `/admin/rfqs`, `/admin/rfqs/[id]` | Done (list E2E) | Real (assign, notes, decide, create quotation) |
| Quotations / detail | `/admin/quotations`, `/admin/quotations/[id]` | Done (list E2E) | Real (edit, submit, approve, return, revise) |
| Orders / detail | `/admin/orders`, `/admin/orders/[id]` | Done (list E2E) | Real (5-step review, allocation, cancel, payments, shipments) |
| Payments | `/admin/payments` | Done, E2E | Real (verify, reject) |
| Shipments / detail | `/admin/shipments`, `/admin/shipments/[id]` | Done (list E2E) | Real (status, documents) |
| Inventory / batch / ledger | `/admin/inventory`, `/admin/inventory/[id]`, `/admin/inventory/ledger` | Done (list E2E) | Real (receive, transfer, adjust, reserve, quality, release) |
| Products / detail | `/admin/products`, `/admin/products/[id]` | Done (list E2E) | Real |
| Manufacturers / detail | `/admin/manufacturers`, `/admin/manufacturers/[id]` | Done (list E2E) | Real |
| Warehouses | `/admin/warehouses` | Done, E2E | Real (warehouses and locations) |
| Compliance | `/admin/compliance`, `/admin/compliance/countries/[code]` | Done (list E2E) | Real |
| Eligibility / detail | `/admin/compliance/eligibility`, `/admin/compliance/eligibility/[id]` | Done (list E2E) | Real |
| Documents / detail | `/admin/documents`, `/admin/documents/[id]` | Done (list E2E) | Real |
| Staff | `/admin/staff` | Done, E2E, browser-tested | Real (list, filters, sorting, search) |
| Staff invitations | `/admin/staff/invitations` | Done, E2E, browser-tested | Real (invite, resend, revoke) |
| Staff profile | `/admin/staff/[id]` | Done, browser-tested | Real (details, role, status, invitation, MFA reset, activity) |
| Audit log | `/admin/audit-logs` | Done, E2E, browser-tested | Real (filters, search, CSV export) |
| Audit event | `/admin/audit-logs/[id]` | Done, browser-tested | Real |
| Accept invitation | `/accept-invitation` | Done, browser-tested (page only; acceptance covered by API tests) | Real |

---

## 3. Components developed

| Area | Components | Path |
|---|---|---|
| UI primitives | `Button`, `Container`, `SectionHeading`, `Breadcrumbs`, `Notice`, `Reveal`, `BackToTop`, `MotionProvider` (+ `motionFeatures.ts`) | `components/ui/` |
| Layout | `Navbar`, `Footer`, `Logo`, `LanguageSelector` (placeholder), `PageHero`, `PageSkeleton` | `components/layout/` |
| Home sections | `Hero`, `TrustFeatures`, `ProductCategories`, `MarketsSection`, `AboutSection`, `CTASection` | `components/home/` |
| Shared sections | `CTABand`, `FeatureGrid`, `ProcessSteps` | `components/shared/` |
| Public products/markets | `ProductCard`, `ProductExplorer`, `MarketCard` | `components/products/`, `components/markets/` |
| Public forms | `ContactForm`, `QuoteForm`, `fields`, `FormFeedback` (`EnquiryNote`, `SubmissionResult`), `useEnquiryForm` hook | `components/forms/` |
| Auth | `AuthShell`, `LoginForm`, `PasswordForms`, `RegisterWizard`, `StatusBadge`, `ui` | `components/auth/` |
| Account | `AccountActions`, `MfaPanel`, `PortalHeader` | `components/account/` |
| Buyer portal | `CatalogueFilters`, `NotificationsPanel`, `PortalLocked`, `ProductTile` | `components/portal/` |
| RFQ / quotation | `RfqForm`, `BuyerActions`, `Display`, `QuotationDocument`, `PrintButton` | `components/rfq/` |
| Back office | `Kit` (tables, row links, panels), `ApiForm` (generic API-backed form), `DecisionPanel`, `RfqActions`, `QuotationEditor`, `QuotationActions` | `components/admin/` |
| Operations / compliance | `OrderParts`, `Parts` | `components/ops/`, `components/compliance/` |

Supporting libraries in `lib/`: `auth/` (client, server, types, options), `portal/server.ts`,
`rfq/` (types, labels, BigInt money preview), `ops/`, `compliance/`, `validation.ts`, `seo.ts`,
`site.ts` (brand and contact placeholders), `products.ts` and `markets.ts` (static data),
`enquiry.ts` (enquiry submission client).

---

## 4. Technology and architecture

| Layer | Technology |
|---|---|
| Frontend | Next.js 16.4.6 (App Router, Cache Components, React Compiler, Turbopack), React 19.3, TypeScript 5, Tailwind CSS 4.3, Framer Motion 14 (lazy `LazyMotion`), lucide-react icons |
| Backend | Python 3.11, FastAPI, async PyMongo, Pydantic, argon2-cffi; optional Sentry |
| Database | MongoDB 7 (Atlas intended for production), `$jsonSchema` validators on every collection, GridFS for private files |
| Infrastructure (written, not deployed) | Docker (website + API images), docker-compose, Caddy (HTTPS), `mongodump` backup script |
| Tests | pytest (API), custom Node E2E smoke script, ESLint, `tsc` |

**APIs and integrations**

- Internal REST API: 172 endpoints across auth, buyer, catalogue, portal, RFQs, orders, admin,
  inventory, catalogue admin, compliance, documents, enquiries and health (165 before the enquiries
  work, plus 7 for enquiries; `docs/API.md` lists them).
- Email: console backend in development (stored in `email_outbox`), SMTP in production.
- No third-party integrations (no payment gateway, no shipping carrier API, no analytics, no
  third-party scripts).

**Important architectural decisions**

- The browser only talks to the website origin. `next.config.ts` rewrites `/api/*` to FastAPI, so
  cookies are first-party and no backend URL or secret reaches client code.
- `proxy.ts` (Next.js 16's replacement for middleware) only checks that a session cookie exists for
  `/account`, `/portal` and `/admin`; every real authorization check is on the server and in the API.
- Server-side sessions with hashed tokens; CSRF via Origin check plus signed double-submit token.
- Role-based permissions in `backend/app/security/rbac.py`; buyers are scoped to their company and
  get 404 for records they may not see.
- Money is `Decimal` / `Decimal128`, never floats; the frontend preview uses BigInt with the same
  rounding rules and the server recomputes on save.
- Single-document atomic updates with status and version matching instead of multi-document
  transactions (works on any MongoDB topology).
- The platform records human compliance decisions; it never decides legal eligibility itself and
  never generates government certificates.
- Strict security headers (CSP, HSTS in production, frame denial); CSP still allows
  `'unsafe-inline'` scripts (accepted risk).

---

## 5. Backend and database progress

### Real, implemented functionality (verified by 257 passing API tests)

| Workflow | Backend modules | Collections |
|---|---|---|
| Accounts, sessions, MFA | `accounts.py`, `sessions.py`, `mfa.py`, `security/*`, `routers/auth.py` | `users`, `sessions`, `auth_tokens`, `rate_limits`, `email_outbox` |
| Buyer registration and verification | `documents.py`, `routers/buyer.py`, `routers/admin.py` | `organizations`, GridFS `buyer_documents` |
| Private catalogue | `catalogue.py`, `routers/portal.py`, `routers/admin_catalogue.py` | `products`, `catalogue_terms`, `manufacturers`, `batch_allocations`, GridFS `product_documents`, `manufacturer_documents` |
| RFQs and quotations | `rfqs.py`, `quotations.py`, `money.py`, `routers/rfqs.py`, `routers/admin_rfqs.py` | `rfqs`, `quotations`, `counters`, GridFS `rfq_documents` |
| Orders, payments, shipments | `orders.py`, `routers/portal_orders.py`, `routers/admin_orders.py` | `orders`, `payments`, `shipments`, GridFS `payment_documents`, `shipment_documents` |
| Inventory | `inventory.py`, `routers/admin_inventory.py` | `warehouses`, `locations`, `batches`, `stock_movements`, `stock_reservations` |
| Compliance | `compliance.py`, `models_compliance.py`, `routers/admin_compliance.py` | `country_profiles`, `product_eligibility`, `export_documents` |
| Controlled documents | `registry.py`, `routers/admin_documents.py` | `controlled_documents`, GridFS `controlled_files` |
| Website enquiries | `routers/enquiries.py`, `models.py` (`EnquiryIn`, `EnquiryReceiptOut`, `EnquiryStatusIn`, `EnquiryAssignIn`, `EnquiryNoteIn`) | `enquiries` |
| Audit and notifications | `audit.py`, `notifications.py`, `emailer.py` | `audit_logs`, `notifications` |
| Operations CLI | `cli.py` | `init-db`, `create-staff`, `seed-demo-catalogue`, `maintenance`, `expire-quotations`, `reset-mfa` |

Business rules enforced on the server and covered by tests include: four-eyes quotation approval,
five-step order approval with segregation of duties, FEFO allocation, concurrent reservations that
never oversell, payment verification by a second person, compliance gates on quotations, orders and
dispatch, quotation expiry, and buyer isolation.

### Frontend-only placeholders and mock data

| Item | Where | What it does today |
|---|---|---|
| Request-a-quote product list | `components/forms/QuoteForm.tsx` | Submission is real, but the products offered are the demo list from `lib/products.ts`, labelled "Demonstration products". |
| Public product catalogue | `lib/products.ts` (12 demo products) | Static demonstration data, labelled as such on the page. |
| Market pages | `lib/markets.ts` | Static content for Nepal and Kenya. |
| Portal/admin catalogue data | `backend/app/demo_catalogue.json`, `demo_seed.py` | Demo records flagged `is_demo: true`, shown with "Demonstration" notices. Seeder refuses to run in production. |
| Brand, contact details, sender address | `lib/site.ts`, `BRAND_NAME` | "YOUR BRAND" and placeholder contact details. |
| Logo | `components/layout/Logo.tsx` | Placeholder mark. |
| Language selector | `components/layout/LanguageSelector.tsx` | English only; menu states more languages are planned. |
| Privacy policy / terms | `components/layout/Footer.tsx` | "Coming soon" labels, no pages. |
| Country profiles (India, Nepal, Kenya) | seeded reference data | Start **unverified**, which blocks all trading by design until compliance staff verify them. |

---

## 6. UI/UX progress

| Area | Status |
|---|---|
| Responsive design | Tailwind responsive layouts throughout. **Verified** no horizontal scroll at 375 px on `/`, `/products`, `/request-quote`, `/register`. Per docs, public pages were checked at 375 px; portal and admin pages were not checked at mobile width in this session. |
| Desktop and mobile layouts | Navbar collapses to a menu button on mobile (seen in screenshot); language selector hidden between 1024–1279 px by design. |
| Navigation | Public navbar and footer, breadcrumbs, portal header, admin navigation, back-to-top button; `/portal` and `/admin` redirect to their dashboards; unauthenticated users are redirected to `/login?next=…` (**verified** by E2E). |
| Animations | Framer Motion loaded lazily (`LazyMotion` + `m`); `Reveal` scroll animations; content stays visible without JavaScript (per docs). |
| Forms | Client-side validation with error summary and focus management on public forms; 4-step registration wizard with uploads; generic `ApiForm` for back-office actions; RFQ form with document upload; quotation editor with live money preview. |
| Loading states | `Suspense` with `PageSkeleton` fallbacks on 40 portal/admin/account pages. No route-level `loading.tsx` files. |
| Error states | `app/error.tsx`, `app/global-error.tsx`, `app/not-found.tsx` (404 **verified** by E2E); form error summaries; API errors surfaced through `Notice`; `PortalLocked` for buyers who are not approved yet. |
| Accessibility | Error summaries linked to fields, focus moved to results, `aria-describedby`, keyboard-dismissable menus. Not audited in this session. |

---

## 7. Current problems

### Bugs

- Legacy order `SO-2026-00001` in the **development** database has an old shape; per docs its detail
  page may fail. The list page was fixed to tolerate it. Development data only.

### Incomplete functionality

- No staff-management or audit-log screens.
- No privacy policy or terms pages.
- No malware scanning of uploads.
- No invite flow for additional buyer users.

### UI issues

- Placeholder brand name, logo and contact details are visible on every page.
- Portal and admin pages were not checked at mobile width in this session.
- Detail pages (`[id]` routes) are not in the E2E smoke test; they are covered only indirectly by API
  tests.
- On the dev server, `/contact` has a second, hidden copy of the form inside React's streaming
  placeholder (`<div hidden id="S:0">`), so field ids appear twice in the DOM. Only one copy is
  visible and submission works. Not investigated; check whether it also happens in the production
  build.

### Backend integration problems

- None found in the checks run. All 51 E2E checks passed against the dev servers.
- Deprecation warning in tests: `starlette.testclient` with `httpx` is deprecated ("install
  `httpx2` instead"). Harmless now, will need attention on a future FastAPI/Starlette upgrade.

### Technical blockers

- **Not deployed.** Docker is not installed on the development machine, so the container images and
  compose stack have never been built or run (per docs).
- Real company data, real products/manufacturers/stock and verified country profiles must be
  entered before trading is possible (business tasks).
- Atlas, hosting, DNS and SMTP (SPF/DKIM/DMARC) are not provisioned.

### Housekeeping

- Stray crash dumps `bash.exe.stackdump` in the project root and in `backend/` (not source files).
- `backend/.env.dev-accounts` holds development account passwords in plain text. It is git-ignored,
  but `docs/SECURITY.md` recommends rotating these accounts before any shared or staging use.
- The project is not under version control; there is no history to roll back to.

---

## 8. Files changed

Without git, changes can only be inferred from modification dates. All project files fall on
27–29 November 2026 (134 files dated 27 Nov, 90 dated 28 Nov, 104 dated 29 Nov, excluding
`node_modules`, `.next` and the Python virtual environment).

**Most recently modified (29 Nov 2026), grouped by the work they belong to:**

- Staff two-step sign-in: `backend/app/mfa.py`, `backend/app/security/totp.py`,
  `backend/app/routers/auth.py`, `backend/app/routers/admin.py`, `backend/app/cli.py`,
  `backend/app/sessions.py`, `backend/app/accounts.py`, `backend/app/config.py`,
  `backend/app/deps.py`, `backend/app/models.py`, `backend/app/domain.py`,
  `backend/requirements.txt`, `backend/tests/test_mfa.py`, `components/account/MfaPanel.tsx`,
  `components/auth/LoginForm.tsx`, `app/account/page.tsx`, `lib/auth/server.ts`, `lib/auth/types.ts`.
- Production hardening (Phase 9): `backend/app/main.py`, `backend/app/db.py`, `backend/app/net.py`,
  `backend/app/routers/admin_orders.py`, `backend/tests/test_production.py`,
  `backend/tests/test_units.py`, `next.config.ts`, `app/layout.tsx`, `components/ui/MotionProvider.tsx`,
  `components/ui/motionFeatures.ts`, `components/ui/Reveal.tsx`, `components/ui/BackToTop.tsx`,
  `components/layout/Navbar.tsx`, `components/layout/LanguageSelector.tsx`, `lib/rfq/types.ts`,
  `lib/ops/types.ts`, `package.json`.
- Deployment (created): `Dockerfile`, `.dockerignore`, `backend/Dockerfile`, `backend/.dockerignore`,
  `backend/requirements-prod.txt`, `deploy/docker-compose.yml`, `deploy/Caddyfile`,
  `deploy/backup-mongodump.sh`, `deploy/env.example`, `scripts/e2e-smoke.mjs`.
- Documentation: `README.md`, `docs/API.md`, `docs/DATABASE.md`, `docs/DEPLOYMENT.md`,
  `docs/ENVIRONMENT.md`, `docs/SECURITY.md`, `docs/TESTING.md`, `docs/ADMIN_GUIDE.md`,
  `docs/BUYER_GUIDE.md`, `docs/PRODUCTION_READINESS.md`.

**Created by this report:** `docs/DEVELOPMENT_PROGRESS_REPORT.md`.

**Touched automatically while producing this report:** starting the dev server (`next dev`) re-writes
the generated block in `AGENTS.md`, which updated its modification time. No source files were edited.
Tests ran against a throwaway database that pytest drops afterwards.

**Deleted:** none known (no version control to confirm).

### Enquiries wiring (29 Nov 2026)

Created:
- `backend/app/routers/enquiries.py`: `POST /api/enquiries` (public; CSRF, origin check, 5 per hour
  per IP, 3 per hour per email; stores the enquiry; notifies sales; optional copy to
  `ENQUIRY_NOTIFY_EMAIL`; never emails the visitor) and `GET /api/admin/enquiries`,
  `GET /api/admin/enquiries/{id}`, `POST /api/admin/enquiries/{id}/status` (sales and super admin;
  versioned updates; audited).
- `backend/tests/test_enquiries.py` (22 tests).
- `app/admin/enquiries/page.tsx`: list with status and type filters, search, and a follow-up form.

Modified:
- Backend: `domain.py` (enquiry kinds, types, statuses), `security/rbac.py` (`enquiries:manage` for
  sales admin and super admin), `db.py` (`enquiries` schema and indexes), `models.py`, `config.py`
  (`enquiry_notify_email`), `main.py` (router registration), `tests/test_rbac.py`.
- Website: `lib/enquiry.ts` (real API call), `components/forms/useEnquiryForm.ts` (sent and error
  states, server error message), `components/forms/FormFeedback.tsx` (placeholder notices replaced
  by `EnquiryNote` and a confirmation with the reference), `ContactForm.tsx`, `QuoteForm.tsx`,
  `lib/auth/options.ts`, `lib/portal/server.ts` (Enquiries tab), `lib/ops/labels.ts`,
  `lib/ops/types.ts`, `scripts/e2e-smoke.mjs`.
- Configuration and docs: `backend/.env.example`, `deploy/env.example`, `docs/API.md`,
  `docs/DATABASE.md`, `docs/ENVIRONMENT.md`, `docs/SECURITY.md`, `docs/TESTING.md`,
  `docs/ADMIN_GUIDE.md`.

Test data: the browser check left two enquiries (`ENQ-2026-00001`, `-00002`, filled with obvious
test values) and one follow-up note in the **development** database.

---

### Enquiry system completed (29 Nov 2026)

Backend
- `backend/app/routers/enquiries.py` (rewritten): honeypot (`website`), duplicate detection by
  `client_token` and by a fingerprint of the answers within 24 hours (answered with the stored
  reference, not counted against limits, race-safe through a unique partial index), `EnquiryReceiptOut`
  response model, staff notifications in a background task (in-app and email to every active staff
  account with `enquiries:manage`, plus `ENQUIRY_NOTIFY_EMAIL`) with the outcome recorded on the
  enquiry, and new staff endpoints `GET /assignees`, `POST /{id}/assign`, `POST /{id}/notes`.
- `models.py`: `EnquiryIn` gains `phone`, `product_interests` (list), `client_token`, `website`; one-line
  fields refuse control characters; free text is cleaned. New `EnquiryReceiptOut`, `EnquiryAssignIn`,
  `EnquiryNoteIn`; `EnquiryStatusIn` no longer allows "new".
- `domain.py`: statuses `new, contacted, qualified, converted, closed`; history events.
- `db.py`: `enquiries` schema rewritten (new fields listed above) and indexes on assignee, fingerprint
  and a unique partial index on `client_token`.
- `emailer.py`: `send(..., raise_errors=True)` lets callers record SMTP failures (default behaviour
  unchanged).
- `tests/test_enquiries.py`: rewritten, 40 tests.

Website
- `lib/enquiry.ts`: new payload fields, `duplicate` in the receipt, `newClientToken()`.
- `components/forms/useEnquiryForm.ts`: idempotency key per set of answers, synchronous double-submit
  guard, honeypot value, server field errors mapped back onto the form fields.
- `components/forms/FormFeedback.tsx`: `HoneypotField`, "already received" confirmation.
- `ContactForm.tsx`, `QuoteForm.tsx`: optional phone field; quote sends `product_interests`.
- `lib/validation.ts`: `optionalPhone`.
- `app/admin/enquiries/page.tsx` (rewritten as a table with assignee filter) and new
  `app/admin/enquiries/[id]/page.tsx`.
- `lib/ops/labels.ts`, `lib/ops/types.ts`: new statuses, events, notification labels, detail types.

Docs: `docs/API.md`, `DATABASE.md`, `SECURITY.md`, `TESTING.md`, `ENVIRONMENT.md`, `ADMIN_GUIDE.md`.

Development data: the two earlier test enquiries were migrated to the new shape with a one-off script
(not part of the codebase); the browser checks added `ENQ-2026-00004` and `-00005` (obvious test values)
and assigned, noted and qualified `-00004`. Reference `-00003` was skipped by a double-click race before
the synchronous guard was added; only one enquiry was stored.

### Phase 2: staff management and audit log (29 Nov 2026)

Highlights: Operations Admin role; staff invitations with single-use links (status `invited`, no
shared passwords), resend and revoke; role and status changes with self-change, escalation and
last-super-admin guards; audit records gain module, outcome, request correlation id and actor name,
secrets are redacted, and a failed audit write now fails the request (staff changes are undone); audit
list filters, detail and CSV export; manual stock operations (receive, transfer, adjust, reserve,
release) are now audited; new pages `/admin/staff`, `/admin/staff/invitations`, `/admin/staff/[id]`,
`/admin/audit-logs`, `/admin/audit-logs/[id]`, `/accept-invitation`; `ApiForm` gained an accessible
confirmation step; the one-time-link pages read the link token once (fixes "invalid link" in
development mode). Tests: 333 API tests, E2E 58.

### Admin panel management and permission matrix (29 Nov 2026)

Highlights: a module/action capability matrix (`security/capabilities.py`) on top of the existing
permissions, returned as `user.capabilities` by `/api/auth/me` and per role by `/api/admin/staff/roles`;
admin tabs, page access, create/export/archive buttons follow it, and denied pages show a notice on the
dashboard. New `manufacturers:verify` (compliance) so inventory administrators can keep the manufacturer
directory without verifying. Manufacturers: search and filters, archive/restore with a reason and
dependency checks. Products: archive/restore need a reason, archive refused with open orders. Warehouses:
detail page, edit, location editing, deactivate/reactivate with a reason (refused while stock is held;
deactivated warehouses refuse stock). CSV exports for buyers, products, manufacturers, inventory, orders,
payments and shipments (audited, rate limited, formula-escaped). Fixed: a refused receipt no longer
leaves an empty batch, and archived manufacturers cannot be used for new batches. Tests: 353 API tests,
E2E 78.

### Enquiry management completed (7 Dec 2026)

The enquiry module (granular `enquiries:*` permissions configurable per role, full-page detail, edit,
assignment, validated status transitions, priority, notes, archive/restore, retention-protected soft
delete, attachments, CSV export) gained: a communication history (log calls, emails and meetings;
staff-only, audited without the text), a Deleted view with restore for staff holding the restore
permission, and protection so only a super administrator can change the super administrator role's
enquiry permissions. All admin pages now use the shared `can()` permission helper for page access and
role-only buttons. Tests: 361 API tests (48 for enquiries); a scripted end-to-end enquiry workflow
against the running site.

### Admin panel Batches 1 and 2 (7 Dec 2026)

Following `docs/ADMIN_PANEL_GAP_ANALYSIS.md`.

**Batch 1.** The legacy order SO-2026-00001 was converted to the current order format and to the
buyer-agreed 70% advance / 30% balance terms:

- a dry run first, then apply only with an approved fingerprint of the record and the planned change;
- a JSON backup and an `order.migrated` audit record;
- the original quotation and terms kept.

Orders now carry an optional payment schedule (advance before dispatch, balance after delivery), shown to
staff and the buyer.

**Batch 2.**

- **Payment detail page** (`/admin/payments/{id}`). It shows:
  - reference, order, buyer, amount, method, transaction reference and dates;
  - verification or rejection details, history with names, documents;
  - audit events, for audit viewers only;
  - the order's payments and how this payment counts against the advance and the balance.
- **Payment void.** New `payments:void` permission (finance; super admin), `POST /api/admin/payments/{id}/void`:
  - only payments awaiting verification, never by the person who recorded them;
  - a reason of at least 10 characters;
  - status `cancelled`, shown as "Voided", with a `void` record;
  - audit `payment.voided`; the buyer is notified;
  - verified, not-confirmed and voided payments stay final; there is still no delete.
- **Quotation withdrawal.** New `quotations:withdraw` permission (sales; super admin), `POST /api/admin/quotations/{id}/withdraw`:
  - only sent, viewed or in-negotiation quotations with no order;
  - a reason of at least 10 characters and the current `version`;
  - status `withdrawn` with a `withdrawal` record;
  - revisions, the published copy and history are kept; the RFQ closes;
  - audit `quotation.withdrawn`;
  - the buyer is notified (without the reason) and can no longer accept;
  - orders are never touched.
- **Payment and shipment search.** These run in the database and paginate:
  - free text over references (payments: transaction and bank references; shipments: tracking reference and carrier), the order and the buyer;
  - order and buyer filters, inclusive date ranges on a chosen date, whitelisted sorts;
  - per-status counts within the search;
  - the CSV exports apply the same search;
  - new indexes for the sorts and date ranges.

Tests: 399 API tests (16 new: 7 payment management, 5 withdrawal, 4 search); TypeScript and ESLint clean;
E2E smoke 78/78.

### Batch 2 audit corrections, phase 1 (7 Dec 2026)

The post-implementation audit of Batch 2 found no critical or high defects. Phase 1 fixes the three low ones:

- **L1, void reason visibility.** The void form now says the reason is shared with the buyer (notification and
  email) in the field label, under the field and in the confirmation. Buyer-visible behaviour is unchanged.
  Text in `lib/ops/notices.ts`; UI test `tests/ui/payment-void-notice.test.mjs` (`npm run test:ui`).
- **L2, expiry before withdrawal.** Withdrawing checks the validity first. A quotation past its validity is
  marked expired through the same code as the scheduled expiry (`expire_one`, with its audit record and
  notices) and the request returns `409 quotation_expired`; nothing is withdrawn.
- **L3, export quota.** Payment and shipment exports check the date range, and the enquiry export all its
  filters, before counting the request against the 30-per-hour export limit.

Tests: 405 API tests (6 new), 3 UI tests; TypeScript and ESLint clean.

Phase 2 is planned: audit atomicity across financial actions (L4 below), then order-level payment locking
(P2) and four-eyes payment enforcement (P4). Phase 3: the three leftover `pharma_test_*` databases were
checked (test-only data, no overlap with the development database, not in use) and backed up to
`backend/db-backups/leftover-test-dbs-2026-12-07/`. Nothing has been dropped.

### Batch 2 audit corrections, phase 2: L4 audit consistency (8 Dec 2026)

Covered actions never leave a status change without its audit event: payment verify, reject and void;
quotation withdrawal; order review approval (sales, compliance, finance, final) and rejection. The logic is in
`backend/app/audited.py`. The audit event is built first with a fixed `_id`.

- **Replica set or Atlas:** the conditional status change and the audit insert run in one transaction. A
  failed insert aborts both: `503 audit_unavailable`.
- **Standalone MongoDB:**
  - The status change and a `pending_audit` marker are saved in one single-document write; then the event
    is inserted and the marker removed.
  - If the insert fails, a guarded rollback runs (same marker, `updated_at` and `version`):
    `503 audit_unavailable`.
  - If the rollback is impossible or fails, the marker is kept, a critical log line and an in-app notice
    go to audit viewers, and the response is `503 audit_pending`.
- **Recovery** runs at API startup, inline before the next covered action on the record, and via
  `python -m app.cli recover-audits`. It inserts the event under its fixed id (a repeat is a no-op) and
  removes the marker. It never writes business fields. It refuses markers that do not match the record.
- **Notifications, emails and follow-ups** (stock release on rejection) run only after the change and its
  event are stored.
- **Schema:** an optional `pending_audit` property and a partial index on `payments`, `quotations` and
  `orders`.

Files: `backend/app/audited.py` (new), `audit.py`, `orders.py`, `quotations.py`, `routers/admin_orders.py`,
`routers/admin_rfqs.py`, `db.py`, `cli.py`, `main.py`; tests `backend/tests/test_audit_atomicity.py` (new, 24)
and `test_orders.py`. Docs: API, DATABASE, TESTING, ADMIN_GUIDE, DEPLOYMENT, PRODUCTION_READINESS.

Results (8 Dec 2026, 22:47–23:07 IST):

- API tests, standalone MongoDB 7.0.11: 428 passed, 1 skipped (the transaction test), exit 0.
- API tests, single-node replica set: 413 passed, 16 skipped (the marker-path tests), exit 0.
- Focused financial, RBAC and audit files: standalone 79 passed and 1 skipped; replica set 64 passed and 16
  skipped.
- UI tests 3/3; E2E smoke 78/78; TypeScript and ESLint clean.

Earlier runs had 5 failures in each mode. They were date checks run between local and UTC midnight (the
tests use the local date, the server the UTC date), plus connection losses during a run that slept for six
hours. They pass when rerun within the same UTC day; see `docs/TESTING.md`.

Development database: no pending markers; schema and indexes present; SO-2026-00001 unchanged (same
SHA-256 as before validation, version 4, 70/30 schedule intact). The only new events are E2E sign-ins,
sign-outs and exports.

The two limits found in that validation are fixed in the next section.

### L4 follow-up fixes: inventory confirmation and durable follow-ups (9 Dec 2026)

**1. Inventory confirmation is covered.** `order.inventory_confirmed` now goes through `audited.apply` like
the other order steps (transaction on a replica set; marker, rollback and recovery on standalone). Permissions,
FEFO rules and the allocation lock are unchanged.
- The batches are reserved first, under the lock.
- If the confirmation then cannot be recorded with its audit event (`audit_unavailable`, the order changed,
  `audit_recovery_pending`), `orders.allocate` releases every reservation it made (with ledger entries) and
  clears the lock. No reservation stands without a recorded confirmation.
- On `audit_pending` the confirmation is stored, so its reservations stay with it. The standalone rollback
  now restores array paths (`lines.N.allocations`), so a rolled-back order is byte-identical.

**2. Dependent actions are durable follow-ups** (`backend/app/followups.py`, collection `follow_ups`):

| Operation | Follow-ups |
| --- | --- |
| Order rejection | release reserved stock; buyer notice and email; notice to the order's creator |
| Order approval steps | notice to the next reviewers (skipped if the order has moved on); after final approval, the buyer notice and email and the shipping team's notice |
| Inventory confirmation | notice to the finance reviewers (same guard) |
| Quotation withdrawal | close the RFQ (only while it is still quoted); buyer notice and email; sales team notice |
| Payment verify, reject, void | buyer notice and email |

- **Stored with the change:** in the same transaction on a replica set. On standalone they go in the
  `pending_audit` marker, then into `follow_ups` before the marker is removed. If that store fails, the
  marker is kept, an alert goes out, and recovery stores them. A `503` stores nothing.
- **Run only after** the change and its audit event are stored: in the request, at API startup (background),
  by `maintenance`, and by `recover-audits`. Before, recovery wrote the event but never sent the notices
  or released the stock.
- **Exactly once in effect:**
  - a fixed `_id` per follow-up and a lease-based claim;
  - stock release: each reservation is claimed once;
  - notices: unique `notifications.key`;
  - emails: a per-recipient `delivered` list.
- **Original context kept:** `actor_id` (the reservation's `closed_by`), the note, and the change time
  (`at`, used as the notices' `created_at`).
- **Failures:** retried with backoff, never repeating the change. After 6 attempts the follow-up is
  `failed`, kept, logged CRITICAL (`FOLLOW-UP FAILED`), and audit viewers get a *Follow-up failed* notice.
  `python -m app.cli recover-audits --retry-failed` resumes it. `recover-audits` exits non-zero while
  anything is failed or waiting.
- **Newer decisions win:** a guarded follow-up whose record has moved on is `skipped`. Stock is released
  only while the order is still rejected.

Files:
- New: `backend/app/followups.py`.
- Changed: `audited.py`, `orders.py`, `quotations.py`, `db.py` (`follow_ups` schema and indexes,
  `notifications.key` unique partial index, `pending_audit.follow_ups`), `cli.py`, `main.py`,
  `routers/admin_orders.py` and `routers/admin_rfqs.py`.
- Tests: `backend/tests/test_audit_atomicity.py` (24 → 35).
- Docs: API, DATABASE, ADMIN_GUIDE, DEPLOYMENT, PRODUCTION_READINESS, TESTING.

Results (9 Dec 2026):
- API tests, standalone MongoDB 7.0.11: 438 passed, 2 skipped (transaction tests), exit 0.
- API tests, single-node replica set: 419 passed, 21 skipped (marker-path tests), exit 0.
- `test_audit_atomicity.py`: standalone 33 passed and 2 skipped; replica set 14 passed and 21 skipped.
- UI tests 3/3; E2E smoke 78/78; TypeScript and ESLint clean.

Both suites ran with `TZ=UTC0` (see `docs/TESTING.md`, date boundary). One replica-set run was abandoned
because the machine slept for about 16 hours mid-run and crossed UTC midnight. It was rerun in full with
the machine kept awake. In the abandoned run, one test failed because its assertion counted the order's
earlier follow-ups too; it now counts only the rejection's. That run also showed one error around the
sleep. It was not diagnosed, because the stopped run left no traceback; the full rerun had no errors.

Development database:
- the `follow_ups` collection, validator and indexes, and the `notifications.followup_key` index, were
  created at startup; `follow_ups` is empty;
- no markers;
- SO-2026-00001 unchanged (same SHA-256, version 4, 70/30 schedule intact);
- no business record updated;
- the only new events are E2E sign-ins, sign-outs and exports.

Remaining limits:
- **Email at-least-once in one narrow window.** A crash between an SMTP send and the `delivered` update
  can resend that one email when the follow-up is retried. In-app notices and stock releases are exactly
  once.
- **Release time.** A stock release run by recovery records its ledger and `closed_at` time when it runs;
  the actor and note are the original ones.
- **Startup is best effort.** Follow-ups whose retry is not yet due run at the next action on that record,
  the next `maintenance` run (every 30 minutes), or `recover-audits`.
- **Order cancellation** (not an L4-covered action) still records its audit event and releases stock as
  before.
- **Date boundary.** Local-date tests can fail between local and UTC midnight.

## P2: order-level payment concurrency protection (9 Dec 2026)

Payments reported or recorded at the same moment can no longer take an order's reported total (pending +
verified) beyond its total. Repeated submissions are idempotent.

**Design** (`backend/app/payment_locks.py`):
- One lock document per order in `payment_locks`, with `_id` equal to the order id, so the unique `_id` index
  is the per-order constraint.
- Atomic acquisition: one find-and-modify that matches only a free or expired lock. It gives a random
  ownership token, an incremented `fence` and a 30-second lease. Expiry uses the server clock (`$$NOW`), and
  there is no TTL index.
- Release and all writes through the lock match on owner and fence.
- Capacity is taken by one fenced single-document write: the payment is written as the lock's `intent` while
  the lease holds. The intent is then rolled forward and never discarded: payment insert (fixed `_id`), then
  follow-ups, then the audit event, then the intent is cleared.
- Every acquirer completes a leftover intent before it recounts the verified and pending totals. Recovery
  (`audited.recover_all`) completes intents of expired leases.
- The same protocol runs on standalone MongoDB and on a replica set.
- Idempotency: an optional `client_token` (the payment forms send one per payment), with a unique partial index
  on `(order_id, recorded_by, client_token)`.
- Payment decisions (verify, reject, void) do not take the lock: verifying leaves the reported total unchanged,
  and rejecting or voiding only frees capacity.
- Behaviour change: the *Payment to verify* staff notice is now a durable follow-up of the payment's audit
  event. It is sent once, after the payment and its audit record are stored, instead of directly.

Files:
- New: `backend/app/payment_locks.py`, `backend/tests/test_payment_concurrency.py` (17 tests).
- Changed: `routers/admin_orders.py` (`record_payment` under the lock, `client_token`, `200 duplicate`),
  `routers/portal_orders.py`, `models.py` (`PaymentIn.client_token`), `db.py` (`payment_locks` schema and index,
  `payments.client_token` and `client_token_unique`), `audited.py` (`recover_all` completes payment intents),
  `components/admin/ApiForm.tsx` (`idempotent`), and the two payment forms.
- Docs: API, DATABASE, ADMIN_GUIDE, DEPLOYMENT, TESTING.

Results (9 Dec 2026, `TZ=UTC0`):
- API tests, standalone MongoDB 7.0.11: 455 passed, 2 skipped, exit 0.
- API tests, single-node replica set: 436 passed, 21 skipped, exit 0.
- `test_payment_concurrency.py`: 17 passed on each.
- UI tests 3/3; E2E smoke 78/78; TypeScript and ESLint exit 0.
- Mutation check: with the lock's exclusion removed, the eight-way race recorded 4 x 100.00 against 373.46 and
  its test failed.

Development database:
- `payment_locks` (empty) and `payments.client_token_unique` were created at startup;
- quotations, orders, payments, RFQs and organisations hash identically before and after;
- SO-2026-00001 is unchanged (same SHA-256, 70/30 schedule intact);
- the only new audit events are E2E sign-ins, sign-outs and exports.

Remaining limits:
- **Fixed timing.** The lease (30 s) and the wait (5 s) are constants. A recorder paused past 30 s is refused
  (`409 payment_conflict`) and retries.
- **Reference gaps.** A recorder that loses its lock after building the payment has used up a `PAY-` reference
  number.
- **Orphan documents.** Documents are stored before the lock. If the process stops before the intent is
  written, the files stay in GridFS unattached. They are harmless, because they are listed only through
  their payment.
- **Documents on replay.** A repeat that finds its payment already stored does not attach new documents.

## P4: four-eyes payment review (9 Dec 2026)

Before P4 only verification refused the person who recorded a payment, and that refusal was not audited.
Rejection ("Not received") had no check at all, so a finance user could reject a payment they had recorded.

- **Rule.** Whoever recorded a payment can neither verify nor reject it, whatever their role. Super
  administrators are included: RBAC.md already said they are subject to segregation of duties, and no
  emergency override is documented, so none was added. Voiding is unchanged (the recorder was already refused).
- **Enforcement** (`backend/app/routers/admin_orders.py`):
  - `_refuse_own_review` runs first in both the verify and the reject route. It audits the refused attempt
    (`payment.verify_refused` / `payment.reject_refused`, outcome `denied`, `refused: four_eyes`), then answers
    `403 four_eyes`. If that audit record cannot be written, the request is still refused, never turned into a 503.
  - `_payment_transition` now also matches `recorded_by != actor` in the atomic update, so the rule holds even if
    a route check were skipped. A miss for the recorder is reported as `403 four_eyes`.
  - `_review_blocked` gives the list and detail `can_verify`, `can_reject` and `review_blocked` (the reason shown
    in the UI).
- **UI.** The payment list and detail show the reason instead of the verify and reject forms. The detail's audit
  history labels the two refused actions.
- **Unchanged.** RBAC permissions, the P2 lock, idempotency, recovery, and the L4 audit and follow-up design.
  Buyer-reported payments are reviewed as before.
- **Tests.** `backend/tests/test_payment_four_eyes.py`, 14 tests. With the reject guard and the update condition
  removed, 8 of them fail.
- **Results (9 Dec 2026).**
  - Full suite on standalone MongoDB 7.0.11: 469 passed, 2 skipped.
  - Full suite on the single-node replica set: 450 passed, 21 skipped (the same standalone-only tests as before).
  - The targeted payment, RBAC, audit and order files: 98 passed and 2 skipped on standalone; 79 passed and 21 skipped on the replica set. The P2 and P4 files ran in full on both (31 passed).
  - E2E 78/78, UI tests 3/3, TypeScript and ESLint clean.
  - Dev database: business collections hash identically before and after; SO-2026-00001 and its 70/30 schedule are unchanged.
- **Limits.** Void refusals are still not audited (unchanged behaviour, outside P4). For its recorder, a refused
  attempt on a payment that is already decided is answered `403 four_eyes` rather than `409`.

## P5-A: structured payment policy (10 Dec 2026)

P5 (financial and dispatch integrity) runs in five reviewed sub-phases. Only P5-A is done. P5-B to P5-E wait
for approval.

**Source snapshot.** Git is not configured, so before any change the tree was saved outside it:

- archive: `E:/workspace/health-snapshots/p5-pre-2026-12-09/source.tar.gz`;
- archive checksum: `source.tar.gz.sha256`;
- file list: `contents.txt`;
- per-file manifest: `manifest.sha256` (316 files).

Excluded: `node_modules`, `.next`, `backend/.venv`, caches, `backend/.env`, `backend/.env.dev-accounts`, other
`.env` files, `backend/db-backups`, `backend/migration-backups`, `.claude/settings.local.json` and stray dumps.
To verify, extract the archive, hash every file and check the hashes against the live tree; all 316 matched.

Before P5-A, new orders had no payment schedule. Quotation payment terms were free text, and finance could
approve any figure, `0` included (audit finding H1).

- **Model** (`backend/app/payment_terms.py`, new).
  - A quotation carries `content.payment_plan`:
    - a named policy (`standard_70_30`), or `custom` by whole percentage or by fixed advance amount;
    - an advance due `before_dispatch` and a balance due `after_delivery`;
    - optional notes for each.
  - Amounts are computed on the server:
    - advance = total × percent / 100, rounded half up (or the fixed amount);
    - balance = total − advance, so they always add up to the total.
  - The buyer-facing `payment_terms` text is generated from the plan and never read back.
- **Default and configuration.**
  - New quotations start with `Settings.default_payment_policy` (`standard_70_30`; unknown keys are refused at
    start-up).
  - Sales can choose a custom split. Like everything else on a quotation, it then needs approval by a different
    person (the existing quotation four-eyes rule).
- **Workflow.**
  - Submit and approval require a plan that adds up to the total.
  - When the order is created, the accepted plan is copied into the order's own `payment_schedule`
    (`source: quotation`, `quotation_revision`). The copy is recalculated against the order total and must match
    to the cent; otherwise `409 payment_terms_invalid` and no order is created.
  - Finance reviews against the schedule. Any other figure, `0` included, gets `422` (unchanged rule, now
    applied to every new order).
  - Dispatch needs verified payments covering the advance (unchanged check; pending, rejected and voided
    payments never count).
  - No endpoint changes an order's schedule. An audited amendment workflow is backlog, not built.
- **Legacy policy** (documented in ADMIN_GUIDE §3 and API.md). An order without a schedule, created before P5 or
  from a quotation sent before P5 (free text only), keeps the pre-P5 rule: finance sets the amount required
  before dispatch, from 0 to the total. Its terms are never interpreted, and the audit records
  `payment_policy: legacy`. A draft prepared before P5 must be saved again (it then gets the default plan)
  before it can be approved.
- **Existing data.** No migration was run and no document was rewritten. SO-2026-00001 already has its 70/30
  schedule (2,550.88 + 1,093.24 = 3,644.12) and reads the same. Its accepted quotation is untouched.
- **Schema.**
  - `quotations` content and published content accept the optional `payment_plan`.
  - `payment_terms` is widened to 500 characters on quotations and orders.
  - `orders.payment_schedule` accepts `policy: custom`, null percentages (fixed split) and the new optional
    fields (`basis`, `currency`, descriptions, `terms`, `quotation_revision`).
  - The change only widens what is accepted. It is applied by `init_db` (`collMod`) at API start. No indexes
    were added.
- **API change.** `PUT /api/admin/quotations/{id}` takes `payment_plan` and no longer accepts `payment_terms`
  (`422`).
- **Audit.**
  - `quotation.updated`, `quotation.approved`, `order.created` and `order.finance_approved` now record the
    payment policy.
  - `quotation.updated` and `quotation.approved` also record the terms.
  - `order.created` also records the advance and balance.
- **UI.**
  - The quotation editor replaces the free-text field with a policy selector, a percentage or amount field and
    notes, plus a live advance/balance preview computed like the server.
  - The quotation document shows the split.
  - The order and payment panels label fixed splits.
  - The finance review form asks for a figure only on legacy orders.
- **Tests.**
  - New: `backend/tests/test_payment_policy.py` (83 tests) and `tests/ui/payment-plan.test.mjs` (5 tests).
  - Adapted to the new 70/30 default, without removing checks:
    - `approve_all` no longer sends `prepayment_required: "0"`;
    - the five-step test now asserts `0`, `999999` and `373.46` are refused;
    - the full-fulfilment test expects the 261.42 advance;
    - the payment detail test asserts the schedule position instead of "no schedule";
    - the compliance test omits the zero figure;
    - the legacy-migration fixture drops the schedule, as SO-2026-00001 had none;
    - the quotation fixture no longer sends free-text terms.
- **Results (10 Dec 2026).**
  - Standalone MongoDB 7.0.11: 552 passed, 2 skipped (P4: 469 + 83 new).
  - Single-node replica set: 533 passed, 21 skipped (P4: 450 + 83; same standalone-only skips).
  - E2E 78/78, UI tests 8/8, TypeScript and ESLint clean, no API errors logged.
  - Dev database:
    - business collections hash identically before and after;
    - SO-2026-00001 and its schedule are byte-identical;
    - the only changes are the widened validators and 13 audit records written by the E2E run (3 sign-ins,
      3 sign-outs, 7 CSV exports).
- **Limits.**
  - No amendment workflow, so a schedule cannot be changed even with approval.
  - The balance is tracked but not collected: receivables and reminders are P7, and no due period is invented.
  - The editor was checked by type-checking, UI tests and API tests, not by clicking through a draft in the
    browser: the dev database has no draft quotation, and none was created there.

## P5-B to P8: dispatch integrity, refunds, receivables, production hardening (10 Dec 2026)

All four phases are **development complete** and committed in three commits:

- `39083fd`: P5-B to P5-E, P6 and P7 part 1.
- `098b776`: P7 complete and P8 part 1.
- The P8 commit.

| Phase | Delivered |
|---|---|
| P5-B | Atomic, idempotent dispatch: transaction where supported, otherwise a fenced dispatch intent; everything revalidated at dispatch; no duplicate ledger movement on retry |
| P5-C | Expiry, release and quantity rechecked per allocated batch at dispatch; Compliance-managed minimum shelf-life rules (four eyes). **None seeded**: a missing rule is never treated as approval |
| P5-D | Duplicate bank-transfer reference: warning when reported, refusal at verification. The override is **disabled** because no authority for it has been decided |
| P5-E | Crash-safe shipment creation on the audited-operation and follow-up framework |
| P6 | Refunds against verified payments (four eyes, never above the refundable amount, history kept); cancellation refused while payments await verification; audit atomicity for the remaining quotation, order, buyer, eligibility, document and stock actions; critical emails sent as durable follow-ups |
| P7 | Payment-schedule amendments before dispatch, approved by a second finance user; receivables report and daily digest (only when `RECEIVABLE_DUE_DAYS` is set); dual approval for super-administrator invitations and elevations; staff access review; controlled corrections; list search, sorting and exports |
| P8 | Production refuses a standalone MongoDB; ClamAV upload scanning with quarantine and audit (fail closed); least-privilege `pharmaApp` database role with an insert-only audit log (rehearsed on an auth-enabled server); backup manifest and restore verification into a separate database (rehearsed); connection string kept out of process arguments; health, readiness and worker endpoints; system check with alerts and an admin page; Playwright and axe at 375 and 1280 px (three accessibility defects fixed); deployment, monitoring and disaster-recovery runbooks |

**Verification for the P8 commit (10 Dec 2026)**

- Backend, standalone MongoDB: **651 passed, 2 skipped**. The skipped tests are transaction-path tests that
  need a replica set.
- Backend, replica set rs0: **616 passed, 37 skipped**. Every skip is a standalone-only path: audit
  markers, intent fencing and marker rollback.
- `tsc` and ESLint over the whole repository: **0 problems**. UI tests: **8 of 8**.
- `npm audit`: **0 vulnerabilities**, development packages included. The two advisories that came in through
  ESLint (`cross-spawn` 7.0.6, `minimatch` 11.0.9) were fixed by `npm audit fix`, which moved them to
  7.1.2 and 11.0.12; lint, type-check, UI tests and the build were rerun clean.
- `next build`: **succeeded**.
- Against the production build:
  - E2E smoke test: **78 passed, 0 failed**.
  - Playwright accessibility and layout: **72 passed** (35 pages × 2 widths, plus the 2 sign-in setups),
    with no axe WCAG 2.1 A/AA violations.
- Development database:
  - Business data is byte-identical to the P5-A snapshot. SO-2026-00001 is unchanged (advance 2,550.88,
    balance 1,093.24).
  - The only additions are 34 audit records from test sign-ins and read-only exports.

**Not verified here** (no Docker, ClamAV, MongoDB Database Tools or Atlas on this machine):

- the compose stack;
- a real clamd and a real EICAR upload;
- `mongodump`, `mongorestore` and the two shell scripts (syntax-checked only);
- Atlas point-in-time recovery.

All of these are on the staging checklist in DEPLOYMENT.md.

**Remaining roadmap items** (business or infrastructure, not code):

- C3: legal entity details.
- C4: country and product verification from official sources.
- C6: infrastructure, meaning the Atlas, DNS, SMTP and host accounts.
- M7: cryptographically chained audit log (optional; the log is append-only through the database role).
- L1–L6.

## 9. Next development tasks

**The development roadmap closed on 10 December 2026** (see [HANDOVER.md](HANDOVER.md)). Final verification:

- Backend, standalone: 651 passed, 2 skipped.
- Backend, replica set: 616 passed, 37 skipped.
- `tsc` and ESLint: 0 problems.
- UI tests: 8 of 8.
- Clean `next build`: succeeded.
- Against the production build: E2E smoke 78 of 78; Playwright and axe 72 of 72.
- `npm audit`: 0 vulnerabilities.
- Development business data: unchanged.

The items below are handover follow-ups (staging, business, regulatory and housekeeping), not open development phases.

In suggested order:

1. **Staging deployment** following DEPLOYMENT.md §§1–5 and the §12 checklist. This includes:
   - the EICAR and scanner-down tests;
   - restore rehearsals with `mongodump` and Atlas point-in-time recovery;
   - the database-role check;
   - `npm run test:e2e` and `npm run test:browser` against staging.
2. **Business decisions** (not invented in code):
   - `RECEIVABLE_DUE_DAYS`;
   - minimum shelf-life rules per country and product;
   - who may override a duplicate bank-transfer reference;
   - RPO and RTO;
   - backup retention and a compliance policy.
3. **Business launch tasks:**
   - legal entity details, privacy policy and terms (with legal advice);
   - the real catalogue and country profiles verified by compliance;
   - `ENQUIRY_NOTIFY_EMAIL`, and the Atlas, DNS and SMTP accounts.
4. **Smaller items:**
   - Move the Python test client off the deprecated `httpx` path.
   - Add Python dependency scanning to CI.
   - Remove the stray `bash.exe.stackdump` files.
   - Drop the empty, unused `order_documents.files` collection from the dev database (only with approval).
   - Extend the E2E test to the write workflows on staging.

---

## 10. Instructions for continuation

**Read first**

- `AGENTS.md`: this Next.js version (16.4.6) has breaking changes from older versions. Read the
  relevant guide in `node_modules/next/dist/docs/` before writing Next.js code. Route protection
  lives in `proxy.ts` (not `middleware.ts`), and Cache Components are on.
- `README.md` (architecture, quick start), then `docs/API.md`, `docs/DATABASE.md`,
  `docs/SECURITY.md` and `docs/PRODUCTION_READINESS.md`.
- `backend/README.md` explains the RFQ/quotation rules and roles in detail.

**Running locally**

- MongoDB 7 must be running on `127.0.0.1:27017`.
- `.claude/launch.json` defines two servers: `api` (uvicorn on :8000 from `backend/.venv`) and
  `web` (`npm run dev` on :3000). The website forwards `/api/*` to the API.
- Development staff and buyer accounts are listed in `backend/.env.dev-accounts` (git-ignored; do
  not copy its contents into docs or chat).

**Verifying changes**

- API: `cd backend; .\.venv\Scripts\python.exe -m pytest -q` (uses a throwaway database).
- Website: `npm run lint`, `npm run typecheck`, `npm run build`.
- End to end: `npm run test:e2e` with the `E2E_*` variables described in `docs/TESTING.md`.

**Rules the code relies on — keep them**

- Never return `internal_*` fields, other companies' data or draft quotation details to buyers;
  serializers are allow-listed and queries use explicit projections.
- Money is `Decimal`/`Decimal128`; never introduce floats.
- Every status transition matches the current status (and `version` for edits); keep that pattern
  for new workflows.
- Every new endpoint needs a permission check in `security/rbac.py` and an audit entry for
  business actions.
- Segregation of duties (four eyes) applies to quotations, orders, payments and document
  verification.
- Do not add claims of certifications, registrations, stock or manufacturer partnerships the
  company has not confirmed. Keep demo data labelled as demo data.
- The platform records human compliance decisions; it must not decide legal eligibility or generate
  government certificates.
