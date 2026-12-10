# Deployment guide

The reference deployment is one Linux host running Docker Compose (`deploy/docker-compose.yml`)
plus a MongoDB Atlas cluster. Any platform that runs two containers can host it the same way (for
example the website on a Node.js host and the API on a container service); keep the API private and
reachable only from the website.

```
Internet ─443─> caddy (HTTPS, certificates) ─> web:3000 (Next.js) ─/api/*─> api:8000 (FastAPI) ─TLS─> MongoDB Atlas
                                                                         maintenance (every 30 min) ─┘
```

## 1. MongoDB Atlas

1. Create a project and an **M10 or larger dedicated cluster** (Cloud Backup with point-in-time
   restore needs a dedicated tier) in a region close to the host.
2. **Database user for the app**: password authentication, role `readWrite` on the `pharma_export`
   database only. If you prefer not to give it `dbAdmin`, set `INIT_DB_ON_STARTUP=false` and run
   `python -m app.cli init-db` with a separate admin user on each deploy (it applies validators and
   indexes and is safe to repeat).
3. **Network access**: allow only the host's static egress IP (no `0.0.0.0/0`). Prefer VPC peering
   or Private Endpoint when the host runs in a cloud VPC.
4. TLS is on by default with `mongodb+srv://`. Encryption at rest is on by default in Atlas.
5. **Backups**: enable Cloud Backup with continuous (point-in-time) restore. Suggested policy:
   hourly snapshots kept 2 days, daily kept 30 days, monthly kept 12 months, PITR window 7 days.
   Test a restore into a separate cluster every quarter.
6. Set Atlas alerts for: host down, replication lag, disk > 80 %, connections > 80 % and failed backups.

Private documents (buyer licences, payment proofs, certificates) are stored **inside the database**
in GridFS buckets, so they are covered by the same access controls, encryption and backups. There
is no public object storage bucket and no file URL that bypasses the API.

Transactions: the code uses single-document atomic updates with guards (stock, reservations,
approvals), which are correct on any topology. Atlas is a replica set, so multi-document
transactions are also available if later changes need them.

## 2. Host

- Ubuntu 24.04 LTS (or similar) with Docker Engine and the Compose plugin; 2 vCPU / 4 GB RAM is a
  comfortable start.
- Firewall: allow inbound 22 (from your admin IPs only), 80 and 443. Nothing else.
- Automatic security updates (`unattended-upgrades`), SSH keys only, no root login.

## 3. Domain and HTTPS

1. Create DNS `A`/`AAAA` records for `example.com` and `www.example.com` pointing at the host.
2. Set `DOMAIN` and `ACME_EMAIL` in `deploy/.env`. Caddy obtains and renews Let's Encrypt
   certificates automatically and redirects `www.` and plain HTTP to `https://DOMAIN`.
3. The website sends HSTS (`max-age` 2 years, include subdomains). Submit to the preload list only
   when every subdomain is permanently HTTPS.
4. Configure the email domain: SPF, DKIM and DMARC records for the address in `EMAIL_FROM`.

## 4. Configure and start

```sh
git clone <repository> /srv/pharma && cd /srv/pharma
cp deploy/env.example deploy/.env && chmod 600 deploy/.env
# edit deploy/.env: DOMAIN, ACME_EMAIL, MONGODB_URI, SECRET_KEY, SMTP_*, EMAIL_FROM, optional SENTRY_DSN
docker compose -f deploy/docker-compose.yml --env-file deploy/.env up -d --build
docker compose -f deploy/docker-compose.yml --env-file deploy/.env ps        # all healthy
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

Create further staff accounts the same way with their role (`sales_admin`, `compliance_admin`,
`inventory_admin`, `finance_admin`). A super administrator can also invite staff through the API
(`POST /api/admin/staff`, which emails a set-password link); there is no staff screen in the back office yet.

Do **not** run `seed-demo-catalogue` in production (it refuses to). Enter real products,
manufacturers, country rules and stock through the back office.

## 5. Verify the deployment

```sh
E2E_BASE_URL=https://example.com E2E_STAFF_EMAIL=... E2E_STAFF_PASSWORD=... \
E2E_BUYER_EMAIL=... E2E_BUYER_PASSWORD=... npm run test:e2e
```

Use dedicated test accounts (a test buyer company approved by staff). The run is read-only apart
from signing in and out. Also check:

- `https://example.com/api/docs` returns 404 (API docs are off in production).
- Response headers include `Strict-Transport-Security`, `Content-Security-Policy`, `X-Frame-Options: DENY`.
- A test email (password reset to a staff address) arrives and its link opens the site over https.

## 6. Updates and rollback

```sh
git pull && docker compose -f deploy/docker-compose.yml --env-file deploy/.env up -d --build
```

Schema changes are additive and applied at startup by `init_db` (validators use `collMod`). To roll
back, check out the previous commit and rebuild; for data problems use Atlas point-in-time restore
into a new cluster and switch `MONGODB_URI`.

## 7. Scheduled jobs

The `maintenance` service runs `python -m app.cli maintenance` every 30 minutes: quotations past
their validity and eligibility approvals past their review date or document expiry become expired
(the API also applies these lazily when the records are read). Sessions, one-time tokens, rate
limits, the development outbox and year-old notifications expire through MongoDB TTL indexes.

Audit records still pending after an interrupted financial action (standalone MongoDB only; see
`docs/DATABASE.md`) are written at API startup and before the record's next audited change. To write them
on demand, run `python -m app.cli recover-audits`. It is safe to repeat, and exits non-zero if anything was
refused or failed.

The same runs also complete **payments interrupted while being recorded** (P2, `payment_locks`). A
payment's intent stays on its order's lock if the process stopped after writing it, or if the payment's audit
record could not be written. Once the lock's 30-second lease has expired, the intent is rolled forward once
and counted, and `recover-audits` reports it as recovered. A payment intent that still cannot be completed
logs CRITICAL `PAYMENT INTENT NOT COMPLETED` and counts as failed (non-zero exit). Alert on that line too.
Payment locks need no cleanup job and no TTL index.

The same runs (startup, `maintenance` and `recover-audits`) also run **follow-ups** that are due:
- stock release on order rejection;
- RFQ close on quotation withdrawal;
- buyer and staff notices and buyer emails.

A follow-up that is still failing after 6 attempts (several hours with backoff) is kept as `failed`. It
raises a CRITICAL log line `FOLLOW-UP FAILED` and an in-app *Follow-up failed* notice to audit viewers. Alert
on that log line. Fix the cause (usually SMTP), then run `python -m app.cli recover-audits --retry-failed`.
`recover-audits` exits non-zero while any follow-up is failed or waiting for a retry.

## 8. Monitoring and logs

- **Errors**: set `SENTRY_DSN` (the API image includes `sentry-sdk`); no cookies, bodies or user
  details are sent. Unhandled errors return `{"error": {"code": "server_error", "request_id": ...}}`
  to the client and log the stack trace with the same request id.
- **Logs**: `docker compose logs -f api web caddy`. Ship them to your log platform with the Docker
  logging driver of your choice; API access logs carry method, path, status, duration and request id.
- **Uptime**: monitor `https://DOMAIN/api/health` (checks the database too) and `https://DOMAIN/`.
- **Audit**: staff actions are in the `audit_logs` collection, readable through `GET /api/admin/audit-logs`
  (super admins) and on each record's history panel; there is no separate audit screen yet.

## 9. Secondary backups (optional)

`deploy/backup-mongodump.sh` writes a compressed `mongodump` archive (including GridFS files) and
keeps 30 days. Run it daily from cron on a separate machine with a read-only database user, and
store the archives encrypted: they contain private business documents.

## 10. Production checklist

- [ ] `ENVIRONMENT=production`, `COOKIE_SECURE=true`, https `FRONTEND_ORIGIN` (the API refuses to start otherwise)
- [ ] Random `SECRET_KEY` and `MFA_ENCRYPTION_KEY`; Atlas user limited to `readWrite` on one database; IP access list set
- [ ] Every staff account has two-step sign-in set up (required in production) and has stored its recovery codes
- [ ] SMTP working with SPF/DKIM/DMARC; `EMAIL_FROM` is an address the company owns
- [ ] Cloud Backup with PITR on; restore tested
- [ ] `SENTRY_DSN` or another error monitor configured; uptime check on `/api/health`
- [ ] First super admin created; demo data absent; placeholders (brand, contacts) replaced
- [ ] Country profiles reviewed against official sources and verified by compliance before trading
- [ ] `npm run test:e2e` passes against the live domain
