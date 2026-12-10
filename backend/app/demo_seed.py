"""Demonstration catalogue and inventory for development and review. Refuses to run in production.

Products come from `demo_catalogue.json`, exported from the website's demonstration data
(lib/products.ts). Manufacturers, warehouses, batches, quantities and market eligibility are
invented placeholders, flagged `is_demo: true`, and the portal labels them as demonstration data.
Replace them with verified records.

Re-running keeps product and manufacturer ids (so existing RFQs and quotations stay valid) and
rebuilds the demonstration warehouse, batches, ledger and manual reservations. All stock arrives
through recorded receipts in the inventory ledger, exactly as real stock would.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from . import inventory

SEED_FILE = Path(__file__).with_name("demo_catalogue.json")

UNITS = {"Oral liquid": "bottles", "Injection": "packs"}


def _midnight(days_from_today: int) -> datetime:
    now = datetime.now(UTC)
    return datetime(now.year, now.month, now.day, tzinfo=UTC) + timedelta(days=days_from_today)


def _eligibility(index: int) -> list[str]:
    if index % 4 == 3:
        return ["Nepal"]
    if index % 5 == 4:
        return ["Kenya"]
    return ["Nepal", "Kenya"]


async def _upsert(db: AsyncDatabase, collection: str, key: dict[str, Any], fields: dict[str, Any], now: datetime) -> dict[str, Any]:
    return await db[collection].find_one_and_update(
        key, {"$set": {**fields, "updated_at": now}, "$setOnInsert": {"created_at": now}}, upsert=True, return_document=ReturnDocument.AFTER
    )


async def seed_demo_catalogue(db: AsyncDatabase, *, environment: str) -> dict[str, int]:
    if environment == "production":
        raise RuntimeError("The demonstration catalogue must not be loaded in production.")
    demo_batches = await db.batches.distinct("_id", {"is_demo": True})
    held = await db.stock_reservations.count_documents({"batch_id": {"$in": demo_batches}, "purpose": "order", "status": "active"})
    if held:
        raise RuntimeError("Sales orders hold reservations on demonstration stock. Cancel or ship them before rebuilding it.")
    await db.stock_movements.delete_many({"batch_id": {"$in": demo_batches}})
    await db.stock_reservations.delete_many({"batch_id": {"$in": demo_batches}})
    await db.batch_allocations.delete_many({"batch_id": {"$in": demo_batches}})
    await db.batches.delete_many({"is_demo": True})
    demo_warehouses = await db.warehouses.distinct("_id", {"is_demo": True})
    await db.locations.delete_many({"warehouse_id": {"$in": demo_warehouses}})
    await db.warehouses.delete_many({"is_demo": True})

    now = datetime.now(UTC)
    mfr: dict[str, dict[str, Any]] = {}
    for key, name, disclosure in (("A", "Demonstration Manufacturer A", "buyers"), ("B", "Demonstration Manufacturer B", "on_request")):
        mfr[key] = await _upsert(db, "manufacturers", {"name": name, "is_demo": True}, {
            "country": "India", "disclosure": disclosure, "status": "active", "is_demo": True,
            "verification": {"status": "unverified", "note": "Demonstration record.", "by": None, "at": None},
            "contact": None, "permissions": [], "internal_agreement_ref": f"DEMO-INTERNAL-AGREEMENT-{key}",
            "internal_notes": "Demonstration record.",
        }, now)

    warehouse = {"code": "DEMO-WH", "name": "Demonstration warehouse", "country": "India", "address": None, "licence_reference": None,
                 "status": "active", "is_demo": True, "created_at": now, "updated_at": now}
    warehouse["_id"] = (await db.warehouses.insert_one(warehouse)).inserted_id
    locations = {}
    for code, kind, temp in (("A-01", "ambient", "15-25 C"), ("A-02", "ambient", "15-25 C"), ("C-01", "cold_chain", "2-8 C"),
                             ("Q-01", "quarantine", None), ("D-01", "dispatch", None)):
        doc = {"warehouse_id": warehouse["_id"], "code": code, "type": kind, "description": "Demonstration location",
               "temperature_range": temp, "status": "active", "is_demo": True, "created_at": now, "updated_at": now}
        locations[code] = (await db.locations.insert_one(doc)).inserted_id

    source = json.loads(SEED_FILE.read_text(encoding="utf-8"))["products"]
    batch_count = 0
    for i, p in enumerate(source):
        manufacturer = mfr["B"] if i % 3 == 2 else mfr["A"]
        product = await _upsert(db, "products", {"slug": p["slug"]}, {
            **p, "manufacturer_id": manufacturer["_id"], "eligible_countries": _eligibility(i), "status": "active", "is_demo": True,
            "reorder_level": 300 if i % 4 == 1 else None,
            "internal_reference_cost": {"currency": "USD", "amount": 1.0 + i, "note": "demonstration value"},
            "internal_notes": "Demonstration record.",
        }, now)
        unit = UNITS.get(p["dosage_form"], "cartons")
        store = locations["C-01"] if p["dosage_form"] == "Injection" else locations["A-01"]
        docs = [{"type": d, "availability": "available" if d == "coa" else "on_request"} for d in p["documentation"]]

        async def batch(suffix: str, qty: int, *, location=store, released: bool = True, **overrides: Any) -> dict[str, Any]:
            nonlocal batch_count
            fields = dict(
                product_id=product["_id"], manufacturer_id=manufacturer["_id"], batch_number=f"DEMO-{i + 1:02d}{suffix}",
                manufacturing_date=_midnight(-120), expiry_date=_midnight(600), unit=unit, storage_conditions=p["storage"],
                packaging=p["packaging"], documents=docs, is_demo=True, supplier_reference="DEMO-RECEIPT",
                internal_purchase_cost={"currency": "USD", "amount": 0.5 + i}, internal_supplier_agreement_ref="DEMO-INTERNAL-SUPPLY",
                internal_notes="Demonstration record.",
            )
            doc = inventory.new_batch(**{**fields, **overrides})
            doc["_id"] = (await db.batches.insert_one(doc)).inserted_id
            await inventory.receive(db, doc["_id"], location, qty, actor=None, note="Demonstration receipt.",
                                    reference={"type": "receipt", "id": None, "label": "DEMO-RECEIPT"})
            if released:
                await db.batches.update_one({"_id": doc["_id"]}, {"$set": {"quality_status": "approved", "status": "released"}})
            batch_count += 1
            return doc

        main = await batch("A", 450 + 37 * i)
        # Another company's hold on part of the main batch (internal only; buyers see the reduced availability).
        await inventory.reserve(db, main["_id"], store, 50, purpose="manual", actor=None, reference="Demonstration hold")
        if i % 2 == 0:
            market = "Nepal" if i % 4 == 0 else "Kenya"
            await batch("B", 120, expiry_date=_midnight(300 if i % 4 else 150), country_restrictions=[market])
        if i % 3 == 0:
            await batch("Q", 200, location=locations["Q-01"], released=False)
        if i == 1:
            await batch("X", 30, manufacturing_date=_midnight(-800), expiry_date=_midnight(-10))
        if i == 5:
            depleted = await batch("D", 40)
            await inventory.adjust(db, depleted["_id"], store, -40, reason="count_correction", note="Demonstration: sold out.", actor=None)

    return {"manufacturers": 2, "products": len(source), "warehouses": 1, "locations": len(locations), "batches": batch_count}
