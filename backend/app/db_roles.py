"""Least-privilege MongoDB role for the running application (P8; docs/SECURITY.md, "Database access").

The audit log is append-only for the application: the role grants `find` and `insert` on `audit_logs` and nothing
else, so even a compromised or buggy API process cannot edit or delete history. Quarantined uploads are append-only
too. Business collections get find/insert/update/remove (records are cancelled, reversed or archived by the code,
never deleted, but GridFS rollbacks and session clean-up need remove). Schema work (collections, validators,
indexes) belongs to a separate maintenance user that runs `python -m app.cli init-db`; run the API with
INIT_DB_ON_STARTUP=false.

The collection list is generated from the code (SCHEMAS, INDEXES, GridFS buckets), so it cannot drift; a test checks
that every collection the application creates is covered.
"""

from __future__ import annotations

from typing import Any

from .db import (
    CONTROLLED_BUCKET,
    DOCUMENT_BUCKET,
    ENQUIRY_DOCUMENT_BUCKET,
    INDEXES,
    MANUFACTURER_DOCUMENT_BUCKET,
    PAYMENT_DOCUMENT_BUCKET,
    PRODUCT_DOCUMENT_BUCKET,
    QUARANTINE_BUCKET,
    RFQ_DOCUMENT_BUCKET,
    SCHEMAS,
    SHIPMENT_DOCUMENT_BUCKET,
)

ROLE_NAME = "pharmaApp"
APPEND_ONLY = {"audit_logs", f"{QUARANTINE_BUCKET}.files", f"{QUARANTINE_BUCKET}.chunks"}
BUCKETS = (DOCUMENT_BUCKET, RFQ_DOCUMENT_BUCKET, PAYMENT_DOCUMENT_BUCKET, SHIPMENT_DOCUMENT_BUCKET, PRODUCT_DOCUMENT_BUCKET,
           MANUFACTURER_DOCUMENT_BUCKET, ENQUIRY_DOCUMENT_BUCKET, CONTROLLED_BUCKET, QUARANTINE_BUCKET)
READ_WRITE = ["find", "insert", "update", "remove", "listIndexes"]
APPEND = ["find", "insert", "listIndexes"]


def collections() -> list[str]:
    names = set(SCHEMAS) | set(INDEXES)
    for bucket in BUCKETS:
        names |= {f"{bucket}.files", f"{bucket}.chunks"}
    return sorted(names)


def privileges(db_name: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"resource": {"db": db_name, "collection": ""}, "actions": ["listCollections"]}]
    for name in collections():
        actions = list(APPEND if name in APPEND_ONLY else READ_WRITE)
        if name.endswith((".files", ".chunks")):
            actions.append("createIndex")  # GridFS checks its two indexes on first upload (already created by init-db)
        out.append({"resource": {"db": db_name, "collection": name}, "actions": actions})
    return out


def create_role_command(db_name: str) -> dict[str, Any]:
    """The `createRole` command (self-hosted MongoDB); Atlas custom roles take the same actions per collection."""
    return {"createRole": ROLE_NAME, "privileges": privileges(db_name), "roles": []}
