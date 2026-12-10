# Shared helpers for the Oracle Cloud scripts (sourced, not run). Bash only.
# The repository is expected at /srv/pharma/app (APP_DIR), secrets at /srv/pharma/secrets, backups at
# /srv/pharma/backups and deployment state (current and previous release tag) at /srv/pharma/state.
set -euo pipefail

ORACLE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_DIR="$(cd "$ORACLE_DIR/.." && pwd)"
APP_DIR="$(cd "$DEPLOY_DIR/.." && pwd)"
SECRETS_DIR="${SECRETS_DIR:-/srv/pharma/secrets}"
STATE_DIR="${STATE_DIR:-/srv/pharma/state}"
BACKUP_DIR="${BACKUP_DIR:-/srv/pharma/backups}"
export SECRETS_DIR

# The release that is running (its images are tagged with it). Set by deploy.sh; rollback.sh switches it back.
if [ -z "${APP_TAG:-}" ] && [ -f "$STATE_DIR/current-tag" ]; then
  APP_TAG="$(cat "$STATE_DIR/current-tag")"
fi
export APP_TAG="${APP_TAG:-current}"

compose() {
  docker compose -f "$DEPLOY_DIR/docker-compose.yml" -f "$ORACLE_DIR/docker-compose.oracle.yml" \
    --env-file "$DEPLOY_DIR/.env" "$@"
}

# A value from deploy/.env without sourcing it (it holds secrets; nothing is printed).
env_value() {
  sed -n "s/^$1=//p" "$DEPLOY_DIR/.env" | tail -n 1
}

die() { echo "ERROR: $*" >&2; exit 1; }
note() { echo "==> $*"; }

require_env_file() {
  [ -f "$DEPLOY_DIR/.env" ] || die "deploy/.env is missing (run deploy/oracle/init-secrets.sh first)"
  local mode
  mode="$(stat -c %a "$DEPLOY_DIR/.env")"
  [ "$mode" = "600" ] || die "deploy/.env must be mode 600 (it is $mode): chmod 600 deploy/.env"
}

require_arm64() {
  [ "$(uname -m)" = "aarch64" ] || die "this host is $(uname -m), not aarch64 (Ampere A1)"
}

wait_healthy() {  # wait_healthy <service> <seconds>
  local svc="$1" limit="$2" waited=0 cid state
  while :; do
    cid="$(compose ps -q "$svc" 2>/dev/null || true)"
    state="$( [ -n "$cid" ] && docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$cid" 2>/dev/null || echo missing)"
    [ "$state" = "healthy" ] && return 0
    [ "$waited" -ge "$limit" ] && { echo "$svc is '$state' after ${limit}s" >&2; return 1; }
    sleep 5; waited=$((waited + 5))
  done
}
