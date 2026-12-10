"""Staff: the controlled document register.

Access follows the record a document belongs to (see registry.VIEW / MANAGE / VERIFY). Files are
returned only by GET /documents/{id}/file, which checks permission and writes an access log entry;
there are no public or pre-signed links. Every upload, new version, verification and withdrawal is
audited with the document's state before and after.
"""

import re
from typing import Annotated, Any

from bson import ObjectId
from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile

from .. import audit, registry
from ..deps import Auth, DbDep, SettingsDep, csrf_protect, require_permission
from ..domain import DOCUMENT_OWNERS, OWNER_DOCUMENT_TYPES
from ..errors import ApiError
from ..models_compliance import DocumentUploadIn, DocumentVerifyIn, DocumentWithdrawIn
from ..security.rbac import Permission
from .admin_compliance import history
from .admin_orders import parse_payload
from .buyer import file_response

router = APIRouter(prefix="/api/admin", tags=["admin-documents"],
                   dependencies=[Depends(csrf_protect), Depends(require_permission(Permission.ADMIN_ACCESS))])

StaffAuth = Annotated[Auth, Depends(require_permission(Permission.ADMIN_ACCESS))]
STATES = ("verified", "pending", "rejected", "expired", "expiring")


async def _names(db, ids: set) -> dict[ObjectId, str]:
    ids = {i for i in ids if i is not None}
    return {u["_id"]: u["full_name"] async for u in db.users.find({"_id": {"$in": list(ids)}}, {"full_name": 1})} if ids else {}


async def _doc(db, document_id: str, auth: Auth) -> dict[str, Any]:
    doc = await db.controlled_documents.find_one({"_id": ObjectId(document_id)}) if ObjectId.is_valid(document_id) else None
    # A document the viewer may not see looks exactly like one that does not exist.
    if doc is None or not registry.can(registry.VIEW, doc["owner_type"], auth.permissions):
        raise ApiError(404, "not_found", "Document not found.")
    return doc


def _state_query(state: str, settings) -> dict[str, Any]:
    today = registry.today()
    current = {"$or": [{"expiry_date": None}, {"expiry_date": {"$gte": today}}]}
    return {
        "verified": {"verification.status": "verified", **current},
        "pending": {"verification.status": "pending", **current},
        "rejected": {"verification.status": "rejected"},
        "expired": {"expiry_date": {"$lt": today}},
        "expiring": {"expiry_date": registry.expiring_query(settings.document_expiry_warning_days)["expiry_date"]},
    }[state]


@router.get("/documents")
async def list_documents(
    db: DbDep, settings: SettingsDep, auth: StaffAuth,
    owner_type: Annotated[str | None, Query(max_length=20)] = None,
    owner_id: Annotated[str | None, Query(pattern=r"^[0-9a-f]{24}$")] = None,
    document_type: Annotated[str | None, Query(max_length=60, pattern=r"^[a-z_]+$")] = None,
    state: Annotated[str | None, Query(max_length=20)] = None,
    status: Annotated[str, Query(pattern=r"^(active|superseded|withdrawn|all)$")] = "active",
    q: Annotated[str | None, Query(max_length=100)] = None,
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> dict:
    viewable = registry.viewable_owner_types(auth.permissions)
    if not viewable:
        raise ApiError(403, "forbidden", "You do not have permission to see controlled documents.")
    if owner_type and owner_type not in DOCUMENT_OWNERS:
        raise ApiError(422, "validation_error", "Unknown record type.")
    if state and state not in STATES:
        raise ApiError(422, "validation_error", "Unknown state.")
    base: dict[str, Any] = {"owner_type": {"$in": [owner_type] if owner_type in viewable else [] if owner_type else viewable}}
    if owner_id:
        base["owner_id"] = ObjectId(owner_id)
    if document_type:
        base["document_type"] = document_type
    if q and q.strip():
        pattern = re.compile(re.escape(q.strip()), re.IGNORECASE)
        base["$and"] = [{"$or": [{"title": pattern}, {"reference_number": pattern}, {"filename": pattern}]}]
    query = {**base, **({"status": status} if status != "all" else {}), **(_state_query(state, settings) if state else {})}
    total = await db.controlled_documents.count_documents(query)
    rows = [d async for d in db.controlled_documents.find(query).sort([("uploaded_at", -1), ("_id", -1)]).skip((page - 1) * page_size).limit(page_size)]
    labels = await registry.owner_labels(db, rows)
    names = await _names(db, registry.people(rows))
    active = {**base, "status": "active"}
    counts = {s: await db.controlled_documents.count_documents({**active, **_state_query(s, settings)}) for s in STATES}
    return {
        "items": [registry.view(d, staff=True, names=names, label=labels.get((d["owner_type"], d["owner_id"]))) for d in rows],
        "total": total, "page": page, "page_size": page_size, "pages": max(1, -(-total // page_size)), "counts": counts,
        "owner_types": viewable, "can_upload": [o for o in DOCUMENT_OWNERS if registry.can(registry.MANAGE, o, auth.permissions)],
        "document_types": {o: list(OWNER_DOCUMENT_TYPES[o]) for o in viewable},
    }


@router.get("/documents/owners")
async def owner_options(db: DbDep, auth: StaffAuth, owner_type: Annotated[str, Query(max_length=20)],
                        q: Annotated[str | None, Query(max_length=100)] = None) -> dict:
    """Records a document can be attached to, for the upload form (only types the viewer may add to)."""
    if owner_type not in DOCUMENT_OWNERS or not registry.can(registry.MANAGE, owner_type, auth.permissions):
        raise ApiError(403, "forbidden", "You cannot add documents to this kind of record.")
    field = {"product": "name", "manufacturer": "name", "batch": "batch_number", "buyer": "legal_name"}.get(owner_type, "reference")
    query: dict[str, Any] = {}
    if q and q.strip():
        query[field] = re.compile(re.escape(q.strip()), re.IGNORECASE)
    rows = [r async for r in db[registry.OWNER_COLLECTIONS[owner_type]].find(query).sort([(field, 1), ("_id", 1)]).limit(200)]
    return {"items": [{"id": str(r["_id"]), "label": registry.owner_label(owner_type, r)} for r in rows]}


@router.post("/documents", status_code=201)
async def upload_document(
    request: Request, db: DbDep, settings: SettingsDep, auth: StaffAuth,
    payload: Annotated[str, Form(max_length=5000)],
    document: Annotated[UploadFile, File()],
) -> dict:
    body = parse_payload(DocumentUploadIn, payload)
    doc, previous = await registry.create(db, settings, body, document, auth.user, auth.permissions)
    await audit.record(db, "document.version_added" if previous else "document.uploaded", request=request, actor=auth.user,
                       target_type="document", target_id=doc["_id"], before=registry.snapshot(previous) if previous else None,
                       after=registry.snapshot(doc), owner_type=doc["owner_type"], owner_id=str(doc["owner_id"]), document_type=doc["document_type"])
    if previous:
        await audit.record(db, "document.superseded", request=request, actor=auth.user, target_type="document", target_id=previous["_id"],
                           before=registry.snapshot(previous), after={**registry.snapshot(previous), "status": "superseded"},
                           replaced_by=str(doc["_id"]))
    return {"document": registry.view(doc, staff=True, names={auth.user["_id"]: auth.user["full_name"]})}


@router.get("/documents/{document_id}")
async def get_document(document_id: str, db: DbDep, auth: StaffAuth) -> dict:
    doc = await _doc(db, document_id, auth)
    versions = [d async for d in db.controlled_documents.find({"lineage_id": doc["lineage_id"]}).sort("version", -1)]
    names = await _names(db, registry.people(versions))
    owner, _ = await registry.resolve_owner(db, doc["owner_type"], doc["owner_id"])
    label = registry.owner_label(doc["owner_type"], owner)
    activity = []
    for d in versions:
        activity += [{**h, "version": d["version"]} for h in await history(db, "document", d["_id"], limit=100)]
    activity.sort(key=lambda h: h["at"], reverse=True)
    perms = auth.permissions
    active = doc["status"] == "active"
    return {
        "document": registry.view(doc, staff=True, names=names, label=label),
        "versions": [registry.view(d, staff=True, names=names, label=label) for d in versions],
        "activity": activity[:200],
        "can": {
            "new_version": active and registry.can(registry.MANAGE, doc["owner_type"], perms),
            "withdraw": active and registry.can(registry.MANAGE, doc["owner_type"], perms),
            "verify": active and registry.can(registry.VERIFY, doc["owner_type"], perms) and doc["uploaded_by"] != auth.user["_id"],
        },
        "verify_blocked_reason": "You uploaded this document, so someone else has to verify it." if doc["uploaded_by"] == auth.user["_id"] else None,
    }


@router.get("/documents/{document_id}/file")
async def download_document(document_id: str, request: Request, db: DbDep, auth: StaffAuth) -> Response:
    doc = await _doc(db, document_id, auth)
    data = await registry.read_file(db, doc)
    await audit.record(db, "document.downloaded", request=request, actor=auth.user, target_type="document", target_id=doc["_id"],
                       version=doc["version"], owner_type=doc["owner_type"])
    return file_response({"filename": doc["filename"], "metadata": {"content_type": doc["content_type"]}}, data)


@router.post("/documents/{document_id}/verify")
async def verify_document(document_id: str, body: DocumentVerifyIn, request: Request, db: DbDep, auth: StaffAuth) -> dict:
    doc = await _doc(db, document_id, auth)
    updated = await registry.verify(db, doc, body.decision, body.note, auth.user, auth.permissions)
    await audit.record(db, f"document.{body.decision}", request=request, actor=auth.user, target_type="document", target_id=doc["_id"],
                       before=registry.snapshot(doc), after=registry.snapshot(updated), reason=body.note)
    return await get_document(document_id, db, auth)


@router.post("/documents/{document_id}/withdraw")
async def withdraw_document(document_id: str, body: DocumentWithdrawIn, request: Request, db: DbDep, auth: StaffAuth) -> dict:
    doc = await _doc(db, document_id, auth)
    updated = await registry.withdraw(db, doc, body.reason, auth.user, auth.permissions)
    await audit.record(db, "document.withdrawn", request=request, actor=auth.user, target_type="document", target_id=doc["_id"],
                       before=registry.snapshot(doc), after=registry.snapshot(updated), reason=body.reason)
    return await get_document(document_id, db, auth)
