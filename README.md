# Pharmaceutical Export Procurement Platform

A B2B website and procurement platform for an India-based pharmaceutical merchant exporter serving
buyers in Nepal and Kenya: a public marketing site, a private buyer portal (catalogue, RFQs,
quotations, orders, shipments, payments, shared documents) and a staff back office (buyer
verification, quotation approval, the five-step order approval, inventory with FEFO allocation,
payments reconciliation, shipments, regulatory compliance and controlled documents).

> The platform records human compliance decisions. It never decides on its own that a product is
> legally approved for export or import, and it never generates government-issued certificates.

## Architecture

```
Browser ──HTTPS──> Caddy ──> Next.js 16 (website, SSR) ──/api/*──> FastAPI (Python 3.11) ──> MongoDB Atlas
                                                                                         └─ GridFS (private files)
```

- **Website** (`app/`, `components/`, `lib/`): Next.js App Router with Cache Components. The
  browser only talks to the website's origin; `/api/*` is forwarded to the API, so session
  cookies are first-party and no API address or secret reaches client code.
- **API** (`backend/app/`): FastAPI with an async PyMongo client, Pydantic validation, Argon2id
  passwords, server-side sessions (hashed tokens), signed double-submit CSRF tokens, role-based
  permissions and an append-only audit log.
- **Database**: MongoDB with `$jsonSchema` validators on every collection; private documents are
  stored in GridFS buckets and served only through permission-checked, logged endpoints.
- **Deployment** ([docs/VERCEL_DEPLOYMENT.md](docs/VERCEL_DEPLOYMENT.md)): the website on Vercel, the
  API, worker and ClamAV on a separate container host, and MongoDB Atlas. Vercel proxies `/api/*` with
  a shared secret (the origin lock), so the browser still sees one origin. The Docker Compose stack
  above remains supported for a single-server deployment. No hosting has been provisioned yet.

## Quick start (development)

Requirements: Node.js 20.9+ (22 recommended), Python 3.11+, MongoDB 7 (local `mongod` or Atlas).

```powershell
# 1. API
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env          # then set SECRET_KEY (see docs/ENVIRONMENT.md)
.\.venv\Scripts\python.exe -m app.cli create-staff --email you@yourcompany.example --name "Your Name" --role super_admin
.\.venv\Scripts\python.exe -m app.cli seed-demo-catalogue    # optional, development only
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --port 8000

# 2. Website (repository root, second terminal)
Copy-Item .env.example .env.local
npm ci
npm run dev                           # http://localhost:3000
```

API reference in development: http://127.0.0.1:8000/api/docs (disabled in production).

## Scripts

| Command | What it does |
|---|---|
| `npm run dev` / `build` / `start` | Website development server, production build, production server |
| `npm run lint`, `npm run typecheck` | ESLint and TypeScript checks |
| `npm run test:e2e` | End-to-end smoke test through the website and API (see docs/TESTING.md) |
| `npm run test:browser` | Playwright + axe accessibility and layout checks at 375 and 1280 px |
| `cd backend; .\.venv\Scripts\python.exe -m pytest -q` | API unit and integration tests (throwaway database) |
| `python -m app.cli init-db` | Create collections, validators and indexes |
| `python -m app.cli create-staff ...` | Create a staff account (password prompted) |
| `python -m app.cli maintenance` | Scheduled housekeeping every 30 minutes: expiries, audit and payment/dispatch recovery, due follow-ups, receivables digest, heartbeat and system check |
| `python -m app.cli reset-mfa --email ...` | Break-glass reset of a staff member's two-step sign-in (audited) |

## Documentation

| Document | For |
|---|---|
| [docs/HANDOVER.md](docs/HANDOVER.md) | **Start here**: project handover, status, what is left before production |
| [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md) | Every environment variable, website and API |
| [docs/VERCEL_DEPLOYMENT.md](docs/VERCEL_DEPLOYMENT.md) | **Official deployment direction**: website on Vercel, API and worker on a separate container host, MongoDB Atlas; provider comparison, costs, staging and production checklists (no infrastructure created yet) |
| [docs/DEPLOYMENT_PLAN.md](docs/DEPLOYMENT_PLAN.md) | Earlier hosting analysis (Stage 1 plan); superseded for hosting by VERCEL_DEPLOYMENT.md |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Production deployment, Atlas, domain, HTTPS, backups, monitoring |
| [docs/MONITORING.md](docs/MONITORING.md) | Health checks, alerts, system check, incident response |
| [docs/DISASTER_RECOVERY.md](docs/DISASTER_RECOVERY.md) | Backups, restore into a separate database, verification, rehearsal record |
| [docs/API.md](docs/API.md) | API conventions, errors, security model and the endpoint list |
| [docs/DATABASE.md](docs/DATABASE.md) | Collections, validation, indexes, files, retention |
| [docs/TESTING.md](docs/TESTING.md) | Test suites and how to run them |
| [docs/SECURITY.md](docs/SECURITY.md) | Security controls and audit findings |
| [docs/ADMIN_GUIDE.md](docs/ADMIN_GUIDE.md) | Staff: day-to-day use of the back office |
| [docs/BUYER_GUIDE.md](docs/BUYER_GUIDE.md) | Buyers: registration, RFQs, orders, payments, documents |
| [docs/PRODUCTION_READINESS.md](docs/PRODUCTION_READINESS.md) | Phase 9 acceptance report: status, findings, limitations |
| [backend/README.md](backend/README.md) | API development notes per phase |

## Placeholders to replace before launch

The brand name (`YOUR BRAND` in `lib/site.ts` and `BRAND_NAME`), contact details, the sender email
address and the demonstration catalogue are placeholders. The site does not claim certifications,
registrations, stock or manufacturer partnerships that the company has not confirmed; keep it that way.
