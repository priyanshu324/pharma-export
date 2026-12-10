# Security

## Controls in place

| Area | Control |
|---|---|
| Passwords | Argon2id (argon2-cffi defaults); 12+ characters, blocklist and personal-information check; constant-time answers for unknown emails |
| Staff MFA | Two-step sign-in with an authenticator app (RFC 6238 TOTP), required for staff in production; secrets encrypted at rest (AES-256-GCM); codes accepted once (replay-proof); 6 code attempts per 15 minutes; ten single-use recovery codes stored as hashes; a session counts only if it passed the second step; super-admin reset (audited) and a command-line break-glass reset |
| Sessions | Random 256-bit token in an `HttpOnly`, `SameSite=Lax`, `Secure`, `__Host-` cookie; only its SHA-256 is stored; idle and absolute expiry (staff 60 min / 12 h); rotation at sign-in; revocation at sign-out, reset, suspension and on demand |
| CSRF | Origin allow-list on every write plus an HMAC-signed double-submit token bound to the session |
| Authorization | Permission checks on every endpoint; buyers scoped to their company; 404 for records the caller may not see; segregation of duties for quotations, orders, payments and document verification |
| Input validation | Pydantic models with strict types and limits; MongoDB `$jsonSchema` validators on every collection; regex searches are escaped; ids validated |
| Uploads | Content sniffing (PDF/JPEG/PNG only), size and count limits, sanitised names, request size ceiling before parsing; stored in private GridFS buckets |
| Downloads | Permission check, `attachment`, sandboxing CSP, `no-store`, audit entry per download; no public or signed URLs |
| Rate limits | Sign-in, registration, resends, resets, token use and website enquiries per IP and per hashed identifier; per-session write limit |
| Website enquiries | Honeypot field against automated submissions; repeats recognised by an idempotency key and by a hash of the answers (not stored twice, not counted against limits); one-line fields refuse control characters and line breaks; nothing is emailed to the address in the form; staff notification failures are recorded, never undo the stored enquiry |
| Transport | HTTPS via Caddy with automatic certificates; HSTS; API not exposed to the internet |
| Headers | CSP, `X-Frame-Options: DENY`, `frame-ancestors 'none'`, `nosniff`, Referrer-Policy, Permissions-Policy, COOP; no `X-Powered-By` or `Server` |
| Secrets | Environment only; production refuses placeholder or weak `SECRET_KEY`, insecure cookies, console email, http origin or a localhost database; nothing secret in client bundles; `.env*` git-ignored |
| Database | Atlas user limited to `readWrite` on one database; IP access list or private networking; TLS; encryption at rest; backups with PITR |
| Audit | Append-only audit log (no edit or delete endpoints) of security and business actions: actor and role, module, outcome (success, failure, denied), before/after state, reason, request correlation id, UTC time; secrets redacted before writing; read access limited to `audit:view`; exports audited. If an audit record cannot be written the request fails with 503 instead of reporting success, and staff account changes are undone. The log is not cryptographically tamper-proof |
| Staff accounts | Invitations by single-use, time-limited links (48 h by default) that the invitee uses to choose their own password; no shared or default passwords; resend voids the old link; revoke voids it; no self role or status change; no granting permissions the administrator lacks; the last active super administrator is protected; refused attempts audited as denied |
| Errors | Generic JSON 500 with a request id; stack traces only in server logs; optional Sentry without personal data |
| Data minimisation | Purchase costs, supplier agreements, internal notes and other buyers' allocations never leave staff APIs (allow-listed serializers, explicit projections) |

## Phase 9 audit findings

| # | Finding | Severity | Status |
|---|---|---|---|
| 1 | The website sent no security headers (no CSP, HSTS, frame protection, permissions policy) and advertised `X-Powered-By` | Medium | **Fixed**: headers in `next.config.ts` |
| 2 | Authenticated writes had no rate limit (only sign-in and registration did) | Medium | **Fixed**: per-session write limit in the CSRF dependency |
| 3 | Production configuration accepted the placeholder `SECRET_KEY` and a localhost database | Medium | **Fixed**: startup refuses both |
| 4 | Trusted proxies matched exact IPs only; in containers the website's IP changes, which would make every user share one rate-limit bucket (or lose real client IPs) | Medium | **Fixed**: CIDR ranges supported |
| 5 | Unhandled errors produced a plain-text 500 with no correlation id and no structured log | Low | **Fixed**: JSON 500 + request id + logged stack trace; access log; optional Sentry |
| 6 | Admin orders list crashed on a legacy order missing `destination_country` | Low (availability) | **Fixed**: tolerant serializer (order data unchanged) |
| 7 | Unfiltered staff lists and buyer order lists sorted without a supporting index | Low (performance) | **Fixed**: recency indexes |
| 8 | CSP allows `'unsafe-inline'` scripts (Next.js inline bootstrap without per-request nonces) | Low | **Accepted**: no third-party scripts, no user-supplied HTML is rendered, React escapes output. Revisit with nonce-based CSP if the rendering model allows |
| 9 | No multi-factor authentication for staff | Medium | **Fixed**: authenticator-app two-step sign-in, required for staff in production (buyers keep password sign-in) |
| 10 | Uploaded files are type-checked but not virus-scanned | Medium | **Open**: add malware scanning (for example ClamAV) before files become downloadable; files are already served as sandboxed attachments |
| 11 | Python dependencies not checked with a vulnerability scanner in this audit (npm: 0 known vulnerabilities in production dependencies) | Low | **Open**: run `pip-audit -r backend/requirements-prod.txt` in CI |
| 12 | During the audit the local development test-account passwords were printed in a tool log on the developer machine | Low | **Open**: rotate the development test accounts in `backend/.env.dev-accounts`; never reuse them anywhere else |

## Reporting

Report suspected vulnerabilities privately to the company's security contact (to be defined before
launch). Include the `X-Request-ID` of affected requests.
