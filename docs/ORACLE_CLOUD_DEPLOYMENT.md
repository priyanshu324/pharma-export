# Oracle Cloud Always Free deployment

The platform runs on one Oracle Cloud Infrastructure (OCI) Always Free Ampere A1 (ARM64) VM in India, using Docker
Compose. MongoDB runs on the same VM as a single-node replica set. No paid service is used.

**Status (10 December 2026):** the deployment files are written, and the MongoDB and access-control part is
rehearsed (§13). **No Oracle resource has been created yet**, and nothing is deployed or online.

**Owner's approval (10 December 2026): staging only.**

- Always Free resources only, with the A1 VM at no more than 2 OCPU / 12 GB.
- No Pay As You Go upgrade and no paid resources. Stop and ask if anything is not Always Free or the cost is not ₹0.
- No production deployment and no commercial operations.
- The development database stays untouched.
- Credentials and private SSH keys stay on the owner's computer.
- The owner creates the SSH key and all Oracle resources in the console (§4) and supplies the staging server's IP.
  Nothing is provisioned on the owner's behalf.
- Staging uses a temporary `<ip-with-dashes>.sslip.io` hostname while there is no company domain (§6, limitations
  in §12).

| Stage | State |
|---|---|
| Infrastructure created | No. Approved for staging; waiting for the owner's console work and the server IP (§4) |
| Application deployed | No |
| Staging validated | No |
| Production technically ready | No |
| Commercial operations authorized | No. That needs the business and regulatory approvals |

Related documents: [DEPLOYMENT.md](DEPLOYMENT.md) (general runbook and the staging/UAT checklist in §12),
[DISASTER_RECOVERY.md](DISASTER_RECOVERY.md), [MONITORING.md](MONITORING.md), [SECURITY.md](SECURITY.md),
[DEPLOYMENT_PLAN.md](DEPLOYMENT_PLAN.md) (why this design).

---

## 1. Architecture

```
Internet ──80/443──> OCI security list (80, 443 open; 22 from the owner's IP only)
                         │
              Ampere A1 VM, Ubuntu 24.04 aarch64, Docker Compose
              ┌──────────────────────────────────────────────────────────────┐
  edge net    │ caddy (HTTPS, Let's Encrypt) ──> web (Next.js :3000)         │
  app net     │ web ──/api/*──> api (FastAPI :8000) ──> clamav (:3310)       │
              │ maintenance (every 30 min)                                   │
  data net    │ api, maintenance, init-db ──> mongo (rs0, auth, :27017)      │
  (internal:  │ mailpit (staging only; inbox on 127.0.0.1:8025 via SSH)      │
  no internet)└──────────────────────────────────────────────────────────────┘
   volumes: mongo_data (database + GridFS documents), caddy_data, clamav_db
   host:    /srv/pharma/{app,secrets,backups,state}
```

- **Only Caddy publishes ports (80 and 443).** The API, the website, MongoDB, ClamAV, Mailpit's SMTP port and the
  worker are reachable only on Docker's private networks.
- **The browser only talks to the website.** Next.js forwards `/api/*` to FastAPI over the private network. This is
  the existing design and was not changed.
- **MongoDB sits on an `internal` network.** It has no route to the internet and its port cannot be published.
  Authentication is on (a keyFile plus users). Clients connect to it without TLS, which is the "protected internal
  connection" option: the traffic never leaves the VM's Docker bridge.
- **Files:**
  - [deploy/docker-compose.yml](../deploy/docker-compose.yml) is the existing base stack. The ClamAV image name
    became a variable; nothing else changed.
  - [deploy/oracle/docker-compose.oracle.yml](../deploy/oracle/docker-compose.oracle.yml) is the Oracle overlay. It
    adds MongoDB, the tools container and Mailpit, plus image tags, memory limits and the private data network.
  - [deploy/oracle/](../deploy/oracle) holds the scripts (§7–§10) and the VM's cloud-init.

## 2. Oracle resources (all Always Free)

| Resource | Setting | Always Free limit | Expected cost |
|---|---|---|---|
| Region | The tenancy's **home region**: India West (Mumbai, `ap-mumbai-1`) or India South (Hyderabad, `ap-hyderabad-1`) | Always Free compute only in the home region | ₹0 |
| Compute | VM.Standard.A1.Flex, **2 OCPU, 12 GB** | 1,500 OCPU-hours and 9,000 GB-hours a month, which is 2 OCPU / 12 GB running all month | ₹0 |
| Image | Canonical Ubuntu 24.04 (aarch64) | n/a | ₹0 |
| Boot volume | **100 GB** | 200 GB total across boot and block volumes | ₹0 |
| VCN, subnet, internet gateway, security list | One of each (the "Create VCN with Internet Connectivity" wizard) | Included | ₹0 |
| Public IPv4 | **Ephemeral** (assigned at creation) | Included; do not reserve one | ₹0 |
| Outbound data | Updates, image pulls, Let's Encrypt, ClamAV signatures | 10 TB a month | ₹0 |
| **Not used** | Load balancer, paid block volumes, Autonomous DB, container registry, NAT gateway, paid monitoring | n/a | n/a |

**Target monthly OCI cost: ₹0.**

### Cost protection

Do these during the console work in §4:

1. **Before every "Create" button, check the label.** The console shows an "Always Free-eligible" label on the
   shape, the image and the boot volume. If it is missing, stop.
2. **Keep the account on the Free Tier.** Do not click "Upgrade to Pay As You Go".
   - After the 30-day trial credit ends, a Free Tier account cannot run paid resources. That is the real spending
     cap.
   - Paid resources created during the trial are stopped or removed when the trial ends, so create none.
3. **Create a budget alert.** Go to Billing & Cost Management → Budgets → Create budget, for the root compartment,
   with an amount of ₹1 and an alert at 1% of actual spend, sent to your email.
   - This is a notification, not a cap.
4. **Optional: add a compartment quota** that allows only A1 cores up to 2.
   - Example policy: `zero compute-core quotas in tenancy`, then
     `set compute-core quota standard-a1-core-count to 2 in tenancy`.
   - Quotas are free, but check the statement syntax in the console's quota editor before saving.
5. **Check the cost report monthly.** It is under Billing & Cost Management → Cost analysis. It should read 0.

### Idle reclamation

Oracle may reclaim an Always Free VM that stays idle for 7 days, meaning CPU, network **and** memory (for A1) are all
under 20%.

- This stack uses about 40–50% of 12 GB, mostly ClamAV's signatures and MongoDB's cache. That keeps it above the
  memory threshold.
- `status.sh` warns if memory use drops below 25%.
- Reclamation stops the VM. It does not delete it, but treat it as a reason to keep off-server backups (§9).

## 3. Resource budget (12 GB RAM, 2 OCPU)

| Service | Memory limit | Typical use |
|---|---|---|
| Ubuntu, Docker, sshd, fail2ban | n/a | about 0.8 GB |
| caddy | 256 MB | about 40 MB |
| web (Next.js) | 768 MB | 150–300 MB |
| api (2 uvicorn workers) | 1 GB | about 300 MB |
| maintenance | 512 MB | under 150 MB, only while running |
| clamav | 4 GB | about 1.4 GB, rising to about 2.8 GB while signatures reload |
| mongo (WiredTiger cache capped at 1.5 GB) | 3 GB | 1.5–2.2 GB |
| mailpit (staging) | 256 MB | about 30 MB |
| **Total** | **9.8 GB of limits** | **about 4.5–5.5 GB** |

- **Image builds happen on the VM.** No paid registry or CI is needed. `deploy.sh` builds the API image, then the
  website image, one at a time.
  - The Next.js build peaks at about 2.5 GB, on top of the running stack, which fits.
  - A 4 GB swap file (cloud-init) is a safety margin, not a working budget.
  - The first build takes roughly 10–15 minutes on 2 OCPU.
- **Disk.** Of the 100 GB boot volume, plan about 10 GB for the OS and Docker images, plus the database and
  backups.
  - The website and API images are kept for the current and previous release only.
  - Remove older ones yourself with `docker image rm pharma-api:<tag> pharma-web:<tag>`. Build cache can be cleared
    with `docker builder prune`.
  - Nothing removes database volumes or backups automatically.
  - `deploy.sh` refuses to start with less than 5 GB free; `backup.sh` refuses with less than 2 GB free.
- **Logs.** Docker logs rotate at 5 × 20 MB per container (`/etc/docker/daemon.json`).

## 4. Owner's console work (after approval)

Never paste passwords, private keys or API secrets into chat. Each step below is done by you in the Oracle console or
on your computer.

1. **Account.**
   - Sign up for Oracle Cloud Free Tier and choose **Mumbai or Hyderabad as the home region**. This cannot be
     changed later.
   - Oracle verifies the card; Always Free resources are not charged.
2. **SSH key, on your computer.** Run:
   ```powershell
   ssh-keygen -t ed25519 -f $HOME\.ssh\oracle_pharma -C pharma-oracle
   ```
   The private key stays on your computer. Only `oracle_pharma.pub` is given to Oracle.
3. **Network.**
   - Go to Networking → Virtual cloud networks → Start VCN Wizard → "Create VCN with Internet Connectivity".
   - Then go to the public subnet's **Default Security List** and change the ingress rules to:
     - TCP 22 from **your IP/32 only**. Replace the default `0.0.0.0/0` rule.
     - TCP 80 from 0.0.0.0/0. Let's Encrypt validation and the redirect to HTTPS need it.
     - TCP 443 from 0.0.0.0/0. In staging, the application refuses addresses not in `STAGING_ALLOW_IPS`; only the
       health endpoints are open.
   - Keep the egress rule as it is (all destinations).
4. **Instance.** Go to Compute → Instances → Create.
   - Image: Canonical Ubuntu 24.04.
   - Shape: Ampere VM.Standard.A1.Flex with **2 OCPU / 12 GB**. Check the Always Free-eligible label.
   - Networking: the public subnet, with "Assign a public IPv4 address" on.
   - SSH: upload `oracle_pharma.pub`.
   - Boot volume: custom size **100 GB**.
   - Advanced options → Management → paste [deploy/oracle/cloud-init.yaml](../deploy/oracle/cloud-init.yaml).
   - "Out of capacity" errors are common for A1 in some availability domains. Retry later or pick another
     availability domain in the same region. Never switch to a paid shape.
5. **Tell me the public IP**, and whether staging should use your own domain or the free hostname `<ip-with-dashes>.sslip.io` (§6).

## 5. Server preparation

Once cloud-init has finished (about 5 minutes after the VM starts), run these from your computer:

```powershell
ssh -i $HOME\.ssh\oracle_pharma ubuntu@<public-ip>
```

On the server:

```bash
cloud-init status --wait      # expect "status: done"
uname -m                      # expect aarch64
docker version --format '{{.Server.Arch}} {{.Server.Version}}'; docker compose version
sudo sshd -T | grep -E 'passwordauthentication|permitrootlogin'   # both "no"
```

**Code transfer, with no third party involved.** On your computer, in the repository:

```powershell
git bundle create pharma.bundle main
scp -i $HOME\.ssh\oracle_pharma pharma.bundle ubuntu@<public-ip>:/srv/pharma/
```

Then on the server:

```bash
git clone --branch main /srv/pharma/pharma.bundle /srv/pharma/app
```

A private GitHub repository is an alternative, but only if you approve one.

## 6. Hostname and HTTPS

The application requires HTTPS: secure `__Host-` cookies, and production refuses an `http://` origin. Caddy obtains
a Let's Encrypt certificate automatically for the hostname in `DOMAIN`.

- **With your own domain:** add an A record `staging.<domain>` → the VM's IP at your DNS provider. Only you change
  DNS.
- **Without a domain (staging):** use `<ip-with-dashes>.sslip.io`, for example `203-0-113-7.sslip.io`.
  - sslip.io is a free public wildcard DNS service. It needs no account and stores nothing.
  - It is a third-party service, so it is used only with your approval.
- **Bare-IP certificates:** Let's Encrypt has issued six-day certificates for bare IP addresses since January 2026,
  but they need a newer Caddy than the pinned 2.8.4. They are not used here.

**Verification.**

- `deploy.sh` calls `https://<host>/api/health` with certificate checking on.
- From your computer, run `sh deploy/check-deployment.sh https://<host>` (Git Bash). It checks:
  - the redirect to HTTPS;
  - HSTS, CSP and the other security headers;
  - that `/api/docs` is hidden;
  - that admin routes need a session;
  - the certificate's expiry date.

HTTPS counts as working only after these pass.

## 7. Configuration and deployment

```bash
cd /srv/pharma/app
# Staging (tester IPs space-separated; your current public IP at least):
sudo deploy/oracle/init-secrets.sh staging <host> <your-email> "<your-ip>"
deploy/oracle/deploy.sh
deploy/oracle/status.sh
```

**[init-secrets.sh](../deploy/oracle/init-secrets.sh)** runs once. It generates everything with `openssl rand` and
prints nothing:

- the MongoDB keyFile;
- the root, app, schema and backup passwords, as files under `/srv/pharma/secrets/mongo` (owner uid 999, mode 400);
- `SECRET_KEY` and `MFA_ENCRYPTION_KEY`.

It writes `deploy/.env` (mode 600). It refuses to overwrite an existing `.env` or existing secrets.

- **Development credentials are never copied.** The production database starts empty: no business data is imported.
- **The `.env` variables** follow [ENVIRONMENT.md](ENVIRONMENT.md). The Oracle-specific ones are:
  - `CLAMAV_IMAGE=clamav/clamav-debian:1.5.1`
  - `SECRETS_DIR`
  - `MONGODB_URI=mongodb://pharma_app:…@mongo:27017/?replicaSet=rs0&authSource=admin`
  - staging only: `COMPOSE_PROFILES=mailcapture`, `CADDYFILE=Caddyfile.staging` and `STAGING_ALLOW_IPS`
- **No secret is exposed through `NEXT_PUBLIC_` variables.** The website gets only `NEXT_PUBLIC_SITE_URL` (the
  public address).

**[deploy.sh](../deploy/oracle/deploy.sh)** is used for the first deployment and for every update. It:

1. checks that the host is aarch64, `.env` is mode 600, the code is committed and at least 5 GB is free;
2. builds `pharma-api:<commit>` and `pharma-web:<commit>` natively for ARM64, then **verifies each image is
   linux/arm64** (no QEMU emulation);
3. pulls the other images;
4. starts MongoDB;
5. runs [mongo-setup.js](../deploy/oracle/mongo-setup.js). It is idempotent. It:
   - initiates replica set `rs0`, waits for PRIMARY;
   - creates or updates the least-privilege role `pharmaApp` from `python -m app.cli db-role`, so it always matches
     the deployed code;
   - creates or updates the users `pharma_app`, `pharma_maint` and `pharma_backup`;
   - **commits a test transaction**;
6. runs `init-db` with the schema user;
7. starts everything and waits until ClamAV, the API and the website are healthy;
8. checks HTTPS and records the release in `/srv/pharma/state/current-tag`.

The production `.env` differs from staging in these ways:

- `init-secrets.sh production …` leaves the SMTP settings empty.
- Production refuses to start until `EMAIL_FROM` and the SMTP server are filled in with a provider you have
  approved (§8).
- There is no `CADDYFILE` or `STAGING_ALLOW_IPS`, and no Mailpit.
- Staff MFA is enforced.

**Staff accounts and the catalogue.**

- Create the first staff account with `python -m app.cli create-staff` through
  `docker compose … run --rm api …` (DEPLOYMENT.md §4).
- No demo data, approvals, licences or products are created. The catalogue stays private, and products stay
  unverified until Compliance verifies them in the application.

## 8. Email and malware scanning

**Email.**

- **Staging:** Mailpit runs on the VM and captures every message in memory. Nothing is delivered to customers or
  manufacturers.
  - To read the inbox, open an SSH tunnel:
    ```powershell
    ssh -i $HOME\.ssh\oracle_pharma -L 8025:127.0.0.1:8025 ubuntu@<ip>
    ```
    Then browse to `http://localhost:8025`.
- **Production:** needs real SMTP, which means an external provider. Free tiers exist (for example Brevo, about 300
  emails a day, or Resend, 3,000 a month), plus SPF and DKIM on a domain the company owns.
  - **Not enabled without your approval.**
  - Until then, production does not start; the configuration check refuses it.
  - Durable notification records, retries and failure tracking are unchanged.

**Malware scanning.**

- ClamAV (`clamav/clamav-debian:1.5.1`, native arm64) scans every upload before it is stored.
- The existing controls are unchanged:
  - the size limit, plus content-type and magic-byte checks;
  - quarantine (`quarantine_documents` GridFS, append-only for the app);
  - downloads stay restricted.
- If clamd is down, uploads are refused with 503 `scan_unavailable`, and the API does not start until ClamAV is
  healthy.
- There is no setting that turns scanning off in production.

**EICAR test (staging only).** Follow DEPLOYMENT.md §5:

- upload the EICAR test string, and expect 422 `malware_detected` plus a quarantine record;
- stop ClamAV with `docker compose … stop clamav`, and expect uploads refused with 503;
- start ClamAV again.

## 9. Backups and recovery

**[backup.sh](../deploy/oracle/backup.sh), run nightly by cron.**

- It runs `mongodump` of the whole application database as the read-only `pharma_backup` user, including all GridFS
  documents.
- The dump is **streamed into `age` encryption to your public key**, so no unencrypted copy is written. The server
  holds only the public key and **cannot decrypt its own backups**.
- Each backup produces three files:
  - the encrypted archive;
  - its SHA-256 checksum;
  - a manifest (counts, content hashes and indexes) for verification.
- It writes `last-success`, which `status.sh` reports.
- It refuses to run with less than 2 GB free.
- **Retention:** nothing is deleted unless `BACKUP_KEEP_DAYS` is set.

**Setup.**

1. On your computer, run `age-keygen -o pharma-backup.key`. Keep the file offline, for example in a password
   manager.
2. Copy its `# public key: age1…` line to the server:
   ```bash
   sudo install -m 600 -o ubuntu /dev/null /srv/pharma/secrets/backup-recipients.txt
   ```
   Then paste the `age1…` line into that file.
3. For the staging restore rehearsal only, a separate staging key pair may be kept on the staging server.
4. Add the cron jobs:
   ```bash
   ( crontab -l 2>/dev/null; echo '30 2 * * * /srv/pharma/app/deploy/oracle/backup.sh >> /srv/pharma/backups/backup.log 2>&1' ) | crontab -
   ```

**Restore rehearsal, with [restore-test.sh](../deploy/oracle/restore-test.sh).** Run
`deploy/oracle/restore-test.sh <archive.age> <identity file>`. It:

1. checks the checksum;
2. decrypts;
3. restores into a **new** database `pharma_export_restore_<stamp>`. It refuses the live name, refuses a name without
   `_restore_` or with existing collections, and never uses `--drop`;
4. runs `app.cli verify-restore` against the manifest.

The live database is never written. The restored copy stays until you remove it.

- **Important:** the manifest is taken right after the dump. If the application was writing in between, the
  comparison can report differences. Rehearse when the system is quiet (staging) and read any difference before
  treating it as a failure.

**Limits of a zero-cost strategy.** Backups on the same VM do **not** survive deletion of the VM, a boot-volume
failure, account suspension or reclamation. Off-server copies are therefore required:

- **Pull to your computer** (free, recommended now):
  ```powershell
  scp -i $HOME\.ssh\oracle_pharma "ubuntu@<ip>:/srv/pharma/backups/*" D:\pharma-backups\
  ```
  Run it weekly, or as a scheduled task. The files are encrypted, so they are safe on any disk.
- **OCI Object Storage** (Always Free has an allowance; check the current figure on Oracle's Always Free page and
  the bucket's eligibility before use). It needs an IAM policy for the instance and an upload tool. It is not set
  up yet, and is proposed for after staging sign-off.
- **There is no point-in-time recovery.** The recovery point is the last nightly backup, unless backups run more
  often.

**Business decisions awaiting approval (not invented):**

- **Backup retention.** Proposed 30 daily backups.
- **Backup frequency.** Proposed nightly, plus before each deployment.
- **Recovery point objective.** Proposed 24 hours with nightly backups. Lower needs more frequent dumps.
- **Recovery time objective.** Proposed 4 hours: a new VM from cloud-init, `deploy.sh`, then a restore.

**Full recovery onto a new VM:**

1. Create the VM (§4) and prepare it (§5).
2. Run `init-secrets.sh` and `deploy.sh`. They create an empty database.
3. Restore into a `_restore_` copy and verify it.
4. Switching the live database to a verified copy is a separate, deliberate operation with your authorization. Use
   `mongorestore` with `--nsFrom`/`--nsTo` into `pharma_export` on the new, empty server. It is not scripted, so it
   cannot happen by accident.

## 10. Monitoring and operations

- **[status.sh](../deploy/oracle/status.sh)** reports, and exits 1 if anything needs attention:
  - each container's state, health, restart count and **image architecture**;
  - memory per container and for the host (with the idle-reclamation warning);
  - disk usage and Docker disk usage;
  - the replica set state (PRIMARY);
  - `/api/health`, `/ready` and `/worker`;
  - the application's system check: worker heartbeat, failed or overdue follow-ups, pending audits, incomplete
    payment and dispatch intents, and the malware scanner;
  - the age of the last backup.

  It prints counts only.
- **Cron.** Add a status check that keeps the last output:
  ```bash
  */15 * * * * /srv/pharma/app/deploy/oracle/status.sh > /srv/pharma/state/status.txt 2>&1
  ```
- **Built-in alerts** are unchanged: the maintenance run alerts audit viewers in the application (MONITORING.md).
- **External uptime checks** (a free third-party monitor) are optional and only with your approval.
- **Updates:**
  - Code: bring in the new bundle with `git -C /srv/pharma/app pull /srv/pharma/pharma.bundle main`, then run
    `deploy/oracle/deploy.sh`. Take a backup first with `backup.sh`.
  - OS security updates install automatically. Reboot in a planned window (monthly) with `sudo reboot`. The
    containers restart themselves, and MongoDB gets 60 seconds to shut down cleanly.
- **Rollback.** [rollback.sh](../deploy/oracle/rollback.sh) switches the API, worker and website back to the
  previous release's images. The database is not touched; schema changes are additive.

## 11. Security checklist

- [ ] The security list has 22 from the owner's IP only, plus 80 and 443. No other ingress.
- [ ] `sudo ss -tlnp` on the VM shows only 22, 80 and 443 on public addresses, plus 127.0.0.1:8025 on staging.
      27017, 8000, 3000 and 3310 are not listed.
- [ ] From outside, a port scan of the IP finds 22 (from your IP only), 80 and 443.
- [ ] Password SSH is off, root login is off, and fail2ban is active.
- [ ] `deploy/.env` is mode 600. `/srv/pharma/secrets` is mode 700, `mongo/*` mode 400. Nothing secret is in Git.
- [ ] MongoDB refuses unauthenticated reads. The app user cannot modify or delete audit logs, drop collections or
      read other databases. The backup user is read-only.
- [ ] The containers run as non-root users: api and web (uid 10001), mongod (uid 999). No privileged containers.
      The Docker socket is not mounted anywhere.
- [ ] Cookies are `__Host-` and Secure, CSRF and origin checks are on (`FRONTEND_ORIGIN` is https), and
      `TRUSTED_PROXIES` covers only the Docker networks.
- [ ] Staging: pages from non-tester IPs answer 403, and the robots header is `noindex`.
- [ ] RBAC, four-eyes approvals, payment verification, compliance gates and audit logging are unchanged (no code
      changes).

## 12. Known limitations

- **One VM, one MongoDB node.** There is no high availability: a VM outage is downtime.
- **Recovery comes from nightly encrypted dumps** plus off-server copies. There is no point-in-time recovery.
- **Always Free has no SLA**, its allowances can change, and A1 capacity is sometimes unavailable at creation.
- **MongoDB traffic inside the VM is not TLS-encrypted.** It is confined to an internal Docker network with
  authentication.
- **Production email needs an external SMTP provider** and a company domain with SPF and DKIM. Both need approval.
- **Without a domain**, staging uses an sslip.io hostname (with approval). The hostname follows the IP: a new VM
  means a new hostname.

## 13. What was rehearsed locally (10 Dec 2026)

There was no Oracle VM and no Docker. The rehearsal used MongoDB 7.0.11 on Windows on a throwaway port, with the same
keyFile authentication and single-node replica set. The development database was not touched.

| Check | Result |
|---|---|
| Health check before replica-set initiation | Unhealthy, as designed |
| Health check after initiation | Healthy |
| `mongo-setup.js`, first run | Replica set initiated, PRIMARY, role `pharmaApp` (58 privileges) and three users created, transaction committed |
| `mongo-setup.js`, second run | Idempotent: role and users updated, no errors |
| Unauthenticated read | Refused (`requires authentication`) |
| `init-db` as `pharma_maint` | Collections, validators and indexes created |
| Validators | Active: a test document outside the schema was rejected |
| App user: system check, backup manifest (46 collections), transaction | Allowed |
| App user: delete or update audit logs, drop a collection, read the `admin` database | Refused (code 13) |
| Backup user | Can read, cannot write |
| API as the app user | `/api/health` 200, `/ready` 200; `/worker` 503 before the first maintenance run, 200 after it; admin routes 401 |
| Maintenance run as the app user | Completed; system check ok |
| Full backend test suite against the authenticated replica set (root user) | 616 passed, 37 skipped (the same topology-dependent skips as the unauthenticated replica-set run), 0 failed |

Still to be verified on the VM, because it needs Docker or Linux:

- building and running the ARM64 images;
- Caddy and the certificate;
- `mongodump`/`mongorestore` with age encryption and `verify-restore`;
- ClamAV and EICAR;
- the end-to-end and browser suites against the live URL;
- the firewall checks.

ARM64 availability was checked on Docker Hub and PyPI on 10 Dec 2026:

| Component | linux/arm64 |
|---|---|
| mongo:7.0.50 | Yes |
| clamav/clamav-debian:1.5.1 | Yes (clamav/clamav: amd64 only) |
| caddy:2.8.4-alpine | Yes |
| python:3.11-slim | Yes |
| node:22-alpine | Yes |
| axllent/mailpit:v1.34.1 | Yes |
| Python wheels: pymongo, pydantic-core, cryptography, argon2-cffi-bindings, uvloop, httptools, watchfiles | Yes |
| npm native packages: @next/swc, @tailwindcss/oxide, lightningcss, @unrs/resolver-binding | Yes (`linux-arm64-musl` entries in the lockfile) |
