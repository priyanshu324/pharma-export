"""Staff: product and manufacturer administration, controlled vocabularies, documents, and the admin dashboard.

Every dashboard figure comes from a database query at request time. Sections are included only
for staff whose role covers them (financial figures need `payments:view`).
"""

import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any

from bson import ObjectId
from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from .. import accounts, audit, compliance, documents, inventory, money, registry
from ..catalogue import today
from ..db import MANUFACTURER_DOCUMENT_BUCKET, PRODUCT_DOCUMENT_BUCKET
from ..deps import Auth, DbDep, SettingsDep, csrf_protect, require_any_permission, require_permission
from ..domain import (
    ACTIVE_ORDER_STATUSES,
    MANUFACTURER_DOCUMENT_TYPES,
    MANUFACTURER_VERIFICATION,
    OPEN_QUOTATION_STATUSES,
    OPEN_SHIPMENT_STATUSES,
    PENDING_RFQ_STATUSES,
    PRODUCT_DOCUMENTS,
    BatchStatus,
    PaymentStatus,
)
from ..errors import ApiError
from ..models import ManufacturerIn, ManufacturerPermissionIn, ManufacturerVerifyIn, ProductIn, ReasonIn, TermIn
from ..security.rbac import Permission
from .buyer import file_response

router = APIRouter(prefix="/api/admin", tags=["admin-catalogue"],
                   dependencies=[Depends(csrf_protect), Depends(require_permission(Permission.ADMIN_ACCESS))])

P = Permission
ViewProducts = Annotated[Auth, Depends(require_any_permission(P.PRODUCTS_MANAGE, P.INVENTORY_VIEW, P.MANUFACTURERS_VIEW))]
ManageProducts = Annotated[Auth, Depends(require_permission(P.PRODUCTS_MANAGE))]
ViewManufacturers = Annotated[Auth, Depends(require_any_permission(P.MANUFACTURERS_VIEW, P.PRODUCTS_MANAGE))]
ManageManufacturers = Annotated[Auth, Depends(require_permission(P.MANUFACTURERS_MANAGE))]
VerifyManufacturers = Annotated[Auth, Depends(require_permission(P.MANUFACTURERS_VERIFY))]
StaffAuth = Annotated[Auth, Depends(require_permission(P.ADMIN_ACCESS))]


def _oid(value: str, what: str) -> ObjectId:
    if not ObjectId.is_valid(value):
        raise ApiError(404, "not_found", f"{what} not found.")
    return ObjectId(value)


def _d(value: datetime | None) -> str | None:
    return value.date().isoformat() if value else None


# ---------------------------------------------------------------- controlled vocabularies


@router.get("/catalogue-terms")
async def list_terms(db: DbDep, auth: ViewProducts) -> dict:
    rows = [t async for t in db.catalogue_terms.find().sort([("kind", 1), ("order", 1), ("value", 1)])]
    used = {k: set(await db.products.distinct(k)) for k in ("dosage_form", "therapeutic_category")}
    return {"items": [{"id": str(t["_id"]), "kind": t["kind"], "value": t["value"], "status": t["status"], "in_use": t["value"] in used[t["kind"]]}
                      for t in rows]}


@router.post("/catalogue-terms", status_code=201)
async def add_term(body: TermIn, request: Request, db: DbDep, auth: ManageProducts) -> dict:
    order = await db.catalogue_terms.count_documents({"kind": body.kind})
    try:
        res = await db.catalogue_terms.insert_one({"kind": body.kind, "value": body.value, "status": "active", "order": order, "created_at": datetime.now(UTC)})
    except DuplicateKeyError as exc:
        raise ApiError(409, "exists", "This entry already exists.", fields={"value": "Already exists."}) from exc
    await audit.record(db, "catalogue_term.added", request=request, actor=auth.user, target_type="catalogue_term", target_id=res.inserted_id,
                       kind=body.kind, value=body.value)
    return await list_terms(db, auth)


@router.post("/catalogue-terms/{term_id}/{action}")
async def set_term_status(term_id: str, action: str, request: Request, db: DbDep, auth: ManageProducts) -> dict:
    if action not in {"archive", "restore"}:
        raise ApiError(404, "not_found", "Unknown action.")
    t = await db.catalogue_terms.find_one_and_update({"_id": _oid(term_id, "Entry")},
                                                     {"$set": {"status": "archived" if action == "archive" else "active"}})
    if t is None:
        raise ApiError(404, "not_found", "Entry not found.")
    await audit.record(db, f"catalogue_term.{action}d", request=request, actor=auth.user, target_type="catalogue_term", target_id=t["_id"])
    return await list_terms(db, auth)


# ---------------------------------------------------------------- products


async def _check_product(db, body: ProductIn) -> ObjectId:
    for kind, value in (("dosage_form", body.dosage_form), ("therapeutic_category", body.therapeutic_category)):
        if not await db.catalogue_terms.find_one({"kind": kind, "value": value, "status": "active"}):
            raise ApiError(422, "validation_error", "Choose a value from the managed list.", fields={kind: "Choose a value from the managed list."})
    mid = ObjectId(body.manufacturer_id)
    m = await db.manufacturers.find_one({"_id": mid}, {"status": 1})
    if m is None or m.get("status") == "archived":
        raise ApiError(422, "validation_error", "Choose an active manufacturer.", fields={"manufacturer_id": "Choose an active manufacturer."})
    return mid


def _product_row(p: dict[str, Any], manufacturers: dict[ObjectId, str], stock: dict[ObjectId, dict[str, int]]) -> dict[str, Any]:
    s = stock.get(p["_id"], {})
    return {
        "id": str(p["_id"]), "slug": p["slug"], "name": p["name"], "generic_name": p["generic_name"], "strength": p["strength"],
        "dosage_form": p["dosage_form"], "therapeutic_category": p["therapeutic_category"], "category": p["category"], "status": p["status"],
        "manufacturer": {"id": str(p["manufacturer_id"]), "name": manufacturers.get(p["manufacturer_id"])},
        "eligible_countries": p["eligible_countries"], "reorder_level": p.get("reorder_level"), "is_demo": p.get("is_demo", False),
        "on_hand": s.get("on_hand", 0), "available": s.get("available", 0), "batches": s.get("batches", 0),
    }


async def _stock_by_product(db, pids: list[ObjectId]) -> dict[ObjectId, dict[str, int]]:
    return {r["_id"]: r async for r in await db.batches.aggregate([
        {"$match": {"product_id": {"$in": pids}}},
        {"$group": {"_id": "$product_id", "on_hand": {"$sum": {"$ifNull": ["$on_hand", 0]}}, "batches": {"$sum": 1},
                    "available": {"$sum": {"$cond": [{"$and": [{"$eq": ["$status", "released"]}, {"$gt": ["$expiry_date", today()]}]},
                                                     "$quantity_available", 0]}}}},
    ])}


@router.get("/products")
async def list_products(
    db: DbDep, auth: ViewProducts,
    status: Annotated[str | None, Query(pattern="^(active|inactive|archived)$")] = None,
    q: Annotated[str | None, Query(max_length=80)] = None,
    page: Annotated[int, Query(ge=1, le=500)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> dict:
    query: dict[str, Any] = {"status": status} if status else {"status": {"$ne": "archived"}}
    if q and q.strip():
        pattern = re.compile(re.escape(q.strip()), re.IGNORECASE)
        query["$or"] = [{"name": pattern}, {"generic_name": pattern}, {"slug": pattern}]
    total = await db.products.count_documents(query)
    rows = [p async for p in db.products.find(query).sort([("name", 1), ("strength", 1)]).skip((page - 1) * page_size).limit(page_size)]
    manufacturers = {m["_id"]: m["name"] async for m in db.manufacturers.find({}, {"name": 1})}
    stock = await _stock_by_product(db, [p["_id"] for p in rows])
    return {"items": [_product_row(p, manufacturers, stock) for p in rows], "total": total, "page": page, "page_size": page_size,
            "can_manage": P.PRODUCTS_MANAGE in auth.permissions}


@router.post("/products", status_code=201)
async def create_product(body: ProductIn, request: Request, db: DbDep, auth: ManageProducts) -> dict:
    mid = await _check_product(db, body)
    now = datetime.now(UTC)
    doc = {**body.model_dump(), "manufacturer_id": mid, "is_demo": False, "internal_reference_cost": None, "internal_notes": None,
           "archived_at": None, "created_at": now, "updated_at": now}
    try:
        doc["_id"] = (await db.products.insert_one(doc)).inserted_id
    except DuplicateKeyError as exc:
        raise ApiError(409, "slug_taken", "Another product already uses this web address (slug).", fields={"slug": "Already used."}) from exc
    await audit.record(db, "product.created", request=request, actor=auth.user, target_type="product", target_id=doc["_id"], name=body.name)
    return await get_product(str(doc["_id"]), db, auth)


@router.get("/products/{product_id}")
async def get_product(product_id: str, db: DbDep, auth: ViewProducts) -> dict:
    p = await db.products.find_one({"_id": _oid(product_id, "Product")})
    if p is None:
        raise ApiError(404, "not_found", "Product not found.")
    manufacturers = {m["_id"]: m["name"] async for m in db.manufacturers.find({"_id": p["manufacturer_id"]}, {"name": 1})}
    stock = await _stock_by_product(db, [p["_id"]])
    batches = [b async for b in db.batches.find({"product_id": p["_id"]}).sort("expiry_date", 1).limit(100)]
    return {"product": {
        **_product_row(p, manufacturers, stock), "description": p["description"], "packaging": p["packaging"], "storage": p["storage"],
        "documentation": p["documentation"], "archived_at": accounts.iso(p.get("archived_at")),
        "documents": await documents.list_files(db, PRODUCT_DOCUMENT_BUCKET, {"metadata.product_id": p["_id"]}),
        "batch_list": [{"id": str(b["_id"]), "batch_number": b["batch_number"], "expiry_date": _d(b["expiry_date"]), "status": b["status"],
                        "quality_status": b.get("quality_status"), "on_hand": b.get("on_hand"), "available": b["quantity_available"]} for b in batches],
        "can_manage": P.PRODUCTS_MANAGE in auth.permissions,
    }}


@router.put("/products/{product_id}")
async def update_product(product_id: str, body: ProductIn, request: Request, db: DbDep, auth: ManageProducts) -> dict:
    oid = _oid(product_id, "Product")
    mid = await _check_product(db, body)
    before = await db.products.find_one({"_id": oid})
    if before is None:
        raise ApiError(404, "not_found", "Product not found.")
    if before["status"] == "archived":
        raise ApiError(409, "archived", "Restore the product before editing it.")
    changes = {k: v for k, v in {**body.model_dump(), "manufacturer_id": mid}.items() if before.get(k) != v}
    try:
        await db.products.update_one({"_id": oid}, {"$set": {**changes, "updated_at": datetime.now(UTC)}})
    except DuplicateKeyError as exc:
        raise ApiError(409, "slug_taken", "Another product already uses this web address (slug).", fields={"slug": "Already used."}) from exc
    await audit.record(db, "product.updated", request=request, actor=auth.user, target_type="product", target_id=oid, fields=sorted(changes))
    return await get_product(product_id, db, auth)


@router.post("/products/{product_id}/archive")
async def archive_product(product_id: str, body: ReasonIn, request: Request, db: DbDep, auth: ManageProducts) -> dict:
    return await _set_product_status(product_id, "archive", body.reason, request, db, auth)


@router.post("/products/{product_id}/restore")
async def restore_product(product_id: str, body: ReasonIn, request: Request, db: DbDep, auth: ManageProducts) -> dict:
    return await _set_product_status(product_id, "restore", body.reason, request, db, auth)


async def _set_product_status(product_id: str, action: str, reason: str, request: Request, db, auth: Auth) -> dict:
    """Archive or restore. Archiving is a soft delete: RFQs, quotations, orders and batches keep pointing at the product."""
    oid = _oid(product_id, "Product")
    if action == "archive":
        if await db.stock_reservations.count_documents({"product_id": oid, "status": "active"}):
            raise ApiError(409, "reserved_stock", "This product has reserved stock for open orders. Archive it once they are fulfilled or cancelled.")
        if await db.orders.count_documents({"lines.product_id": oid, "status": {"$in": list(ACTIVE_ORDER_STATUSES)}}):
            raise ApiError(409, "open_orders", "Open sales orders include this product. Archive it once they are delivered or cancelled.")
    target = {"archive": ("archived", datetime.now(UTC)), "restore": ("inactive", None)}[action]
    p = await db.products.find_one_and_update({"_id": oid, "status": {"$ne": target[0]}},
                                              {"$set": {"status": target[0], "archived_at": target[1], "updated_at": datetime.now(UTC)}})
    if p is None:
        if await db.products.count_documents({"_id": oid}) == 0:
            raise ApiError(404, "not_found", "Product not found.")
        raise ApiError(409, "invalid_transition", "The product already has this status.")
    await audit.record(db, f"product.{action}d", request=request, actor=auth.user, target_type="product", target_id=oid, reason=reason,
                       before={"status": p["status"]}, after={"status": target[0]})
    return await get_product(product_id, db, auth)


@router.post("/products/{product_id}/documents", status_code=201)
async def upload_product_documents(
    product_id: str, request: Request, db: DbDep, settings: SettingsDep, auth: ManageProducts,
    documents_: Annotated[list[UploadFile], File(alias="documents")], document_types: Annotated[list[str], Form()],
) -> dict:
    oid = _oid(product_id, "Product")
    if not await db.products.find_one({"_id": oid}, {"_id": 1}):
        raise ApiError(404, "not_found", "Product not found.")
    files = await documents.validate_uploads(settings, documents_, document_types, required=True, allowed_types=PRODUCT_DOCUMENTS)
    ids = await documents.store(db, files, organization_id=None, uploaded_by=auth.user["_id"], bucket_name=PRODUCT_DOCUMENT_BUCKET,
                                metadata={"product_id": oid})
    await audit.record(db, "product.document_uploaded", request=request, actor=auth.user, target_type="product", target_id=oid, documents=[str(i) for i in ids])
    return await get_product(product_id, db, auth)


@router.get("/products/{product_id}/documents/{document_id}")
async def product_document(product_id: str, document_id: str, db: DbDep, auth: ViewProducts) -> Response:
    doc, data = await documents.open_file(db, PRODUCT_DOCUMENT_BUCKET, {"metadata.product_id": _oid(product_id, "Product")}, document_id)
    return file_response(doc, data)


# ---------------------------------------------------------------- manufacturers


def _manufacturer_view(m: dict[str, Any], product_count: int = 0) -> dict[str, Any]:
    v = m.get("verification") or {"status": "unverified"}
    return {
        "id": str(m["_id"]), "name": m["name"], "legal_name": m.get("legal_name"), "country": m["country"], "disclosure": m["disclosure"],
        "status": m.get("status", "active"), "contact": m.get("contact") or {},
        "permissions": [{**p, "valid_until": _d(p.get("valid_until")),
                         "expired": bool(p.get("valid_until") and p["valid_until"] <= today())} for p in m.get("permissions", [])],
        "verification": {"status": v["status"], "note": v.get("note"), "at": accounts.iso(v.get("at"))},
        "is_demo": m.get("is_demo", False), "product_count": product_count,
    }


def _manufacturer_doc(body: ManufacturerIn) -> dict[str, Any]:
    data = body.model_dump()
    data["permissions"] = [{**p, "valid_until": datetime(p["valid_until"].year, p["valid_until"].month, p["valid_until"].day, tzinfo=UTC)
                            if p.get("valid_until") else None} for p in data["permissions"]]
    return data


@router.get("/manufacturers")
async def list_manufacturers(
    db: DbDep, auth: ViewManufacturers, include_archived: bool = False,
    status: Annotated[str | None, Query(pattern="^(active|archived)$")] = None,
    verification: Annotated[str | None, Query(max_length=20)] = None,
    q: Annotated[str | None, Query(max_length=80)] = None,
) -> dict:
    query: dict[str, Any] = {"status": status} if status else ({} if include_archived else {"status": {"$ne": "archived"}})
    if verification in MANUFACTURER_VERIFICATION:
        query["verification.status"] = verification
    if q and q.strip():
        pattern = re.compile(re.escape(q.strip()), re.IGNORECASE)
        query["$or"] = [{"name": pattern}, {"legal_name": pattern}, {"country": pattern}]
    counts = {r["_id"]: r["n"] async for r in await db.products.aggregate([{"$group": {"_id": "$manufacturer_id", "n": {"$sum": 1}}}])}
    rows = [m async for m in db.manufacturers.find(query).sort("name", 1).limit(500)]
    status_counts = {r["_id"] or "active": r["n"]
                     async for r in await db.manufacturers.aggregate([{"$group": {"_id": "$status", "n": {"$sum": 1}}}])}
    return {"items": [_manufacturer_view(m, counts.get(m["_id"], 0)) for m in rows], "status_counts": status_counts,
            "can_manage": P.MANUFACTURERS_MANAGE in auth.permissions}


@router.post("/manufacturers", status_code=201)
async def create_manufacturer(body: ManufacturerIn, request: Request, db: DbDep, auth: ManageManufacturers) -> dict:
    now = datetime.now(UTC)
    doc = {**_manufacturer_doc(body), "status": "active", "verification": {"status": "unverified", "note": None, "by": None, "at": None},
           "is_demo": False, "internal_agreement_ref": None, "internal_notes": None, "created_at": now, "updated_at": now}
    doc["_id"] = (await db.manufacturers.insert_one(doc)).inserted_id
    await audit.record(db, "manufacturer.created", request=request, actor=auth.user, target_type="manufacturer", target_id=doc["_id"], name=body.name)
    return await get_manufacturer(str(doc["_id"]), db, auth)


@router.get("/manufacturers/{manufacturer_id}")
async def get_manufacturer(manufacturer_id: str, db: DbDep, auth: ViewManufacturers) -> dict:
    m = await db.manufacturers.find_one({"_id": _oid(manufacturer_id, "Manufacturer")})
    if m is None:
        raise ApiError(404, "not_found", "Manufacturer not found.")
    products = [p async for p in db.products.find({"manufacturer_id": m["_id"]}, {"name": 1, "strength": 1, "status": 1}).sort("name", 1)]
    pid_names = {p["_id"]: f"{p['name']} {p['strength']}" for p in products}
    batch_query = {"$or": [{"manufacturer_id": m["_id"]}, {"manufacturer_id": {"$exists": False}, "product_id": {"$in": list(pid_names)}}]}
    batches = [b async for b in db.batches.find(batch_query, {"batch_number": 1, "product_id": 1, "received_quantity": 1, "received_at": 1,
                                                              "quality_status": 1, "status": 1, "expiry_date": 1, "supplier_reference": 1})
               .sort("received_at", -1).limit(100)]
    events = [e async for e in db.audit_logs.find({"target.type": "manufacturer", "target.id": m["_id"]}).sort("created_at", -1).limit(30)]
    return {"manufacturer": {
        **_manufacturer_view(m, len(products)),
        "products": [{"id": str(p["_id"]), "name": pid_names[p["_id"]], "status": p["status"]} for p in products],
        # Supplier history: batches received from this manufacturer, with their quality outcome.
        "supply_history": [{"batch_id": str(b["_id"]), "batch_number": b["batch_number"], "product": pid_names.get(b["product_id"]),
                            "received_quantity": b.get("received_quantity"), "received_at": accounts.iso(b.get("received_at")),
                            "quality_status": b.get("quality_status"), "status": b["status"], "expiry_date": _d(b["expiry_date"]),
                            "supplier_reference": b.get("supplier_reference")} for b in batches],
        "documents": await documents.list_files(db, MANUFACTURER_DOCUMENT_BUCKET, {"metadata.manufacturer_id": m["_id"]}),
        "events": [{"action": e["action"], "at": accounts.iso(e["created_at"]), "note": e.get("reason") or (e.get("metadata") or {}).get("note")}
                   for e in events],
        "archived_at": accounts.iso(m.get("archived_at")),
        "can_manage": P.MANUFACTURERS_MANAGE in auth.permissions,
        "can_verify": P.MANUFACTURERS_VERIFY in auth.permissions,
    }}


@router.put("/manufacturers/{manufacturer_id}")
async def update_manufacturer(manufacturer_id: str, body: ManufacturerIn, request: Request, db: DbDep, auth: ManageManufacturers) -> dict:
    oid = _oid(manufacturer_id, "Manufacturer")
    new = _manufacturer_doc(body)
    m = await db.manufacturers.find_one_and_update({"_id": oid, "status": {"$ne": "archived"}}, {"$set": {**new, "updated_at": datetime.now(UTC)}})
    if m is None:
        if await db.manufacturers.count_documents({"_id": oid}):
            raise ApiError(409, "archived", "Restore the manufacturer before editing it.")
        raise ApiError(404, "not_found", "Manufacturer not found.")
    changed = sorted(k for k in ("name", "legal_name", "country", "disclosure", "contact", "permissions") if m.get(k) != new.get(k))
    await audit.record(db, "manufacturer.updated", request=request, actor=auth.user, target_type="manufacturer", target_id=oid, fields=changed)
    return await get_manufacturer(manufacturer_id, db, auth)


@router.post("/manufacturers/{manufacturer_id}/permissions", status_code=201)
async def add_manufacturer_permission(manufacturer_id: str, body: ManufacturerPermissionIn, request: Request, db: DbDep, auth: ManageManufacturers) -> dict:
    oid = _oid(manufacturer_id, "Manufacturer")
    entry = body.model_dump()
    if entry.get("valid_until"):
        entry["valid_until"] = datetime(entry["valid_until"].year, entry["valid_until"].month, entry["valid_until"].day, tzinfo=UTC)
    result = await db.manufacturers.update_one({"_id": oid}, {"$push": {"permissions": entry}, "$set": {"updated_at": datetime.now(UTC)}})
    if result.matched_count == 0:
        raise ApiError(404, "not_found", "Manufacturer not found.")
    await audit.record(db, "manufacturer.permission_added", request=request, actor=auth.user, target_type="manufacturer", target_id=oid,
                       type=body.type, number=body.number)
    return await get_manufacturer(manufacturer_id, db, auth)


@router.post("/manufacturers/{manufacturer_id}/archive")
async def archive_manufacturer(manufacturer_id: str, body: ReasonIn, request: Request, db: DbDep, auth: ManageManufacturers) -> dict:
    """Soft delete: no new products or batches can use it; batches, orders and documents keep their reference."""
    oid = _oid(manufacturer_id, "Manufacturer")
    if await db.products.count_documents({"manufacturer_id": oid, "status": {"$ne": "archived"}}):
        raise ApiError(409, "in_use", "Products still use this manufacturer. Archive them or move them to another manufacturer first.")
    if await db.batches.count_documents({"manufacturer_id": oid, "on_hand": {"$gt": 0}}):
        raise ApiError(409, "stock_on_hand", "Stock from this manufacturer is still on hand. Archive it once that stock is used or written off.")
    return await _set_manufacturer_status(oid, "archived", body.reason, request, db, auth)


@router.post("/manufacturers/{manufacturer_id}/restore")
async def restore_manufacturer(manufacturer_id: str, body: ReasonIn, request: Request, db: DbDep, auth: ManageManufacturers) -> dict:
    return await _set_manufacturer_status(_oid(manufacturer_id, "Manufacturer"), "active", body.reason, request, db, auth)


async def _set_manufacturer_status(oid: ObjectId, status: str, reason: str, request: Request, db, auth: Auth) -> dict:
    now = datetime.now(UTC)
    match = {"_id": oid, "status": {"$ne": "archived"}} if status == "archived" else {"_id": oid, "status": "archived"}
    m = await db.manufacturers.find_one_and_update(match, {"$set": {"status": status, "archived_at": now if status == "archived" else None,
                                                                    "updated_at": now}})
    if m is None:
        if await db.manufacturers.count_documents({"_id": oid}) == 0:
            raise ApiError(404, "not_found", "Manufacturer not found.")
        raise ApiError(409, "invalid_transition", "The manufacturer already has this status.")
    await audit.record(db, "manufacturer.archived" if status == "archived" else "manufacturer.restored", request=request, actor=auth.user,
                       target_type="manufacturer", target_id=oid, reason=reason, before={"status": m.get("status", "active")},
                       after={"status": status})
    return await get_manufacturer(str(oid), db, auth)


@router.post("/manufacturers/{manufacturer_id}/verification")
async def verify_manufacturer(manufacturer_id: str, body: ManufacturerVerifyIn, request: Request, db: DbDep, auth: VerifyManufacturers) -> dict:
    oid = _oid(manufacturer_id, "Manufacturer")
    if body.status == "verified":
        m = await db.manufacturers.find_one({"_id": oid}, {"permissions": 1})
        docs = await documents.list_files(db, MANUFACTURER_DOCUMENT_BUCKET, {"metadata.manufacturer_id": oid})
        if not m or not m.get("permissions") or not docs:
            raise ApiError(409, "evidence_required", "Record at least one licence or permission and upload its document before verifying.")
    m = await db.manufacturers.find_one_and_update(
        {"_id": oid}, {"$set": {"verification": {"status": body.status, "note": body.note, "by": auth.user["_id"], "at": datetime.now(UTC)},
                                "updated_at": datetime.now(UTC)}})
    if m is None:
        raise ApiError(404, "not_found", "Manufacturer not found.")
    await audit.record(db, f"manufacturer.{body.status}", request=request, actor=auth.user, target_type="manufacturer", target_id=oid, note=body.note,
                       status_from=(m.get("verification") or {}).get("status"), status_to=body.status)
    return await get_manufacturer(manufacturer_id, db, auth)


@router.post("/manufacturers/{manufacturer_id}/documents", status_code=201)
async def upload_manufacturer_documents(
    manufacturer_id: str, request: Request, db: DbDep, settings: SettingsDep, auth: ManageManufacturers,
    documents_: Annotated[list[UploadFile], File(alias="documents")], document_types: Annotated[list[str], Form()],
) -> dict:
    oid = _oid(manufacturer_id, "Manufacturer")
    if not await db.manufacturers.find_one({"_id": oid}, {"_id": 1}):
        raise ApiError(404, "not_found", "Manufacturer not found.")
    files = await documents.validate_uploads(settings, documents_, document_types, required=True, allowed_types=MANUFACTURER_DOCUMENT_TYPES)
    ids = await documents.store(db, files, organization_id=None, uploaded_by=auth.user["_id"], bucket_name=MANUFACTURER_DOCUMENT_BUCKET,
                                metadata={"manufacturer_id": oid})
    await audit.record(db, "manufacturer.document_uploaded", request=request, actor=auth.user, target_type="manufacturer", target_id=oid,
                       documents=[str(i) for i in ids])
    return await get_manufacturer(manufacturer_id, db, auth)


@router.get("/manufacturers/{manufacturer_id}/documents/{document_id}")
async def manufacturer_document(manufacturer_id: str, document_id: str, db: DbDep, auth: ViewManufacturers) -> Response:
    doc, data = await documents.open_file(db, MANUFACTURER_DOCUMENT_BUCKET, {"metadata.manufacturer_id": _oid(manufacturer_id, "Manufacturer")}, document_id)
    return file_response(doc, data)


# ---------------------------------------------------------------- dashboard


async def _count_by(db, collection: str, field: str = "status", match: dict[str, Any] | None = None) -> dict[str, int]:
    return {r["_id"]: r["n"] async for r in await db[collection].aggregate([{"$match": match or {}}, {"$group": {"_id": f"${field}", "n": {"$sum": 1}}}])}


async def _money_by_currency(db, collection: str, match: dict[str, Any], field: str) -> dict[str, str]:
    return {r["_id"]: money.money_str(money.from_bson(r["amount"]), r["_id"]) async for r in await db[collection].aggregate([
        {"$match": match}, {"$group": {"_id": "$currency", "amount": {"$sum": f"${field}"}}}])}


@router.get("/dashboard")
async def dashboard(db: DbDep, settings: SettingsDep, auth: StaffAuth) -> dict:
    perms = auth.permissions
    now = today()
    data: dict[str, Any] = {"generated_at": accounts.iso(datetime.now(UTC))}
    if P.BUYERS_VIEW in perms:
        statuses = await _count_by(db, "organizations", "verification.status")
        data["buyers"] = {"total": sum(statuses.values()), "pending_approval": statuses.get("pending", 0) + statuses.get("info_requested", 0),
                          "approved": statuses.get("approved", 0), "by_status": statuses}
    if perms & {P.INVENTORY_VIEW, P.PRODUCTS_MANAGE}:
        found = await inventory.alerts(db)
        sellable = {"status": BatchStatus.RELEASED.value, "expiry_date": {"$gt": now}}
        available = {r["_id"]: r["n"] async for r in await db.batches.aggregate([
            {"$match": sellable}, {"$group": {"_id": "$unit", "n": {"$sum": "$quantity_available"}}}])}
        data["inventory"] = {
            "active_products": await db.products.count_documents({"status": "active"}),
            "total_batches": await db.batches.count_documents({}),
            "batches_in_stock": await db.batches.count_documents({"on_hand": {"$gt": 0}}),
            "available_by_unit": available,
            "reserved_units": next(iter([r["n"] async for r in await db.batches.aggregate([{"$group": {"_id": None, "n": {"$sum": {"$ifNull": ["$reserved", 0]}}}}])]), 0),
            "alerts": {k: len(v) for k, v in found.items()},
            "near_expiry_days": inventory.NEAR_EXPIRY_DAYS,
        }
    if P.RFQS_VIEW in perms:
        data["sales"] = {
            "pending_rfqs": await db.rfqs.count_documents({"status": {"$in": list(PENDING_RFQ_STATUSES)}}),
            "unassigned_rfqs": await db.rfqs.count_documents({"status": {"$in": ["submitted", "under_review"]}, "assigned_to": None}),
            "pending_quotations": await db.quotations.count_documents({"status": {"$in": ["draft", "pending_approval", *OPEN_QUOTATION_STATUSES]}}),
            "quotations_awaiting_approval": await db.quotations.count_documents({"status": "pending_approval"}),
            "quotations_by_status": await _count_by(db, "quotations"),
        }
    if P.ORDERS_VIEW in perms:
        by_status = await _count_by(db, "orders")
        data["orders"] = {"active": sum(by_status.get(s, 0) for s in ACTIVE_ORDER_STATUSES), "by_status": by_status}
    if P.SHIPMENTS_VIEW in perms:
        by_status = await _count_by(db, "shipments")
        data["shipments"] = {"in_progress": sum(by_status.get(s, 0) for s in OPEN_SHIPMENT_STATUSES), "by_status": by_status,
                             "delayed": by_status.get("delayed", 0)}
    if P.PAYMENTS_VIEW in perms:
        open_orders = {"status": {"$nin": ["rejected", "cancelled"]}}
        ordered = await _money_by_currency(db, "orders", open_orders, "total")
        verified = await _money_by_currency(db, "payments", {"status": PaymentStatus.VERIFIED.value}, "amount")
        pending = await _money_by_currency(db, "payments", {"status": PaymentStatus.PENDING.value}, "amount")
        recent = await _money_by_currency(db, "payments", {"status": PaymentStatus.VERIFIED.value,
                                                           "verification.at": {"$gte": datetime.now(UTC) - timedelta(days=30)}}, "amount")
        outstanding = {c: money.money_str(max(Decimal(v) - Decimal(verified.get(c, "0")), Decimal(0)), c) for c, v in ordered.items()}
        data["finance"] = {"order_value": ordered, "verified_payments": verified, "pending_verification": pending,
                           "outstanding": outstanding, "verified_last_30_days": recent,
                           "payments_to_verify": await db.payments.count_documents({"status": PaymentStatus.PENDING.value})}
    if P.COMPLIANCE_VIEW in perms:
        await compliance.expire_due(db)
        unexpired = {"$or": [{"expiry_date": None}, {"expiry_date": {"$gte": registry.today()}}]}
        data["compliance"] = {
            "profiles_not_verified": await db.country_profiles.count_documents({"verification_status": {"$ne": "verified"}}),
            "eligibility_by_status": await _count_by(db, "product_eligibility"),
            "documents_awaiting_verification": await db.controlled_documents.count_documents({"status": "active", "verification.status": "pending", **unexpired}),
            "documents_expired": await db.controlled_documents.count_documents({"status": "active", "expiry_date": {"$lt": registry.today()}}),
            "documents_expiring": await db.controlled_documents.count_documents(registry.expiring_query(settings.document_expiry_warning_days)),
            "expiry_warning_days": settings.document_expiry_warning_days,
        }
    return data
