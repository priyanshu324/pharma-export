#!/usr/bin/env bash
# Restore rehearsal: decrypt a backup, restore it into a NEW database named <db>_restore_<stamp>, and compare it with
# the manifest taken at backup time. The live database is never written; the restored copy is left in place for you
# to inspect (remove it yourself when done: see the deployment guide).
#
#   deploy/oracle/restore-test.sh /srv/pharma/backups/pharma_export-<stamp>.archive.gz.age <age identity file>
#
# The identity file is the PRIVATE age key. For production backups it lives off the server; copy it in only for the
# rehearsal (a file readable by you alone) and delete it afterwards. Staging may keep a staging-only key.
source "$(dirname "$0")/lib.sh"

archive="${1:?usage: restore-test.sh <archive.gz.age> <age identity file>}"
identity="${2:?usage: restore-test.sh <archive.gz.age> <age identity file>}"
require_env_file
[ -f "$archive" ] || die "no such file: $archive"
[ -f "$identity" ] || die "no such identity file: $identity"
manifest="${archive%.archive.gz.age}.manifest.json"
[ -f "$manifest" ] || die "the manifest $manifest is missing"
db="$(env_value MONGODB_DB)"
restore_db="${db}_restore_$(date -u +%Y%m%d%H%M%S)"

note "Checking the archive checksum"
( cd "$(dirname "$archive")" && sha256sum -c "$(basename "$archive").sha256" )

note "Restoring into $restore_db (the live database $db is not touched)"
age -d -i "$identity" "$archive" \
  | compose --profile tools run --rm -T --no-deps -e MONGODB_DB="$db" -e RESTORE_DB="$restore_db" db-tools /oracle/restore.sh

note "Comparing $restore_db with the manifest"
# verify-restore is read-only and refuses the live database. It needs read access to the copy, so this one-off run
# uses the administrator account (password read from the secret file inside the container, never on a command line).
compose run --rm -T --no-deps --user 0:0 -v "$SECRETS_DIR/mongo:/run/mongo:ro" -v "$(dirname "$manifest"):/backups:ro" \
  --entrypoint sh maintenance -c \
  'MONGODB_URI="mongodb://$(cat /run/mongo/root-username):$(cat /run/mongo/root-password)@mongo:27017/?replicaSet=rs0&authSource=admin" exec python -m app.cli verify-restore --manifest "/backups/$1" --db "$2"' \
  sh "$(basename "$manifest")" "$restore_db"
note "Restore rehearsal passed. The copy $restore_db is still there for inspection."
