# Deployment plan: hosting architecture, costs and rollout (Stage 1)

Date: 10 December 2026. Status: **awaiting go-ahead.** No infrastructure has been created, nothing has been
paid for, the code has not left this machine, and no email has been sent.

**Superseded for hosting (10 Dec 2026).** The owner has chosen the Vercel direction: the website on Vercel,
the API, worker and malware scanner on a separate container host, and MongoDB Atlas. See
[VERCEL_DEPLOYMENT.md](VERCEL_DEPLOYMENT.md), which is the official deployment guide. An earlier free-VM
plan was abandoned and removed. This document is kept for its requirements analysis (§1), the
self-hosted Docker Compose option (A) and the cost background.

This plan selects the hosting for the platform as it is built. The operational detail is in
[DEPLOYMENT.md](DEPLOYMENT.md), [MONITORING.md](MONITORING.md) and
[DISASTER_RECOVERY.md](DISASTER_RECOVERY.md).

## 1. What the repository requires (inspected, not assumed)

| Component | As built | What hosting must provide |
|---|---|---|
| Website | Next.js 16.4.6, React 19.3, TypeScript, Tailwind 4; `output: "standalone"`; Node 22 image (`Dockerfile`) | A Node server (server rendering, Cache Components, `proxy.ts` route protection) |
| Browser ↔ API | The browser talks **only to the website origin**. `next.config.ts` rewrites `/api/*` to `BACKEND_URL`, and server components call `BACKEND_URL` directly (`lib/auth/server.ts`). Sessions are `__Host-` cookies, so they stay first-party. | A **private** network path from the website to the API. The API does not need, and should not have, a public address. |
| API | FastAPI on Python 3.11 (`backend/Dockerfile`), uvicorn with 2 workers, a non-root user, a health check | A container host. Client IPs for rate limiting come from `X-Forwarded-For`, trusted only from `TRUSTED_PROXIES` (address ranges allowed). |
| Database | MongoDB with multi-document transactions. **Production refuses a standalone server.** Validators and indexes are applied by `app.cli init-db`; the least-privilege role comes from `app.cli db-role`. | A MongoDB Atlas replica set, plus a **stable outbound IP** for the Atlas access list |
| Files | GridFS buckets **inside the database** (licences, certificates, payment proofs). No object storage is used. | Nothing extra: the files live in Atlas and are covered by its backups |
| Malware scanning | ClamAV (clamd TCP 3310), fail closed. The app refuses to start in production without it. | A container with **about 2 GB of memory** for the signatures, on the private network only |
| Background work | `app.cli maintenance` every 30 minutes: expiries, audit and payment/dispatch recovery, due follow-ups and emails, receivables digest, heartbeat, system check. Jobs use leases, so an overlapping run is safe. | One scheduled runner (not one per web instance) |
| Email | SMTP (STARTTLS 587). Production refuses the console outbox. | An SMTP provider. **SPF, DKIM and DMARC on the company domain.** |
| HTTPS | Caddy with automatic Let's Encrypt certificates (`deploy/Caddyfile`) | A domain whose DNS the company controls |
| Packaging | `deploy/docker-compose.yml`: caddy, web, api, clamav, maintenance, init-db, with only ports 80 and 443 published | Docker and Compose v2 |

Facts that shape the choice:

1. The design keeps the API private. Any platform that puts the website on a separate edge network forces
   the API onto the public internet. It also stops `X-Forwarded-For` being trusted safely (see §2), which
   would break per-client rate limiting.
2. ClamAV and the worker are mandatory, always-on parts of the system. A plan that sleeps, has no
   always-on service or cannot run a 2 GB private container is not acceptable.
3. The Atlas access list should name this platform's own outbound IP, not a range shared with other
   customers.

## 2. Options considered

| Option | Verdict |
|---|---|
| **A. One Linux VM running the existing Docker Compose stack, plus MongoDB Atlas** | **Recommended.** Runs exactly as built, with a static IP and a private Docker network. Lowest cost. |
| **B. Render: web service, two private services (API and ClamAV), a cron job, plus MongoDB Atlas** | **Runner-up.** Managed, with no OS to patch, but about 3× the cost once the Atlas allow-list is done properly. |
| Vercel (website) + Render, Railway or Fly (API) | **Rejected in this first analysis; now the chosen direction.** VERCEL_DEPLOYMENT.md resolves the objection below with an origin lock: Vercel adds a secret header to every proxied `/api` request, the API refuses requests without it, and it reads the visitor address only from requests that carry it. Original objection: The `/api/*` rewrite would have to reach a **public** API. Vercel's egress addresses are shared by all its customers, so `TRUSTED_PROXIES` cannot safely include them. The API would then see every visitor as a Vercel address, and the per-IP sign-in and registration limits would be shared by everyone. A business site also needs Vercel Pro ($20/month), and the API, ClamAV and worker still need a second provider. |
| Cloudflare Workers/Pages for the website | **Rejected** for the same public-API reason, plus Next 16 runtime differences that would need code changes. |
| Fly.io (all services on its private network) | Viable: about $6.70/month per 1 GB Machine and $12.70 per 2 GB after the October 2026 RAM increase. Comparable to B, with more manual operation (Machines, volumes, egress IP setup). Not chosen over A or B. |
| AWS or Google Cloud (ECS/Cloud Run plus NAT for a static IP) | Viable but over-built for this load: NAT gateway, load balancer and IAM add cost and complexity with no benefit at launch. |

### A vs B in detail

| Criterion | A: VM + Compose + Atlas | B: Render + Atlas |
|---|---|---|
| Compatibility | **Identical** to the tested design. No code or config changes. | The existing Dockerfiles work. Caddy is dropped (Render terminates TLS), `TRUSTED_PROXIES` becomes Render's private range, and the worker becomes a Render Cron Job. Small configuration changes, all of which need re-testing. |
| Reliability | One host: if it fails, the site is down until a new VM is built (about 1 hour from this runbook; the host keeps no data). Docker restarts crashed containers. | Managed restarts, zero-downtime deploys and health-checked rollouts. Each service is still a single instance unless scaled (more cost). |
| Security | Static IP for the Atlas access list. Only 80 and 443 are open; the API and clamd never leave the Docker network. **You patch the OS** (unattended security updates, set up by the bootstrap file). | No OS to patch, and private services. The default outbound IPs are **shared per region**: an exact Atlas allow-list needs Dedicated IPs ($100/month, Pro workspace). |
| Database connectivity | Public internet with TLS and an IP allow-list | The same, or AWS PrivateLink on a Pro workspace |
| Uploads and downloads | Through Caddy, 70 MB request ceiling and 10 MB per file (app limit) | Through Render's proxy |
| Background worker | The existing `maintenance` container | Render Cron Job (billed per second, $1 minimum) |
| Deploy and rollback | `git checkout <tag>` then `docker compose up -d --build` (runbook §6). The previous images stay on the host. | Push to deploy, one-click rollback in the dashboard |
| Operational effort | Medium: OS updates, disk, Docker. All scripted. | Low |
| Scaling | Vertical (resize the VM in minutes). Horizontal needs a load balancer later. | Per-service instance sizes and counts |
| **Production cost per month** | **about $80–140** | **about $290–320** (about $170–200 if the allow-list uses Render's shared regional IP ranges) |

**Recommendation: Option A.** It deploys the system exactly as built and tested, costs least, and gives
the database a precise network restriction at no extra cost. Its weak point, a single host, fits the agreed
recovery model: everything that matters is in Atlas, and a new host can be built from git and the password
manager well within the proposed 4-hour RTO. Moving to B later needs no code changes: the same images run
there.

## 3. Architecture (Option A)

```
                   Internet
                      │  HTTPS 443 (HTTP 80 → redirect; Let's Encrypt)
   ┌──────────────────▼───────────────────────────────────────────── VM (Ubuntu 24.04, Docker) ──┐
   │  caddy ──► web (Next.js :3000) ──/api/*──► api (FastAPI :8000) ──► clamav (:3310)            │
   │            edge network          app network (private, never published)  ▲                   │
   │                                      maintenance (every 30 min) ─────────┘                   │
   │  firewall: 22 (admin IPs only), 80, 443 · unattended security updates · static public IP      │
   └──────────────────────────────────────┬───────────────────────────────────────┬───────────────┘
                                          │ TLS 27017, allow-list = VM IP         │ SMTP 587 STARTTLS
                              MongoDB Atlas M10 replica set             Transactional email provider
                              (business data + GridFS documents;        (SPF, DKIM, DMARC on the
                               Cloud Backup with point-in-time restore)  company domain)
   Outside: Sentry (errors) · uptime monitor on /api/health/ready and /api/health/worker
```

Domain layout: a **single origin**, `https://<domain>`, with `www.` redirected to it. The API is reached at
`https://<domain>/api/*` through the website and has **no** `api.` subdomain. This is deliberate: it keeps
the session cookies first-party and the API off the internet. Staging uses `https://staging.<domain>`.

## 4. Environments

| | Local development | Staging / UAT | Production |
|---|---|---|---|
| Host | This PC | VM: 2 vCPU, 4 GB (smallest size that fits ClamAV) | VM: 4 vCPU, 8 GB (room for ClamAV signature reloads) |
| Database | Local MongoDB (`pharma_export`, never used elsewhere) | **Atlas Free (M0)** in its own Atlas project, database `pharma_staging` | **Atlas M10 dedicated**, own project, database `pharma_export`, starts **empty** |
| Atlas users | none | Staging API user, staging schema user | `pharmaApp`-role API user, separate schema user (deleted credentials after setup) |
| Email | Console outbox | **SMTP capture inbox** (for example the Mailtrap sandbox): mail is captured, never delivered | Company SMTP provider |
| Access | localhost | `staging.<domain>`, limited by `deploy/Caddyfile.staging` to approved IP addresses (health endpoints stay public for uptime checks); `noindex` | Public |
| Data | Development data | Synthetic test companies and products only | Real data, entered through the back office |
| Secrets | `backend/.env` (local) | Its own values | Its own values, stored in the company password manager |

No credential, database or data moves between environments. The development database is never connected
to staging or production.

## 5. Estimated costs (USD per month, December 2026; confirm on each provider's page before approving)

| Item | Staging (Option A) | Production (Option A) | Production (Option B, Render) |
|---|---|---|---|
| Compute | VM 2 vCPU / 4 GB: about $5 (Hetzner) to $24 (DigitalOcean / Lightsail) | VM 4 vCPU / 8 GB: about $10 (Hetzner CX33, EU) to $48 (DigitalOcean / Lightsail in Asia or the US) | 3 × Standard ($25 each) + cron (about $1) + Pro workspace $25 = **$101** |
| Static outbound IP | included | included | Dedicated IPs **$100** (or shared regional ranges) |
| MongoDB Atlas | M0 **$0** | M10 about **$57** (+ storage over the default) | M10 about **$57** |
| Atlas backups | none (staging) | Cloud Backup + continuous PITR: estimated **$5–15** for a database under 10 GB | same |
| File storage | inside Atlas (GridFS) | inside Atlas | inside Atlas |
| Email | capture inbox **$0** | Resend free tier (3,000 a month) **$0**, Postmark **$15** (10,000), or Amazon SES about $0.10 per 1,000 | same |
| Error monitoring | Sentry developer tier **$0** | Sentry **$0** (1 user) to $26 (team) | same |
| Uptime monitoring | free tier **$0** | free tier **$0** (check the commercial-use terms) to about $20 | same |
| Off-platform backup copy (optional) | — | object storage, about **$1–5** | same |
| **Total per month** | **about $5–25** | **about $80–140** | **about $290–320** |
| One-time | — | domain registration about $10–20 a year if a new domain is needed; otherwise $0 | same |

Staging can be deleted after UAT sign-off and recreated for later releases.

## 6. Rollout

| Stage | Steps | Needs from you |
|---|---|---|
| 1. Architecture | This document | **Approval of Option A and the cost ranges** |
| 2. Staging | Create the VM from `deploy/cloud-init.yaml`; transfer the code; Atlas M0 project and users; `deploy/.env` with staging values; `init-db`; `up -d`; check with `deploy/check-deployment.sh`; `npm run test:e2e` and `npm run test:browser` against staging; EICAR and scanner-down tests; restore rehearsal into a separate database; role check; then DEPLOYMENT.md §12 (technical, then business UAT by each role with synthetic data) | Accounts, domain and DNS access, how the code gets to the server (§7) |
| 3. Production preparation | Atlas M10 + Cloud Backup with PITR; production VM; DNS; SMTP domain verification; Sentry and uptime; `init-db` with the schema user; API user with the `pharmaApp` role; role check | **Cost approval** for the paid items |
| 4. Production deployment | Deploy the release tag; health checks; smoke and browser tests; rollback rehearsal; first super administrator; **commercial operation stays restricted** (no unverified products or countries; ordering stays gated by the existing compliance controls) | Explicit go-ahead |
| 5. Handover | URLs, environment documentation (no secrets), monitoring, backups, costs, rollback | — |

## 7. Decisions and access needed from you

1. **Approve Option A** and the staging cost (about $5–25 a month).
2. **VM provider and region.** Pick the region nearest your staff and buyers. Atlas goes in the same
   region of its cloud (for example AWS ap-south-1 Mumbai, eu-central-1 Frankfurt or us-east-1).
   Suggested: Hetzner (cheapest, EU, US and Singapore regions), or DigitalOcean / AWS Lightsail where an
   in-country region matters.
3. **Accounts.** I cannot create accounts or enter passwords, API keys or tokens. Please create, or
   confirm you already have:
   - the VM provider account;
   - MongoDB Atlas, with separate projects for staging and production;
   - an SMTP capture inbox for staging;
   - later: the production SMTP provider and Sentry.
4. **Server access for me.** When creating the staging VM, add an SSH public key, using the
   `ssh_authorized_keys` line in `deploy/cloud-init.yaml`. I can generate a key pair on this computer for
   you to paste; the private key never leaves this computer.
5. **Secrets.** You place the connection strings and SMTP credentials in `deploy/.env` on the server,
   following the template in `deploy/env.example`. I will not see or type them. The random `SECRET_KEY`
   and `MFA_ENCRYPTION_KEY` are generated on the server by a command you run.
6. **Domain.** Which domain the company owns, and whether I may get the DNS records you need to add
   (`staging` A record; later the apex, `www`, CAA, SPF, DKIM and DMARC). No domain will be bought, and
   no existing record changed, without your confirmation.
7. **Getting the code to the server.** Either:
   - (a) a **private** GitHub repository under your account (`gh` is signed in), which is needed later
     for CI; or
   - (b) a direct copy over SSH (a `git bundle`), with no third party.

   Until you choose, nothing is pushed.

Still your decisions, not set by deployment:

- the receivable due period;
- minimum shelf-life thresholds;
- who may override a duplicate bank-transfer reference;
- RPO/RTO and backup retention.

Until they are decided, the related features stay disabled or unset.

## Sources (pricing and platform facts, December 2026)

- ClamAV: [official multi-arch Debian images](https://blog.clamav.net/2024/01/clamav-debian-multi-arch-docker-images.html),
  [clamav-debian on Docker Hub](https://hub.docker.com/r/clamav/clamav-debian)
- Free tiers: [hosting free tiers side by side](https://flaviocopes.com/hosting-free-tiers/),
  [Render on free tiers](https://render.com/articles/platforms-with-a-real-free-tier-for-developers-in-2026)

- MongoDB Atlas pricing: [mongodb.com/pricing](https://www.mongodb.com/pricing); free cluster limits:
  [Atlas free/shared limitations](https://www.mongodb.com/docs/atlas/reference/free-shared-limitations/)
- Render: [private network](https://render.com/docs/private-network),
  [outbound IP addresses](https://render.com/docs/outbound-ip-addresses),
  [dedicated IPs](https://render.com/docs/dedicated-ips), pricing summaries
  ([Kuberns](https://kuberns.com/blogs/render-pricing/), [Temps](https://temps.sh/blog/render-pricing-2026))
- Fly.io: [resource pricing](https://flyio-landing.fly.dev/docs/about/pricing/),
  [October 2026 RAM change](https://dev.to/pavel-hostim/flyio-pricing-2026-what-changed-on-1-october-and-what-it-costs-in-europe-1pjl)
- Hetzner: [2026 price adjustments](https://agentdeals.dev/hetzner-pricing-2026),
  [cost-optimized plans](https://www.bitdoze.com/hetzner-cloud-cost-optimized-plans/)
- Vercel: [pricing](https://vercel.com/pricing), [Pro plan](https://vercel.com/docs/plans/pro-plan)
- Email: [Resend vs SES vs Postmark](https://www.buildmvpfast.com/blog/resend-vs-ses-vs-postmark-transactional-email-deliverability-saas-2026),
  [email API pricing](https://www.buildmvpfast.com/api-costs/email)

Prices come from the providers' pages and recent third-party summaries, and some sources disagree. The
ranges above allow for that. Confirm each price at checkout.
