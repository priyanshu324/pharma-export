"""Backup and restore verification (P8; docs/DISASTER_RECOVERY.md).

A manifest records, for every collection of a database (GridFS `*.files` and `*.chunks` included), the document count,
a SHA-256 over the documents' exact BSON bytes in `_id` order, and the index names. Restores are checked by computing
the manifest of the *restored copy* and comparing it with the manifest taken when the backup was made.

Rules this module enforces:
* it only reads (find, list_collections, list_indexes); it never writes to either database;
* a restore is never verified in, or compared against, the live database by mistake: `verify` refuses a target whose
  name is the configured live database, because restoring over the live database is never a test.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from bson.codec_options import CodecOptions
from bson.raw_bson import RawBSONDocument
from pymongo.asynchronous.database import AsyncDatabase

FORMAT = 1
_RAW = CodecOptions(document_class=RawBSONDocument)


class RestoreTargetError(ValueError):
    """The database to verify is the live database (or missing)."""


async def manifest(db: AsyncDatabase) -> dict[str, Any]:
    collections: dict[str, Any] = {}
    names = sorted(n for n in await db.list_collection_names() if not n.startswith("system."))
    for name in names:
        coll = db.get_collection(name, codec_options=_RAW)
        digest = hashlib.sha256()
        count = 0
        async for raw in coll.find({}, sort=[("_id", 1)]):
            digest.update(raw.raw)
            count += 1
        indexes = sorted([ix["name"] async for ix in await db[name].list_indexes()])
        collections[name] = {"count": count, "sha256": digest.hexdigest(), "indexes": indexes}
    return {"format": FORMAT, "database": db.name, "taken_at": datetime.now(UTC).isoformat(), "collections": collections}


def compare(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    """Differences between two manifests (empty when the restored copy matches the backup exactly)."""
    problems: list[str] = []
    want, got = expected["collections"], actual["collections"]
    for name in sorted(set(want) - set(got)):
        problems.append(f"{name}: missing from the restored copy ({want[name]['count']} documents expected)")
    for name in sorted(set(got) - set(want)):
        problems.append(f"{name}: present in the restored copy but not in the backup manifest")
    for name in sorted(set(want) & set(got)):
        w, g = want[name], got[name]
        if w["count"] != g["count"]:
            problems.append(f"{name}: {g['count']} documents, expected {w['count']}")
        elif w["sha256"] != g["sha256"]:
            problems.append(f"{name}: same count but different content (hash mismatch)")
        if w["indexes"] != g["indexes"]:
            problems.append(f"{name}: indexes {g['indexes']}, expected {w['indexes']}")
    return problems


async def verify(restored: AsyncDatabase, expected: dict[str, Any], *, live_db_name: str) -> list[str]:
    if restored.name == live_db_name:
        raise RestoreTargetError(f"'{restored.name}' is the live database. Restore into a separately named database "
                                 "(for example <name>_restore_<date>) and verify that copy; never test a restore on the live data.")
    if restored.name not in await restored.client.list_database_names():
        raise RestoreTargetError(f"Database '{restored.name}' does not exist on this server; restore the archive into it first.")
    return compare(expected, await manifest(restored))


def dumps(m: dict[str, Any]) -> str:
    return json.dumps(m, indent=2, sort_keys=True)
