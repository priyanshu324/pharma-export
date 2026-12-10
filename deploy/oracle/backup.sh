#!/usr/bin/env bash
# Encrypted MongoDB backup (all collections of the application database, including GridFS documents).
#
#   deploy/oracle/backup.sh             # as the ubuntu user; cron runs it nightly (docs/ORACLE_CLOUD_DEPLOYMENT.md)
#
# Writes to $BACKUP_DIR (default /srv/pharma/backups):
#   <db>-<UTC stamp>.archive.gz.age   mongodump archive, encrypted with age to the PUBLIC key(s) in
#                                     $SECRETS_DIR/backup-recipients.txt; this server cannot decrypt it
#   ....age.sha256                    checksum of the encrypted file
#   <db>-<UTC stamp>.manifest.json    counts, content hashes and indexes, for `app.cli verify-restore`
#   last-success                      time of the last complete backup (status.sh reports its age)
# The dump is streamed straight into age: no unencrypted copy touches the disk.
#
# Retention: nothing is deleted unless BACKUP_KEEP_DAYS is set (in the environment or deploy/.env). The retention
# period is a business decision; see the deployment guide for the recommended value awaiting approval.
#
# A backup on the same VM does not survive losing the VM or the account: copy the encrypted files off the server
# (docs/ORACLE_CLOUD_DEPLOYMENT.md, "Off-server copies").
source "$(dirname "$0")/lib.sh"

require_env_file
command -v age >/dev/null || die "age is not installed (sudo apt-get install age)"
recipients="$SECRETS_DIR/backup-recipients.txt"
[ -s "$recipients" ] || die "$recipients is missing: add the age public key(s) that may decrypt backups"
db="$(env_value MONGODB_DB)"
min_free_mb="${BACKUP_MIN_FREE_MB:-2048}"
avail_mb="$(df -Pm "$BACKUP_DIR" | awk 'NR==2 {print $4}')"
[ "$avail_mb" -ge "$min_free_mb" ] || die "only ${avail_mb} MB free in $BACKUP_DIR (minimum ${min_free_mb} MB); backup not taken"

umask 077
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
base="$BACKUP_DIR/${db}-${stamp}"
note "Dumping $db (encrypted with age)"
compose --profile tools run --rm -T --no-deps -e MONGODB_DB="$db" db-tools /oracle/dump.sh \
  | age -R "$recipients" -o "$base.archive.gz.age.part"
mv "$base.archive.gz.age.part" "$base.archive.gz.age"
( cd "$BACKUP_DIR" && sha256sum "$(basename "$base.archive.gz.age")" > "$(basename "$base.archive.gz.age").sha256" )

note "Manifest"
compose run --rm -T --no-deps maintenance python -m app.cli backup-manifest --out - > "$base.manifest.json.part"
mv "$base.manifest.json.part" "$base.manifest.json"

size="$(du -h "$base.archive.gz.age" | cut -f1)"
date -u +%Y-%m-%dT%H:%M:%SZ > "$BACKUP_DIR/last-success"
note "Backup complete: $base.archive.gz.age ($size)"

keep="${BACKUP_KEEP_DAYS:-$(env_value BACKUP_KEEP_DAYS)}"
if [[ "$keep" =~ ^[0-9]+$ ]] && [ "$keep" -ge 1 ]; then
  find "$BACKUP_DIR" -maxdepth 1 -name "${db}-*" -type f -mtime +"$keep" -print -delete | sed 's/^/  removed (older than retention): /'
else
  echo "  Retention not configured (BACKUP_KEEP_DAYS unset): no backup was deleted."
fi
