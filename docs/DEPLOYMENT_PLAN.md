# Deployment plan: hosting architecture, costs and rollout (Stage 1)

Date: 10 December 2026. Status: **awaiting go-ahead.** No infrastructure has been created, nothing has been
paid for, the code has not left this machine, and no email has been sent.

**The owner has chosen free hosting:** Oracle Cloud Always Free in India with MongoDB self-hosted on the same VM
(option F2 below). The implementation is [ORACLE_CLOUD_DEPLOYMENT.md](ORACLE_CLOUD_DEPLOYMENT.md). Section 0 is the free plan. Sections 1–7 remain the paid reference
plan and the upgrade path.

This plan selects the hosting for the platform as it is built. The operational detail is in
[DEPLOYMENT.md](DEPLOYMENT.md), [MONITORING.md](MONITORING.md) and
[DISASTER_RECOVERY.md](DISASTER_RECOVERY.md).

## 0. Free hosting plan (owner's choice, 10 Dec 2026)

### What "free" has to cover

The platform cannot run with parts switched off:

- **ClamAV** is an always-on process that needs about 2 GB of memory. Uploads are refused while it is down,
  and production refuses to start without it.
- **The maintenance worker** runs every 30 minutes.
- **The website** must reach the API privately.
- **The database** must be a MongoDB replica set.

That rules out every free plan that sleeps, has 512 MB of memory, or allows one service:

| Free offer | Why it cannot host this platform |
|---|---|
| Render free web service | Sleeps when idle; 512 MB; no free private services or cron jobs, so there is nowhere to run ClamAV or the worker |
| Koyeb free | One small service only |
| Railway, Fly.io | No lasting free tier for new accounts (small monthly credits or a trial) |
| Vercel Hobby, Cloudflare Pages | Website only; the API would become public (see §2). Vercel Hobby is meant for personal projects. |
| Google Cloud / AWS free tiers | 1 GB VMs or time-limited credits: too small for ClamAV, or not free for long |

**The free option that can run the complete platform without weakening any security control is Oracle Cloud
"Always Free".** It provides an ARM (Ampere A1) virtual machine that does not sleep, has a public IP and
persistent block storage. It runs the existing Docker Compose stack unchanged apart from one setting: the
ARM build of ClamAV (`CLAMAV_IMAGE=clamav/clamav-debian:1.5`, an official image built for amd64 and arm64).
Every other image (Caddy, Python 3.11, Node 22) and every Python dependency has ARM64 builds (checked on
Docker Hub and PyPI, 10 Dec 2026).

### The two free options for the database

| | **F1: Oracle VM + MongoDB Atlas Free (M0)** (recommended to start) | F2: Oracle VM + MongoDB on the same VM |
|---|---|---|
| Cost | $0 | $0 |
| Replica set / transactions | Atlas Free is a 3-node replica set. Transaction support is **not stated in Atlas's limits page**, so it will be proved on staging by the test suite before anything else. | A single-node replica set (`--replSet`), as used for this project's tests |
| Storage | **0.5 GB, including all uploaded documents** (GridFS): roughly 100–300 typical PDFs | The VM disk (up to 200 GB free) |
| Throughput | Capped at 100 operations a second (ample for a B2B pilot) | VM limits |
| Backups | No point-in-time restore. Free clusters keep only a few daily snapshots (check the live Atlas page), plus our own `deploy/backup-mongodump.sh` archive with a manifest. | Entirely ours: nightly `mongodump` plus manifest to Oracle Object Storage (free allowance), restore-verified |
| Operations | Managed by MongoDB | We run, patch and back up the database. Losing the disk without a fresh backup means losing data. |
| Upgrade path | One click to Atlas M10 (about $57 a month) when trading starts. No code change. | Migrate to Atlas later with `mongodump` / `mongorestore` and a verification run |

**Recommendation: start with F1.** It keeps the database managed and separate from the server, so losing
the VM loses nothing. The 0.5 GB limit is the trigger to upgrade, and the system check and Atlas alerts
show when it is getting close.

### Free services around it

| Need | Free choice | Limit |
|---|---|---|
| Staging email | SMTP capture inbox (for example Mailtrap sandbox) | Mail is captured, never delivered: ideal for testing |
| Production email | Brevo (about 300 emails a day) or Resend (3,000 a month, 100 a day) free plans, over SMTP | Needs the company's own domain verified for SPF and DKIM |
| HTTPS | Let's Encrypt through Caddy (already configured) | Needs a hostname |
| Error monitoring | Sentry developer plan | 1 user |
| Uptime monitoring | UptimeRobot or Better Stack free plans | 5-minute (or 3-minute) checks; confirm commercial-use terms |

### What cannot be free

- **A domain name.** HTTPS works on a free hostname: staging can use a free DNS name such as a DuckDNS
  subdomain or an `sslip.io` address. Sending business email that passes SPF, DKIM and DMARC needs a
  domain the company owns (about $10–20 a year). If the company already owns one, this costs nothing more.
- **Oracle sign-up** asks for a card to verify identity. Always Free resources are not charged.

### Risks of running free (accept them knowingly)

- **No uptime guarantee or support** from Oracle or Atlas Free.
- **Oracle can reclaim idle Always Free VMs.** The trigger is low CPU, network and memory use (under 20%)
  for 7 days. This stack keeps ClamAV's signatures in memory, which helps, but it is not a guarantee.
  Third-party guides say converting the account to Pay-As-You-Go (Always Free usage stays $0) removes
  idle reclamation; confirm in Oracle's terms. Either way, the VM holds no data with F1, and the runbook
  rebuilds it in about an hour.
- **Free allowances change without notice.** Some 2026 reports say the Ampere allowance was cut from
  4 OCPU / 24 GB to 2 OCPU / 12 GB, while Oracle's page still shows 4 / 24. Either size fits this stack:
  2 OCPU and 12 GB give ample room.
- **ARM capacity** in popular regions is sometimes unavailable at creation time. Retry, or pick another
  home region (which cannot be changed later).
- **The 0.5 GB database limit** (F1) and the lack of point-in-time restore.

**Suitable for staging, UAT and a controlled pilot. Not recommended for full commercial operation** with
regulated documents and payment records. Upgrade the database to Atlas M10 (about $57 a month) before
that; the VM can stay free.

### Free architecture

```
Internet ─443─> Oracle Always Free ARM VM (Ubuntu 24.04, Docker; static public IP)
                 caddy ─> web (Next.js) ─/api/*─> api (FastAPI) ─> clamav (clamav-debian, arm64)
                                                   maintenance (every 30 min)
                    │ TLS, Atlas access list = the VM's IP          │ SMTP 587
          MongoDB Atlas Free (M0), separate projects         capture inbox (staging) /
          for staging and production                         Brevo or Resend (production)
Outside: Sentry (free) · UptimeRobot or Better Stack (free) on /api/health/ready and /api/health/worker
```

### Free rollout

1. **You:**
   - Create an Oracle Cloud account (choose the home region carefully).
   - Create a MongoDB Atlas account with a "staging" project and a Free cluster.
   - Create a Mailtrap (or similar) sandbox.
   - Tell me the domain, or that staging should use a free hostname.
2. **Me:**
   - Generate an SSH key pair on this computer and give you the public half.
3. **You:**
   - Create the VM: Ampere A1, Ubuntu 24.04, 2 OCPU / 12 GB, 100 GB boot volume.
   - Paste `deploy/cloud-init.yaml` with that key.
   - Open ports 80 and 443 in the VCN security list.
   - Add the VM's IP to the Atlas access list.
   - Put the connection strings and SMTP settings into `deploy/.env` on the server.
4. **Me:**
   - Copy the code to the server (git bundle over SSH, or a private GitHub repository if you approve one).
   - Run `init-db` and `up -d`.
   - Run `deploy/check-deployment.sh`.
   - Prove transactions on Atlas Free with the backend test suite against a throwaway database.
   - Run the E2E and browser suites against staging.
   - Run the EICAR and scanner-down tests, the restore rehearsal and the role check.
5. **Together:** the UAT checklist in [DEPLOYMENT.md](DEPLOYMENT.md) §12. Production uses a second VM, or
   the same one after staging is removed, and its own Atlas project, after your explicit go-ahead.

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
| Vercel (website) + Render, Railway or Fly (API) | **Rejected.** The `/api/*` rewrite would have to reach a **public** API. Vercel's egress addresses are shared by all its customers, so `TRUSTED_PROXIES` cannot safely include them. The API would then see every visitor as a Vercel address, and the per-IP sign-in and registration limits would be shared by everyone. A business site also needs Vercel Pro ($20/month), and the API, ClamAV and worker still need a second provider. |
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

- Oracle Cloud: [Always Free resources](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm),
  [reported 2026 allowance change](https://dev.to/karthik_yk/oracles-famous-free-4-core24gb-arm-tier-is-now-2-core12gb-check-the-docs-2jln),
  [reclamation reports](https://dev.to/yuanqiang_leng_79a0c309a2/oracle-cloud-free-tier-reclamation-sudden-account-bans-nov-2026-the-15-minute-zero-data-loss-oh)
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
