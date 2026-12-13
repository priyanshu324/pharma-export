# Production readiness report (Phase 9)

Audit date: 29 November 2026. Scope: the whole platform (website, buyer portal, back office, API,
database, deployment). No new business features were added; changes were limited to production
issues found in the audit.

## Verdict

**Ready for a staging deployment and user acceptance testing. Not yet ready for a live production
launch**: every automated test passes, but the launch blockers below are business or
infrastructure steps that cannot be completed in code (real company details, verified country
rules, a deployed environment), plus one recommended security control (malware scanning of
uploads). Staff two-step sign-in, the other recommended control, was added after the audit.

## Update after P8 (10 December 2026)

Status in the four categories this project uses:

| Category | Status |
|---|---|
| Development complete | **Yes. The roadmap is closed** (10 Dec 2026, [HANDOVER.md](HANDOVER.md)). |
| Staging/UAT ready | **Yes, once the staging environment exists.** Deploy it from DEPLOYMENT.md and run its §12 checklist. |
| Production ready | **No.** See the conditions below. |
| External business/compliance tasks pending | **Yes.** Listed below. |

Production needs:

- staging sign-off;
- tests with a real ClamAV, `mongodump`/`mongorestore` and Atlas point-in-time recovery (not available here);
- the infrastructure accounts: Atlas, DNS, SMTP and the host;
- the business tasks below;
- explicit written authorization.

Pending business decisions and tasks:

- the receivable due period;
- shelf-life thresholds;
- the duplicate bank-transfer override authority;
- RPO and RTO, and backup retention;
- legal entity details, privacy policy and terms;
- country and product verification from official sources;
- the real catalogue.

| Suite (10 Dec 2026) | Result |
|---|---|
| API tests, standalone MongoDB | **651 passed, 2 skipped** (transaction-path tests that need a replica set) |
| API tests, replica set | **616 passed, 37 skipped** (standalone-only paths) |
| `tsc`, ESLint (whole repository), UI tests | **0 errors, 0 problems, 8 of 8 passed** |
| `next build` | **Succeeded** |
| E2E smoke test against the production build | **78 passed, 0 failed** |
| Playwright + axe at 375 and 1280 px against the production build | **72 passed** (no WCAG 2.1 A/AA violations) |
| Restore verification rehearsal (copy into a separate database) | **Match**; tampering detected; the live database refused |
| Database role rehearsal (auth-enabled MongoDB) | **13 of 13 checks**: audit log insert-only |
| `npm audit` (development packages included) | **0 vulnerabilities** (`cross-spawn` and `minimatch`, both through ESLint, updated by `npm audit fix`) |

The tables below are the original Phase 9 audit, kept for history.

## Test results

| Suite | Result |
|---|---|
| API unit and integration tests (`pytest`, 257 tests incl. 29 new in Phase 9 and 17 for staff MFA) | **257 passed, 0 failed** |
| TypeScript (`tsc --noEmit`) | **0 errors** |
| ESLint | **0 problems** |
| Production build (`next build`, standalone output) | **Succeeded**, 78 routes |
| End-to-end smoke test against the **production build** (`npm run test:e2e`) | **51 passed, 0 failed** |
| End-to-end smoke test against the development server | **51 passed, 0 failed** |
| `npm audit --omit=dev` | **0 vulnerabilities** |
| Manual browser checks (production build) | Strict CSP without violations; no failed resources; images served as AVIF; hero visible at first paint; 375 px layout without horizontal scroll on public pages |

Critical workflows covered by automated tests with realistic data: buyer registration and
verification, sign-in/session security, RFQ → quotation (four-eyes pricing approval, negotiation,
acceptance, expiry) → sales order (five approvals with segregation of duties) → allocation (FEFO,
concurrent reservations never oversell) → payment (reported, verified by a second person) →
shipment (documents, prepayment, dispatch, delivery); compliance gates; document permissions,
versions, expiry and access log; buyer isolation; RBAC matrix.

## Changes made in Phase 9

Backend
- Generic JSON 500 handler with request id; stack traces only in logs; `X-Request-ID` on every response; access log.
- Optional Sentry error monitoring without personal data (`SENTRY_DSN`, `requirements-prod.txt`).
- Per-session write rate limit (`WRITE_RATE_LIMIT`).
- Production start-up refuses a placeholder or non-random `SECRET_KEY` and a localhost database.
- `TRUSTED_PROXIES` accepts CIDR ranges (needed behind containers).
- `python -m app.cli maintenance` for scheduled expiry jobs.
- Recency indexes for unfiltered staff lists and buyer order lists.
- Admin orders list tolerates a legacy order shape (found on the development database).

Website
- Security headers: CSP, HSTS (production), `X-Frame-Options`, Referrer-Policy, Permissions-Policy, COOP; `X-Powered-By` removed.
- Images served as AVIF/WebP with a 30-day optimiser cache.
- Animation library loaded lazily after hydration (`LazyMotion`, `m`): about 38 kB less JavaScript on the critical path of every page.
- Above-the-fold content is visible at first paint (better LCP); content stays visible without JavaScript.
- Standalone server output for the container image.

Deployment and documentation
- `Dockerfile` (website), `backend/Dockerfile` (API, non-root, health check), `deploy/docker-compose.yml`
  (Caddy HTTPS, website, private API, maintenance), `deploy/Caddyfile`, `deploy/env.example`,
  `deploy/backup-mongodump.sh`.
- README and `docs/`: environment reference, deployment guide (Atlas, domain, HTTPS, backups,
  monitoring, checklist), API reference (165 endpoints), database reference, testing, security,
  admin guide, buyer guide.
- `scripts/e2e-smoke.mjs` (`npm run test:e2e`) for staging and post-deploy checks.

## Completed features (Phases 1–8)

Public website with SEO metadata, sitemap and Open Graph images; buyer registration with document
upload, email verification and staff review; private catalogue with market-restricted batches;
RFQs and quotations with approval and negotiation; sales orders with the five-step approval;
payments with manual reconciliation; shipments with lifecycle and documents; admin dashboard;
products, manufacturers, warehouses and an auditable inventory ledger with FEFO; regulatory
compliance (country profiles, eligibility matrix, gates); controlled document register with
versions, expiry, sharing and access logging; export document checklists.

## Security findings

See [SECURITY.md](SECURITY.md) for the full table. Summary: eight findings fixed (website security
headers, authenticated write rate limiting, weak-secret and localhost-database guards, container
proxy trust, error handling and monitoring, a list crash, missing indexes, and staff two-step
sign-in); one accepted (CSP `'unsafe-inline'` for scripts); three open recommendations (malware
scanning of uploads, Python dependency scanning in CI, rotating the development test accounts).

## Staff two-step sign-in (added after the audit)

Authenticator-app codes (RFC 6238) after the password, required for staff in production
(`STAFF_MFA_REQUIRED`, which production refuses to switch off) and optional in development. Staff
without it are held at **My account** until it is set up. Secrets are encrypted at rest
(AES-256-GCM, `MFA_ENCRYPTION_KEY`); each code works once; six code attempts per 15 minutes; ten
single-use recovery codes stored as hashes; sessions count only after the second step; super
administrators can reset a lost device (audited), and `python -m app.cli reset-mfa` is the
break-glass path. Verified by 17 API tests and in the browser (setup, sign-in with a code, turning
it off). Buyers keep password sign-in. QR codes are not drawn (no new front-end dependency): staff
type the setup key or tap the `otpauth://` link on their phone.

## Remaining issues and launch blockers

| # | Item | Owner | Blocks launch |
|---|---|---|---|
| 1 | Replace placeholders: brand name, contact details, sender address | Business | Yes |
| 1a | Privacy policy and terms & conditions do not exist yet (the footer shows "Coming soon"); the platform collects personal and company data, so a privacy policy written with legal advice is required | Business / legal | Yes |
| 2 | Enter real products, manufacturers and stock; demonstration catalogue must not be loaded | Business / operations | Yes |
| 3 | Record and **verify** the India, Nepal and Kenya country profiles against official sources (they start unverified, which blocks all trading by design) | Compliance | Yes |
| 4 | Provision Atlas (dedicated tier, backups with PITR), host, DNS, SMTP with SPF/DKIM/DMARC; run the deployment checklist | Infrastructure | Yes |
| 5 | Multi-factor authentication for staff | Development | **Done** (two-step sign-in; every staff member must set it up after deploy) |
| 6 | Malware scanning of uploaded files | Development | Recommended |
| 7 | Staff management and audit log have API endpoints but no back-office screens (staff are created with the CLI) | Development | No |
| 7a | Financial and dispatch integrity (P5): structured payment terms (P5-A) are implemented. Atomic dispatch (P5-B), expiry and shelf-life checks at dispatch (P5-C), duplicate bank-reference detection (P5-D) and crash-safe shipment creation (P5-E) are still open. See DEVELOPMENT_PROGRESS_REPORT.md | Development | Yes, until P5 is complete |
| 8 | Legacy order SO-2026-00001 in the development database has an old shape; its detail page may fail (kept unchanged as instructed) | Development | No (development data only) |

## Deployment status

Not deployed. Target (13 Dec 2026): website on Vercel; API, ClamAV and maintenance on Render
(`render.yaml`); MongoDB Atlas. Render staging approved (about $93 a month), not yet created; see
[VERCEL_DEPLOYMENT.md](VERCEL_DEPLOYMENT.md) §17. The container images and compose stack were written and the standalone production
build was run and tested locally, but **Docker is not installed on the development machine, so the
images have not been built or run**; build them on the target host (or in CI) and run the E2E test
against the deployed domain before go-live.

## Known limitations

- The platform records human compliance decisions; it does not determine legal eligibility and
  does not generate government certificates (by design).
- Most workflows use single-document atomic operations, which work on any MongoDB topology. The audited
  financial actions (payment verify, reject and void; quotation withdrawal; order review approvals,
  inventory confirmation and rejections) commit the status change, its audit event and its follow-ups in one
  transaction on a replica set or Atlas.
  On standalone MongoDB they fall back to a `pending_audit` marker with rollback and recovery
  (`docs/DATABASE.md`). Run production on a replica set (Atlas) so the transactional path is used.
- Product search uses case-insensitive regular expressions (fine for a catalogue of hundreds to a
  few thousand products; move to Atlas Search beyond that).
- The E2E test drives HTTP like a browser but not a real browser engine; visual layout was checked
  manually on key pages, not exhaustively on every page and breakpoint.
- Two markets (Nepal, Kenya) are built in; adding a market needs a country profile and small code
  changes to the market list.
- Payments are reconciled manually; there is no payment gateway or bank integration (by design).
