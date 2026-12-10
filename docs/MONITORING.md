# Monitoring, alerts and incident response (P8)

What is watched, how a person is told, and what they do. Code: `backend/app/monitoring.py`, the health
routes in `backend/app/main.py`, the maintenance command in `backend/app/cli.py`.

## Health endpoints (for uptime monitors)

| Endpoint | 200 when | 503 when | Use |
|---|---|---|---|
| `GET /api/health` | the API answers and the database responds to `ping` | (500 if the database is down) | container health check (Dockerfile) |
| `GET /api/health/ready` | database reachable **and**, with `MALWARE_SCAN=clamav`, clamd answers `PING` | either is down | external uptime check every 1–5 minutes |
| `GET /api/health/worker` | the maintenance worker completed a run within `WORKER_STALE_MINUTES` (default 90) | no completed run in that time, or none recorded | external uptime check every 5–15 minutes |

The answers carry no internal details (`{"status": "ok", "database": true, "malware_scanner": true}` and
`{"status": "ok", "minutes_since_last_run": 12}`) and are never cached. Point an uptime service (Atlas does
not do this) at `https://<domain>/api/health/ready` and `https://<domain>/api/health/worker` and at the home
page, alerting by email and phone.

## The system check

After each maintenance run (every 30 minutes) the worker records its heartbeat in `heartbeats` and runs the
system check. Staff with `audit:view` see the same check live at **Admin → System check** (`/admin/system`,
`GET /api/admin/system/status`). It reports:

| Check | A problem when | What it means / what to do |
|---|---|---|
| Database topology | production on a standalone server | cannot happen at startup (refused); if seen, stop and move to the replica set |
| Maintenance worker | no completed run within `WORKER_STALE_MINUTES`, or the last run failed | `docker compose logs maintenance`; fix the error (often database or SMTP credentials) |
| Follow-ups failed | a follow-up failed all 6 attempts | usually SMTP; fix it, then `python -m app.cli recover-audits --retry-failed` |
| Follow-ups overdue / stuck | due more than an hour ago, or a lease expired 15+ minutes ago | the worker is not running or keeps failing: see above |
| Changes waiting for their audit record | a `pending_audit` marker survived the worker's recovery | run `python -m app.cli recover-audits`; if it refuses a record, compare the marker with the record's history before clearing anything (DATABASE.md) |
| Incomplete intents | a payment lock or a dispatch still carries an intent after its lease | run `recover-audits`; a repeated failure logs `PAYMENT INTENT NOT COMPLETED` or a dispatch error with the order reference |
| Malware scanner | clamd does not answer | uploads are refused (fail closed) until it is back: `docker compose ps clamav`, `docker compose logs clamav` |

When there is a problem the worker:

1. logs one CRITICAL line per problem starting with `ALERT ` (for log-based alerting), and
2. sends an in-app notice *"System check: N problem(s) need attention"* to everyone with `audit:view`,
   repeated only when the set of problems changes or after 6 hours.

A stopped worker cannot report itself: that is what `/api/health/worker` is for.

## Logs and errors

- **Errors**: set `SENTRY_DSN` (the API image includes `sentry-sdk`); no cookies, bodies or user details are
  sent. Unhandled errors return `{"error": {"code": "server_error", "request_id": ...}}` to the client and log
  the stack trace with the same request id.
- **Logs**: `docker compose logs -f api web caddy maintenance clamav`; ship them with the Docker logging driver
  of your choice and keep them at least 90 days. API access logs carry method, path, status, duration and
  request id (no bodies, cookies or query strings).
- **Log alerts** (any of these needs a person the same day):

| Log line starts with | Source |
|---|---|
| `ALERT ` | system check (above) |
| `AUDIT PENDING:` | a business change whose audit record could not be written yet |
| `FOLLOW-UP FAILED` | a follow-up that failed all retries |
| `PAYMENT INTENT NOT COMPLETED` | a payment interrupted while being recorded that recovery could not finish |
| `malware detected in an upload` (WARNING) | an infected upload was refused and quarantined: review it (below) |
| `malware scanner unreachable` / `malware scan failed` (ERROR) | uploads are being refused |

- **Audit**: every staff action is in the audit log (**Admin → Audit log**), append-only for the application.

## Incident response

1. **Acknowledge** the alert in the channel the team uses and name one person in charge.
2. **Assess**: *Admin → System check*, `/api/health/ready`, `docker compose ps`, the last 30 minutes of logs
   (search by the request id from a user's report).
3. **Contain** without destroying evidence:
   - suspected account compromise: suspend the staff account or buyer from the back office (sessions are
     revoked) and reset its password; for a super administrator, use a second super administrator;
   - suspected secret leak: rotate it (SECRET_KEY signs CSRF tokens; rotating it signs everyone out; rotating
     MFA_ENCRYPTION_KEY resets staff two-step sign-in), and the Atlas password;
   - bad data written: stop the cause; **never** restore over the live database (DISASTER_RECOVERY.md);
   - infected upload: it is already refused and kept in the `quarantine` GridFS bucket, which no endpoint
     serves. Note the uploader from the `document.malware_detected` audit entry; contact them if it is a
     buyer; do not download the file to a workstation.
4. **Recover**: `python -m app.cli recover-audits` after any crash; check that the System check is clear.
5. **Record** within 2 working days: timeline (UTC), impact (which records, which customers), root cause,
   what was changed, and follow-up actions. If personal data or a regulated record may be affected,
   involve compliance at once: notification duties and deadlines are a business and legal decision.

Customer-facing messages about an incident are sent only with management's explicit approval.
