"""Private buyer portal: dashboard, notifications, catalogue, products and batches.

Every route requires `catalogue:view` through `require_catalogue_access`, which
for buyers also demands an approved company and a confirmed email. All buyer
data is scoped to the company in the session, never to an id in the URL.
"""

import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from bson import ObjectId
from fastapi import APIRouter, Depends, Query

from .. import ratelimit
from ..accounts import iso
from ..catalogue import (
    BATCH_FIELDS,
    PRODUCT_FIELDS,
    batch_detail,
    disclosed_manufacturers,
    product_detail,
    product_summary,
    products_with_stock,
    sellable_batch_query,
    viewer_for,
)
from ..deps import Auth, DbDep, csrf_protect, require_catalogue_access
from ..domain import (
    DOSAGE_FORMS,
    THERAPEUTIC_CATEGORIES,
    ACTIVE_ORDER_STATUSES,
    OPEN_SHIPMENT_STATUSES,
    OPEN_QUOTATION_STATUSES,
    MARKETS,
    PENDING_RFQ_STATUSES,
    PRODUCT_CATEGORIES,
)
from ..errors import ApiError
from ..notifications import view as notification_view
from ..quotations import expire_due
from ..rfqs import buyer_quotation_status, response_status

router = APIRouter(prefix="/api/portal", tags=["portal"], dependencies=[Depends(csrf_protect)])

PortalAuth = Annotated[Auth, Depends(require_catalogue_access)]

NOT_FOUND_PRODUCT = "Product not found."
NOT_FOUND_BATCH = "This batch is not available to your account."


async def _throttle(db, auth: Auth) -> None:
    # Generous for people; slows down bulk scraping of the private catalogue.
    await ratelimit.enforce(db, "portal-read", str(auth.user["_id"]), limit=600, window_seconds=600)


def _oid(value: str, message: str) -> ObjectId:
    if not ObjectId.is_valid(value):
        raise ApiError(404, "not_found", message)
    return ObjectId(value)


def _date(value: datetime | None) -> str | None:
    return value.date().isoformat() if value else None


def _strength_key(value: str) -> tuple[float, str]:
    match = re.match(r"\s*([\d.]+)", value)
    return (float(match.group(1)) if match else float("inf"), value)


# ---------------------------------------------------------------- dashboard


@router.get("/dashboard")
async def dashboard(db: DbDep, auth: PortalAuth) -> dict:
    if auth.is_staff:
        raise ApiError(403, "buyer_only", "The buyer dashboard is only available to buyer accounts.")
    org_id = auth.user["organization_id"]
    await expire_due(db)
    org = await db.organizations.find_one({"_id": org_id}, {"legal_name": 1, "verification": 1})
    viewer = await viewer_for(db, auth)
    now = datetime.now(UTC)
    scope = {"organization_id": org_id}

    async def recent(collection: str, query: dict[str, Any], fields: dict[str, int]) -> list[dict[str, Any]]:
        cursor = db[collection].find({**scope, **query}, fields).sort([("updated_at", -1), ("_id", -1)]).limit(5)
        return [d async for d in cursor]

    rfq_query = {"status": {"$in": list(PENDING_RFQ_STATUSES)}}
    order_query = {"status": {"$in": list(ACTIVE_ORDER_STATUSES)}}
    rfqs = await recent("rfqs", rfq_query, {"reference": 1, "status": 1, "item_count": 1, "submitted_at": 1, "updated_at": 1})
    # Only quotations that have been sent: drafts and internal approvals never reach the buyer.
    published = {"published": {"$ne": None}}
    quotations = await recent("quotations", published, {"reference": 1, "status": 1, "valid_until": 1, "updated_at": 1, "published.revision": 1})
    orders = await recent("orders", order_query, {"reference": 1, "status": 1, "updated_at": 1})
    shipments = await recent("shipments", {"status": {"$ne": "cancelled"}}, {"reference": 1, "status": 1, "last_event": 1, "eta": 1, "updated_at": 1})
    notes = [n async for n in db.notifications.find({"user_id": auth.user["_id"]}).sort("created_at", -1).limit(5)]

    eligible_ids = await db.products.distinct("_id", {"status": "active", "eligible_countries": viewer.market})
    with_stock = await products_with_stock(db, viewer, eligible_ids)

    return {
        "organization": {
            "legal_name": org["legal_name"],
            "market": viewer.market,
            "verification_status": org["verification"]["status"],
            "approved_at": iso(org["verification"].get("decided_at")),
        },
        "counts": {
            "pending_rfqs": await db.rfqs.count_documents({**scope, **rfq_query}),
            "open_quotations": await db.quotations.count_documents(
                {**scope, "status": {"$in": list(OPEN_QUOTATION_STATUSES)}, "valid_until": {"$gte": now}}
            ),
            "active_orders": await db.orders.count_documents({**scope, **order_query}),
            "shipments_in_progress": await db.shipments.count_documents({**scope, "status": {"$in": list(OPEN_SHIPMENT_STATUSES)}}),
            "unread_notifications": await db.notifications.count_documents({"user_id": auth.user["_id"], "read_at": None}),
            "eligible_products": len(eligible_ids),
            "products_with_batches": len(with_stock),
        },
        "pending_rfqs": [
            {"id": str(r["_id"]), "reference": r["reference"], "status": r["status"], "response_status": response_status(r, None),
             "item_count": r["item_count"],
             "submitted_at": iso(r.get("submitted_at")), "updated_at": iso(r["updated_at"])}
            for r in rfqs
        ],
        "recent_quotations": [
            {"id": str(q["_id"]), "reference": q["reference"], "status": buyer_quotation_status(q),
             "revision": q["published"]["revision"], "valid_until": _date(q.get("valid_until")), "updated_at": iso(q["updated_at"])}
            for q in quotations
        ],
        "active_orders": [
            {"id": str(o["_id"]), "reference": o["reference"], "status": o["status"], "updated_at": iso(o["updated_at"])}
            for o in orders
        ],
        "shipment_updates": [
            {
                "id": str(s["_id"]),
                "reference": s["reference"],
                "status": s["status"],
                "eta": _date(s.get("eta")),
                "last_event": (
                    {"description": s["last_event"]["description"], "location": s["last_event"].get("location"),
                     "at": iso(s["last_event"]["at"])}
                    if s.get("last_event")
                    else None
                ),
                "updated_at": iso(s["updated_at"]),
            }
            for s in shipments
        ],
        "notifications": [notification_view(n) for n in notes],
    }


# ---------------------------------------------------------------- notifications


@router.get("/notifications")
async def list_notifications(
    db: DbDep,
    auth: PortalAuth,
    unread_only: bool = False,
    page: Annotated[int, Query(ge=1, le=500)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
) -> dict:
    query: dict[str, Any] = {"user_id": auth.user["_id"]}
    if unread_only:
        query["read_at"] = None
    total = await db.notifications.count_documents(query)
    cursor = db.notifications.find(query).sort("created_at", -1).skip((page - 1) * page_size).limit(page_size)
    return {
        "items": [notification_view(n) async for n in cursor],
        "total": total,
        "unread": await db.notifications.count_documents({"user_id": auth.user["_id"], "read_at": None}),
        "page": page,
        "page_size": page_size,
    }


@router.post("/notifications/read-all")
async def read_all_notifications(db: DbDep, auth: PortalAuth) -> dict:
    result = await db.notifications.update_many(
        {"user_id": auth.user["_id"], "read_at": None}, {"$set": {"read_at": datetime.now(UTC)}}
    )
    return {"updated": result.modified_count}


@router.post("/notifications/{notification_id}/read")
async def read_notification(notification_id: str, db: DbDep, auth: PortalAuth) -> dict:
    oid = _oid(notification_id, "Notification not found.")
    note = await db.notifications.find_one({"_id": oid, "user_id": auth.user["_id"]})
    if note is None:
        raise ApiError(404, "not_found", "Notification not found.")
    if note.get("read_at") is None:
        note["read_at"] = datetime.now(UTC)
        await db.notifications.update_one({"_id": oid}, {"$set": {"read_at": note["read_at"]}})
    return {"notification": notification_view(note)}


# ---------------------------------------------------------------- catalogue


@router.get("/catalogue/facets")
async def catalogue_facets(db: DbDep, auth: PortalAuth) -> dict:
    await _throttle(db, auth)
    viewer = await viewer_for(db, auth)
    active = {"status": "active"}
    manufacturers = await disclosed_manufacturers(db, viewer)
    used_manufacturers = set(await db.products.distinct("manufacturer_id", active))
    present = {
        field: set(await db.products.distinct(field, active)) for field in ("category", "therapeutic_category", "dosage_form")
    }
    # Managed order (catalogue_terms), falling back to the built-in vocabulary order.
    terms = {kind: [t["value"] async for t in db.catalogue_terms.find({"kind": kind}).sort([("order", 1), ("value", 1)])]
             or list(builtin) for kind, builtin in (("dosage_form", DOSAGE_FORMS), ("therapeutic_category", THERAPEUTIC_CATEGORIES))}
    return {
        "categories": [c for c in PRODUCT_CATEGORIES if c in present["category"]],
        # Managed order first; any value in use but missing from the managed list is still offered.
        "therapeutic_categories": [t for t in terms["therapeutic_category"] if t in present["therapeutic_category"]]
        + sorted(present["therapeutic_category"] - set(terms["therapeutic_category"])),
        "dosage_forms": [d for d in terms["dosage_form"] if d in present["dosage_form"]]
        + sorted(present["dosage_form"] - set(terms["dosage_form"])),
        "strengths": sorted(await db.products.distinct("strength", active), key=_strength_key),
        "manufacturers": sorted(
            ({"id": str(m["_id"]), "name": m["name"]} for m in manufacturers.values() if m["_id"] in used_manufacturers),
            key=lambda m: m["name"],
        ),
        "countries": list(MARKETS),
        "your_market": viewer.market,
    }


@router.get("/products")
async def list_products(
    db: DbDep,
    auth: PortalAuth,
    q: Annotated[str | None, Query(max_length=80)] = None,
    category: Annotated[Literal[PRODUCT_CATEGORIES] | None, Query()] = None,  # type: ignore[valid-type]
    # Managed vocabularies (catalogue_terms): matched exactly, so unknown values simply find nothing.
    therapeutic_category: Annotated[str | None, Query(max_length=80)] = None,
    dosage_form: Annotated[str | None, Query(max_length=80)] = None,
    strength: Annotated[str | None, Query(max_length=60)] = None,
    manufacturer: Annotated[str | None, Query(max_length=24)] = None,
    country: Annotated[Literal[MARKETS] | None, Query()] = None,  # type: ignore[valid-type]
    available: bool = False,
    page: Annotated[int, Query(ge=1, le=500)] = 1,
    page_size: Annotated[int, Query(ge=1, le=48)] = 12,
) -> dict:
    await _throttle(db, auth)
    viewer = await viewer_for(db, auth)
    manufacturers = await disclosed_manufacturers(db, viewer)
    conditions: list[dict[str, Any]] = [{"status": "active"}]
    empty = False

    if q and q.strip():
        pattern = re.compile(re.escape(q.strip()), re.IGNORECASE)
        conditions.append({"$or": [{"name": pattern}, {"generic_name": pattern}]})
    for field, value in (
        ("category", category),
        ("therapeutic_category", therapeutic_category),
        ("dosage_form", dosage_form),
        ("strength", strength.strip() if strength else None),
    ):
        if value:
            conditions.append({field: value})
    if manufacturer:
        # Filtering by a manufacturer the viewer may not see returns nothing (and reveals nothing).
        oid = ObjectId(manufacturer) if ObjectId.is_valid(manufacturer) else None
        if oid is None or oid not in manufacturers:
            empty = True
        else:
            conditions.append({"manufacturer_id": oid})
    if country:
        conditions.append({"eligible_countries": country})
    if available:
        if not viewer.is_staff:
            conditions.append({"eligible_countries": viewer.market})
        conditions.append({"_id": {"$in": list(await products_with_stock(db, viewer))}})

    query = {"$and": conditions}
    total = 0 if empty else await db.products.count_documents(query)
    docs: list[dict[str, Any]] = []
    if total:
        cursor = (
            db.products.find(query, PRODUCT_FIELDS)
            .sort([("name", 1), ("strength", 1), ("_id", 1)])
            .skip((page - 1) * page_size)
            .limit(page_size)
        )
        docs = [d async for d in cursor]
    in_stock = await products_with_stock(db, viewer, [d["_id"] for d in docs]) if docs else set()
    return {
        "items": [product_summary(d, viewer, manufacturers, in_stock) for d in docs],
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, -(-total // page_size)),
        "your_market": viewer.market,
    }


@router.get("/products/{product_id}")
async def get_product(product_id: str, db: DbDep, auth: PortalAuth) -> dict:
    await _throttle(db, auth)
    oid = _oid(product_id, NOT_FOUND_PRODUCT)
    product = await db.products.find_one({"_id": oid, "status": "active"}, PRODUCT_FIELDS)
    if product is None:
        raise ApiError(404, "not_found", NOT_FOUND_PRODUCT)
    viewer = await viewer_for(db, auth)
    batches: list[dict[str, Any]] = []
    if viewer.eligible(product):
        cursor = db.batches.find({**sellable_batch_query(viewer), "product_id": oid}, BATCH_FIELDS).sort("expiry_date", 1)
        batches = [b async for b in cursor]
    manufacturers = await disclosed_manufacturers(db, viewer)
    return {"product": product_detail(product, viewer, manufacturers, batches), "your_market": viewer.market}


@router.get("/batches/{batch_id}")
async def get_batch(batch_id: str, db: DbDep, auth: PortalAuth) -> dict:
    await _throttle(db, auth)
    oid = _oid(batch_id, NOT_FOUND_BATCH)
    viewer = await viewer_for(db, auth)
    # Unknown, unreleased, expired, sold-out and other-market batches all look the same: not found.
    batch = await db.batches.find_one({**sellable_batch_query(viewer), "_id": oid}, BATCH_FIELDS)
    product = await db.products.find_one({"_id": batch["product_id"], "status": "active"}, PRODUCT_FIELDS) if batch else None
    if batch is None or product is None or not viewer.eligible(product):
        raise ApiError(404, "not_found", NOT_FOUND_BATCH)
    return {"batch": batch_detail(batch, product)}
