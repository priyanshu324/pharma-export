#!/usr/bin/env sh
# Secondary, off-platform backup (the primary is MongoDB Atlas Cloud Backup with point-in-time restore).
# Dumps the whole database, including GridFS private documents, to a compressed archive and keeps 30 days.
#
#   MONGODB_URI=... MONGODB_DB=pharma_export BACKUP_DIR=/srv/backups ./deploy/backup-mongodump.sh
#
# Use a read-only database user (backup or read role). Store archives on encrypted storage with restricted
# access: they contain buyer licences, payment proofs and other private business documents.
set -eu

: "${MONGODB_URI:?set MONGODB_URI}"
: "${MONGODB_DB:?set MONGODB_DB}"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
KEEP_DAYS="${KEEP_DAYS:-30}"

umask 077
mkdir -p "$BACKUP_DIR"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
archive="$BACKUP_DIR/${MONGODB_DB}-${stamp}.archive.gz"

# --uri is read from the environment variable so the password is not visible in the process list.
mongodump --uri="$MONGODB_URI" --db="$MONGODB_DB" --archive="$archive" --gzip --quiet
echo "Backup written: $archive"

find "$BACKUP_DIR" -name "${MONGODB_DB}-*.archive.gz" -mtime +"$KEEP_DAYS" -delete

# Restore (into a separate database first, then verify):
#   mongorestore --uri="$RESTORE_URI" --archive="$archive" --gzip --nsFrom="${MONGODB_DB}.*" --nsTo="${MONGODB_DB}_restore.*"
