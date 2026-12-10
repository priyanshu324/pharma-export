"""Staff: warehouses and locations, batches, stock movements (receive, transfer, adjust, reserve, release),
quality decisions, the ledger, alerts and discrepancy checks. Quantities only change through app.inventory."""

import re
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from bson import ObjectId
from fastapi import APIRouter, Depends, Query, Request
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from .. import accounts, audit, batch_corrections, inventory
from ..catalogue import today
from ..deps import Auth, DbDep, csrf_protect, require_permission
from ..domain import MOVEMENT_TYPES, BatchStatus, QualityStatus
from ..errors import ApiError
from ..models import AdjustIn, BatchCorrectionIn, BatchCreateIn, DecisionNoteIn, LocationIn, QualityIn, ReasonIn, ReceiveIn, ReleaseIn, ReserveIn, TransferIn, WarehouseIn
from ..orders import as_datetime
from ..security.rbac import Permission

router = APIRouter(prefix="/api/admin", tags=["admin-inventory"],
                   dependencies=[Depends(csrf_protect), Depends(require_permission(Permission.ADMIN_ACCESS))])


def _perm(*p: Permission):
    return Annotated[Auth, Depends(require_permission(*p))]


View = _perm(Permission.INVENTORY_VIEW)
Manage = _perm(Permission.INVENTORY_VIEW, Permission.INVENTORY_MANAGE)
Adjust = _perm(Permission.INVENTORY_VIEW, Permission.INVENTORY_ADJUST)
Release = _perm(Permission.INVENTORY_VIEW, Permission.INVENTORY_RELEASE)
Warehouses = _perm(Permission.INVENTORY_VIEW, Permission.WAREHOUSES_MANAGE)


def _oid(value: str, what: str) -> ObjectId:
    if not ObjectId.is_valid(value):
        raise ApiError(404, "not_found", f"{what} not found.")
    return ObjectId(value)


def _d(value: datetime | None) -> str | None:
    return value.date().isoformat() if value else None


async def _names(db, ids: set) -> dict[ObjectId, str]:
    ids = {i for i in ids if i is not None}
    return {u["_id"]: u["full_name"] async for u in db.users.find({"_id": {"$in": list(ids)}}, {"full_name": 1})} if ids else {}


async def _locations(db, ids: set | None = None) -> dict[ObjectId, dict[str, Any]]:
    query = {"_id": {"$in": list(ids)}} if ids is not None else {}
    locs = {loc["_id"]: loc async for loc in db.locations.find(query)}
    whs = {w["_id"]: w async for w in db.warehouses.find({"_id": {"$in": list({loc["warehouse_id"] for loc in locs.values()})}})}
    for loc in locs.values():
        loc["warehouse"] = whs.get(loc["warehouse_id"])
    return locs


def _loc_label(loc: dict[str, Any] | None) -> str | None:
    if not loc:
        return None
    return f"{loc['warehouse']['code']} / {loc['code']}" if loc.get("warehouse") else loc["code"]


# ---------------------------------------------------------------- warehouses and locations


def _warehouse_view(w: dict[str, Any], locs: list[dict[str, Any]], stock: dict[ObjectId, dict[str, int]]) -> dict[str, Any]:
    return {
        "id": str(w["_id"]), "code": w["code"], "name": w["name"], "country": w["country"], "address": w.get("address"),
        "licence_reference": w.get("licence_reference"), "status": w["status"], "is_demo": w.get("is_demo", False),
        "locations": [{"id": str(loc["_id"]), "code": loc["code"], "type": loc["type"], "description": loc.get("description"),
                       "temperature_range": loc.get("temperature_range"), "status": loc["status"],
                       "on_hand": stock.get(loc["_id"], {}).get("on_hand", 0), "reserved": stock.get(loc["_id"], {}).get("reserved", 0)}
                      for loc in sorted(locs, key=lambda x: x["code"])],
    }


async def _location_stock(db, location_ids: list[ObjectId] | None = None) -> dict[ObjectId, dict[str, int]]:
    match = [{"$match": {"stock.location_id": {"$in": location_ids}}}] if location_ids is not None else []
    return {r["_id"]: r async for r in await db.batches.aggregate([
        {"$unwind": "$stock"}, *match,
        {"$group": {"_id": "$stock.location_id", "on_hand": {"$sum": "$stock.on_hand"}, "reserved": {"$sum": "$stock.reserved"}}},
    ])}


async def _stock_held(db, warehouse_id: ObjectId) -> int:
    """Units on hand in the warehouse's locations (reserved stock is part of on hand)."""
    loc_ids = await db.locations.distinct("_id", {"warehouse_id": warehouse_id})
    return sum(s.get("on_hand", 0) for s in (await _location_stock(db, loc_ids)).values()) if loc_ids else 0


@router.get("/warehouses")
async def list_warehouses(
    db: DbDep, auth: View,
    status: Annotated[str | None, Query(pattern="^(active|inactive)$")] = None,
    q: Annotated[str | None, Query(max_length=80)] = None,
) -> dict:
    query: dict[str, Any] = {"status": status} if status else {}
    if q and q.strip():
        pattern = re.compile(re.escape(q.strip()), re.IGNORECASE)
        query["$or"] = [{"code": pattern}, {"name": pattern}, {"country": pattern}]
    whs = [w async for w in db.warehouses.find(query).sort("code", 1)]
    locs = [loc async for loc in db.locations.find({"warehouse_id": {"$in": [w["_id"] for w in whs]}})]
    stock = await _location_stock(db)
    return {"items": [_warehouse_view(w, [loc for loc in locs if loc["warehouse_id"] == w["_id"]], stock) for w in whs],
            "can_manage": Permission.WAREHOUSES_MANAGE in auth.permissions}


@router.get("/warehouses/{warehouse_id}")
async def get_warehouse(warehouse_id: str, db: DbDep, auth: View) -> dict:
    w = await db.warehouses.find_one({"_id": _oid(warehouse_id, "Warehouse")})
    if w is None:
        raise ApiError(404, "not_found", "Warehouse not found.")
    locs = [loc async for loc in db.locations.find({"warehouse_id": w["_id"]})]
    events = [e async for e in db.audit_logs.find({"target.type": "warehouse", "target.id": w["_id"]}).sort("created_at", -1).limit(30)]
    view = _warehouse_view(w, locs, await _location_stock(db, [loc["_id"] for loc in locs]))
    return {"warehouse": {**view, "can_manage": Permission.WAREHOUSES_MANAGE in auth.permissions,
                          "events": [{"action": e["action"], "at": accounts.iso(e["created_at"]), "note": e.get("reason")} for e in events]}}


@router.post("/warehouses", status_code=201)
async def create_warehouse(body: WarehouseIn, request: Request, db: DbDep, auth: Warehouses) -> dict:
    now = datetime.now(UTC)
    doc = {**body.model_dump(), "is_demo": False, "created_at": now, "updated_at": now}
    try:
        doc["_id"] = (await db.warehouses.insert_one(doc)).inserted_id
    except DuplicateKeyError as exc:
        raise ApiError(409, "code_taken", "A warehouse with this code already exists.", fields={"code": "Already used."}) from exc
    await audit.record(db, "warehouse.created", request=request, actor=auth.user, target_type="warehouse", target_id=doc["_id"], code=body.code)
    return {"warehouse": _warehouse_view(doc, [], {})}


@router.put("/warehouses/{warehouse_id}")
async def update_warehouse(warehouse_id: str, body: WarehouseIn, request: Request, db: DbDep, auth: Warehouses) -> dict:
    oid = _oid(warehouse_id, "Warehouse")
    current = await db.warehouses.find_one({"_id": oid}, {"status": 1})
    if current is None:
        raise ApiError(404, "not_found", "Warehouse not found.")
    if body.status != current["status"]:
        raise ApiError(409, "use_status_action", "Use Deactivate or Reactivate to change the warehouse status (a reason is required).")
    try:
        w = await db.warehouses.find_one_and_update({"_id": oid}, {"$set": {**body.model_dump(), "updated_at": datetime.now(UTC)}},
                                                    return_document=ReturnDocument.AFTER)
    except DuplicateKeyError as exc:
        raise ApiError(409, "code_taken", "A warehouse with this code already exists.", fields={"code": "Already used."}) from exc
    if w is None:
        raise ApiError(404, "not_found", "Warehouse not found.")
    await audit.record(db, "warehouse.updated", request=request, actor=auth.user, target_type="warehouse", target_id=oid)
    return {"warehouse": _warehouse_view(w, [loc async for loc in db.locations.find({"warehouse_id": oid})], {})}


@router.post("/warehouses/{warehouse_id}/deactivate")
async def deactivate_warehouse(warehouse_id: str, body: ReasonIn, request: Request, db: DbDep, auth: Warehouses) -> dict:
    """Stops new receipts and transfers into the warehouse. Refused while it still holds stock; history is untouched."""
    oid = _oid(warehouse_id, "Warehouse")
    held = await _stock_held(db, oid)
    if held:
        raise ApiError(409, "stock_on_hand", f"This warehouse still holds {held} units. Transfer or write off its stock before deactivating it.")
    return await _set_warehouse_status(oid, "inactive", body.reason, request, db, auth)


@router.post("/warehouses/{warehouse_id}/reactivate")
async def reactivate_warehouse(warehouse_id: str, body: ReasonIn, request: Request, db: DbDep, auth: Warehouses) -> dict:
    return await _set_warehouse_status(_oid(warehouse_id, "Warehouse"), "active", body.reason, request, db, auth)


async def _set_warehouse_status(oid: ObjectId, status: str, reason: str, request: Request, db, auth: Auth) -> dict:
    w = await db.warehouses.find_one_and_update({"_id": oid, "status": {"$ne": status}},
                                                {"$set": {"status": status, "updated_at": datetime.now(UTC)}})
    if w is None:
        if await db.warehouses.count_documents({"_id": oid}) == 0:
            raise ApiError(404, "not_found", "Warehouse not found.")
        raise ApiError(409, "invalid_transition", "The warehouse already has this status.")
    await audit.record(db, "warehouse.deactivated" if status == "inactive" else "warehouse.reactivated", request=request, actor=auth.user,
                       target_type="warehouse", target_id=oid, reason=reason, before={"status": w["status"]}, after={"status": status})
    return await get_warehouse(str(oid), db, auth)


@router.post("/warehouses/{warehouse_id}/locations", status_code=201)
async def create_location(warehouse_id: str, body: LocationIn, request: Request, db: DbDep, auth: Warehouses) -> dict:
    w = await db.warehouses.find_one({"_id": _oid(warehouse_id, "Warehouse")})
    if w is None:
        raise ApiError(404, "not_found", "Warehouse not found.")
    now = datetime.now(UTC)
    doc = {**body.model_dump(), "warehouse_id": w["_id"], "is_demo": False, "created_at": now, "updated_at": now}
    try:
        doc["_id"] = (await db.locations.insert_one(doc)).inserted_id
    except DuplicateKeyError as exc:
        raise ApiError(409, "code_taken", "This warehouse already has a location with that code.", fields={"code": "Already used."}) from exc
    await audit.record(db, "location.created", request=request, actor=auth.user, target_type="location", target_id=doc["_id"], code=body.code)
    return {"location": {"id": str(doc["_id"]), "code": doc["code"], "type": doc["type"], "status": doc["status"]}}


@router.put("/locations/{location_id}")
async def update_location(location_id: str, body: LocationIn, request: Request, db: DbDep, auth: Warehouses) -> dict:
    oid = _oid(location_id, "Location")
    current = await db.locations.find_one({"_id": oid})
    if current is None:
        raise ApiError(404, "not_found", "Location not found.")
    if body.status == "inactive" or body.type != current["type"]:
        held = await db.batches.count_documents({"stock": {"$elemMatch": {"location_id": oid, "on_hand": {"$gt": 0}}}})
        if held:
            raise ApiError(409, "location_in_use", "Move the stock out of this location before changing its type or deactivating it.")
    try:
        await db.locations.update_one({"_id": oid}, {"$set": {**body.model_dump(), "updated_at": datetime.now(UTC)}})
    except DuplicateKeyError as exc:
        raise ApiError(409, "code_taken", "This warehouse already has a location with that code.") from exc
    await audit.record(db, "location.updated", request=request, actor=auth.user, target_type="location", target_id=oid)
    return {"ok": True}


# ---------------------------------------------------------------- batches


def batch_row(b: dict[str, Any], products: dict[ObjectId, dict[str, Any]]) -> dict[str, Any]:
    p = products.get(b["product_id"], {})
    managed = "on_hand" in b
    return {
        "id": str(b["_id"]), "batch_number": b["batch_number"], "product": {"id": str(b["product_id"]), "name": p.get("name"), "strength": p.get("strength")},
        "manufacturing_date": _d(b["manufacturing_date"]), "expiry_date": _d(b["expiry_date"]), "unit": b["unit"],
        "status": b["status"], "quality_status": b.get("quality_status"), "managed": managed,
        "received_quantity": b.get("received_quantity"), "on_hand": b.get("on_hand"), "reserved": b.get("reserved"),
        "available": b["quantity_available"], "dispatched": b.get("dispatched"), "expired": b["expiry_date"] <= today(),
        "days_to_expiry": (b["expiry_date"] - today()).days, "country_restrictions": b.get("country_restrictions", []),
        "is_demo": b.get("is_demo", False),
    }


@router.get("/batches")
async def list_batches(
    db: DbDep, auth: View,
    product_id: Annotated[str | None, Query(pattern="^[0-9a-f]{24}$")] = None,
    status: Annotated[BatchStatus | None, Query()] = None,
    quality: Annotated[QualityStatus | None, Query()] = None,
    expiring_within: Annotated[int | None, Query(ge=0, le=3650)] = None,
    q: Annotated[str | None, Query(max_length=60)] = None,
    in_stock: bool = False,
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> dict:
    query: dict[str, Any] = {}
    if product_id:
        query["product_id"] = ObjectId(product_id)
    if status:
        query["status"] = status.value
    if quality:
        query["quality_status"] = quality.value
    if expiring_within is not None:
        query["expiry_date"] = {"$lte": today() + timedelta(days=expiring_within)}
    if in_stock:
        query["on_hand"] = {"$gt": 0}
    if q and q.strip():
        pattern = re.compile(re.escape(q.strip()), re.IGNORECASE)
        pids = await db.products.distinct("_id", {"$or": [{"name": pattern}, {"generic_name": pattern}]})
        query["$or"] = [{"batch_number": pattern}, {"product_id": {"$in": pids}}]
    total = await db.batches.count_documents(query)
    rows = [b async for b in db.batches.find(query).sort([("expiry_date", 1), ("batch_number", 1)]).skip((page - 1) * page_size).limit(page_size)]
    products = {p["_id"]: p async for p in db.products.find({"_id": {"$in": list({b["product_id"] for b in rows})}}, {"name": 1, "strength": 1})}
    return {"items": [batch_row(b, products) for b in rows], "total": total, "page": page, "page_size": page_size}


@router.post("/batches", status_code=201)
async def create_batch(body: BatchCreateIn, request: Request, db: DbDep, auth: Manage) -> dict:
    product = await db.products.find_one({"_id": ObjectId(body.product_id)})
    if product is None or product["status"] == "archived":
        raise ApiError(422, "validation_error", "Choose an active product.", fields={"product_id": "Choose an active product."})
    manufacturer_id = ObjectId(body.manufacturer_id) if body.manufacturer_id else product["manufacturer_id"]
    if not await db.manufacturers.find_one({"_id": manufacturer_id, "status": {"$ne": "archived"}}, {"_id": 1}):
        raise ApiError(422, "validation_error", "Choose an active manufacturer.", fields={"manufacturer_id": "Unknown or archived manufacturer."})
    if body.expiry_date <= datetime.now(UTC).date():
        raise ApiError(422, "validation_error", "This batch has already expired.", fields={"expiry_date": "Already expired."})
    await inventory._location(db, ObjectId(body.location_id))  # checked before the batch exists, so a refusal leaves nothing behind
    batch = inventory.new_batch(
        product_id=product["_id"], manufacturer_id=manufacturer_id, batch_number=body.batch_number,
        manufacturing_date=as_datetime(body.manufacturing_date), expiry_date=as_datetime(body.expiry_date), unit=body.unit,
        storage_conditions=body.storage_conditions or product["storage"], packaging=body.packaging or product["packaging"],
        country_restrictions=body.country_restrictions, supplier_reference=body.supplier_reference,
        documents=[{"type": d, "availability": "on_request"} for d in product.get("documentation", [])],
    )
    try:
        batch["_id"] = (await db.batches.insert_one(batch)).inserted_id
    except DuplicateKeyError as exc:
        raise ApiError(409, "batch_exists", "This product already has a batch with that number. Receive more stock into it instead.",
                       fields={"batch_number": "Already exists for this product."}) from exc
    await audit.record(db, "batch.created", request=request, actor=auth.user, target_type="batch", target_id=batch["_id"], batch_number=body.batch_number)
    await inventory.receive(db, batch["_id"], ObjectId(body.location_id), body.quantity, actor=auth.user, note=body.note,
                            reference={"type": "receipt", "id": None, "label": body.supplier_reference})
    return await get_batch(str(batch["_id"]), db, auth)


@router.get("/batches/{batch_id}")
async def get_batch(batch_id: str, db: DbDep, auth: Auth = Depends(require_permission(Permission.INVENTORY_VIEW))) -> dict:
    b = await db.batches.find_one({"_id": _oid(batch_id, "Batch")})
    if b is None:
        raise ApiError(404, "not_found", "Batch not found.")
    product = await db.products.find_one({"_id": b["product_id"]}, {"name": 1, "strength": 1, "generic_name": 1, "slug": 1})
    manufacturer = await db.manufacturers.find_one({"_id": b.get("manufacturer_id") or (product or {}).get("manufacturer_id")}, {"name": 1})
    locs = await _locations(db, {s["location_id"] for s in b.get("stock", [])})
    movements = [m async for m in db.stock_movements.find({"batch_id": b["_id"]}).sort("seq", -1).limit(200)]
    reservations = [r async for r in db.stock_reservations.find({"batch_id": b["_id"], "status": "active"}).sort("created_at", 1)]
    orders_ = {o["_id"]: o["reference"] async for o in db.orders.find({"_id": {"$in": [r["order_id"] for r in reservations if r.get("order_id")]}}, {"reference": 1})}
    events = [e async for e in db.audit_logs.find({"target.type": "batch", "target.id": b["_id"]}).sort("created_at", -1).limit(50)]
    more_locs = await _locations(db, {m.get("to_location_id") for m in movements} | {m.get("location_id") for m in movements} - {None})
    names = await _names(db, {m.get("actor_id") for m in movements} | {(e.get("actor") or {}).get("id") for e in events})
    perms = auth.permissions
    actions = []
    if "on_hand" in b:
        if Permission.INVENTORY_MANAGE in perms:
            actions += ["receive", "transfer", "reserve"]
        if Permission.INVENTORY_ADJUST in perms:
            actions.append("adjust")
        if Permission.INVENTORY_RELEASE in perms:
            if b.get("quality_status") == QualityStatus.PENDING:
                actions.append("quality")
            actions.append("release")
    return {"batch": {
        **batch_row(b, {b["product_id"]: product or {}}),
        "product": {"id": str(b["product_id"]), "name": (product or {}).get("name"), "strength": (product or {}).get("strength"),
                    "generic_name": (product or {}).get("generic_name")},
        "manufacturer": {"id": str(manufacturer["_id"]), "name": manufacturer["name"]} if manufacturer else None,
        "storage_conditions": b["storage_conditions"], "packaging": b["packaging"], "quality_note": b.get("quality_note"),
        "supplier_reference": b.get("supplier_reference"), "received_at": accounts.iso(b.get("received_at")),
        "ledger_seq": b.get("ledger_seq"),
        "stock": [{"location_id": str(s["location_id"]), "location": _loc_label(locs.get(s["location_id"])),
                   "location_type": (locs.get(s["location_id"]) or {}).get("type"), "on_hand": s["on_hand"], "reserved": s["reserved"],
                   "available": s["available"]} for s in b.get("stock", [])],
        "reservations": [{"id": str(r["_id"]), "quantity": r["quantity"], "purpose": r["purpose"], "reference": r.get("reference"),
                          "order": {"id": str(r["order_id"]), "reference": orders_.get(r["order_id"])} if r.get("order_id") else None,
                          "location": _loc_label(locs.get(r["location_id"])), "created_at": accounts.iso(r["created_at"])} for r in reservations],
        "movements": [movement_view(m, more_locs, names) for m in movements],
        "events": [{"action": e["action"], "actor": names.get((e.get("actor") or {}).get("id")), "at": accounts.iso(e["created_at"]),
                    "note": (e.get("metadata") or {}).get("note")} for e in events],
        "discrepancies": [d["problems"] for d in await inventory.discrepancies(db, [b["_id"]])],
        "allowed_actions": actions,
    }}


def movement_view(m: dict[str, Any], locs: dict[ObjectId, dict[str, Any]], names: dict[ObjectId, str]) -> dict[str, Any]:
    ref = m.get("reference") or {}
    return {
        "id": str(m["_id"]), "seq": m["seq"], "type": m["type"], "quantity": m["quantity"], "delta_on_hand": m["delta_on_hand"],
        "delta_reserved": m["delta_reserved"], "balance_after": m["balance_after"], "location": _loc_label(locs.get(m.get("location_id"))),
        "to_location": _loc_label(locs.get(m.get("to_location_id"))), "reason": m.get("reason"), "note": m.get("note"),
        "reference": {"type": ref.get("type"), "id": str(ref["id"]) if ref.get("id") else None, "label": ref.get("label")} if ref else None,
        "actor": names.get(m.get("actor_id")), "created_at": accounts.iso(m["created_at"]),
    }


@router.post("/batches/{batch_id}/receive")
async def receive_stock(batch_id: str, body: ReceiveIn, request: Request, db: DbDep, auth: Manage) -> dict:
    oid = _oid(batch_id, "Batch")
    await inventory.receive(db, oid, ObjectId(body.location_id), body.quantity, actor=auth.user, note=body.note,
                            reference={"type": "receipt", "id": None, "label": body.supplier_reference})
    await audit.record(db, "stock.received", request=request, actor=auth.user, target_type="batch", target_id=oid,
                       quantity=body.quantity, location_id=body.location_id, supplier_reference=body.supplier_reference, note=body.note)
    return await get_batch(batch_id, db, auth)


@router.post("/batches/{batch_id}/transfer")
async def transfer_stock(batch_id: str, body: TransferIn, request: Request, db: DbDep, auth: Manage) -> dict:
    oid = _oid(batch_id, "Batch")
    await inventory.transfer(db, oid, ObjectId(body.from_location_id), ObjectId(body.to_location_id), body.quantity,
                             actor=auth.user, note=body.note)
    await audit.record(db, "stock.transferred", request=request, actor=auth.user, target_type="batch", target_id=oid,
                       quantity=body.quantity, from_location_id=body.from_location_id, to_location_id=body.to_location_id, note=body.note)
    return await get_batch(batch_id, db, auth)


@router.post("/batches/{batch_id}/adjust")
async def adjust_stock(batch_id: str, body: AdjustIn, request: Request, db: DbDep, auth: Adjust) -> dict:
    oid = _oid(batch_id, "Batch")
    # P6: the adjustment, its ledger entry and this audit event are stored together (app/inventory.py `_adjust_audited`).
    event = audit.build_event("stock.adjusted", request=request, actor=auth.user, target_type="batch", target_id=oid,
                              delta=body.delta, location_id=body.location_id, adjustment_reason=body.reason, note=body.note)
    await inventory.adjust(db, oid, ObjectId(body.location_id), body.delta, reason=body.reason, note=body.note, actor=auth.user, event=event)
    return await get_batch(batch_id, db, auth)


@router.post("/batches/{batch_id}/reservations", status_code=201)
async def reserve_stock(batch_id: str, body: ReserveIn, request: Request, db: DbDep, auth: Manage) -> dict:
    oid = _oid(batch_id, "Batch")
    await inventory.reserve(db, oid, ObjectId(body.location_id), body.quantity, purpose="manual", actor=auth.user,
                            reference=body.reference, note=body.note)
    await audit.record(db, "stock.reserved", request=request, actor=auth.user, target_type="batch", target_id=oid,
                       quantity=body.quantity, location_id=body.location_id, purpose="manual", note=body.note)
    return await get_batch(batch_id, db, auth)


@router.post("/reservations/{reservation_id}/release")
async def release_manual_reservation(reservation_id: str, request: Request, db: DbDep, auth: Manage) -> dict:
    res = await db.stock_reservations.find_one({"_id": _oid(reservation_id, "Reservation")})
    if res is None:
        raise ApiError(404, "not_found", "Reservation not found.")
    if res["purpose"] != "manual":
        raise ApiError(409, "order_reservation", "Order reservations are released by cancelling or rejecting the order.")
    await inventory.release_reservation(db, res["_id"], actor=auth.user, note="Released manually.")
    await audit.record(db, "stock.reservation_released", request=request, actor=auth.user, target_type="batch", target_id=res["batch_id"],
                       quantity=res["quantity"], reservation_id=str(res["_id"]))
    return await get_batch(str(res["batch_id"]), db, auth)


async def _status_change(db, request: Request, auth: Auth, b: dict[str, Any], set_fields: dict[str, Any], action: str, note: str,
                         guard: dict[str, Any]) -> None:
    result = await db.batches.update_one({"_id": b["_id"], **guard}, {"$set": {**set_fields, "updated_at": datetime.now(UTC)}})
    if result.matched_count == 0:
        raise ApiError(409, "invalid_transition", "This batch has changed. Reload it and try again.")
    await audit.record(db, action, request=request, actor=auth.user, target_type="batch", target_id=b["_id"], note=note,
                       **{f"{k}_from": b.get(k) for k in set_fields if k in {"status", "quality_status"}},
                       **{f"{k}_to": v for k, v in set_fields.items() if k in {"status", "quality_status"}})


# ---------------------------------------------------------------- P7: controlled correction of batch details

async def _names(db, ids: set) -> dict[ObjectId, str]:
    ids = {i for i in ids if i is not None}
    return {u["_id"]: u["full_name"] async for u in db.users.find({"_id": {"$in": list(ids)}}, {"full_name": 1})} if ids else {}


@router.get("/batches/{batch_id}/corrections")
async def list_batch_corrections(batch_id: str, db: DbDep, auth: View) -> dict:
    rows = [c async for c in db.batch_corrections.find({"batch_id": _oid(batch_id, "Batch")}).sort("created_at", -1)]
    names = await _names(db, {c["requested_by"] for c in rows} | {c.get("decided_by") for c in rows})
    return {"items": [batch_corrections.view(c, names) for c in rows], "me": str(auth.user["_id"]),
            "can_request": Permission.INVENTORY_MANAGE in auth.permissions, "can_decide": Permission.INVENTORY_RELEASE in auth.permissions}


@router.post("/batches/{batch_id}/corrections", status_code=201)
async def request_batch_correction(batch_id: str, body: BatchCorrectionIn, request: Request, db: DbDep, auth: Manage) -> dict:
    b = await db.batches.find_one({"_id": _oid(batch_id, "Batch")})
    if b is None:
        raise ApiError(404, "not_found", "Batch not found.")
    c = await batch_corrections.request(db, b, {"batch_number": body.batch_number, "manufacturing_date": body.manufacturing_date,
                                                "expiry_date": body.expiry_date}, reason=body.reason, actor=auth.user, req=request)
    return {"correction": batch_corrections.view(c, {auth.user["_id"]: auth.user["full_name"]})}


async def _correction(db, correction_id: str) -> dict[str, Any]:
    c = await db.batch_corrections.find_one({"_id": _oid(correction_id, "Correction")})
    if c is None:
        raise ApiError(404, "not_found", "Correction not found.")
    return c


@router.post("/batch-corrections/{correction_id}/decision")
async def decide_batch_correction(correction_id: str, body: DecisionNoteIn, request: Request, db: DbDep, auth: Release) -> dict:
    c = await batch_corrections.decide(db, await _correction(db, correction_id), approve=body.decision == "approve", note=body.note,
                                       actor=auth.user, req=request)
    return {"correction": batch_corrections.view(c, await _names(db, {c["requested_by"], c.get("decided_by")}))}


@router.post("/batch-corrections/{correction_id}/cancel")
async def cancel_batch_correction(correction_id: str, body: ReasonIn, request: Request, db: DbDep, auth: Manage) -> dict:
    c = await batch_corrections.cancel(db, await _correction(db, correction_id), reason=body.reason, actor=auth.user, req=request)
    return {"correction": batch_corrections.view(c, await _names(db, {c["requested_by"]}))}


@router.post("/batches/{batch_id}/quality")
async def quality_decision(batch_id: str, body: QualityIn, request: Request, db: DbDep, auth: Release) -> dict:
    b = await db.batches.find_one({"_id": _oid(batch_id, "Batch")})
    if b is None:
        raise ApiError(404, "not_found", "Batch not found.")
    if b.get("quality_status") != QualityStatus.PENDING:
        raise ApiError(409, "invalid_transition", "The quality decision for this batch has already been made.")
    fields: dict[str, Any] = {"quality_status": body.quality_status, "quality_note": body.note}
    if body.quality_status == QualityStatus.REJECTED:
        fields["status"] = BatchStatus.BLOCKED.value
    await _status_change(db, request, auth, b, fields, f"batch.quality_{body.quality_status}", body.note, {"quality_status": QualityStatus.PENDING.value})
    return await get_batch(batch_id, db, auth)


@router.post("/batches/{batch_id}/release")
async def release_decision(batch_id: str, body: ReleaseIn, request: Request, db: DbDep, auth: Release) -> dict:
    b = await db.batches.find_one({"_id": _oid(batch_id, "Batch")})
    if b is None:
        raise ApiError(404, "not_found", "Batch not found.")
    if body.status == b["status"]:
        raise ApiError(409, "invalid_transition", "The batch already has this status.")
    if body.status == BatchStatus.RELEASED:
        if b.get("quality_status", QualityStatus.APPROVED) != QualityStatus.APPROVED:
            raise ApiError(409, "quality_pending", "Only a batch that passed its quality review can be released.")
        if b["expiry_date"] <= today():
            raise ApiError(409, "expired", "An expired batch cannot be released.")
    if body.status in {BatchStatus.BLOCKED, BatchStatus.QUARANTINE} and b.get("reserved", 0) > 0:
        raise ApiError(409, "reserved_stock", "Release the batch's reservations (or cancel the orders) before blocking it.")
    await _status_change(db, request, auth, b, {"status": body.status}, f"batch.{body.status}", body.note, {"status": b["status"]})
    return await get_batch(batch_id, db, auth)


# ---------------------------------------------------------------- ledger, alerts, discrepancies


@router.get("/stock-movements")
async def list_movements(
    db: DbDep, auth: View,
    type: Annotated[str | None, Query(pattern="^(" + "|".join(MOVEMENT_TYPES) + ")$")] = None,  # noqa: A002
    product_id: Annotated[str | None, Query(pattern="^[0-9a-f]{24}$")] = None,
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict:
    query: dict[str, Any] = {}
    if type:
        query["type"] = type
    if product_id:
        query["product_id"] = ObjectId(product_id)
    total = await db.stock_movements.count_documents(query)
    rows = [m async for m in db.stock_movements.find(query).sort([("created_at", -1), ("_id", -1)]).skip((page - 1) * page_size).limit(page_size)]
    batches = {b["_id"]: b async for b in db.batches.find({"_id": {"$in": list({m["batch_id"] for m in rows})}}, {"batch_number": 1, "unit": 1})}
    products = {p["_id"]: p async for p in db.products.find({"_id": {"$in": list({m["product_id"] for m in rows})}}, {"name": 1, "strength": 1})}
    locs = await _locations(db, {m.get("location_id") for m in rows} | {m.get("to_location_id") for m in rows} - {None})
    names = await _names(db, {m.get("actor_id") for m in rows})
    items = []
    for m in rows:
        view = movement_view(m, locs, names)
        b, p = batches.get(m["batch_id"], {}), products.get(m["product_id"], {})
        view["batch"] = {"id": str(m["batch_id"]), "batch_number": b.get("batch_number"), "unit": b.get("unit")}
        view["product"] = {"name": p.get("name"), "strength": p.get("strength")}
        items.append(view)
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/inventory/alerts")
async def inventory_alerts(db: DbDep, auth: View) -> dict:
    found = await inventory.alerts(db)
    pids = {b["product_id"] for key in ("near_expiry", "expired", "quarantined", "unreleased") for b in found[key]}
    pids |= {d["product_id"] for d in found["discrepancies"]}
    products = {p["_id"]: p async for p in db.products.find({"_id": {"$in": list(pids)}}, {"name": 1, "strength": 1})}

    def rows(key: str) -> list[dict[str, Any]]:
        return [batch_row(b, products) for b in found[key]]

    return {
        "low_stock": [{**x, "product_id": str(x["product_id"])} for x in found["low_stock"]],
        "near_expiry": rows("near_expiry"), "expired": rows("expired"), "quarantined": rows("quarantined"), "unreleased": rows("unreleased"),
        "discrepancies": [{"batch_id": str(d["batch_id"]), "batch_number": d["batch_number"],
                           "product": (products.get(d["product_id"]) or {}).get("name"), "problems": d["problems"]} for d in found["discrepancies"]],
        "near_expiry_days": inventory.NEAR_EXPIRY_DAYS,
    }
