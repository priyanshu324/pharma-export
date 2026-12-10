#!/usr/bin/env bash
# Operational status in one screen: containers, architecture, restarts, memory, disk, MongoDB replica set, application
# health, the application's own system check and the last backup. Prints counts only: no business data, no secrets.
#   deploy/oracle/status.sh
source "$(dirname "$0")/lib.sh"
require_env_file
warn=0
flag() { echo "  ATTENTION: $*"; warn=1; }

note "Release: $APP_TAG (previous: $(cat "$STATE_DIR/previous-tag" 2>/dev/null || echo none))   host: $(uname -m), $(nproc) CPU"

note "Containers"
for svc in $(compose ps --services); do
  cid="$(compose ps -q "$svc")"
  read -r state health restarts image <<<"$(docker inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}-{{end}} {{.RestartCount}} {{.Config.Image}}' "$cid")"
  arch="$(docker image inspect -f '{{.Architecture}}' "$image" 2>/dev/null || echo '?')"
  printf '  %-12s %-8s %-10s restarts=%-3s %-6s %s\n' "$svc" "$state" "$health" "$restarts" "$arch" "$image"
  [ "$state" = "running" ] || flag "$svc is $state"
  [ "$health" = "-" ] || [ "$health" = "healthy" ] || flag "$svc health is $health"
  [ "$restarts" -eq 0 ] || flag "$svc has restarted $restarts time(s) (docker compose logs $svc)"
  [ "$arch" = "arm64" ] || flag "$svc image is $arch, not arm64"
done

note "Memory (limits in docker-compose.oracle.yml)"
docker stats --no-stream --format '  {{.Name}}: {{.MemUsage}} ({{.MemPerc}}), CPU {{.CPUPerc}}' $(compose ps -q)
read -r total used avail <<<"$(free -m | awk '/^Mem:/ {print $2, $3, $7}')"
echo "  host: ${used} MB used of ${total} MB, ${avail} MB available; swap: $(free -m | awk '/^Swap:/ {print $3"/"$2" MB"}')"
[ "$avail" -ge 1024 ] || flag "less than 1 GB of memory available"
pct=$(( used * 100 / total ))
[ "$pct" -ge 25 ] || flag "memory use is ${pct}%: Oracle may treat an Always Free A1 VM as idle below 20% CPU, network AND memory over 7 days"

note "Disk"
df -h / "$BACKUP_DIR" | awk 'NR==1 || !seen[$0]++' | sed 's/^/  /'
root_pct="$(df -P / | awk 'NR==2 {gsub("%","",$5); print $5}')"
[ "$root_pct" -lt 80 ] || flag "root filesystem is ${root_pct}% full"
docker system df | sed 's/^/  /'

note "MongoDB"
compose exec -T mongo mongosh --quiet --norc --eval '
  const h = db.hello();
  print("  replica set " + h.setName + ", this node " + (h.isWritablePrimary ? "PRIMARY" : (h.secondary ? "SECONDARY" : "not primary")) + ", hosts " + h.hosts.join(","));
  quit(h.isWritablePrimary ? 0 : 1)' || flag "MongoDB is not a writable PRIMARY"

note "Application health"
compose exec -T api python - <<'PY' || flag "API health endpoints are not all OK"
import json, sys, urllib.request, urllib.error
bad = 0
for path in ("/api/health", "/api/health/ready", "/api/health/worker"):
    try:
        with urllib.request.urlopen("http://127.0.0.1:8000" + path, timeout=10) as r:
            print(f"  {path}: {r.status}")
    except urllib.error.HTTPError as e:
        print(f"  {path}: {e.code}"); bad = 1
sys.exit(bad)
PY

note "System check (worker, follow-ups, pending audits, incomplete intents, malware scanner)"
compose run --rm -T --no-deps maintenance python - <<'PY' || flag "the system check needs attention"
import asyncio, sys
from app.config import get_settings
from app.db import connect
from app import monitoring

async def main():
    s = get_settings()
    client = connect(s.mongodb_uri)
    try:
        snap = await monitoring.snapshot(client[s.mongodb_db], s)
    finally:
        await client.close()
    c = snap["checks"]
    print(f"  status: {snap['status']}")
    print(f"  worker: last ok {c['worker']['minutes_since_ok']} min ago, stale={c['worker']['stale']}")
    print(f"  follow-ups: {c['follow_ups']}")
    print(f"  pending audits: {sum(c['pending_audits'].values())}   intents: {c['intents']}")
    print(f"  malware scanner: {c.get('malware_scanner')}")
    for p in snap["problems"]:
        print(f"  problem: {p}")
    return 0 if snap["status"] == "ok" else 1

sys.exit(asyncio.run(main()))
PY

note "Backups"
if [ -f "$BACKUP_DIR/last-success" ]; then
  last="$(cat "$BACKUP_DIR/last-success")"
  age_h=$(( ($(date -u +%s) - $(date -u -d "$last" +%s)) / 3600 ))
  echo "  last complete backup: $last (${age_h} h ago); $(ls "$BACKUP_DIR"/*.age 2>/dev/null | wc -l) archive(s), $(du -sh "$BACKUP_DIR" | cut -f1) in total"
  [ "$age_h" -le 26 ] || flag "the last complete backup is ${age_h} hours old"
else
  flag "no backup has completed yet"
fi

[ "$warn" -eq 0 ] && note "All checks OK" || { note "Some checks need attention (see ATTENTION lines)"; exit 1; }
