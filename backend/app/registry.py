"""Controlled documents: versioned, access-controlled, expiring files with an audit trail.

Files live in a private GridFS bucket and are served only through authorized API endpoints
(routers/admin_documents.py for staff, routers/portal_orders.py for the buyer's own shared files);
every download is logged. Nothing is deleted through the API: a document is superseded by a new
version or withdrawn, and the file stays on record at least until its retention date."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from bson import ObjectId
from fastapi import UploadFile
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from . import accounts, documents
from .config import Settings
from .db import CONTROLLED_BUCKET, document_bucket
from .domain import BUYER_LINKED_OWNERS, OWNER_DOCUMENT_TYPES
from .errors import ApiError
from .models_compliance import DocumentUploadIn
from .security.rbac import Permission as P

OWNER_COLLECTIONS = {"manufacturer": "manufacturers", "product": "products", "batch": "batches", "buyer": "organizations",
                     "order": "orders", "shipment": "shipments", "payment": "payments"}

# Who may see, add and verify each kind of document (any one of the listed permissions).
# Buyer company documents follow the Phase 3 rule: sales does not read buyers' files.
VIEW: dict[str, frozenset[P]] = {
    "manufacturer": frozenset({P.MANUFACTURERS_VIEW, P.COMPLIANCE_VIEW}),
    "product": frozenset({P.INVENTORY_VIEW, P.PRODUCTS_MANAGE, P.COMPLIANCE_VIEW}),
    "batch": frozenset({P.INVENTORY_VIEW, P.COMPLIANCE_MANAGE}),
    "buyer": frozenset({P.BUYER_DOCUMENTS_VIEW}),
    "order": frozenset({P.ORDERS_VIEW}),
    "shipment": frozenset({P.SHIPMENTS_VIEW, P.COMPLIANCE_MANAGE}),
    "payment": frozenset({P.PAYMENTS_VIEW}),
}
MANAGE: dict[str, frozenset[P]] = {
    "manufacturer": frozenset({P.MANUFACTURERS_MANAGE}),
    "product": frozenset({P.PRODUCTS_MANAGE, P.COMPLIANCE_MANAGE}),
    "batch": frozenset({P.INVENTORY_MANAGE, P.INVENTORY_RELEASE}),
    "buyer": frozenset({P.BUYERS_VERIFY}),
    "order": frozenset({P.ORDERS_CREATE, P.COMPLIANCE_MANAGE}),
    "shipment": frozenset({P.SHIPMENTS_MANAGE}),
    "payment": frozenset({P.PAYMENTS_RECORD}),
}
VERIFY: dict[str, frozenset[P]] = {owner: frozenset({P.COMPLIANCE_MANAGE}) for owner in OWNER_COLLECTIONS} | {
    "payment": frozenset({P.PAYMENTS_VERIFY}),
}

# Lower is better when picking the document that satisfies a requirement.
_RANK = {"verified": 0, "pending": 1, "expired": 2, "rejected": 3}


def can(table: dict[str, frozenset[P]], owner_type: str, permissions: frozenset[P]) -> bool:
    return bool(table[owner_type] & permissions)


def viewable_owner_types(permissions: frozenset[P]) -> list[str]:
    return [o for o in OWNER_COLLECTIONS if can(VIEW, o, permissions)]


def day_start(day: date) -> datetime:
    return datetime.combine(day, time(0), tzinfo=UTC)


def today() -> datetime:
    return day_start(datetime.now(UTC).date())


def is_expired(doc: dict[str, Any]) -> bool:
    """A document is valid through its expiry date and expired from the day after."""
    return bool(doc.get("expiry_date")) and doc["expiry_date"] < today()


def state(doc: dict[str, Any]) -> str:
    """verified, pending, expired or rejected for an active document; otherwise its status."""
    if doc["status"] != "active":
        return doc["status"]
    if doc["verification"]["status"] == "rejected":
        return "rejected"
    if is_expired(doc):
        return "expired"
    return doc["verification"]["status"]


async def best(db: AsyncDatabase, owner_type: str, owner_id: ObjectId | None, document_type: str) -> dict[str, Any] | None:
    """The active document of this type that best satisfies a requirement (verified and current first)."""
    if owner_id is None:
        return None
    rows = [d async for d in db.controlled_documents.find(
        {"owner_type": owner_type, "owner_id": owner_id, "document_type": document_type, "status": "active"})]
    if not rows:
        return None
    return min(rows, key=lambda d: (_RANK[state(d)], -d["version"]))


async def resolve_owner(db: AsyncDatabase, owner_type: str, owner_id: ObjectId) -> tuple[dict[str, Any], ObjectId | None]:
    owner = await db[OWNER_COLLECTIONS[owner_type]].find_one({"_id": owner_id})
    if owner is None:
        raise ApiError(404, "not_found", "The record this document belongs to was not found.")
    org = owner["_id"] if owner_type == "buyer" else owner.get("organization_id") if owner_type in BUYER_LINKED_OWNERS else None
    return owner, org


def owner_label(owner_type: str, owner: dict[str, Any] | None) -> str | None:
    if owner is None:
        return None
    if owner_type == "product":
        return " ".join(x for x in (owner.get("name"), owner.get("strength")) if x)
    if owner_type == "manufacturer":
        return owner.get("name")
    if owner_type == "batch":
        return owner.get("batch_number")
    if owner_type == "buyer":
        return owner.get("legal_name")
    return owner.get("reference")


async def owner_labels(db: AsyncDatabase, rows: list[dict[str, Any]]) -> dict[tuple[str, ObjectId], str | None]:
    wanted: dict[str, set[ObjectId]] = {}
    for r in rows:
        wanted.setdefault(r["owner_type"], set()).add(r["owner_id"])
    labels: dict[tuple[str, ObjectId], str | None] = {}
    for owner_type, ids in wanted.items():
        async for owner in db[OWNER_COLLECTIONS[owner_type]].find({"_id": {"$in": list(ids)}}):
            labels[(owner_type, owner["_id"])] = owner_label(owner_type, owner)
    return labels


def _retention(now: datetime, years: int) -> datetime:
    try:
        return now.replace(year=now.year + years)
    except ValueError:  # 29 February
        return now.replace(year=now.year + years, day=28)


async def create(
    db: AsyncDatabase, settings: Settings, body: DocumentUploadIn, upload: UploadFile, actor: dict[str, Any], permissions: frozenset[P],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Store a new controlled document, or a new version of one (body.supersedes). Returns (document, superseded)."""
    owner_type = body.owner_type
    if not can(MANAGE, owner_type, permissions):
        raise ApiError(403, "forbidden", "You do not have permission to add this kind of document.")
    allowed = OWNER_DOCUMENT_TYPES[owner_type]
    if body.document_type not in allowed:
        raise ApiError(422, "validation_error", "Choose a document type that fits this record.", fields={"document_type": "Not valid for this record."})
    if body.buyer_visible and owner_type not in BUYER_LINKED_OWNERS:
        raise ApiError(422, "validation_error", "Only documents about a buyer's own company, orders, shipments or payments can be shared with that buyer.",
                       fields={"buyer_visible": "Cannot be shared with a buyer."})
    owner_id = ObjectId(body.owner_id)
    _, organization_id = await resolve_owner(db, owner_type, owner_id)
    (validated,) = await documents.validate_uploads(settings, [upload], [body.document_type], required=True, allowed_types=allowed)

    if await db.controlled_documents.find_one({"owner_type": owner_type, "owner_id": owner_id, "sha256": validated.sha256, "status": "active"}):
        raise ApiError(409, "duplicate_document", "This exact file is already on record for this item.")
    previous = None
    if body.supersedes:
        previous = await db.controlled_documents.find_one({"_id": ObjectId(body.supersedes)})
        if previous is None or (previous["owner_type"], previous["owner_id"], previous["document_type"]) != (owner_type, owner_id, body.document_type):
            raise ApiError(422, "validation_error", "A new version must be for the same record and document type.",
                           fields={"supersedes": "Does not match this record and document type."})
        if previous["status"] != "active":
            raise ApiError(409, "invalid_transition", "Only the current version of a document can be replaced.")

    now = datetime.now(UTC)
    bucket = document_bucket(db, CONTROLLED_BUCKET)
    file_id = await bucket.upload_from_stream(validated.filename, validated.data, metadata={
        "owner_type": owner_type, "owner_id": owner_id, "organization_id": organization_id, "document_type": body.document_type,
        "content_type": validated.content_type, "sha256": validated.sha256, "size": len(validated.data), "uploaded_by": actor["_id"],
    })
    if previous is not None:
        claimed = await db.controlled_documents.find_one_and_update(
            {"_id": previous["_id"], "status": "active"}, {"$set": {"status": "superseded", "superseded_at": now}})
        if claimed is None:
            await bucket.delete(file_id)
            raise ApiError(409, "conflict", "Someone else replaced this document a moment ago. Reload it.")
    new_id = ObjectId()
    doc = {
        "_id": new_id, "owner_type": owner_type, "owner_id": owner_id, "organization_id": organization_id,
        "document_type": body.document_type, "title": body.title, "reference_number": body.reference_number, "issued_by": body.issued_by,
        "issue_date": day_start(body.issue_date) if body.issue_date else None,
        "expiry_date": day_start(body.expiry_date) if body.expiry_date else None,
        "lineage_id": previous["lineage_id"] if previous else new_id, "version": previous["version"] + 1 if previous else 1,
        "supersedes": previous["_id"] if previous else None, "status": "active",
        "file_id": file_id, "filename": validated.filename, "content_type": validated.content_type, "size": len(validated.data),
        "sha256": validated.sha256, "buyer_visible": body.buyer_visible,
        "verification": {"status": "pending", "by": None, "at": None, "note": None}, "withdrawn": None, "superseded_at": None,
        "uploaded_by": actor["_id"], "uploaded_at": now, "retention_until": _retention(now, settings.document_retention_years),
    }
    try:
        await db.controlled_documents.insert_one(doc)
    except DuplicateKeyError:
        if previous is not None:
            await db.controlled_documents.update_one({"_id": previous["_id"], "status": "superseded"},
                                                     {"$set": {"status": "active", "superseded_at": None}})
        await bucket.delete(file_id)
        raise ApiError(409, "conflict", "Someone else added a version a moment ago. Reload it.") from None
    return doc, previous


async def verify(db: AsyncDatabase, doc: dict[str, Any], decision: str, note: str, actor: dict[str, Any], permissions: frozenset[P],
                 *, request: Any = None) -> dict[str, Any]:
    """Verify or reject the current version of a document. P6: the decision and its audit event are stored together
    (app/audited.py); the previous decision stays in the audit trail."""
    from . import audit, audited

    if not can(VERIFY, doc["owner_type"], permissions):
        raise ApiError(403, "forbidden", "You do not have permission to verify this document.")
    if doc["uploaded_by"] == actor["_id"]:
        raise ApiError(403, "four_eyes", "You uploaded this document, so someone else has to verify it.")
    if doc["status"] != "active":
        raise ApiError(409, "invalid_transition", "Only the current version of a document can be verified.")
    if decision == "verified" and is_expired(doc):
        raise ApiError(409, "document_expired", "This document has expired, so it cannot be verified. Upload the current one as a new version.")
    now = datetime.now(UTC)
    verification = {"status": decision, "by": actor["_id"], "at": now, "note": note}
    event = audit.build_event(f"document.{decision}", request=request, actor=actor, target_type="document", target_id=doc["_id"],
                              before=snapshot(doc), after=snapshot({**doc, "verification": verification}), reason=note)
    updated = await audited.apply(db, "controlled_documents",
                                  query={"_id": doc["_id"], "status": "active", "verification.status": doc["verification"]["status"]},
                                  update={"$set": {"verification": verification, "updated_at": now}}, event=event)
    if updated is None:
        raise ApiError(409, "conflict", "This document has changed. Reload it.")
    return updated


async def withdraw(db: AsyncDatabase, doc: dict[str, Any], reason: str, actor: dict[str, Any], permissions: frozenset[P]) -> dict[str, Any]:
    if not can(MANAGE, doc["owner_type"], permissions):
        raise ApiError(403, "forbidden", "You do not have permission to withdraw this document.")
    updated = await db.controlled_documents.find_one_and_update(
        {"_id": doc["_id"], "status": "active"},
        {"$set": {"status": "withdrawn", "withdrawn": {"by": actor["_id"], "at": datetime.now(UTC), "reason": reason}}},
        return_document=ReturnDocument.AFTER,
    )
    if updated is None:
        raise ApiError(409, "invalid_transition", "Only the current version of a document can be withdrawn.")
    return updated


async def read_file(db: AsyncDatabase, doc: dict[str, Any]) -> bytes:
    stream = await document_bucket(db, CONTROLLED_BUCKET).open_download_stream(doc["file_id"])
    return await stream.read()


def _day(value: datetime | None) -> str | None:
    return value.date().isoformat() if value else None


def snapshot(doc: dict[str, Any]) -> dict[str, Any]:
    """The fields an audit entry records before and after a change."""
    return {"status": doc["status"], "version": doc["version"], "verification": doc["verification"]["status"],
            "expiry_date": _day(doc.get("expiry_date")), "buyer_visible": doc["buyer_visible"], "sha256": doc["sha256"]}


def view(doc: dict[str, Any], *, staff: bool, names: dict[ObjectId, str] | None = None, label: str | None = None) -> dict[str, Any]:
    names = names or {}
    expiry = doc.get("expiry_date")
    out: dict[str, Any] = {
        "id": str(doc["_id"]),
        "owner": {"type": doc["owner_type"], "id": str(doc["owner_id"]), "label": label},
        "document_type": doc["document_type"], "title": doc["title"], "reference_number": doc.get("reference_number"),
        "issued_by": doc.get("issued_by"), "issue_date": _day(doc.get("issue_date")), "expiry_date": _day(expiry),
        "expired": is_expired(doc), "days_to_expiry": (expiry - today()).days if expiry else None,
        "version": doc["version"], "status": doc["status"], "state": state(doc),
        "filename": doc["filename"], "content_type": doc["content_type"], "size": doc["size"], "uploaded_at": accounts.iso(doc["uploaded_at"]),
    }
    if staff:
        v = doc["verification"]
        out.update({
            "lineage_id": str(doc["lineage_id"]), "supersedes": str(doc["supersedes"]) if doc.get("supersedes") else None,
            "sha256": doc["sha256"], "buyer_visible": doc["buyer_visible"], "uploaded_by": names.get(doc["uploaded_by"]),
            "verification": {"status": v["status"], "by": names.get(v.get("by")), "at": accounts.iso(v.get("at")), "note": v.get("note")},
            "withdrawn": {"by": names.get(doc["withdrawn"]["by"]), "at": accounts.iso(doc["withdrawn"]["at"]), "reason": doc["withdrawn"]["reason"]}
            if doc.get("withdrawn") else None,
            "retention_until": _day(doc["retention_until"]),
        })
    return out


def people(docs: list[dict[str, Any]]) -> set[ObjectId]:
    ids: set[ObjectId] = set()
    for d in docs:
        ids |= {d["uploaded_by"], d["verification"].get("by"), (d.get("withdrawn") or {}).get("by")}
    return {i for i in ids if i is not None}


def expiring_query(days: int) -> dict[str, Any]:
    start = today()
    return {"status": "active", "expiry_date": {"$gte": start, "$lt": start + timedelta(days=days + 1)}}
