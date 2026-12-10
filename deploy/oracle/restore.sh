#!/usr/bin/env bash
# Runs inside the db-tools container: restores a gzip mongodump archive from standard input into RESTORE_DB, a new,
# separately named database. Never the live database, never --drop, and only into a database that is still empty.
set -euo pipefail
: "${MONGODB_DB:?}" "${RESTORE_DB:?}"
[ "$RESTORE_DB" != "$MONGODB_DB" ] || { echo "Refused: RESTORE_DB is the live database" >&2; exit 2; }
case "$RESTORE_DB" in *_restore_*) ;; *) echo "Refused: RESTORE_DB must contain '_restore_'" >&2; exit 2;; esac
umask 077
cfg="$(mktemp)"
trap 'rm -f "$cfg"' EXIT
uri="mongodb://$(cat /run/mongo/root-username):$(cat /run/mongo/root-password)@mongo:27017/?replicaSet=rs0&authSource=admin"
printf "uri: '%s'\n" "$uri" > "$cfg"
existing="$(mongosh --quiet --norc --nodb --eval "
  const fs = require('fs'); const c = new Mongo('mongodb://mongo:27017/?directConnection=true'); const a = c.getDB('admin');
  a.auth(fs.readFileSync('/run/mongo/root-username','utf8').trim(), fs.readFileSync('/run/mongo/root-password','utf8').trim());
  print(c.getDB('$RESTORE_DB').getCollectionNames().length)")"
[ "$existing" = "0" ] || { echo "Refused: $RESTORE_DB already has $existing collection(s)" >&2; exit 2; }
mongorestore --config="$cfg" --archive --gzip --quiet \
  --nsInclude="${MONGODB_DB}.*" --nsFrom="${MONGODB_DB}.*" --nsTo="${RESTORE_DB}.*"
echo "Restored into $RESTORE_DB"
