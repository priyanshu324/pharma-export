#!/usr/bin/env sh
# Restore a backup archive into a SEPARATE database for verification or recovery (docs/DISASTER_RECOVERY.md).
# It never restores over the live database: the target must have a different name, and mongorestore runs without
# --drop, so it stops instead of replacing anything that already exists.
#
#   MONGODB_URI=... MONGODB_DB=pharma_export RESTORE_DB=pharma_export_restore_20261210 \
#     ./deploy/restore-to-copy.sh /srv/backups/pharma_export-20261210T020000Z.archive.gz
#
# Then compare the copy with the manifest taken at backup time:
#   python -m app.cli verify-restore --manifest <archive>.manifest.json --db "$RESTORE_DB"
set -eu

archive="${1:?usage: restore-to-copy.sh <archive.gz>}"
: "${MONGODB_URI:?set MONGODB_URI (a user allowed to write only the restore database)}"
: "${MONGODB_DB:?set MONGODB_DB (the database the backup was taken from)}"
: "${RESTORE_DB:?set RESTORE_DB (a new, separately named database)}"

if [ "$RESTORE_DB" = "$MONGODB_DB" ]; then
  echo "Refused: RESTORE_DB is the live database name ($MONGODB_DB). Restore into a separately named database." >&2
  exit 2
fi
case "$RESTORE_DB" in
  *_restore_*) ;;
  *) echo "Refused: RESTORE_DB must contain '_restore_' so a copy can never be mistaken for the live database." >&2; exit 2 ;;
esac

if [ -f "$archive.sha256" ]; then
  ( cd "$(dirname "$archive")" && sha256sum -c "$(basename "$archive").sha256" )
else
  echo "Warning: no checksum file next to the archive; its integrity is not checked." >&2
fi

umask 077
config="$(mktemp)"
trap 'rm -f "$config"' EXIT INT TERM
escaped="$(printf '%s' "$MONGODB_URI" | sed "s/'/''/g")"
printf "uri: '%s'\n" "$escaped" > "$config"

mongorestore --config="$config" --archive="$archive" --gzip \
  --nsInclude="${MONGODB_DB}.*" --nsFrom="${MONGODB_DB}.*" --nsTo="${RESTORE_DB}.*"
echo "Restored into $RESTORE_DB. Verify it with: python -m app.cli verify-restore --manifest <manifest> --db $RESTORE_DB"
