# Deployment: website on Vercel, API on a container host, MongoDB Atlas

Date: 10 December 2026. **This is the official deployment direction.** It replaces an earlier free-VM plan,
which was abandoned before any infrastructure was created and has been removed from the repository.

> **Status: prepared, not deployed.** No Vercel project, backend service, Atlas cluster, domain or email
> account has been created. Nothing has been paid for, the code has not left this computer, and no
> customer or manufacturer has been contacted. Section 13 lists what is done and what is not.
> **Backend host chosen (10 Dec 2026): option V, a 4 GB Linux VM running
> `deploy/docker-compose.api-host.yml`.** **VM provider approved for staging (10 Dec 2026): DigitalOcean,
> Bangalore (BLR1), Basic 2 vCPU / 4 GB, about $24 a month** (§12.1). You create the droplet; nothing has been
> created yet. Production hosting and its costs still need separate approval.

Related documents:

- [DEPLOYMENT.md](DEPLOYMENT.md): Atlas users and roles, DNS, scheduled jobs, monitoring and the staging/UAT
  checklist (§12). These still apply.
- [ENVIRONMENT.md](ENVIRONMENT.md): every variable.
- [DISASTER_RECOVERY.md](DISASTER_RECOVERY.md): backups and restore.
- [MONITORING.md](MONITORING.md): alerts and health checks.

## 1. Architecture

```
                       ┌──────────────────────── Vercel ────────────────────────┐
Browser ──HTTPS──────> │ Next.js 16 (pages, SSR)                                │
  (one origin:         │ /api/*  ── routing rewrite, adds X-Origin-Secret ──────┼──HTTPS──┐
   www.example.com)    └────────────────────────────────────────────────────────┘         │
                                                                                           v
                       ┌──────────── Backend host (to be chosen, §12) ──────────┐
                       │ FastAPI API (container, backend/Dockerfile)            │
                       │   refuses any request without the secret (origin lock) │
                       │ Maintenance worker (same image, every 30 min)          │
                       │ ClamAV clamd (private network only, port 3310)         │
                       └──────────────────────────┬─────────────────────────────┘
                                                  │ TLS, SCRAM user with the pharmaApp role
                                                  v
                                   MongoDB Atlas (replica set; GridFS holds private files)
```

Why it is split this way:

- **Vercel hosts only the website.** It is a good fit for Next.js and the App Router is unchanged.
- **The API stays a long-running container, not Vercel Functions.** §4 explains why.
- **Browsers still talk to one origin.** `/api/*` is proxied through the website, so session cookies stay
  first-party `__Host-` cookies, CSRF and Origin checks are unchanged, and no API address or secret reaches
  client code. The API is not called cross-origin, so no CORS headers are added.

### The origin lock (new, off by default)

With the API on its own public address, two things must not happen:

1. Visitors call the API directly, bypassing the website.
2. Every visitor appears to come from Vercel's shared addresses. Per-address sign-in and registration
   limits would then be shared by everyone, and a spoofed `X-Forwarded-For` header could choose an
   address.

The repository now handles both. Nothing changes unless the lock is configured.

| Piece | Where | What it does |
|---|---|---|
| `PROXY_SHARED_SECRET` | API ([config.py](../backend/app/config.py)) | When set, every request except `/api/health*` must carry the secret in `X-Origin-Secret`, or it is refused with 403 `origin_required`. The comparison runs in constant time. The value must be at least 32 random characters. |
| `PROXY_CLIENT_IP_HEADER` | API ([net.py](../backend/app/net.py)) | Set it to `x-vercel-forwarded-for`. The visitor's address is read from that header **only** on requests that carry the secret; a malformed value falls back to the peer address. The API refuses this setting without the secret. |
| `vercel.json` | website (repository root) | A routing transform sets `X-Origin-Secret` on every `/api/*` request from the `BACKEND_PROXY_SECRET` environment variable. "set" replaces any value a visitor sent. The request then continues to the existing Next.js rewrite to `BACKEND_URL`. |
| `BACKEND_PROXY_SECRET` | website ([lib/auth/server.ts](../lib/auth/server.ts)) | Server-side page renders send the same header. Server-only: it has no `NEXT_PUBLIC_` prefix. |
| `x-vercel-enable-rewrite-caching: 0` | website ([next.config.ts](../next.config.ts)) | On Vercel builds only: proxied API responses are never cached at the CDN. Every API response also carries `Cache-Control: no-store`. |

Tests: [backend/tests/test_origin_lock.py](../backend/tests/test_origin_lock.py) covers the following:

- requests without the secret, or with a wrong one, are refused;
- health checks stay open;
- the stated address is believed only with the secret;
- sign-in limits count each visitor separately behind the lock;
- the configuration guards work.

Health checks stay open without the secret. They return status flags only, with no business data.

## 2. Vercel project configuration

| Setting | Value |
|---|---|
| Framework preset | Next.js (also pinned in `vercel.json`) |
| Root directory | repository root |
| Install command | `npm ci` |
| Build command | `npm run build` (default) |
| Output | default. `output: "standalone"` in `next.config.ts` is for the Docker image; Vercel handles it. |
| Node.js version | 22.x (the version the project is developed and tested with) |
| Production branch | `main` |
| Region for functions | the one closest to the backend host and Atlas (for example `bom1` Mumbai if they are in India) |
| Deployment Protection | **On for previews** (Vercel Authentication), so preview URLs are not public |
| Git connection | needs a **private** repository. There is no git remote yet; pushing needs your approval. |

**Plan.** Vercel's Hobby plan is limited to personal, non-commercial use. A business website needs **Pro
($20 per member per month)**. Use Pro for production, and confirm the plan for staging against Vercel's
current terms.

### Environments

Each Vercel environment points at its own backend and database. Preview and Production never share one.

| Vercel environment | `BACKEND_URL` | Backend | Atlas |
|---|---|---|---|
| Production (`main`, custom domain) | `https://api.<domain>` | production service | production project |
| Preview, fixed `staging` branch with a stable alias such as `staging.<domain>` | `https://api-staging.<domain>` | staging service | staging project |
| Other preview deployments | the staging backend | staging service | staging project |

The API accepts writes only from its own website origin (`FRONTEND_ORIGIN`, plus `EXTRA_ALLOWED_ORIGINS`).
It cannot wildcard Vercel's per-deployment preview URLs, and that is deliberate. So:

- the staging backend's `FRONTEND_ORIGIN` is the **fixed staging alias**;
- other preview URLs can browse, but their sign-ins and other writes are refused (403 `origin_rejected`);
- previews are for reviewing pages, and UAT runs on the staging alias.

## 3. Environment variables

The full list is in [ENVIRONMENT.md](ENVIRONMENT.md). Set every secret in the provider's dashboard as a
**sensitive/secret** value. Never put one in git, and never paste one into chat.

**Vercel (per environment):**

| Variable | Notes |
|---|---|
| `BACKEND_URL` | the backend's public HTTPS URL. It is used at build time (rewrites) and at run time (server renders). |
| `BACKEND_PROXY_SECRET` | sensitive, and identical to the backend's `PROXY_SHARED_SECRET` for that environment |
| `NEXT_PUBLIC_SITE_URL` | the public origin (`https://www.<domain>` or the staging alias). Public by design. |

**Backend (per environment), in addition to [DEPLOYMENT.md](DEPLOYMENT.md) §4:**

| Variable | Value |
|---|---|
| `ENVIRONMENT` | `production` for both staging and production. Staging must run the same guards. |
| `FRONTEND_ORIGIN` | the website origin (the staging alias for staging) |
| `PROXY_SHARED_SECRET` | a new random value per environment: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `PROXY_CLIENT_IP_HEADER` | `x-vercel-forwarded-for` |
| `TRUSTED_PROXIES` | leave at its default. It is not used for Vercel traffic. |
| `MONGODB_URI`, `MONGODB_DB` | the Atlas SRV string for the `pharmaApp` user, and the database name |
| `MALWARE_SCAN=clamav`, `CLAMAV_HOST`, `CLAMAV_PORT` | clamd's **private** address on the host's internal network |
| `SECRET_KEY`, `MFA_ENCRYPTION_KEY` | new random values per environment |
| `EMAIL_BACKEND=smtp`, `SMTP_*`, `EMAIL_FROM` | a capture inbox for staging, so no real customer receives mail; a verified domain for production |

The production guards in `config.py` refuse to start with an unsafe configuration: `http` origins,
console email, scanning off, MFA off, a localhost database or a weak secret.

## 4. Backend hosting requirements

These come from the code, not from assumptions.

| Requirement | Source in the code | Consequence |
|---|---|---|
| Long-running HTTP API | `backend/Dockerfile` (uvicorn, 2 workers) | needs an always-on container that does not sleep |
| Maintenance every 30 minutes | `python -m app.cli maintenance`: expiries, audit and payment/dispatch recovery, due follow-ups, receivables digest, heartbeat | needs a scheduler (cron job or loop). `/api/health/worker` turns 503 when a run is late. |
| Durable follow-ups and recovery | `followups`, `pending audits` and payment/dispatch intents, processed by the worker under leases | runs are idempotent and lease-protected, so a retried or overlapping run is safe |
| Multi-document transactions | payments (70/30 schedule, four-eyes review, idempotency), dispatch, inventory, audit | needs a replica set. Atlas clusters are replica sets. |
| Uploads up to 10 MB per file, 6 per request (about 61 MB) | `MAX_UPLOAD_BYTES`, `MAX_DOCUMENTS_PER_REQUEST`; the files are stored in GridFS | the website proxy and the API host must pass bodies this large (§7) |
| Malware scanning before storage, fail-closed | `MALWARE_SCAN=clamav`; clamd over TCP 3310 | needs a clamd process with **about 1.4 GB RAM, up to about 2.8 GB while it reloads signatures**, reachable only privately |
| Secrets as environment variables | `config.py` | the host must have encrypted secret settings |
| Health checks and restart | `/api/health` (liveness), `/api/health/ready` (database and scanner), `/api/health/worker` | the host restarts the container on liveness failure; an uptime monitor watches ready and worker |

### Why not Vercel Functions for the API

Moving the API into Vercel serverless functions was evaluated and **rejected**. It cannot be shown to work
without changing the security and business logic:

- **Uploads.** Vercel Functions accept request bodies of at most **4.5 MB**. The platform accepts 10 MB
  files, up to 6 per request.
- **Malware scanning.** clamd is a persistent daemon that needs gigabytes of RAM for its signature
  database. A function cannot host it, and turning scanning off is not acceptable.
- **The worker.** Maintenance is a scheduled, lease-holding job. Running it as a Vercel Cron call would
  need a new privileged HTTP endpoint and depends on function duration limits.
- **Runtime model.** The API is one long-lived ASGI application with a pooled database client. Per-invocation
  cold starts change connection behaviour under transactions. That change has not been tested and would
  need new evidence.

## 5. MongoDB Atlas configuration

What is preserved, and how:

| Control | On Atlas |
|---|---|
| Replica set and transactions | Every Atlas cluster, including the Free tier, is a 3-node replica set. **Transactions on the chosen tier must be proven** by running the replica-set backend suite against a throwaway database in the staging project before any UAT (§10, step 6). Atlas now runs MongoDB 8.0 on the Free tier; the code is tested on 7.0. |
| Least-privilege application user | `python -m app.cli db-role` prints the 58-privilege `pharmaApp` role. Atlas does not accept `db.createRole` from the shell: create the same privileges as an Atlas **custom role** (Database Access → Custom Roles), then a database user with only that role. The Free tier supports custom roles (changes take up to 30 seconds to apply). |
| Schema and index setup | run `python -m app.cli init-db` once with a separate, more privileged schema user, then remove or disable that user |
| Validators and indexes | created by `init-db`, the same as in development |
| Audit-log protection | `pharmaApp` has find/insert/listIndexes only on `audit_logs` and the quarantine bucket: no update, delete or drop |
| GridFS | ordinary collections in the application database; nothing extra to enable |
| Network access | the IP Access List must contain only the backend host's outbound addresses. **Never `0.0.0.0/0`.** The Free tier has no private endpoints or peering (§12 shows what each host offers). |
| TLS and authentication | always on in Atlas (SCRAM user, `mongodb+srv://` string) |
| Separate projects | staging and production in separate Atlas projects with separate users. The development database is never connected. |

**Free tier (M0) limits checked against the platform**
([Atlas Free cluster limits](https://www.mongodb.com/docs/atlas/reference/free-shared-limitations/)):

| Limit | Effect here |
|---|---|
| 0.5 GB storage, including indexes and GridFS | Enough for staging with small synthetic files. Not enough for production document volumes. About forty 10 MB uploads would fill it. |
| 100 operations a second; 10 GB in and 10 GB out per 7 days; 500 connections | Fine for staging and UAT |
| Backups only as a private preview (daily snapshots, 4 kept); no point-in-time restore | Not acceptable for production payments and audit data. Use our own `mongodump` backups for staging. |
| No database auditing, private endpoints, peering, Performance Advisor or log downloads | Acceptable for staging only |
| Paused after 30 days with no connections | The worker connects every 30 minutes, so the cluster stays active |
| `mongodump`/`mongorestore` cannot use `--oplog`, `--oplogReplay` or `--preserveUUID`, or the `admin` database | Our scripts dump only the application database and do not use those options |

**Conclusion:** Free (M0) is suitable for **staging only**. Production needs a dedicated cluster (M10 or
larger, about $57 a month) with Cloud Backup and point-in-time recovery, as already planned in
[DEPLOYMENT.md](DEPLOYMENT.md) §1. Atlas Flex ($8–30 a month, 5 GB) sits between the two. Its feature
support (custom roles, backups) must be checked before it is considered, so it is not recommended here.

## 6. Domains, origins and CORS

- **Website:** `www.<domain>` (production) and `staging.<domain>` (the staging branch alias) on Vercel.
  Until a company domain is confirmed, use the `*.vercel.app` addresses. No domain will be bought, and no
  DNS record changed, without your confirmation.
- **API:** `api.<domain>` and `api-staging.<domain>` on the backend host, with its managed TLS
  certificate. Browsers never call these addresses. They exist for Vercel's proxy and for health monitors.
- **CORS:** not used and not enabled. The browser sees one origin.
- **Origin check:** the API's CSRF Origin check (`FRONTEND_ORIGIN`) stays exactly as it is.
- **Cookies:** `__Host-` cookies are set on the website origin through the proxy. `COOKIE_SECURE=true`.

## 7. Uploads and malware scanning

- clamd runs beside the API on the host's **private** network only. Port 3310 is unencrypted and must
  never be public.
- The API scans every upload before storing it, and refuses the upload when clamd is down (fail-closed).
  `/api/health/ready` reports the scanner.
- If the scanner cannot be provisioned, **do not set `MALWARE_SCAN=off`**. Production refuses that
  setting anyway. Uploads then stay refused, and the blocker is reported.
- **Body size through Vercel.** Vercel's documentation does not state a body-size limit for external
  rewrites. A staging check (§10, step 9) uploads six 10 MB files in one request. If Vercel refuses it,
  the options are:
  - lower `MAX_UPLOAD_BYTES` and `MAX_DOCUMENTS_PER_REQUEST`, which is a business decision;
  - or send uploads directly to the API host, which is a code change needing CORS and a security review.

  Neither is done in advance.
- **EICAR.** The EICAR test file must be refused and quarantined on staging. The scanner-down test must
  refuse uploads.

## 8. Worker and scheduled tasks

- **Job:** `python -m app.cli maintenance`, every 30 minutes, using the API image and the API's environment.
- **Scheduling, by host:** a Render cron job (`*/30 * * * *`), a Railway cron service, a Fly scheduled
  Machine, or the `maintenance` loop service in `deploy/docker-compose.yml`.
- **Leases:** runs take leases, so an overlapping run is harmless.
- **Monitoring:** watch `/api/health/worker` with the uptime monitor. It returns 503 when no run has
  completed within `WORKER_STALE_MINUTES`.
- **Not Vercel Cron:** maintenance is not exposed over HTTP, and that stays the case.

## 9. Backup and restore

| Environment | Primary | Secondary |
|---|---|---|
| Staging (Free) | `deploy/backup-mongodump.sh` from the backend host or an operator machine with a read-only `backup` user, archives on encrypted storage | none |
| Production (M10+) | Atlas Cloud Backup with point-in-time recovery | `deploy/backup-mongodump.sh` off-platform, as in [DISASTER_RECOVERY.md](DISASTER_RECOVERY.md) |

Restoring always goes into a **separate** database:

1. Run `deploy/restore-to-copy.sh`.
2. Run `python -m app.cli verify-restore --manifest ... --db <copy>`, which refuses the live database.

A restore rehearsal is part of staging (§10). Retention, RPO and RTO are still your decisions; the
proposals are in [DISASTER_RECOVERY.md](DISASTER_RECOVERY.md).

## 10. Staging process

Each step names who does it. Claude cannot create accounts, enter passwords, keys or tokens, or approve
payments.

| # | Step | Who |
|---|---|---|
| 1 | **Choose the backend host and approve its monthly cost (§12)** | you |
| 2 | Create a private GitHub repository, then approve the push of `main` | you create it; I push only after your yes |
| 3 | Atlas: a staging project and a Free cluster in the backend host's region; the `pharmaApp` custom role and app user; a schema user; a read-only backup user; an IP Access List with the backend's outbound addresses | you (I can prepare the role definition) |
| 4 | Backend host (option V): create the VM and bring up `deploy/docker-compose.api-host.yml` with its `deploy/.env` (§16) | you create the VM and fill in `deploy/.env`; I can run the commands over SSH once you supply the address |
| 5 | Run `init-db` with the schema user, then remove that user's access | you run it, with my instructions |
| 6 | **Prove transactions on Atlas**: run the replica-set backend suite with `TEST_MONGODB_URI` pointed at a throwaway database in the staging project | together |
| 7 | Vercel: import the repository; set `BACKEND_URL`, `BACKEND_PROXY_SECRET` and `NEXT_PUBLIC_SITE_URL` for Preview; create the `staging` branch and alias; turn on Deployment Protection | you |
| 8 | Origin-lock checks: `curl https://api-staging.../api/auth/csrf` returns 403 `origin_required`; the same call through the staging site returns 200; a sign-in records the visitor's real address, also when a fake `x-vercel-forwarded-for` is sent; API responses carry no CDN cache hit header | me, read-only |
| 9 | Upload checks: six 10 MB files in one registration; EICAR refused and quarantined; scanner stopped means uploads refused | together |
| 10 | `deploy/check-deployment.sh https://staging...`, then `npm run test:e2e` and `npm run test:browser` against staging. Expect one difference: Vercel sends a `Server: Vercel` header, which the script reports. | me |
| 11 | Restore rehearsal into a separate database, and the database role check (refused writes to `audit_logs`) | together |
| 12 | Business UAT by each role with synthetic data ([DEPLOYMENT.md](DEPLOYMENT.md) §12), then sign-off | you and your staff |

Staging is finished only when every step has passed and the results are recorded.

## 11. Security checklist

- [ ] Origin lock on in both environments: a direct API call returns 403, and health checks return 200
- [ ] `PROXY_SHARED_SECRET` and `BACKEND_PROXY_SECRET` are different per environment, and stored only in the
  two dashboards and the company password manager
- [ ] No secret has a `NEXT_PUBLIC_` name. Check this in the Vercel environment list and in the built client bundle.
- [ ] Preview deployments are protected, and only the staging alias is in the staging `FRONTEND_ORIGIN`
- [ ] Atlas: only the backend's outbound addresses on the access list (never `0.0.0.0/0`); TLS; `pharmaApp`
  user for the API; no schema user left active
- [ ] clamd reachable only on the private network; EICAR test passed; `MALWARE_SCAN=clamav`
- [ ] `ENVIRONMENT=production` on staging and production, so the guards run
- [ ] Staff MFA required; the first super-administrator is created with `create-staff`
- [ ] API docs hidden (`/api/docs` 404); security headers present on the website
- [ ] Rewrite caching off for `/api/*`; API responses `no-store`
- [ ] Email on staging goes to a capture inbox only; no real customer or manufacturer is contacted
- [ ] The development database is never connected; production starts with no business transactions

## 12. Backend host comparison and costs

**Decision needed from you.** Prices are in USD per month, December 2026. They come from the providers'
pages and recent summaries, and some sources disagree. Confirm each price at checkout. Nothing has been
bought or subscribed to.

The deciding factor is ClamAV's memory: about 1.4 GB, up to about 2.8 GB while it reloads signatures.
**No free tier can run it**, and the scanner cannot be dropped.

| Option | API | ClamAV (private) | Worker | Static outbound IP for Atlas | Est. monthly | Notes |
|---|---|---|---|---|---|---|
| **R. Render** | Web service Standard, 2 GB: $25 (Starter, 512 MB: $7, is tight for 2 uvicorn workers) | Private service: Standard 2 GB $25 only if signature reloads are not concurrent; otherwise Pro 4 GB $85 | Cron job, about $1 | Outbound addresses are **shared** per region; dedicated IPs are a paid add-on | **about $51–111** | Managed, no OS to patch; Docker deploys from a Git repository; private network between services |
| **W. Railway** | usage: about 0.5 GB and a little CPU, about $6–8 | about 3 GB: about $30 | cron service, cents | check the current offer | **about $35–45** (Hobby includes $5 of usage) | Usage-based, so it is less predictable; private networking |
| **F. Fly.io** | 1 GB Machine, about $6.70 | 3 GB Machine, about $18.70 | scheduled Machine, about $1 | paid static egress IP | **about $27–35** | Mumbai region available; more manual operation; no free tier for new organizations |
| **V. Small VM running the existing `deploy/docker-compose.yml` backend services** (api, maintenance, clamav, Caddy for the API's TLS) | included | included | included | **one static IP**, so the tightest Atlas allow-list | Hetzner CX33 4 vCPU/8 GB about €9 (no India region); DigitalOcean Bangalore or AWS Lightsail Mumbai, 4 GB, about $24 | **Cheapest, and runs exactly as tested**, but you patch the OS (unattended upgrades are in `deploy/cloud-init.yaml`) |
| Vercel Functions | — | — | — | — | — | Rejected (§4) |
| Free tiers (Render Free, Koyeb) | sleeps / 512 MB | **cannot run** | — | — | $0 | Only a restricted staging is possible, with uploads refused because no scanner runs. Buyer registration needs uploads, so UAT would be incomplete. Not recommended. |

Plus, in every option:

| Item | Staging | Production |
|---|---|---|
| Vercel | Hobby ($0) if its terms allow your staging use, otherwise Pro | Pro, $20 per member |
| Atlas | Free M0, $0 | M10 with backup, about $57 or more |
| Email | capture inbox or free tier ($0) | Resend, Postmark or SES, from about $0 to $15 |
| Domain | `*.vercel.app` ($0) | your existing domain |

**Chosen by the owner on 10 Dec 2026: V (a 4 GB VM running the backend compose services).**

- It costs the least and needs no code or configuration changes beyond what is in the repository.
- It runs ClamAV comfortably.
- A single static IP keeps the Atlas access list tight.

If you would rather not maintain a server, choose **R (Render)**. It costs more and its outbound
addresses are shared. Either way, **approval of the monthly amount comes first**. Nothing will be
created before it.

Estimated monthly totals:

| Path | Staging | Production |
|---|---|---|
| V | about $10–24 VM, plus $0 for Vercel Hobby (if allowed), Atlas Free and a capture inbox | about $24 VM + $20 Vercel Pro + about $57 Atlas M10 + email, so **about $100–115** |
| R | about $51–111 | about $130–190 |

Sources: [Vercel rewrites and origin-secret transform](https://vercel.com/docs/routing/rewrites),
[Vercel request headers](https://vercel.com/docs/headers/request-headers),
[Next.js `proxyClientMaxBodySize`](https://nextjs.org/docs/app/api-reference/config/next-config-js/proxyClientMaxBodySize),
[Render pricing](https://render.com/pricing), [Render compute plans](https://render.com/docs/compute-plans),
[Railway pricing](https://docs.railway.com/pricing/plans), [Fly.io pricing](https://fly.io/docs/about/pricing/),
[Atlas Free limits](https://www.mongodb.com/docs/atlas/reference/free-shared-limitations/),
[Atlas Flex costs](https://www.mongodb.com/docs/atlas/billing/atlas-flex-costs/),
[MongoDB pricing](https://www.mongodb.com/pricing).

### 12.1 VM provider for option V

**Approved by the owner for staging on 10 Dec 2026: DigitalOcean BLR1, Basic 2 vCPU / 4 GB, about $24 a
month.** Confirm the exact price at checkout. Droplet backups are not needed (the data lives in Atlas), and
staying under the approved amount means leaving them off. Production needs its own approval.

The VM needs:

- 4 GB RAM and 2 vCPU, x86-64 (the default ClamAV image);
- Ubuntu 24.04 with cloud-init user data;
- a static public IPv4 for the Atlas access list and the API's DNS record;
- a region near India, where Atlas has a matching region.

Prices are approximate (December 2026). Confirm them on the provider's page before you approve.

| Provider and region | Plan | Est. monthly | Static IP | Notes |
|---|---|---|---|---|
| **DigitalOcean, Bangalore (BLR1)** (recommended) | Basic 2 vCPU / 4 GB | about $24 | Reserved IP, free while it is assigned to a droplet | In India. Atlas has AWS Mumbai (`ap-south-1`) close by. Simple billing. |
| AWS Lightsail, Mumbai (`ap-south-1`) | 4 GB / 2 vCPU | about $24 (AWS's own pages disagree; confirm) | Static IP, free while it is attached (confirm) | Same region as Atlas on AWS. A third-party source says the Mumbai bundles include half the usual transfer allowance. |
| Hetzner, Singapore | CPX / CX | unclear | Primary IP, small charge | Not recommended: since mid-2026, ordering new servers is restricted and the prices went up |

Sources: [DigitalOcean droplet pricing](https://www.digitalocean.com/pricing/droplets),
[Lightsail pricing](https://aws.amazon.com/lightsail/pricing/),
[Lightsail bundles](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-bundles.html),
[Hetzner price adjustment](https://docs.hetzner.com/general/infrastructure-and-availability/price-adjustment/).

**Memory on 4 GB.** The steady load is about 2 GB: ClamAV about 1.4 GB, plus the API, the worker and Caddy.
ClamAV peaks at about 2.8 GB while it reloads signatures, so `deploy/cloud-init.yaml` adds 2 GB of swap.
If memory alerts persist on staging, move to 8 GB (about double the price).

## 13. What is done and what is not

**Done in the repository (verified on this computer):**

- Removed the earlier free-VM preparation: its compose overlay, scripts, VM bootstrap and guide (they remain in git history).
- Added the origin lock (API settings, middleware and visitor-address handling) with tests, `vercel.json`,
  the server-side secret header and CDN caching off for `/api/*` on Vercel. All of it is off by default:
  local development, the test suites and the Docker Compose deployment behave exactly as before.
- Kept the single-server Docker Compose deployment ([DEPLOYMENT.md](DEPLOYMENT.md)).
- For option V, added `deploy/docker-compose.api-host.yml` (API, worker, ClamAV and Caddy, no website) and
  `deploy/Caddyfile.api`. Compose refuses to start without `API_DOMAIN`, `SITE_ORIGIN` and `PROXY_SHARED_SECRET`,
  so the backend cannot come up unlocked. `deploy/cloud-init.yaml` now adds 2 GB of swap.

**Not done, and still required (none of it exists yet):**

- The staging droplet itself: DigitalOcean BLR1 is approved (§12.1), and you create the droplet.
- A private git remote, and the push
- Atlas projects, clusters, the custom role, users and access lists
- The backend services, clamd and the scheduled worker
- The Vercel project, environment variables, the staging branch alias and Deployment Protection
- The domain and DNS (or `*.vercel.app`), SMTP, Sentry and the uptime monitor
- Every check in §10, and business UAT
- Production: Vercel Pro, Atlas M10 with point-in-time recovery, and your explicit written go-ahead

## 14. Production checklist

- [ ] Staging §10 complete and signed off
- [ ] Your written authorization for production and its monthly cost
- [ ] Atlas M10 or larger in its own project, with Cloud Backup and point-in-time recovery; custom role user; access list; separate schema user removed after `init-db`
- [ ] Backend services with production secrets (new values, not the staging ones); clamd private; worker scheduled
- [ ] Vercel Pro; production environment variables; custom domain with HTTPS; HSTS
- [ ] DNS: website records at Vercel, API record at the backend host, CAA, and SPF/DKIM/DMARC for the email domain
- [ ] Uptime monitoring on `/api/health/ready` and `/api/health/worker`; Sentry (optional `SENTRY_DSN`)
- [ ] `deploy/check-deployment.sh` against production (expect the `Server: Vercel` note); smoke tests; rollback rehearsed (Vercel "Instant Rollback" plus the previous backend image tag)
- [ ] First super-administrator with MFA; no demo data (`seed-demo-catalogue` is never run in production)
- [ ] Business decisions made or consciously left unset: receivable due period, shelf-life rules, duplicate bank-transfer override, RPO/RTO and retention
- [ ] Commercial operation stays restricted until Compliance has verified countries and products

## 15. Known limitations

- **Two providers to operate.** Vercel for the website, and a second provider for the API, worker and
  scanner. Each has its own logs, alerts and billing.
- **Unverified on Vercel until staging:**
  - the transform header on external rewrites;
  - the request body limit for proxied uploads;
  - the timeout for slow requests;
  - the presence of `x-vercel-forwarded-for` at the API.

  Steps 8 and 9 of §10 cover all four. If the secret header does not arrive, the API refuses every request,
  so the failure is visible and closed, not silent.
- **Preview deployments cannot write.** Only the fixed staging alias is an allowed origin.
- **Atlas Free is for staging only.** It has 0.5 GB of storage and no point-in-time restore.
- **Shared outbound addresses on PaaS hosts** (Render, Railway) make the Atlas access list broader than a
  single static IP.
- **`deploy/check-deployment.sh` flags Vercel's `Server` header.** That header comes from the platform and
  is expected.
- **Server-rendered page requests** reach the API from Vercel's servers, so for those reads the API records
  Vercel's address. This matches today's same-origin setup, where they come from the web container.
  Sign-ins, registrations and other writes go through the proxy and record the visitor's address.

## 16. Option V runbook: the backend VM

You run the steps that need an account, a password or a payment. I can run the rest over SSH, with a key that
stays on your computer, once you give me the server address.

1. **Create the VM** (provider and region from §12.1): Ubuntu 24.04, 2 vCPU / 4 GB, x86-64.
   - Paste `deploy/cloud-init.yaml` as user data, with your SSH **public** key in place of the placeholder.
   - Assign a static/reserved IPv4.
   - In the provider's firewall, allow 22 only from your addresses, and 80 and 443 from anywhere. Vercel's
     addresses are not fixed; the origin lock protects the API.
2. **DNS:** an A record for `API_DOMAIN` (for example `api-staging.<domain>`) pointing at the static IP. Without
   a company domain, a temporary hostname needs your confirmation first.
3. **Atlas:** add the static IP, and nothing else, to the staging project's IP Access List.
4. **Code on the server** in `/srv/pharma`: clone the private repository, or copy a `git bundle` over SSH.
5. **`deploy/.env`** (mode 600, on the server only): start from `deploy/env.example`. Fill in:
   - `API_DOMAIN`, `SITE_ORIGIN` and `ACME_EMAIL`;
   - the Atlas `MONGODB_URI` for the `pharmaApp` user;
   - new `SECRET_KEY`, `MFA_ENCRYPTION_KEY` and `PROXY_SHARED_SECRET`, generated on the server;
   - the capture-inbox SMTP settings.
6. **Schema:** put the schema user's URI in `deploy/.env.admin` (mode 600), then run:
   `docker compose -f deploy/docker-compose.api-host.yml --env-file deploy/.env --profile setup run --rm init-db`.
   Delete `deploy/.env.admin` afterwards and remove that user's access in Atlas.
7. **Start:** `docker compose -f deploy/docker-compose.api-host.yml --env-file deploy/.env up -d --build`.
   ClamAV loads its signatures first, which takes a few minutes.
8. **Check from outside:**
   - `https://<API_DOMAIN>/api/health/ready` returns `ok`.
   - `https://<API_DOMAIN>/api/auth/csrf` returns 403 `origin_required`.
   - `https://<API_DOMAIN>/` returns 404.
   - `/api/health/worker` returns 200 once the first maintenance run has finished.
9. **Vercel Preview environment:**
   - `BACKEND_URL=https://<API_DOMAIN>`;
   - `BACKEND_PROXY_SECRET`, with the same value as on the server;
   - `NEXT_PUBLIC_SITE_URL`, set to the staging alias.

   Then continue with §10, from step 6.

**Updates:** run `git pull` (or copy a new bundle), then `up -d --build`. **Rollback:** check out the previous
tag and run `up -d --build`. Backups: `deploy/backup-mongodump.sh` from cron, with a read-only user (§9).
