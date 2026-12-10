#!/usr/bin/env sh
# Secondary, off-platform backup (the primary is MongoDB Atlas Cloud Backup with point-in-time restore).
# Dumps the whole database, including GridFS private documents, to a compressed archive with a SHA-256 checksum and
# keeps KEEP_DAYS days. See docs/DISASTER_RECOVERY.md.
#
#   MONGODB_URI=... MONGODB_DB=pharma_export BACKUP_DIR=/srv/backups ./deploy/backup-mongodump.sh
#
# Use a read-only database user (backup or read role). Store archives on encrypted storage with restricted
# access: they contain buyer licences, payment proofs and other private business documents.
#
# The connection string (with its password) is never passed as a command-line argument, where `ps` could show it to
# other users: it goes into a temporary YAML file readable only by this user and is given to mongodump with --config
# (the method the MongoDB Database Tools documentation recommends). The file is removed on exit.
set -eu

: "${MONGODB_URI:?set MONGODB_URI}"
: "${MONGODB_DB:?set MONGODB_DB}"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
KEEP_DAYS="${KEEP_DAYS:-30}"

umask 077
mkdir -p "$BACKUP_DIR"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
archive="$BACKUP_DIR/${MONGODB_DB}-${stamp}.archive.gz"

config="$(mktemp)"
trap 'rm -f "$config"' EXIT INT TERM
# YAML single-quoted scalar: a single quote inside is written twice. printf is a shell builtin (no new process).
escaped="$(printf '%s' "$MONGODB_URI" | sed "s/'/''/g")"
printf "uri: '%s'\n" "$escaped" > "$config"

mongodump --config="$config" --db="$MONGODB_DB" --archive="$archive" --gzip --quiet
( cd "$BACKUP_DIR" && sha256sum "$(basename "$archive")" > "$(basename "$archive").sha256" )
echo "Backup written: $archive (checksum in $archive.sha256)"

# Keep the manifest with the archive (counts, content hashes, indexes), taken from the API image:
#   docker compose -f deploy/docker-compose.yml --env-file deploy/.env run --rm maintenance \
#     python -m app.cli backup-manifest --out - > "$archive.manifest.json"

find "$BACKUP_DIR" -name "${MONGODB_DB}-*.archive.gz*" -mtime +"$KEEP_DAYS" -delete

# Restore: never over the live database. Use deploy/restore-to-copy.sh, then `python -m app.cli verify-restore`.
