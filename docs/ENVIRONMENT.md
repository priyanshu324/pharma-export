# Environment variable reference

Secrets live only in environment variables (or the git-ignored `backend/.env`, `.env.local` and
`deploy/.env`). Nothing secret is ever read by client-side code: the website has no `NEXT_PUBLIC_`
secret, and it reaches the API through a same-origin rewrite.

## Website (Next.js)

| Variable | Required | Build or run time | Description |
|---|---|---|---|
| `BACKEND_URL` | yes | **both** | Where the website forwards `/api/*` and makes server-side API calls, e.g. `http://api:8000`. Rewrites are compiled at build time, so set it as a build argument too. Never exposed to browsers. |
| `NEXT_PUBLIC_SITE_URL` | yes | build | Canonical public origin (`https://www.example.com`) for metadata, Open Graph, sitemap and robots. Public by design. |
| `BACKEND_PROXY_SECRET` | only when the website and API are hosted apart (Vercel) | run | The origin-lock secret: the same value as the API's `PROXY_SHARED_SECRET`. Vercel adds it to every proxied `/api/*` request (see `vercel.json`) and server-side API calls send it. Store it as a **sensitive** Vercel variable; never prefix it with `NEXT_PUBLIC_`. See [VERCEL_DEPLOYMENT.md](VERCEL_DEPLOYMENT.md). |
| `NODE_ENV` | set by Next | — | `production` enables HSTS and drops `'unsafe-eval'` / websocket sources from the CSP. |

## API (FastAPI)

Defaults are shown; anything without a default is required. In `ENVIRONMENT=production` the API
refuses to start when `COOKIE_SECURE` is false, `EMAIL_BACKEND` is not `smtp`, `EMAIL_FROM` is
missing, `FRONTEND_ORIGIN` is not https, `SECRET_KEY` is the placeholder or not random, or
`MONGODB_URI` points at localhost.

### Core

| Variable | Default | Description |
|---|---|---|
| `ENVIRONMENT` | `development` | `development`, `test` or `production`. Production hides `/api/docs` and enforces the checks above. |
| `MONGODB_URI` | `mongodb://127.0.0.1:27017` | Atlas: `mongodb+srv://<user>:<password>@<host>/?retryWrites=true&w=majority`. Secret. |
| `MONGODB_DB` | `pharma_export` | Database name. |
| `INIT_DB_ON_STARTUP` | `true` | Apply validators and indexes at startup. Set `false` when the app user lacks `dbAdmin`, and run `python -m app.cli init-db` with an admin user on each deploy. |
| `SECRET_KEY` | — | ≥32 random characters; signs CSRF tokens. `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Secret. Rotating it invalidates CSRF tokens (users simply retry) and, unless `MFA_ENCRYPTION_KEY` is set, every staff authenticator setup. |
| `STAFF_MFA_REQUIRED` | unset | Two-step sign-in for staff. Unset: required in production, optional elsewhere. Production refuses `false`. Staff without it are held at the setup page. |
| `MFA_ENCRYPTION_KEY` | unset | Recommended in production: ≥32 random characters (generate like `SECRET_KEY`) that encrypt authenticator secrets at rest (AES-256-GCM). Unset: derived from `SECRET_KEY`. Secret; never change it without resetting staff MFA. |
| `FRONTEND_ORIGIN` | `http://localhost:3000` | Public website origin: email links and the Origin check on every write. |
| `EXTRA_ALLOWED_ORIGINS` | `[]` | JSON list of further origins allowed to write (rarely needed). |
| `COOKIE_SECURE` | `false` | `true` in production: `Secure` cookies with the `__Host-` prefix. |
| `TRUSTED_PROXIES` | `["127.0.0.1","::1"]` | JSON list of addresses or CIDR ranges allowed to set `X-Forwarded-For` (the website server). Containers: include the network range, e.g. `172.16.0.0/12`. |
| `PROXY_SHARED_SECRET` | unset | Origin lock for a website hosted apart from the API (Vercel). When set, every request except `/api/health*` must carry it in `X-Origin-Secret`, or is refused with 403 `origin_required`. At least 32 characters, random. Unset in the same-origin Docker Compose deployment. |
| `PROXY_CLIENT_IP_HEADER` | unset | With the origin lock on: the header in which the website's proxy passes the visitor's address (Vercel: `x-vercel-forwarded-for`). Read only from requests carrying the secret, so per-visitor sign-in and registration limits keep working. Refused without `PROXY_SHARED_SECRET`. |
| `BRAND_NAME` | `YOUR BRAND` | Name used in emails. |

### Email

| Variable | Default | Description |
|---|---|---|
| `EMAIL_BACKEND` | `console` | `console` (development: logged and kept 7 days in `email_outbox`) or `smtp`. |
| `EMAIL_FROM` | — | Sender address the company owns (configure SPF/DKIM/DMARC). |
| `SMTP_HOST`, `SMTP_PORT` (`587`), `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_STARTTLS` (`true`) | — | SMTP relay. `SMTP_PASSWORD` is secret. |
| `ENQUIRY_NOTIFY_EMAIL` | — | Optional team inbox that also receives each website enquiry. Staff who handle enquiries (sales administrators, super administrators) are always notified in the back office and at their own account email. |

### Sessions, tokens and limits

| Variable | Default | Description |
|---|---|---|
| `BUYER_SESSION_IDLE_MINUTES` / `BUYER_SESSION_ABSOLUTE_HOURS` | `720` / `168` | Buyer session lifetime. |
| `STAFF_SESSION_IDLE_MINUTES` / `STAFF_SESSION_ABSOLUTE_HOURS` | `60` / `12` | Staff session lifetime (shorter). |
| `EMAIL_VERIFICATION_HOURS`, `PASSWORD_RESET_MINUTES`, `STAFF_INVITE_HOURS` | `48`, `60`, `48` | One-time link validity. |
| `WRITE_RATE_LIMIT` | `300` | Writes per signed-in session per 5 minutes (sign-in, registration and resets have their own stricter limits). |
| `MAX_UPLOAD_BYTES` | `10485760` | Per file (PDF, JPEG or PNG, checked by content). |
| `MAX_DOCUMENTS_PER_REQUEST`, `MAX_DOCUMENTS_PER_ORGANIZATION` | `6`, `30` | Upload counts. |

### Compliance and documents

| Variable | Default | Description |
|---|---|---|
| `DOCUMENT_RETENTION_YEARS` | `8` | Minimum retention of controlled documents (confirm against legal advice). |
| `ELIGIBILITY_REVIEW_DAYS` | `365` | An approved product-country eligibility expires after this many days at most. |
| `DOCUMENT_EXPIRY_WARNING_DAYS` | `60` | Documents expiring within this window are flagged. |
| `RECEIVABLE_DUE_DAYS` | unset | Days after delivery by which the balance is due (1–365). **A business decision with no default**: unset, no balance is ever shown as overdue and no overdue digest is sent (P7). |

### Operations

| Variable | Default | Description |
|---|---|---|
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR`. Access logs carry method, path, status, duration and request id, never bodies, cookies or query strings. |
| `SENTRY_DSN` | — | Optional error monitoring (install `requirements-prod.txt`). No personal data is sent. |
| `WEB_CONCURRENCY` | `2` | Uvicorn worker processes in the container. |
| `WORKER_STALE_MINUTES` | `90` | Minutes without a completed maintenance run before `/api/health/worker` answers 503 and the system check alerts (P8). |
| `MALWARE_SCAN` | `off` | `clamav` scans every upload with a ClamAV daemon before it is stored; **required in production** (P8). |
| `CLAMAV_HOST`, `CLAMAV_PORT` | `127.0.0.1`, `3310` | clamd address (the `clamav` service in docker-compose). Never expose it publicly. |
| `CLAMAV_TIMEOUT_SECONDS` | `30` | Connect and reply timeout; a timeout refuses the upload (fail closed). |

## Deployment-only (`deploy/.env`)

| Variable | Description |
|---|---|
| `DOMAIN` | Public domain without scheme; Caddy obtains certificates for it and redirects `www.`. |
| `ACME_EMAIL` | Contact for Let's Encrypt expiry notices. |
| `API_DOMAIN` | API host for Vercel (`deploy/docker-compose.api-host.yml` only): the API's own hostname, served by Caddy with HTTPS. |
| `SITE_ORIGIN` | API host for Vercel only: the website's origin on Vercel. It becomes the API's `FRONTEND_ORIGIN`. |
| `PROXY_SHARED_SECRET` | API host for Vercel only: the origin-lock secret, required there (compose refuses to start without it). See the API table. |

## End-to-end test

| Variable | Description |
|---|---|
| `E2E_BASE_URL` | Site to test (default `http://localhost:3000`). |
| `E2E_STAFF_EMAIL`, `E2E_STAFF_PASSWORD` | A `super_admin` **test** account. |
| `E2E_STAFF_TOTP_SECRET` | That account's authenticator setup key (needed when two-step sign-in is on, as in production). |
| `E2E_BUYER_EMAIL`, `E2E_BUYER_PASSWORD` | An approved `buyer_admin` **test** account. |
