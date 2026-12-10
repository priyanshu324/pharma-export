# Backup and disaster recovery (P8)

**Rule: a restore is never tested by overwriting the live database.** Every restore goes into a new,
separately named database or cluster, is verified there, and only then is used.

## What must be recoverable

Everything is in one MongoDB database (`MONGODB_DB`): business records (companies, quotations, orders,
payments, stock, shipments, approvals), the audit log, and the private documents, which are stored in GridFS
buckets inside the same database (`buyer_documents`, `rfq_documents`, `payment_documents`,
`shipment_documents`, `product_documents`, `manufacturer_documents`, `enquiry_documents`, `controlled_files`,
`quarantine`). A database backup therefore includes the documents; there is no separate file store.

Not in the database (keep them in the company password manager, never in a backup archive): `SECRET_KEY`,
`MFA_ENCRYPTION_KEY` (without it, staff two-step sign-in must be reset), database, SMTP and Sentry
credentials, and `deploy/.env`.

## Targets (proposed; confirm with management)

| | Target | How |
|---|---|---|
| RPO (data that may be lost) | ≤ 15 minutes | Atlas continuous backup (point in time) |
| RTO (time to service) | ≤ 4 hours | restore to a new cluster, verify, switch `MONGODB_URI` |

## 1. Primary: Atlas Cloud Backup with point-in-time restore

Enable on the production cluster (dedicated tier): continuous cloud backup, PITR window 7 days; snapshot
policy hourly ×2 days, daily ×30 days, weekly ×8 weeks, monthly ×12 months. Turn on the Atlas alerts for
failed or missing snapshots. Consider *Backup Compliance Policy* (snapshots that nobody, including project
owners, can delete early) once the retention periods are agreed: it is a one-way setting.

**Restore** (accidental change, corruption, ransomware):

1. Pick the point in time just before the problem (from the audit log's timestamps, in UTC).
2. *Atlas → Backup → Restore → Point in time* into a **new cluster** (or another project), never the
   production cluster.
3. Verify it (section 3), using the manifest of the nearest secondary backup or the counts in the
   restore checklist below.
4. Decide with management: copy specific records back through audited corrections (preferred for a small
   mistake), or switch the application to the restored cluster in a maintenance window (`MONGODB_URI`,
   then `up -d`).

## 2. Secondary: off-platform archive (`deploy/backup-mongodump.sh`)

A daily `mongodump` archive kept outside Atlas (another provider or account), for the case where the Atlas
project itself is lost.

- Runs from cron on a separate machine with a **read-only** database user (`backup` or `read` role).
- The connection string is passed to `mongodump` through a temporary file readable only by the script's
  user (`--config`), never as a command-line argument that `ps` could show. The file is removed on exit.
- Writes `<db>-<UTC time>.archive.gz` and a `.sha256` checksum; keeps `KEEP_DAYS` (default 30).
- Keep the **manifest** with each archive: `python -m app.cli backup-manifest --out <archive>.manifest.json`
  records, per collection, the document count, a SHA-256 over the exact BSON of every document in `_id` order,
  and the index names. The command only reads; it refuses to overwrite an existing manifest.
- Store archives encrypted with restricted access: they contain buyer licences and payment proofs.

## 3. Restore into a separate database and verify

```sh
MONGODB_URI=<user allowed to write only the restore database> MONGODB_DB=pharma_export \
RESTORE_DB=pharma_export_restore_20261210 \
  ./deploy/restore-to-copy.sh /srv/backups/pharma_export-20261210T020000Z.archive.gz
python -m app.cli verify-restore --manifest /srv/backups/pharma_export-20261210T020000Z.archive.gz.manifest.json \
  --db pharma_export_restore_20261210
```

`restore-to-copy.sh` checks the archive's checksum, refuses a target named like the live database or without
`_restore_` in its name, renames the namespaces with `--nsFrom/--nsTo`, and runs without `--drop`.
`verify-restore` (read-only) compares the copy with the manifest and prints either
*"Restore verified ... identical content and indexes"* or every difference (missing collection, count,
content hash, indexes); it exits 1 on a difference and 2 when the target is the live database or does not exist.

## 4. Restore rehearsal

Every quarter, and before go-live: restore the latest archive (and an Atlas PITR point) into a separate
database, run `verify-restore`, start a staging API against the copy, sign in and open a few orders and a
document, then drop the copy. Record date, archive, result, duration and who did it.

### Rehearsal record

| Date (UTC) | What | Result |
|---|---|---|
| 2026-12-10 | Development data (`pharma_export` on the local server, 48 collections, 638 documents including the GridFS buckets): manifest taken read-only; copied byte for byte (raw BSON and the same indexes) into `pharma_export_restore_20261210` on a separate throwaway replica set; `verify` | **Match**: counts, content hashes and indexes identical. Changing one order in the copy was reported as `orders: same count but different content (hash mismatch)`; verifying the live database was refused. Copy dropped. The development database was only read. |
| — | `mongodump`/`mongorestore` and Atlas PITR | **Not yet rehearsed**: the MongoDB Database Tools and Atlas are not available on the development machine. Required on staging before go-live. |

The development database also holds an empty, unused `order_documents.files` collection left from early
development (no code refers to it). It is harmless and is included in backups like any other collection.

## 5. Other failures

| Failure | Recovery |
|---|---|
| API or website container down | `docker compose up -d`; Docker restarts them automatically (`restart: unless-stopped`) |
| Host lost | new host (DEPLOYMENT.md sections 2–4) with the same `deploy/.env` from the password manager; DNS to the new IP (low TTL) |
| ClamAV down | uploads are refused until it is back (fail closed); `docker compose restart clamav` |
| Maintenance worker stopped | `/api/health/worker` alerts; restart it, then `python -m app.cli recover-audits` |
| Interrupted business change (crash mid-request) | automatic: startup and every maintenance run complete or undo it; `recover-audits` on demand |
| Atlas region outage | Atlas fails over within the cluster; for a whole-region loss, restore the latest snapshot to another region |
| Lost `MFA_ENCRYPTION_KEY` | staff two-step sign-in must be reset (`app.cli reset-mfa`, audited) |
