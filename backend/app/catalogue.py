"""Private catalogue: who may see which products, manufacturers and batches.

Privacy is enforced twice: Mongo projections never load internal fields
(costs, supplier agreements, notes, allocations), and serializers return only
an explicit allow-list of fields.

Visibility rules for buyers (staff with `catalogue:view` see every active
product and every sellable batch):
- Products: active only. Every approved buyer may browse them and sees each
  product's market eligibility.
- Manufacturer: named only when its disclosure is "buyers".
- Batches: released, unexpired, quantity above zero, the product eligible for
  the buyer's market, and the batch not restricted to other markets.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase

from .accounts import iso
from .deps import Auth
from .domain import BatchStatus, ManufacturerDisclosure

PRODUCT_FIELDS = {
    "slug": 1, "name": 1, "generic_name": 1, "strength": 1, "dosage_form": 1, "therapeutic_category": 1,
    "category": 1, "description": 1, "packaging": 1, "storage": 1, "documentation": 1, "manufacturer_id": 1,
    "eligible_countries": 1, "is_demo": 1,
}
MANUFACTURER_FIELDS = {"name": 1, "country": 1, "disclosure": 1, "is_demo": 1}
BATCH_FIELDS = {
    "product_id": 1, "batch_number": 1, "manufacturing_date": 1, "expiry_date": 1, "quantity_available": 1,
    "unit": 1, "storage_conditions": 1, "packaging": 1, "documents": 1, "is_demo": 1,
}


@dataclass(frozen=True)
class Viewer:
    is_staff: bool
    market: str | None  # the buyer company's country; None for staff

    def eligible(self, product: dict[str, Any]) -> bool:
        return self.is_staff or (self.market is not None and self.market in product.get("eligible_countries", []))


async def viewer_for(db: AsyncDatabase, auth: Auth) -> Viewer:
    if auth.is_staff:
        return Viewer(is_staff=True, market=None)
    org = await db.organizations.find_one({"_id": auth.user.get("organization_id")}, {"country": 1, "country_other": 1})
    market = None
    if org is not None:
        market = org.get("country_other") if org["country"] == "Other" else org["country"]
    return Viewer(is_staff=False, market=market)


def today() -> datetime:
    now = datetime.now(UTC)
    return datetime(now.year, now.month, now.day, tzinfo=UTC)


def sellable_batch_query(viewer: Viewer) -> dict[str, Any]:
    query: dict[str, Any] = {
        "status": BatchStatus.RELEASED.value,
        "expiry_date": {"$gt": today()},
        "quantity_available": {"$gt": 0},
    }
    if not viewer.is_staff:
        query["$or"] = [{"country_restrictions": {"$size": 0}}, {"country_restrictions": viewer.market}]
    return query


async def disclosed_manufacturers(db: AsyncDatabase, viewer: Viewer) -> dict[ObjectId, dict[str, Any]]:
    query = {} if viewer.is_staff else {"disclosure": ManufacturerDisclosure.BUYERS.value}
    return {m["_id"]: m async for m in db.manufacturers.find(query, MANUFACTURER_FIELDS)}


async def products_with_stock(db: AsyncDatabase, viewer: Viewer, product_ids: list[ObjectId] | None = None) -> set[ObjectId]:
    query = sellable_batch_query(viewer)
    if product_ids is not None:
        query["product_id"] = {"$in": product_ids}
    return set(await db.batches.distinct("product_id", query))


def _date(value: datetime | None) -> str | None:
    return value.date().isoformat() if value else None


def product_summary(
    p: dict[str, Any], viewer: Viewer, manufacturers: dict[ObjectId, dict[str, Any]], in_stock: set[ObjectId]
) -> dict[str, Any]:
    manufacturer = manufacturers.get(p["manufacturer_id"])
    eligible = viewer.eligible(p)
    return {
        "id": str(p["_id"]),
        "slug": p["slug"],
        "name": p["name"],
        "generic_name": p["generic_name"],
        "strength": p["strength"],
        "dosage_form": p["dosage_form"],
        "category": p["category"],
        "therapeutic_category": p["therapeutic_category"],
        "manufacturer": (
            {"id": str(manufacturer["_id"]), "name": manufacturer["name"], "country": manufacturer["country"]}
            if manufacturer
            else None
        ),
        "eligible_countries": p["eligible_countries"],
        "eligible_for_you": None if viewer.is_staff else eligible,
        # A yes/no signal only; quantities are shown per batch to authorized viewers.
        "batches_available": eligible and p["_id"] in in_stock,
        "is_demo": p["is_demo"],
    }


def product_detail(
    p: dict[str, Any], viewer: Viewer, manufacturers: dict[ObjectId, dict[str, Any]], batches: list[dict[str, Any]]
) -> dict[str, Any]:
    eligible = viewer.eligible(p)
    return {
        **product_summary(p, viewer, manufacturers, {p["_id"]} if batches else set()),
        "description": p["description"],
        "packaging": p["packaging"],
        "storage": p["storage"],
        "documentation": p["documentation"],
        "batch_access": "granted" if eligible else "not_eligible",
        "batches": [batch_summary(b) for b in batches] if eligible else [],
    }


def batch_summary(b: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(b["_id"]),
        "batch_number": b["batch_number"],
        "manufacturing_date": _date(b["manufacturing_date"]),
        "expiry_date": _date(b["expiry_date"]),
        "quantity_available": b["quantity_available"],
        "unit": b["unit"],
    }


def batch_detail(b: dict[str, Any], p: dict[str, Any]) -> dict[str, Any]:
    return {
        **batch_summary(b),
        "shelf_life_remaining_days": max(0, (b["expiry_date"] - today()).days),
        "storage_conditions": b["storage_conditions"],
        "packaging": b["packaging"],
        "documents": [{"type": d["type"], "availability": d["availability"]} for d in b["documents"]],
        "is_demo": b["is_demo"],
        "product": {
            "id": str(p["_id"]),
            "name": p["name"],
            "generic_name": p["generic_name"],
            "strength": p["strength"],
            "dosage_form": p["dosage_form"],
        },
        "checked_at": iso(datetime.now(UTC)),
    }
