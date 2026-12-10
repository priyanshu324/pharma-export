# Deployment guide

The reference deployment is one Linux host running Docker Compose (`deploy/docker-compose.yml`)
plus a MongoDB Atlas cluster. Any platform that runs the containers can host it the same way (for
example the website on a Node.js host and the API on a container service); keep the API and the
malware scanner private and reachable only from the website and the API.

```
Internet ─443─> caddy (HTTPS, certificates) ─> web:3000 (Next.js) ─/api/*─> api:8000 (FastAPI) ─TLS─> MongoDB Atlas
                                                                         │      └──> clamav:3310 (upload scanning)
                                                     maintenance (every 30 min) ──┘
```

Related: [MONITORING.md](MONITORING.md) (health checks, alerts, incident response),
[DISASTER_RECOVERY.md](DISASTER_RECOVERY.md) (backups and restore), [SECURITY.md](SECURITY.md),
[ENVIRONMENT.md](ENVIRONMENT.md).

> Nothing in this guide has been run against a real production environment yet. Docker, ClamAV and the
> MongoDB Database Tools were not available on the development machine: the compose file and scripts are
> syntax-checked only. Do the whole guide on **staging** first (section 12).

## 1. MongoDB Atlas

1. Create a project and an **M10 or larger dedicated cluster** (Cloud Backup with point-in-time
   restore needs a dedicated tier) in a region close to the host. Atlas clusters are replica sets;
   **the API and the maintenance worker refuse to start in production on a standalone server**
   (multi-document transactions keep each business change and its audit record together).
2. **Two database users**, password authentication, both limited to the `pharma_export` database:
   - **API user** (`MONGODB_URI` in `deploy/.env`): only the custom role printed by
     `python -m app.cli db-role --db pharma_export`. It allows find/insert/update/remove on business
     collections and **only find and insert on `audit_logs`** and on the malware quarantine, so the
     running application can never edit or delete audit history. In Atlas: *Database Access → Custom
     Roles → Add*, one entry per collection with the printed actions (on self-managed MongoDB, run the
     printed `createRole` command), then assign it to the user.
   - **Schema user** (`deploy/.env.admin`, used only by the `init-db` service): `dbAdmin` and `readWrite`
     on the database. Keep its password out of the running stack: create `.env.admin` (mode 600) for the
     schema step and delete it afterwards.
3. **Network access**: allow only the host's static egress IP (no `0.0.0.0/0`). Prefer VPC peering
   or Private Endpoint when the host runs in a cloud VPC.
4. TLS is on by default with `mongodb+srv://`. Encryption at rest is on by default in Atlas.
5. **Backups**: see [DISASTER_RECOVERY.md](DISASTER_RECOVERY.md). Cloud Backup with continuous
   (point-in-time) restore; hourly snapshots kept 2 days, daily kept 30 days, monthly kept 12 months;
   PITR window 7 days. Rehearse a restore into a separate cluster every quarter.
6. Atlas alerts: host down, replication lag, disk > 80 %, connections > 80 %, failed backups and
   "backup snapshot not taken".

Private documents (buyer licences, payment proofs, certificates) are stored **inside the database**
in GridFS buckets, so they are covered by the same access controls, encryption and backups. There
is no public object storage bucket and no file URL that bypasses the API.

## 2. Host

- Ubuntu 24.04 LTS (or similar) with Docker Engine and the Compose plugin; 2 vCPU / 4 GB RAM is a
  comfortable start (ClamAV alone uses about 1.5 GB of memory for its signatures).
- Firewall: allow inbound 22 (from your admin IPs only), 80 and 443. Nothing else. Ports 3310 (clamd)
  and 8000 (API) are never published.
- Automatic security updates (`unattended-upgrades`), SSH keys only, no root login.

## 3. Domain, HTTPS and email (DNS checklist)

| Record | Value | Purpose |
|---|---|---|
| `A`/`AAAA` `example.com` | host's public IP | website |
| `A`/`AAAA` `www.example.com` | host's public IP | redirected to `https://example.com` by Caddy |
| `CAA` `example.com` | `0 issue "letsencrypt.org"` | only Let's Encrypt may issue certificates |
| `TXT` `example.com` (SPF) | `v=spf1 include:<your SMTP provider> -all` | senders allowed for `EMAIL_FROM` |
| `TXT`/`CNAME` `<selector>._domainkey` (DKIM) | from the SMTP provider | signed mail |
| `TXT` `_dmarc.example.com` | `v=DMARC1; p=quarantine; rua=mailto:dmarc@example.com` (move to `p=reject` after 2–4 clean weeks) | spoofing protection and reports |

1. Set `DOMAIN` and `ACME_EMAIL` in `deploy/.env`. Caddy obtains and renews Let's Encrypt
   certificates automatically and redirects `www.` and plain HTTP to `https://DOMAIN`.
2. The website sends HSTS (`max-age` 2 years, include subdomains). Submit to the preload list only
   when every subdomain is permanently HTTPS.
3. **SMTP**: a transactional provider account owned by the company, `SMTP_STARTTLS=true` on port 587.
   Check SPF, DKIM and DMARC alignment with a test message (for example the headers of a message received
   in Gmail: `spf=pass`, `dkim=pass`, `dmarc=pass`).
4. Lower DNS TTLs to 300 s a day before a cut-over or a host move; raise them again afterwards.

## 4. Configure and start

```sh
git clone <repository> /srv/pharma && cd /srv/pharma
cp deploy/env.example deploy/.env && chmod 600 deploy/.env
# edit deploy/.env: DOMAIN, ACME_EMAIL, MONGODB_URI (API user), SECRET_KEY, MFA_ENCRYPTION_KEY, SMTP_*, EMAIL_FROM, SENTRY_DSN
# create deploy/.env.admin with an editor (mode 600), one line: MONGODB_URI=<schema user connection string>
docker compose -f deploy/docker-compose.yml --env-file deploy/.env --profile setup run --rm init-db
rm deploy/.env.admin
docker compose -f deploy/docker-compose.yml --env-file deploy/.env up -d --build
docker compose -f deploy/docker-compose.yml --env-file deploy/.env ps        # all healthy (clamav takes ~1 minute)
```

Create the first administrator (password typed interactively, never on the command line):

```sh
docker compose -f deploy/docker-compose.yml --env-file deploy/.env exec api \
  python -m app.cli create-staff --email you@yourcompany.example --name "Your Name" --role super_admin
```

Sign in at `https://DOMAIN/login` and set up two-step sign-in under **My account** straight away:
it is required for staff in production, and the back office stays closed until it is done. Keep the
recovery codes somewhere safe. Break-glass (no super administrator can sign in):
`docker compose ... exec api python -m app.cli reset-mfa --email you@yourcompany.example` (audited).

Further staff are invited from **Admin → Staff** (privileged roles need a second super administrator's
approval). Do **not** run `seed-demo-catalogue` in production (it refuses to). Enter real products,
manufacturers, country rules and stock through the back office.

## 5. Verify the deployment

```sh
curl -fsS https://example.com/api/health          # {"status":"ok"}
curl -fsS https://example.com/api/health/ready    # database and malware scanner
curl -fsS https://example.com/api/health/worker   # 503 until the first maintenance run completes (≤ 30 min)
E2E_BASE_URL=https://example.com E2E_STAFF_EMAIL=... E2E_STAFF_PASSWORD=... E2E_STAFF_TOTP_SECRET=... \
E2E_BUYER_EMAIL=... E2E_BUYER_PASSWORD=... npm run test:e2e
E2E_BASE_URL=https://staging.example.com ... npm run test:browser   # axe + layout at 375 and 1280 px
```

Use dedicated test accounts (a test buyer company approved by staff). The runs are read-only apart
from signing in and out. Also check:

- `https://example.com/api/docs` returns 404 (API docs are off in production).
- Response headers include `Strict-Transport-Security`, `Content-Security-Policy`, `X-Frame-Options: DENY`.
- A test email (password reset to a staff address) arrives, passes SPF/DKIM/DMARC, and its link opens the site over https.
- **Malware scanning (EICAR)**, on staging: save the standard EICAR test string as `eicar.txt` and upload it as a
  document (for example on a test product). Expect *"This file was flagged by the malware scanner"*, a
  `document.malware_detected` entry in the audit log and one file in the `quarantine` bucket; a clean PDF still
  uploads. Then stop the scanner (`docker compose ... stop clamav`): uploads must answer 503 `scan_unavailable`
  and `/api/health/ready` 503. Start it again.
- *Admin → System check* (`/admin/system`) shows no problems.

## 6. Updates and rollback (runbook)

**Before** every release: tag it, read its notes for schema changes, confirm a recent Atlas snapshot exists
(or take an on-demand one), and record the running image IDs:
`docker compose -f deploy/docker-compose.yml images > /srv/pharma/releases/$(date -u +%F)-before.txt`.

```sh
git fetch --tags && git checkout <release-tag>
# schema first (additive, safe to repeat), with the schema user: create deploy/.env.admin,
# run the init-db service as in section 4, delete deploy/.env.admin
docker compose -f deploy/docker-compose.yml --env-file deploy/.env up -d --build
curl -fsS https://example.com/api/health/ready && npm run test:e2e   # against the live domain
```

**Rollback** (application problem, data fine): `git checkout <previous-tag>` and run the same `up -d --build`.
Schema changes are additive (new fields, indexes, looser-or-equal validators), so the previous release runs on
the newer schema. Never drop collections, fields or indexes during a rollback.

**Data problem** (wrong data written, accidental change): do **not** restore over the live database. Restore
the point in time just before the problem into a **new cluster or database** (DISASTER_RECOVERY.md), verify
it, compare, and either copy the affected records back through an audited correction or switch
`MONGODB_URI` in a planned maintenance window. Financial, stock, shipment, approval and audit history is
corrected by reversal records, never by deleting.

## 7. Scheduled jobs

The `maintenance` service runs `python -m app.cli maintenance` every 30 minutes:

- quotations past their validity and eligibility approvals past their review date or document expiry
  become expired (the API also applies these lazily when the records are read);
- audit records still pending after an interrupted change are written, interrupted payments and dispatches
  are completed or undone, and due follow-ups run (stock release, RFQ close, notices, emails);
- the receivables digest goes to finance (once a day, only when `RECEIVABLE_DUE_DAYS` is set);
- it then records its **heartbeat** and runs the **system check**, notifying audit viewers when something
  needs a person ([MONITORING.md](MONITORING.md)).

Sessions, one-time tokens, rate limits, the development outbox and year-old notifications expire through
MongoDB TTL indexes. `python -m app.cli recover-audits` runs the recovery part on demand; it is safe to
repeat and exits non-zero if anything was refused or failed. A follow-up still failing after 6 attempts is
kept as `failed` (CRITICAL log `FOLLOW-UP FAILED`); fix the cause, then run
`python -m app.cli recover-audits --retry-failed`.

## 8. Monitoring and logs

See [MONITORING.md](MONITORING.md): error reporting (Sentry), log shipping, the three health endpoints for
uptime monitors, the `ALERT` log lines, the *System check* page and the incident procedure.

## 9. Backups

See [DISASTER_RECOVERY.md](DISASTER_RECOVERY.md): Atlas Cloud Backup with point-in-time restore (primary),
the off-platform `mongodump` archive with its manifest (secondary), and restore verification into a
separate database.

## 10. Production checklist

- [ ] `ENVIRONMENT=production`, `COOKIE_SECURE=true`, https `FRONTEND_ORIGIN`, `MALWARE_SCAN=clamav`, SMTP email (the API refuses to start otherwise)
- [ ] MongoDB is an Atlas replica set (the API refuses a standalone server)
- [ ] Random `SECRET_KEY` and `MFA_ENCRYPTION_KEY`, also stored in the company password manager
- [ ] API database user has only the `pharmaApp` role (`app.cli db-role`); `.env.admin` deleted; IP access list set
- [ ] Every staff account has two-step sign-in set up and has stored its recovery codes
- [ ] DNS checklist (section 3) done; SPF, DKIM and DMARC pass for a test message
- [ ] Cloud Backup with PITR on; restore rehearsal done and recorded (DISASTER_RECOVERY.md)
- [ ] `SENTRY_DSN` set; uptime checks on `/api/health/ready` and `/api/health/worker`; log alerts on lines starting with `ALERT`, `AUDIT PENDING`, `FOLLOW-UP FAILED`, `PAYMENT INTENT NOT COMPLETED`
- [ ] EICAR test done on staging; ClamAV image pinned to the tested version
- [ ] First super admin created; demo data absent; placeholders (brand, contacts) replaced
- [ ] Country profiles reviewed against official sources and verified by compliance before trading
- [ ] Business decisions recorded (receivable due period, shelf-life thresholds, duplicate bank-transfer override)
- [ ] `npm run test:e2e` passes against the live domain

## 11. Environments

| | Development | Staging / UAT | Production |
|---|---|---|---|
| `ENVIRONMENT` | `development` | `production` (same safeguards) | `production` |
| Database | local MongoDB (standalone allowed) | separate Atlas cluster or project, never production data | Atlas dedicated cluster |
| Email | console outbox | SMTP to a test domain or a capture service; no customer addresses | company SMTP |
| Malware scanning | off (or a local clamd) | ClamAV | ClamAV |
| Data | demo catalogue allowed | synthetic test companies and products only | real data |

Staging uses its own secrets, database, SMTP credentials and domain (for example `staging.example.com`,
behind HTTP basic auth or an IP allow-list in Caddy).

## 12. Staging / UAT checklist

Technical (operations):

- [ ] Stack deployed from the release tag with the steps above; all containers healthy
- [ ] `/api/health`, `/api/health/ready`, `/api/health/worker` answer 200 (worker after the first run)
- [ ] `npm run test:e2e` and `npm run test:browser` pass against staging
- [ ] EICAR test and scanner-down test (section 5) pass
- [ ] Restore rehearsal (DISASTER_RECOVERY.md) into a separate database: `verify-restore` reports a match
- [ ] Role check: with the API user, an update or delete on `audit_logs` is refused (`Unauthorized`)
- [ ] Alerting tested: stop the `maintenance` service for longer than `WORKER_STALE_MINUTES` and confirm the
      uptime monitor fires; start it again
- [ ] Rollback rehearsed: deploy the previous tag and back

Business acceptance (each by the role that owns it, with synthetic data):

- [ ] Buyer registration, document upload, verification and the correction flow (Compliance)
- [ ] RFQ → quotation → approval → order, with 70/30 payment terms and a custom-terms approval by a second person (Sales, Finance)
- [ ] Advance payment recorded and verified by a different finance user; dispatch blocked until it is verified (Finance, Operations)
- [ ] Batch release, FEFO allocation, readiness and dispatch; expired or unreleased stock refused (Inventory, Compliance, Operations)
- [ ] Balance after delivery: receivables report and reminders (Finance; needs `RECEIVABLE_DUE_DAYS`)
- [ ] Schedule amendment and batch correction approved by a second person; self-approval refused (Finance, Inventory)
- [ ] Privileged staff invitation with dual approval; access review (Super administrators)
- [ ] Audit log shows every action above with the right person and outcome (Compliance)
- [ ] Emails received with correct sender, links and wording (all)

Sign-off: record who accepted each line, the release tag and the date. Production deployment and any live
customer communication happen only after explicit written authorization.
