# Project handover

Date: 10 December 2026. This document closes the development roadmap (phases 1 to 9, then P2 to P8). It
says what was built, how to work on it, what has been verified, and what must still happen before a
production launch.

## 1. Status

| Category | Status |
|---|---|
| Development roadmap | **Closed.** All planned engineering work is implemented, tested and committed. |
| Deployment direction | **Website on Vercel, API, worker and malware scanner on a separate container host, MongoDB Atlas** ([VERCEL_DEPLOYMENT.md](VERCEL_DEPLOYMENT.md)). The repository is prepared, with an origin lock that is off by default and tested. **No infrastructure has been created.** Backend host (13 Dec 2026): **Render**, from `render.yaml` (API web service, private ClamAV, maintenance cron job, Singapore). Staging on Render approved on 13 Dec 2026: about $93 a month, with ClamAV on 4 GB (VERCEL_DEPLOYMENT.md §17). Code is on the private GitHub repository `priyanshu324/pharma-export`. Option V (a VM) remains as a fallback. The earlier free-VM preparation was abandoned and removed (it remains in git history). |
| Staging/UAT readiness | **Ready to deploy to staging once the host is approved.** The steps are in [VERCEL_DEPLOYMENT.md](VERCEL_DEPLOYMENT.md) §10, followed by the checklist in [DEPLOYMENT.md](DEPLOYMENT.md) §12. |
| Production readiness | **Not yet.** It needs the external items in section 6 and explicit written authorization. |
| Production deployment and customer communication | **Not done.** Neither has been authorized. |

No further code work is required before staging. Anything that staging or UAT turns up should be raised
as a new, separately scoped change.

## 2. What the platform is

A website for a pharmaceutical exporter, with three parts:

- **Public website.** Catalogue, quality and compliance pages, markets, contact form and quote requests.
- **Buyer portal.** Company registration, document verification, RFQs, quotations, orders, payments,
  shipments and documents.
- **Staff back office.** Enquiries, buyers, RFQs, quotations, orders, inventory and batches, compliance,
  payments, refunds, receivables, shipments, documents, staff management, the audit log and the system check.

| Layer | Technology |
|---|---|
| Website | Next.js 16.4.6 (App Router, Cache Components, route protection in `proxy.ts`); React 19; Tailwind 4 |
| API | FastAPI with async PyMongo, under `backend/` |
| Database | MongoDB. A replica set is required in production. Documents are stored in GridFS inside the same database. |
| Upload scanning | ClamAV (clamd), fail closed |
| Deployment | Docker Compose: Caddy, web, api, clamav, maintenance, init-db ([DEPLOYMENT.md](DEPLOYMENT.md)) |

## 3. Business rules enforced in code

- **Payments.**
  - Structured payment terms, 70/30 by default. The accepted terms are copied into the order and never
    change silently.
  - Custom terms, schedule amendments and refunds each need a second person.
  - Only verified payments count towards dispatch.
  - A refund can never exceed the eligible amount.
  - A bank-transfer reference that is already in use is refused at verification.
  - Orders that have no payment schedule keep the legacy behaviour.
- **Stock and dispatch.**
  - Every batch is traceable; allocation is FEFO; the reservation history is kept.
  - Inventory owns readiness, Operations owns dispatch, and Compliance owns batch release.
  - Dispatch revalidates expiry, release, quantity and the minimum shelf life for every batch. It is
    atomic and safe to retry.
- **Controls.**
  - Every permission is checked server-side ([RBAC.md](RBAC.md)).
  - Four eyes: nobody approves their own restricted action.
  - Dual approval for super-administrator invitations and elevations.
  - Every change is written together with its audit record. If the audit record cannot be written, the
    request fails.
- **History.**
  - Financial, stock, shipment, approval and audit history is never deleted. Mistakes are corrected by
    cancellation, reversal or archiving.
  - The application's database role cannot update or delete audit records.

## 4. Working on the code

- **Read first:**
  - `AGENTS.md`: this Next.js version has breaking changes; the guides are in `node_modules/next/dist/docs/`.
  - [DEVELOPMENT_PROGRESS_REPORT.md](DEVELOPMENT_PROGRESS_REPORT.md) §10.
- **Commands:**
  - Run locally: see the README.
  - Environment variables: [ENVIRONMENT.md](ENVIRONMENT.md).
  - API and error codes: [API.md](API.md).
  - Collections, validators and indexes: [DATABASE.md](DATABASE.md).
- **Tests:** [TESTING.md](TESTING.md).
  - Backend: `pytest`, on both MongoDB topologies (`TEST_MONGODB_URI` set to a replica set for the
    transaction paths).
  - Website: `npm run typecheck`, `npm run lint` and `npm run test:ui`.
  - Against a running site: `npm run test:e2e` and `npm run test:browser`.
  - Destructive tests always use throwaway databases. Never test against the development or live database.
- **Repository:**
  - Local git only, with no remote configured.
  - History: baseline `117be85`, then `39083fd`, `098b776`, `9299267`, `daee96a` and the handover commit.
  - Push it to the company's own repository and set up CI before staging (section 6).

## 5. Verification at handover (10 Dec 2026)

| Check | Result |
|---|---|
| Backend tests, standalone MongoDB | **651 passed, 2 skipped, 0 failed**. The 2 skipped are transaction-path tests that need a replica set. |
| Backend tests, replica set | **616 passed, 37 skipped, 0 failed**. The 37 skipped are 32 marker-path, 2 marker-rollback and 1 intent-fencing tests (all standalone-only), plus 2 transaction-path tests that have no equivalent point under transactions. |
| TypeScript, ESLint (whole repository) | 0 errors, 0 problems |
| UI tests | 8 of 8 passed |
| Production build (`next build`, clean, no cache) | Succeeded, with no errors or warnings |
| E2E smoke test against the production build | 78 passed, 0 failed |
| Playwright + axe (WCAG 2.1 A/AA), 375 and 1280 px, against the production build | 72 passed |
| `npm audit` (development packages included) | 0 vulnerabilities (section 7) |
| Restore verification rehearsal | Match. Tampering was detected and the live database was refused ([DISASTER_RECOVERY.md](DISASTER_RECOVERY.md)). |
| Database role rehearsal (auth-enabled MongoDB) | 13 of 13 checks passed. The audit log is insert-only. |
| Development database | Business data is byte-identical to the P5-A snapshot. SO-2026-00001 is unchanged (advance 2,550.88, balance 1,093.24). Test runs added only sign-in and read-only export audit records. |

**Re-run after the Vercel preparation (10 Dec 2026)**, the same suites on the same machine:

| Check | Result |
|---|---|
| Backend tests, standalone | 668 passed, 2 skipped, 0 failed: the 651 above plus 17 origin-lock tests |
| Backend tests, replica set | 633 passed, 37 skipped, 0 failed |
| TypeScript, ESLint and UI tests | 0 errors; 8 of 8 UI tests passed |
| Clean `next build` | Succeeded. The client bundle contains no reference to the proxy secret. |
| `vercel.json` | Valid against Vercel's published schema |
| E2E smoke test, and Playwright + axe, against the production build | 78 passed; 72 passed |
| Development database | Business data hash and database list unchanged |

Behaviour on Vercel itself (the transform header, upload body size, `x-vercel-forwarded-for`) can only be
verified on staging ([VERCEL_DEPLOYMENT.md](VERCEL_DEPLOYMENT.md) §10).

**Not verified on the development machine**, because the tools are not available there:

- the Docker Compose stack;
- a real ClamAV with the EICAR test;
- `mongodump`/`mongorestore` and the backup and restore shell scripts (syntax-checked only);
- Atlas point-in-time restore;
- real SMTP with SPF, DKIM and DMARC.

Every one of these is on the staging checklist.

## 6. Open items before production (outside the code)

**Business decisions.** None of these has been invented in code; each stays disabled or unset until it
is decided.

| Decision | Current behaviour until decided |
|---|---|
| Receivable due period (`RECEIVABLE_DUE_DAYS`) | No balance is shown as overdue, and no overdue digest is sent |
| Minimum shelf-life rules per country and product | None are seeded. A missing rule is never treated as approval. Compliance enters the rules with four eyes. |
| Who may override a duplicate bank-transfer reference | The override is disabled |
| RPO and RTO (proposed: 15 minutes and 4 hours), backup retention, Atlas Backup Compliance Policy | Proposed values are in [DISASTER_RECOVERY.md](DISASTER_RECOVERY.md) |
| Notification duties after an incident | A legal decision ([MONITORING.md](MONITORING.md)) |

**Regulatory and company information**

- Legal entity details, licences and contact details. The website placeholders are listed in the README.
- Privacy policy and terms, drafted with legal advice.
- Country profiles and product eligibility, verified from official sources by Compliance. Trading to a
  country stays blocked until it is verified.
- The real catalogue, manufacturers and stock, entered through the back office. Demo data is never
  loaded in production.

**Infrastructure** ([VERCEL_DEPLOYMENT.md](VERCEL_DEPLOYMENT.md), [DEPLOYMENT.md](DEPLOYMENT.md)). None of it exists yet.

- **Next:** push `render.yaml` (after your yes), create the Atlas staging cluster, then apply the Blueprint (VERCEL_DEPLOYMENT.md §17.2–17.3). Render staging is approved at about $93 a month.
- CI on the private GitHub repository that runs the suites in section 5.
- A Vercel project (Pro for production) with per-environment variables, a fixed staging alias and
  protected previews.
- The backend services (API, private clamd, maintenance every 30 minutes) with the origin lock on.
- Atlas: Free (M0) for staging only. For production, a dedicated cluster (M10 or larger) with point-in-time
  recovery, the `pharmaApp` custom-role user, a separate schema user and an IP access list.
- A domain, DNS (CAA, SPF, DKIM, DMARC) and transactional SMTP.
- Sentry and an uptime monitor on `/api/health/ready` and `/api/health/worker`.
- Secrets generated and stored in the company password manager.

**Staging and UAT**

- Run the §12 checklist in [DEPLOYMENT.md](DEPLOYMENT.md): the technical checks, and business
  acceptance by each role with synthetic data.
- Record the sign-off.
- Production follows only after explicit written authorization.

## 7. Security advisories at handover

`npm audit` reported 0 vulnerabilities on 10 Dec 2026, development packages included. Two advisories in
development-only packages were fixed by a non-breaking lockfile update (`daee96a`). `package.json` did not
change, because the patched versions are within the existing ranges.

| Package (pulled in by) | Before | After | Advisories fixed |
|---|---|---|---|
| `cross-spawn` (`eslint` 9.39.5, requires `^7.0.6`) | 7.0.6 | 7.1.2 | GHSA-ghv9-86vm-4v8m (critical), GHSA-m6qr-m48x-3xhh (high), GHSA-w3gc-668g-rf8f (high): Windows command and argument injection |
| `minimatch` 11 (`@typescript-eslint/typescript-estree` 8.74.0, requires `^11.0.1`) | 11.0.9 | 11.0.12 | GHSA-3924-r96c-gp9w (low) |

Known residual risks (see [SECURITY.md](SECURITY.md)):

- The audit log is append-only but not cryptographically chained.
- clamd traffic is unencrypted and must stay on the private network.
- No Python dependency scanner runs yet; add `pip-audit` to CI.

## 7a. Housekeeping left for the owner

Each of these needs the owner's approval; none was done automatically.

- Two leftover test databases from interrupted test runs on the development server:
  `pharma_test_177db87556` (empty) and `pharma_test_1fb4f42252` (20 test documents). They are not on the
  protected list, but test databases are only dropped with approval.
- An empty, unused `order_documents.files` collection in the development database.
- Stray `bash.exe.stackdump` files (ignored by git).
- The Python test client uses a deprecated `httpx` path (a warning only).

## 8. Document index

| Need | Document |
|---|---|
| Deployment direction, hosting comparison and costs, staging process | [VERCEL_DEPLOYMENT.md](VERCEL_DEPLOYMENT.md) |
| Deploy, update or roll back; staging/UAT checklist | [DEPLOYMENT.md](DEPLOYMENT.md) |
| Alerts, health checks, incidents | [MONITORING.md](MONITORING.md) |
| Backups and restore | [DISASTER_RECOVERY.md](DISASTER_RECOVERY.md) |
| Security controls and review | [SECURITY.md](SECURITY.md), [RBAC.md](RBAC.md) |
| Readiness evidence | [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md) |
| Full development history | [DEVELOPMENT_PROGRESS_REPORT.md](DEVELOPMENT_PROGRESS_REPORT.md) |
| Staff and buyer guides | [ADMIN_GUIDE.md](ADMIN_GUIDE.md), [BUYER_GUIDE.md](BUYER_GUIDE.md) |
