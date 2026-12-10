#!/usr/bin/env bash
# Runs inside the db-tools container: writes a gzip mongodump archive of MONGODB_DB to standard output, as the
# read-only backup user. The connection string goes into a private temporary file (--config), never onto a command line.
set -euo pipefail
: "${MONGODB_DB:?}"
umask 077
cfg="$(mktemp)"
trap 'rm -f "$cfg"' EXIT
printf "uri: 'mongodb://pharma_backup:%s@mongo:27017/?replicaSet=rs0&authSource=admin&readPreference=primary'\n" \
  "$(cat /run/mongo/backup-password)" > "$cfg"
mongodump --config="$cfg" --db="$MONGODB_DB" --archive --gzip --quiet
