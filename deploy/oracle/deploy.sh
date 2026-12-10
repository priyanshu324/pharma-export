#!/usr/bin/env bash
# Build and start the stack for the checked-out commit, or update it to a new commit.
#
#   deploy/oracle/deploy.sh            # run as the ubuntu user (member of the docker group), from anywhere
#
# Steps: checks (ARM64, deploy/.env, committed code, free disk) -> build the API and website images for this
# commit (one at a time, to limit memory) -> start MongoDB -> replica set, role and users (mongo-setup.js, idempotent)
# -> schema (init-db with the schema user) -> start everything -> wait for health -> record the release.
# The previous release's images are kept, so deploy/oracle/rollback.sh can switch back.
source "$(dirname "$0")/lib.sh"

require_arm64
require_env_file
[ -d "$SECRETS_DIR/mongo" ] || die "$SECRETS_DIR/mongo is missing (run sudo deploy/oracle/init-secrets.sh first)"
[ -z "$(git -C "$APP_DIR" status --porcelain --untracked-files=no)" ] || die "the checkout has uncommitted changes; deploy committed code only"
avail_kb="$(df -Pk / | awk 'NR==2 {print $4}')"
[ "$avail_kb" -gt $((5 * 1024 * 1024)) ] || die "less than 5 GB free on / ; free space first (docs/ORACLE_CLOUD_DEPLOYMENT.md, 'Disk')"

new_tag="$(git -C "$APP_DIR" rev-parse --short=12 HEAD)"
old_tag="$(cat "$STATE_DIR/current-tag" 2>/dev/null || true)"
db="$(env_value MONGODB_DB)"
export APP_TAG="$new_tag"
note "Deploying commit $new_tag (running release: ${old_tag:-none})"

# deploy/.env.admin is listed by the base init-db service; on this server init-db builds its connection string from
# the secret files instead, so the file only has to exist.
[ -f "$DEPLOY_DIR/.env.admin" ] || install -m 600 /dev/null "$DEPLOY_DIR/.env.admin"

note "Building images for linux/arm64 (one at a time)"
COMPOSE_PARALLEL_LIMIT=1 compose build api
COMPOSE_PARALLEL_LIMIT=1 compose build web
for img in "pharma-api:$new_tag" "pharma-web:$new_tag"; do
  arch="$(docker image inspect -f '{{.Os}}/{{.Architecture}}' "$img")"
  [ "$arch" = "linux/arm64" ] || die "$img is $arch, expected linux/arm64"
  echo "  $img: $arch"
done

note "Pulling the other images"
compose pull --ignore-buildable --quiet

note "Starting MongoDB"
compose up -d mongo
for i in $(seq 1 60); do
  if compose exec -T mongo mongosh --quiet --norc --eval 'quit(db.adminCommand({ping: 1}).ok === 1 ? 0 : 1)' >/dev/null 2>&1; then break; fi
  [ "$i" -lt 60 ] || die "MongoDB is not answering after 5 minutes (docker compose logs mongo)"
  sleep 5
done

note "Replica set, least-privilege role and users"
compose run --rm -T --no-deps api python -m app.cli db-role --db "$db" > "$STATE_DIR/pharmaApp-role.json"
compose --profile tools run --rm -T --no-deps -e MONGODB_DB="$db" db-tools \
  -c 'cat > /tmp/role.json && ROLE_FILE=/tmp/role.json mongosh --nodb --quiet --norc --file /oracle/mongo-setup.js' \
  < "$STATE_DIR/pharmaApp-role.json"
wait_healthy mongo 120 || die "MongoDB did not become a healthy PRIMARY"

note "Schema: collections, validators and indexes (schema user)"
# Runs as uid 999 so it can read the schema user's password file; the image is read-only to it.
compose --profile setup run --rm -T --no-deps --user 999:999 -v "$SECRETS_DIR/mongo:/run/mongo:ro" --entrypoint sh init-db \
  -c 'MONGODB_URI="mongodb://pharma_maint:$(cat /run/mongo/maint-password)@mongo:27017/?replicaSet=rs0&authSource=admin" exec python -m app.cli init-db'

note "Starting all services"
compose up -d --no-build --remove-orphans
wait_healthy clamav 900 || die "ClamAV is not healthy; uploads stay refused (the API waits for it). docker compose logs clamav"
wait_healthy api 300 || die "the API is not healthy (docker compose logs api). To go back: deploy/oracle/rollback.sh"
wait_healthy web 180 || die "the website is not healthy (docker compose logs web). To go back: deploy/oracle/rollback.sh"

note "Checking HTTPS from this server"
domain="$(env_value DOMAIN)"
if curl -fsS --max-time 20 "https://$domain/api/health" >/dev/null; then
  echo "  https://$domain/api/health answered with a valid certificate"
else
  echo "  WARNING: https://$domain/api/health did not answer yet (certificate still being issued? docker compose logs caddy)"
fi

if [ -n "$old_tag" ] && [ "$old_tag" != "$new_tag" ]; then echo "$old_tag" > "$STATE_DIR/previous-tag"; fi
echo "$new_tag" > "$STATE_DIR/current-tag"
note "Release $new_tag is running. Next: deploy/oracle/status.sh, and deploy/check-deployment.sh https://$domain from your own computer."
