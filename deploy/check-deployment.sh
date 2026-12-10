#!/bin/sh
# Read-only checks against a deployed site (staging or production). Sends only GET/HEAD requests; signs nobody in
# and changes nothing. Usage:  ./deploy/check-deployment.sh https://staging.example.com
# Exit status: 0 when every check passed, 1 otherwise. The worker check is reported but tolerated for the first
# 30 minutes after a fresh deployment (the first maintenance run has not finished yet).
set -u
BASE="${1:?usage: check-deployment.sh https://<domain>}"
BASE="${BASE%/}"
HOST="${BASE#https://}"
fail=0

ok()   { printf 'PASS  %s\n' "$1"; }
bad()  { printf 'FAIL  %s\n' "$1"; fail=1; }
note() { printf 'NOTE  %s\n' "$1"; }

status() { curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$@"; }

case "$BASE" in https://*) ok "base URL uses https" ;; *) bad "base URL must start with https://" ;; esac

code=$(status "http://$HOST/")
case "$code" in 301|302|307|308) ok "http:// redirects to https ($code)" ;; *) bad "http:// answered $code instead of a redirect" ;; esac

code=$(status "$BASE/api/health"); [ "$code" = 200 ] && ok "/api/health 200" || bad "/api/health answered $code"
body=$(curl -s --max-time 20 "$BASE/api/health/ready")
case "$body" in *'"status":"ok"'*|*'"status": "ok"'*) ok "/api/health/ready ok (database and malware scanner)" ;; *) bad "/api/health/ready: $body" ;; esac
code=$(status "$BASE/api/health/worker")
[ "$code" = 200 ] && ok "/api/health/worker 200" || note "/api/health/worker answered $code (expected 503 until the first maintenance run completes)"

code=$(status "$BASE/api/docs"); [ "$code" = 404 ] && ok "API docs hidden (404)" || bad "/api/docs answered $code (must be 404 in production)"
code=$(status "$BASE/api/admin/orders"); case "$code" in 401|403) ok "admin API refuses anonymous access ($code)" ;; *) bad "/api/admin/orders answered $code to an anonymous request" ;; esac

headers=$(curl -s -D - -o /dev/null --max-time 20 "$BASE/")
for h in strict-transport-security content-security-policy x-frame-options x-content-type-options; do
  printf '%s' "$headers" | grep -qi "^$h:" && ok "header $h" || bad "missing header $h"
done
printf '%s' "$headers" | grep -qiE '^(server|x-powered-by):' && bad "server identification header present" || ok "no Server / X-Powered-By header"

expiry=$(echo | openssl s_client -servername "$HOST" -connect "$HOST:443" 2>/dev/null | openssl x509 -noout -enddate 2>/dev/null)
[ -n "$expiry" ] && ok "TLS certificate ($expiry)" || bad "could not read the TLS certificate"

[ "$fail" = 0 ] && echo "All checks passed." || echo "Some checks failed."
exit "$fail"
