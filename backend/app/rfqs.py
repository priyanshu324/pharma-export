"""Requests for quotation: references, eligibility and inventory checks, views and notifications.

Buyer views are built from an explicit allow-list: internal notes, assignees,
inventory figures and staff identities never appear in them.
"""

from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from . import notifications
from .accounts import iso
from .catalogue import BATCH_FIELDS, Viewer, sellable_batch_query
from .db import RFQ_DOCUMENT_BUCKET
from .documents import list_files
from .domain import MARKETS, QUANTITY_UNITS, QuotationStatus, RfqStatus
from .security.rbac import STAFF_ROLES, Permission, permissions_for

RS = RfqStatus
QS = QuotationStatus


async def next_reference(db: AsyncDatabase, prefix: str) -> str:
    """Gap-tolerant yearly sequence, safe under concurrency: RFQ-2026-00042."""
    year = datetime.now(UTC).year
    counter = await db.counters.find_one_and_update(
        {"_id": f"{prefix.lower()}:{year}"}, {"$inc": {"seq": 1}}, upsert=True, return_document=ReturnDocument.AFTER
    )
    return f"{prefix}-{year}-{counter['seq']:05d}"


def org_market(org: dict[str, Any]) -> str:
    return org.get("country_other") or org["country"] if org["country"] == "Other" else org["country"]


def product_snapshot(p: dict[str, Any]) -> dict[str, Any]:
    return {"slug": p.get("slug"), "name": p["name"], "generic_name": p["generic_name"], "strength": p["strength"],
            "dosage_form": p["dosage_form"]}


def _date(value: datetime | None) -> str | None:
    return value.date().isoformat() if value else None


async def rfq_documents(db: AsyncDatabase, rfq_id: ObjectId) -> list[dict[str, Any]]:
    return await list_files(db, RFQ_DOCUMENT_BUCKET, {"metadata.rfq_id": rfq_id})


async def destination_batches(db: AsyncDatabase, destination: str, product_ids: list[ObjectId]) -> dict[ObjectId, list[dict[str, Any]]]:
    """Sellable batches per product for a destination market (released, in date, in stock, not restricted elsewhere)."""
    query = {**sellable_batch_query(Viewer(is_staff=False, market=destination)), "product_id": {"$in": product_ids}}
    found: dict[ObjectId, list[dict[str, Any]]] = {pid: [] for pid in product_ids}
    async for b in db.batches.find(query, BATCH_FIELDS).sort("expiry_date", 1):
        found[b["product_id"]].append(b)
    return found


def default_unit(batches: list[dict[str, Any]]) -> str:
    units = [b["unit"] for b in batches if b["unit"] in QUANTITY_UNITS]
    return max(set(units), key=units.count) if units else "packs"


def packaging_options(product: dict[str, Any], batches: list[dict[str, Any]]) -> list[str]:
    return list(dict.fromkeys([product["packaging"], *(b["packaging"] for b in batches)]))


# ---------------------------------------------------------------- buyer-facing status

def response_status(rfq: dict[str, Any], quotation: dict[str, Any] | None) -> str:
    """One label for "where is my request": combines the RFQ and its quotation as the buyer may see it."""
    status = rfq["status"]
    if status == RS.SUBMITTED:
        return "awaiting_review"
    if status == RS.UNDER_REVIEW:
        return "under_review"
    if status == RS.INFO_REQUESTED:
        return "information_requested"
    if status == RS.APPROVED:
        return "preparing_quotation"
    if status in {RS.REJECTED, RS.CANCELLED}:
        return str(status)
    if quotation is not None and quotation.get("published"):
        return f"quotation_{buyer_quotation_status(quotation)}"
    return "preparing_quotation"


def buyer_quotation_status(q: dict[str, Any]) -> str:
    """Drafts and approvals are internal; while a revision is prepared the buyer sees the quotation as in negotiation."""
    if q["status"] in {QS.DRAFT, QS.PENDING_APPROVAL}:
        return QS.NEGOTIATION.value
    return q["status"]


def message_view(m: dict[str, Any], *, names: dict[ObjectId, str] | None = None) -> dict[str, Any]:
    view = {"side": m["side"], "body": m["body"], "at": iso(m["at"])}
    if names is not None:
        view["author"] = names.get(m["author_id"])
    return view


BUYER_HISTORY = {RS.SUBMITTED, RS.UNDER_REVIEW, RS.INFO_REQUESTED, RS.APPROVED, RS.REJECTED, RS.QUOTED, RS.CLOSED, RS.CANCELLED}


def item_view(i: dict[str, Any]) -> dict[str, Any]:
    return {"product_id": str(i["product_id"]), "product": i["product"], "quantity": i["quantity"], "unit": i["unit"],
            "packaging": i["packaging"], "notes": i.get("notes")}


def rfq_summary(rfq: dict[str, Any], quotation: dict[str, Any] | None) -> dict[str, Any]:
    published = bool(quotation and quotation.get("published"))
    return {
        "id": str(rfq["_id"]),
        "reference": rfq["reference"],
        "status": rfq["status"],
        "response_status": response_status(rfq, quotation),
        "submitted_at": iso(rfq.get("submitted_at")),
        "updated_at": iso(rfq["updated_at"]),
        "destination_country": rfq["destination_country"],
        "item_count": rfq["item_count"],
        "items": [{"name": i["product"]["name"], "strength": i["product"]["strength"], "quantity": i["quantity"], "unit": i["unit"]}
                  for i in rfq["items"]],
        "quotation": {"id": str(quotation["_id"]), "reference": quotation["reference"],
                      "status": buyer_quotation_status(quotation)} if published else None,
    }


def rfq_buyer_detail(rfq: dict[str, Any], quotation: dict[str, Any] | None, docs: list[dict[str, Any]], *, can_manage: bool) -> dict[str, Any]:
    status = rfq["status"]
    actions: list[str] = []
    if can_manage:
        if status == RS.INFO_REQUESTED:
            actions.append("respond")
        if status in {RS.SUBMITTED, RS.UNDER_REVIEW, RS.INFO_REQUESTED, RS.APPROVED}:
            actions.append("cancel")
    return {
        **rfq_summary(rfq, quotation),
        "buyer_reference": rfq.get("buyer_reference"),
        "delivery_location": rfq["delivery_location"],
        "required_by": _date(rfq.get("required_by")),
        "preferred_incoterm": rfq.get("preferred_incoterm"),
        "delivery_requirements": rfq.get("delivery_requirements"),
        "items": [item_view(i) for i in rfq["items"]],
        "documents": docs,
        # Staff side shows as "our team"; individual staff are not named to buyers.
        "messages": [message_view(m) for m in rfq["messages"]],
        "history": [{"status": h["status"], "note": h.get("note") if h["status"] in {RS.INFO_REQUESTED, RS.REJECTED, RS.CANCELLED} else None,
                     "at": iso(h["at"])} for h in rfq["history"] if h["status"] in BUYER_HISTORY],
        "allowed_actions": actions,
    }


# ---------------------------------------------------------------- staff-side checks

async def rfq_checks(db: AsyncDatabase, rfq: dict[str, Any], org: dict[str, Any] | None) -> dict[str, Any]:
    """Eligibility and inventory, recomputed now (catalogue and stock change after submission)."""
    destination = rfq["destination_country"]
    product_ids = [i["product_id"] for i in rfq["items"]]
    products = {p["_id"]: p async for p in db.products.find({"_id": {"$in": product_ids}}, {"status": 1, "eligible_countries": 1, "name": 1})}
    batches = await destination_batches(db, destination, product_ids)
    buyer_country = org_market(org) if org else None
    items = []
    for item in rfq["items"]:
        product = products.get(item["product_id"])
        found = batches.get(item["product_id"], [])
        same_unit = [b for b in found if b["unit"] == item["unit"]]
        available = sum(b["quantity_available"] for b in same_unit)
        items.append({
            "product_id": str(item["product_id"]),
            "name": item["product"]["name"],
            "strength": item["product"]["strength"],
            "requested": item["quantity"],
            "unit": item["unit"],
            "product_active": bool(product and product["status"] == "active"),
            "eligible_for_destination": bool(product and destination in product.get("eligible_countries", [])),
            "eligible_countries": product.get("eligible_countries", []) if product else [],
            "inventory": {
                "available_same_unit": available,
                # None: stock is held in a different unit, so a person has to compare.
                "sufficient": (available >= item["quantity"]) if same_unit else (False if not found else None),
                "batches": [
                    {"id": str(b["_id"]), "batch_number": b["batch_number"], "expiry_date": _date(b["expiry_date"]),
                     "quantity_available": b["quantity_available"], "unit": b["unit"], "packaging": b["packaging"]}
                    for b in found
                ],
            },
        })
    verification = org["verification"]["status"] if org else None
    return {
        "buyer": {"verification_status": verification, "approved": verification == "approved"},
        "country": {
            "destination": destination,
            "buyer_country": buyer_country,
            "destination_is_export_market": destination in MARKETS,
            "matches_buyer_country": buyer_country == destination,
        },
        "items": items,
        "all_products_eligible": all(i["product_active"] and i["eligible_for_destination"] for i in items),
        "all_in_stock": all(i["inventory"]["sufficient"] is True for i in items),
    }


# ---------------------------------------------------------------- notifications

async def staff_with(db: AsyncDatabase, permission: Permission) -> list[ObjectId]:
    roles = [r for r in STAFF_ROLES if permission in permissions_for(r)]
    return [u["_id"] async for u in db.users.find({"role": {"$in": roles}, "status": "active"}, {"_id": 1})]


async def notify_staff(db: AsyncDatabase, user_ids: list[ObjectId | None], *, exclude: ObjectId | None = None, kind: str,
                       level: str, title: str, body: str, link: str) -> int:
    recipients = list(dict.fromkeys(u for u in user_ids if u is not None and u != exclude))
    return await notifications.notify_users(db, recipients, organization_id=None, kind=kind, level=level, title=title, body=body, link=link)
