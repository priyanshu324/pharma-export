#!/usr/bin/env bash
# Switch back to the previous release's images (kept by deploy.sh). The database is not touched: schema changes are
# additive (new collections, validators and indexes), so the previous release keeps working with them.
#   deploy/oracle/rollback.sh
source "$(dirname "$0")/lib.sh"

require_env_file
prev="$(cat "$STATE_DIR/previous-tag" 2>/dev/null || true)"
cur="$(cat "$STATE_DIR/current-tag" 2>/dev/null || true)"
[ -n "$prev" ] || die "no previous release recorded in $STATE_DIR/previous-tag"
docker image inspect "pharma-api:$prev" "pharma-web:$prev" >/dev/null || die "the images for $prev are no longer present"
note "Rolling back from $cur to $prev"
export APP_TAG="$prev"
compose up -d --no-build api web maintenance
wait_healthy api 300 || die "the API is not healthy after the rollback (docker compose logs api)"
wait_healthy web 180 || die "the website is not healthy after the rollback (docker compose logs web)"
echo "$prev" > "$STATE_DIR/current-tag"
echo "$cur" > "$STATE_DIR/previous-tag"
note "Running $prev. The checkout is still at $cur: run 'git -C $APP_DIR checkout $prev' before the next deploy if $cur is abandoned."
