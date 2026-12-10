"""Inventory: receiving, transfers, adjustments, reservations, dispatch, FEFO allocation and the ledger.

How quantities stay correct
---------------------------
* Each batch document holds its per-location stock (`stock[]`) and the batch totals
  (`on_hand`, `reserved`, `quantity_available`, `received_quantity`, `dispatched`).
* Every quantity change is ONE conditional update of that document, which MongoDB applies
  atomically. The filter carries the guard ("this location still has 40 available"), so two
  concurrent reservations can never both take the last units: the second simply does not match.
* The same update increments `ledger_seq`; the movement is then written to `stock_movements`
  with that sequence number (unique per batch). Nothing ever sets a quantity directly.
* Operations over several batches (an order's allocations) reserve one batch at a time and, if a
  later one fails, release the earlier ones with recorded `reservation_release` movements.
* The deployment database may be a standalone MongoDB without multi-document transactions. A crash
  between the batch update and the ledger insert leaves the batch one sequence number ahead of its
  ledger; `discrepancies()` detects exactly that, as well as totals that do not match the
  per-location stock or the active reservations.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from .catalogue import Viewer, sellable_batch_query, today
from .domain import ALLOCATABLE_LOCATION_TYPES, BatchStatus, QualityStatus
from .errors import ApiError

NEAR_EXPIRY_DAYS = 180
log = logging.getLogger("app.inventory")


def _actor(actor: dict[str, Any] | None) -> ObjectId | None:
    return actor["_id"] if actor else None


def balances(batch: dict[str, Any]) -> dict[str, int]:
    return {"on_hand": batch["on_hand"], "reserved": batch["reserved"], "available": batch["quantity_available"]}


async def _apply(
    db: AsyncDatabase,
    batch_id: ObjectId,
    *,
    guard: dict[str, Any],
    inc: dict[str, int],
    movement: dict[str, Any],
    actor: dict[str, Any] | None,
    array_filters: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Apply one quantity change atomically and write its ledger entry. Returns the movement, or None if the guard failed."""
    movement_id = ObjectId()
    now = datetime.now(UTC)
    after = await db.batches.find_one_and_update(
        {"_id": batch_id, "on_hand": {"$exists": True}, **guard},
        {"$inc": {**inc, "ledger_seq": 1}, "$set": {"last_movement_id": movement_id, "updated_at": now}},
        array_filters=array_filters,
        return_document=ReturnDocument.AFTER,
    )
    if after is None:
        return None
    entry = {
        "_id": movement_id,
        "batch_id": batch_id,
        "product_id": after["product_id"],
        "seq": after["ledger_seq"],
        "location_id": None,
        "to_location_id": None,
        "reason": None,
        "note": None,
        "reference": None,
        **movement,
        "balance_after": balances(after),
        "actor_id": _actor(actor),
        "is_demo": after.get("is_demo", False),
        "created_at": now,
    }
    await db.stock_movements.insert_one(entry)
    return entry


async def _location(db: AsyncDatabase, location_id: ObjectId, *, allocatable: bool = False) -> dict[str, Any]:
    loc = await db.locations.find_one({"_id": location_id, "status": "active"})
    # A location in a deactivated warehouse is unusable too (deactivation is refused while the warehouse holds stock).
    if loc is not None and not await db.warehouses.count_documents({"_id": loc["warehouse_id"], "status": "active"}):
        loc = None
    if loc is None:
        raise ApiError(422, "validation_error", "Choose an active storage location.", fields={"location_id": "Choose an active storage location."})
    if allocatable and loc["type"] not in ALLOCATABLE_LOCATION_TYPES:
        raise ApiError(409, "location_not_allocatable", "Stock in quarantine or dispatch locations cannot be reserved.")
    return loc


async def _batch(db: AsyncDatabase, batch_id: ObjectId) -> dict[str, Any]:
    batch = await db.batches.find_one({"_id": batch_id})
    if batch is None:
        raise ApiError(404, "not_found", "Batch not found.")
    if "on_hand" not in batch:
        raise ApiError(409, "batch_not_managed", "This batch predates the inventory ledger. Its stock must be received into a location first.")
    return batch


async def _ensure_slot(db: AsyncDatabase, batch_id: ObjectId, loc: dict[str, Any]) -> None:
    """Add an empty stock entry for a location (idempotent; not a quantity change)."""
    await db.batches.update_one(
        {"_id": batch_id, "stock.location_id": {"$ne": loc["_id"]}},
        {"$push": {"stock": {"location_id": loc["_id"], "warehouse_id": loc["warehouse_id"], "on_hand": 0, "reserved": 0, "available": 0}}},
    )


def _need_positive(quantity: int) -> None:
    if quantity < 1:
        raise ApiError(422, "validation_error", "Enter a quantity of at least 1.", fields={"quantity": "Enter a quantity of at least 1."})


def _short(message: str) -> ApiError:
    return ApiError(409, "insufficient_stock", message)


# ---------------------------------------------------------------- batch creation and quantity movements


def new_batch(**fields: Any) -> dict[str, Any]:
    """A ledger-managed batch with no stock yet. Stock only ever arrives through `receive`."""
    now = datetime.now(UTC)
    return {
        "received_quantity": 0, "on_hand": 0, "reserved": 0, "quantity_available": 0, "dispatched": 0, "stock": [],
        "ledger_seq": 0, "last_movement_id": None, "status": BatchStatus.QUARANTINE.value,
        "quality_status": QualityStatus.PENDING.value, "quality_note": None, "country_restrictions": [], "documents": [],
        "is_demo": False, "received_at": now, "created_at": now, "updated_at": now, **fields,
    }


async def receive(db: AsyncDatabase, batch_id: ObjectId, location_id: ObjectId, quantity: int, *, actor: dict[str, Any] | None,
                  note: str | None = None, reference: dict[str, Any] | None = None) -> dict[str, Any]:
    _need_positive(quantity)
    await _batch(db, batch_id)
    loc = await _location(db, location_id)
    await _ensure_slot(db, batch_id, loc)
    entry = await _apply(
        db, batch_id, guard={},
        inc={"received_quantity": quantity, "on_hand": quantity, "quantity_available": quantity,
             "stock.$[s].on_hand": quantity, "stock.$[s].available": quantity},
        array_filters=[{"s.location_id": loc["_id"]}],
        movement={"type": "receipt", "quantity": quantity, "delta_on_hand": quantity, "delta_reserved": 0,
                  "location_id": loc["_id"], "note": note, "reference": reference},
        actor=actor,
    )
    assert entry is not None
    return entry


async def transfer(db: AsyncDatabase, batch_id: ObjectId, from_id: ObjectId, to_id: ObjectId, quantity: int, *,
                   actor: dict[str, Any] | None, note: str | None = None) -> dict[str, Any]:
    _need_positive(quantity)
    if from_id == to_id:
        raise ApiError(422, "validation_error", "Choose two different locations.", fields={"to_location_id": "Choose a different location."})
    await _batch(db, batch_id)
    await _location(db, from_id)
    dest = await _location(db, to_id)
    await _ensure_slot(db, batch_id, dest)
    entry = await _apply(
        db, batch_id,
        guard={"stock": {"$elemMatch": {"location_id": from_id, "available": {"$gte": quantity}}}},
        inc={"stock.$[a].on_hand": -quantity, "stock.$[a].available": -quantity,
             "stock.$[b].on_hand": quantity, "stock.$[b].available": quantity},
        array_filters=[{"a.location_id": from_id}, {"b.location_id": to_id}],
        movement={"type": "transfer", "quantity": quantity, "delta_on_hand": 0, "delta_reserved": 0,
                  "location_id": from_id, "to_location_id": to_id, "note": note},
        actor=actor,
    )
    if entry is None:
        raise _short("Not enough unreserved stock in that location to transfer.")
    return entry


async def adjust(db: AsyncDatabase, batch_id: ObjectId, location_id: ObjectId, delta: int, *, reason: str, note: str,
                 actor: dict[str, Any] | None, event: dict[str, Any] | None = None) -> dict[str, Any]:
    """Adjust a location's stock. With an audit `event` (P6: every adjustment made by staff) the quantity change, its
    ledger entry and its audit event are stored together (`_adjust_audited`)."""
    if delta == 0:
        raise ApiError(422, "validation_error", "An adjustment must change the quantity.", fields={"delta": "Enter a non-zero quantity."})
    await _batch(db, batch_id)
    loc = await _location(db, location_id)
    await _ensure_slot(db, batch_id, loc)
    guard = {} if delta > 0 else {"stock": {"$elemMatch": {"location_id": location_id, "available": {"$gte": -delta}}}}
    if event is not None:
        return await _adjust_audited(db, batch_id, location_id, delta, guard=guard, reason=reason, note=note, actor=actor, event=event)
    entry = await _apply(
        db, batch_id, guard=guard,
        inc={"on_hand": delta, "quantity_available": delta, "stock.$[s].on_hand": delta, "stock.$[s].available": delta},
        array_filters=[{"s.location_id": location_id}],
        movement={"type": "adjustment", "quantity": abs(delta), "delta_on_hand": delta, "delta_reserved": 0,
                  "location_id": location_id, "reason": reason, "note": note},
        actor=actor,
    )
    if entry is None:
        raise _short("Only unreserved stock can be written off. Release reservations first.")
    return entry


ADJUST_ACTION = "stock.adjusted"


async def _adjust_audited(db: AsyncDatabase, batch_id: ObjectId, location_id: ObjectId, delta: int, *, guard: dict[str, Any],
                          reason: str, note: str, actor: dict[str, Any] | None, event: dict[str, Any]) -> dict[str, Any]:
    """P6 (L4 for stock adjustments): the batch change, its ledger entry and its audit event are never separated.

    The batch is read first and the update is guarded on its `ledger_seq`, so the ledger entry (sequence number and
    balances) is fully known before anything is written. On a replica set the three writes are one transaction. On
    standalone MongoDB the batch update also stores a `pending_audit` marker holding the event and the ledger entry (one
    atomic single-document write); then the audit event, then the ledger entry are inserted (both with fixed ids) and the
    marker is removed. If the audit insert fails the change is undone (only while the batch is exactly as it left it) and
    the answer is 503; a marker left by a crash is completed by `recover_adjustments` (startup, maintenance, the
    recover-audits command), which only ever inserts the event and the entry with their fixed ids."""
    from . import audit, audited

    if event.get("action") != ADJUST_ACTION or (event.get("target") or {}).get("id") != batch_id:
        raise ValueError("an adjustment's audit event must be stock.adjusted for this batch")
    for _attempt in range(6):
        before = await db.batches.find_one({"_id": batch_id})
        if before.get("pending_audit"):
            if await recover_adjustment(db, before) != "recovered":
                raise audited.RecoveryBlockedError()
            continue
        seq, now, movement_id = before.get("ledger_seq", 0) + 1, datetime.now(UTC), ObjectId()
        expected = {**before, "on_hand": before["on_hand"] + delta, "quantity_available": before["quantity_available"] + delta}
        entry = {"_id": movement_id, "batch_id": batch_id, "product_id": before["product_id"], "seq": seq, "location_id": location_id,
                 "to_location_id": None, "reference": None, "type": "adjustment", "quantity": abs(delta), "delta_on_hand": delta,
                 "delta_reserved": 0, "reason": reason, "note": note, "balance_after": balances(expected), "actor_id": _actor(actor),
                 "audit_id": event["_id"], "is_demo": before.get("is_demo", False), "created_at": now}
        query = {"_id": batch_id, "on_hand": {"$exists": True}, "ledger_seq": before.get("ledger_seq"), "pending_audit": {"$exists": False},
                 **guard}
        inc = {"on_hand": delta, "quantity_available": delta, "stock.$[s].on_hand": delta, "stock.$[s].available": delta, "ledger_seq": 1}
        filters = [{"s.location_id": location_id}]
        if await audited.supports_transactions(db):
            async def body(session: Any) -> bool:
                if await db.batches.find_one_and_update(query, {"$inc": inc, "$set": {"last_movement_id": movement_id, "updated_at": now}},
                                                        array_filters=filters, session=session) is None:
                    return False
                await db.stock_movements.insert_one(entry, session=session)
                await audited._insert_audit(db, event, session)
                return True
            try:
                async with db.client.start_session() as session:
                    done = await session.with_transaction(body)
            except ApiError:
                raise
            except PyMongoError:
                raise audit.AuditWriteError() from None
        else:
            marker = {"id": event["_id"], "action": ADJUST_ACTION, "at": now, "status": None, "version": None, "event": event,
                      "movement": entry, "previous_movement_id": before.get("last_movement_id")}
            done = await db.batches.find_one_and_update(
                query, {"$inc": inc, "$set": {"last_movement_id": movement_id, "updated_at": now, "pending_audit": marker}},
                array_filters=filters) is not None
            if done:
                try:
                    await audited._insert_audit(db, event)
                except audit.AuditWriteError:
                    undo = {"$inc": {k: -v for k, v in inc.items()}, "$unset": {"pending_audit": ""},
                            "$set": {"last_movement_id": before.get("last_movement_id"), "updated_at": before.get("updated_at", now)}}
                    undone = await db.batches.update_one({"_id": batch_id, "pending_audit.id": event["_id"], "ledger_seq": seq}, undo,
                                                         array_filters=filters)
                    if undone.modified_count == 1:
                        raise
                    await audited.alert(db, "batches", batch_id, marker, "rollback was not possible after the audit write failed")
                    raise audited.AuditPendingError() from None
                await _finish_adjustment(db, batch_id, marker)
        if done:
            return entry
        current = await db.batches.find_one({"_id": batch_id}, {"ledger_seq": 1, "pending_audit": 1})
        if current.get("ledger_seq") == before.get("ledger_seq") and not current.get("pending_audit"):
            raise _short("Only unreserved stock can be written off. Release reservations first.")
        # Another movement of this batch came first: read it again and retry.
    raise ApiError(409, "conflict", "This batch is changing quickly. Try the adjustment again.")


async def _finish_adjustment(db: AsyncDatabase, batch_id: ObjectId, marker: dict[str, Any]) -> None:
    from pymongo.errors import DuplicateKeyError

    try:
        await db.stock_movements.insert_one(marker["movement"])
    except DuplicateKeyError:
        pass  # stored by an earlier attempt or by recovery (fixed id)
    await db.batches.update_one({"_id": batch_id, "pending_audit.id": marker["id"]}, {"$unset": {"pending_audit": ""}})


async def recover_adjustment(db: AsyncDatabase, batch: dict[str, Any]) -> str:
    """Complete one adjustment whose writer stopped after the batch change: store its audit event and its ledger entry
    (fixed ids) and remove the marker. A marker that does not describe an adjustment of this batch is left, with an alert."""
    from . import audit, audited

    m = batch.get("pending_audit")
    problem = None
    if not isinstance(m, dict) or not isinstance(m.get("event"), dict) or not isinstance(m.get("movement"), dict):
        problem = "the marker is malformed"
    elif m.get("action") != ADJUST_ACTION or m["event"].get("action") != ADJUST_ACTION or m["event"].get("_id") != m.get("id"):
        problem = "the marker is not a stock adjustment"
    elif (m["event"].get("target") or {}).get("id") != batch["_id"] or m["movement"].get("batch_id") != batch["_id"]:
        problem = "the marker belongs to another batch"
    elif m["movement"].get("audit_id") != m["id"] or not isinstance(batch.get("ledger_seq"), int) or batch["ledger_seq"] < m["movement"].get("seq", 0):
        problem = "the batch's ledger is behind the marker's entry"
    if problem:
        await audited.alert(db, "batches", batch["_id"], m if isinstance(m, dict) else None, problem)
        return "invalid"
    try:
        await audit.insert_event(db, m["event"])
        await _finish_adjustment(db, batch["_id"], m)
    except PyMongoError:
        log.error("stock adjustment recovery failed batch=%s", batch["_id"], exc_info=True)
        return "failed"
    return "recovered"


async def recover_adjustments(db: AsyncDatabase, *, limit: int = 500) -> dict[str, int]:
    counts = {"recovered": 0, "invalid": 0, "failed": 0}
    async for b in db.batches.find({"pending_audit": {"$exists": True}}).limit(limit):
        counts[await recover_adjustment(db, b)] += 1
    return counts


async def reserve(db: AsyncDatabase, batch_id: ObjectId, location_id: ObjectId, quantity: int, *, purpose: str,
                  actor: dict[str, Any] | None, order_id: ObjectId | None = None, reference: str | None = None,
                  note: str | None = None, market: str | None = None) -> dict[str, Any]:
    """Reserve released, in-date stock in an allocatable location. Never oversells (guarded update)."""
    _need_positive(quantity)
    await _batch(db, batch_id)
    await _location(db, location_id, allocatable=True)
    reservation_id = ObjectId()
    guard: dict[str, Any] = {
        "status": BatchStatus.RELEASED.value,
        "expiry_date": {"$gt": today()},
        "stock": {"$elemMatch": {"location_id": location_id, "available": {"$gte": quantity}}},
    }
    if market:
        guard["$or"] = [{"country_restrictions": {"$size": 0}}, {"country_restrictions": market}]
    entry = await _apply(
        db, batch_id, guard=guard,
        inc={"reserved": quantity, "quantity_available": -quantity, "stock.$[s].reserved": quantity, "stock.$[s].available": -quantity},
        array_filters=[{"s.location_id": location_id}],
        movement={"type": "reservation", "quantity": quantity, "delta_on_hand": 0, "delta_reserved": quantity,
                  "location_id": location_id, "note": note,
                  "reference": {"type": "order" if order_id else "reservation", "id": order_id or reservation_id, "label": reference}},
        actor=actor,
    )
    if entry is None:
        raise _short("That stock is no longer available (released, in date and unreserved). Refresh and try again.")
    reservation = {
        "_id": reservation_id, "batch_id": batch_id, "product_id": entry["product_id"], "location_id": location_id,
        "quantity": quantity, "purpose": purpose, "order_id": order_id, "shipment_id": None, "reference": reference,
        "status": "active", "note": note, "created_by": _actor(actor), "closed_by": None, "closed_at": None,
        "is_demo": entry["is_demo"], "created_at": entry["created_at"],
    }
    await db.stock_reservations.insert_one(reservation)
    return reservation


async def release_reservation(db: AsyncDatabase, reservation_id: ObjectId, *, actor: dict[str, Any] | None, note: str | None = None) -> dict[str, Any]:
    now = datetime.now(UTC)
    # Claim first: a reservation can be released (or dispatched) exactly once.
    res = await db.stock_reservations.find_one_and_update(
        {"_id": reservation_id, "status": "active"},
        {"$set": {"status": "released", "closed_by": _actor(actor), "closed_at": now, "note": note}},
        return_document=ReturnDocument.AFTER,
    )
    if res is None:
        raise ApiError(409, "invalid_transition", "This reservation is no longer active.")
    q, loc = res["quantity"], res["location_id"]
    entry = await _apply(
        db, res["batch_id"], guard={"stock": {"$elemMatch": {"location_id": loc, "reserved": {"$gte": q}}}},
        inc={"reserved": -q, "quantity_available": q, "stock.$[s].reserved": -q, "stock.$[s].available": q},
        array_filters=[{"s.location_id": loc}],
        movement={"type": "reservation_release", "quantity": q, "delta_on_hand": 0, "delta_reserved": -q, "location_id": loc,
                  "note": note, "reference": {"type": "order" if res.get("order_id") else "reservation",
                                              "id": res.get("order_id") or res["_id"], "label": res.get("reference")}},
        actor=actor,
    )
    if entry is None:  # the batch disagrees with the reservation: surface it rather than hide it
        raise ApiError(409, "stock_discrepancy", "The batch does not hold this reservation. Check the inventory discrepancies report.")
    return res


async def dispatch_reservation(db: AsyncDatabase, reservation_id: ObjectId, *, shipment: dict[str, Any], actor: dict[str, Any] | None) -> dict[str, Any]:
    now = datetime.now(UTC)
    res = await db.stock_reservations.find_one_and_update(
        {"_id": reservation_id, "status": "active"},
        {"$set": {"status": "dispatched", "shipment_id": shipment["_id"], "closed_by": _actor(actor), "closed_at": now}},
        return_document=ReturnDocument.AFTER,
    )
    if res is None:
        raise ApiError(409, "invalid_transition", "A reservation for this shipment is no longer active.")
    q, loc = res["quantity"], res["location_id"]
    entry = await _apply(
        db, res["batch_id"],
        guard={"stock": {"$elemMatch": {"location_id": loc, "reserved": {"$gte": q}, "on_hand": {"$gte": q}}}},
        inc={"on_hand": -q, "reserved": -q, "dispatched": q, "stock.$[s].on_hand": -q, "stock.$[s].reserved": -q},
        array_filters=[{"s.location_id": loc}],
        movement={"type": "dispatch", "quantity": q, "delta_on_hand": -q, "delta_reserved": -q, "location_id": loc,
                  "reference": {"type": "shipment", "id": shipment["_id"], "label": shipment["reference"]}},
        actor=actor,
    )
    if entry is None:
        raise ApiError(409, "stock_discrepancy", "The batch does not hold this reservation. Check the inventory discrepancies report.")
    return res


# ---------------------------------------------------------------- FEFO allocation


async def fefo_plan(db: AsyncDatabase, *, product_id: ObjectId, unit: str, quantity: int, market: str,
                    min_expiry: datetime | None = None) -> tuple[list[dict[str, Any]], int]:
    """First expiry, first out: earliest-expiring sellable batches first, then their allocatable locations.

    Returns (allocations, shortfall). Only released, in-date batches in the same unit, not restricted
    to another market, held in active ambient / cool / cold-chain locations are considered.
    """
    query = {**sellable_batch_query(Viewer(is_staff=False, market=market)), "product_id": product_id, "unit": unit,
             "on_hand": {"$exists": True}}
    if min_expiry is not None:  # the approved minimum shelf life for the destination (app/shelf_life.py)
        query = {"$and": [query, {"expiry_date": {"$gte": min_expiry}}]}
    batches = [b async for b in db.batches.find(query).sort([("expiry_date", 1), ("batch_number", 1)])]
    loc_ids = {s["location_id"] for b in batches for s in b.get("stock", [])}
    locations = {loc["_id"]: loc async for loc in db.locations.find(
        {"_id": {"$in": list(loc_ids)}, "status": "active", "type": {"$in": list(ALLOCATABLE_LOCATION_TYPES)}})}
    plan: list[dict[str, Any]] = []
    remaining = quantity
    for b in batches:
        slots = sorted((s for s in b.get("stock", []) if s["location_id"] in locations and s["available"] > 0),
                       key=lambda s: locations[s["location_id"]]["code"])
        for s in slots:
            if remaining == 0:
                break
            take = min(remaining, s["available"])
            plan.append({"batch_id": b["_id"], "batch_number": b["batch_number"], "expiry_date": b["expiry_date"],
                         "location_id": s["location_id"], "location_code": locations[s["location_id"]]["code"], "quantity": take})
            remaining -= take
        if remaining == 0:
            break
    return plan, remaining


# ---------------------------------------------------------------- integrity checks and alerts


async def discrepancies(db: AsyncDatabase, batch_ids: list[ObjectId] | None = None) -> list[dict[str, Any]]:
    """Batches whose numbers do not reconcile: ledger gaps, location totals, reservations."""
    query: dict[str, Any] = {"on_hand": {"$exists": True}}
    if batch_ids is not None:
        query["_id"] = {"$in": batch_ids}
    batches = [b async for b in db.batches.find(query, {"batch_number": 1, "product_id": 1, "on_hand": 1, "reserved": 1,
                                                        "quantity_available": 1, "stock": 1, "ledger_seq": 1, "pending_dispatch": 1})]
    ids = [b["_id"] for b in batches]
    ledger = {r["_id"]: r async for r in await db.stock_movements.aggregate([
        {"$match": {"batch_id": {"$in": ids}}},
        {"$group": {"_id": "$batch_id", "count": {"$sum": 1}, "on_hand": {"$sum": "$delta_on_hand"}, "reserved": {"$sum": "$delta_reserved"}}},
    ])}
    held = {r["_id"]: r["quantity"] async for r in await db.stock_reservations.aggregate([
        {"$match": {"batch_id": {"$in": ids}, "status": {"$in": ["active", "dispatching"]}}},  # dispatching: still held
        {"$group": {"_id": "$batch_id", "quantity": {"$sum": "$quantity"}}},
    ])}
    found = []
    for b in batches:
        problems = []
        if b.get("pending_dispatch"):  # a dispatch is being applied (app/dispatch.py); its recovery completes or reverses it
            found.append({"batch_id": b["_id"], "batch_number": b["batch_number"], "product_id": b["product_id"],
                          "problems": ["a dispatch is in progress on this batch (it is completed or reversed automatically)"]})
            continue
        led = ledger.get(b["_id"], {"count": 0, "on_hand": 0, "reserved": 0})
        if led["count"] != b["ledger_seq"]:
            problems.append(f"{b['ledger_seq']} movements applied but {led['count']} recorded in the ledger")
        elif led["on_hand"] != b["on_hand"] or led["reserved"] != b["reserved"]:
            problems.append("ledger totals differ from the batch totals")
        stock = b.get("stock", [])
        if sum(s["on_hand"] for s in stock) != b["on_hand"] or sum(s["reserved"] for s in stock) != b["reserved"]:
            problems.append("location stock does not add up to the batch totals")
        if any(s["available"] != s["on_hand"] - s["reserved"] for s in stock):
            problems.append("a location's available quantity is inconsistent")
        if held.get(b["_id"], 0) != b["reserved"]:
            problems.append(f"{b['reserved']} reserved on the batch but {held.get(b['_id'], 0)} in active reservations")
        if problems:
            found.append({"batch_id": b["_id"], "batch_number": b["batch_number"], "product_id": b["product_id"], "problems": problems})
    return found


async def alerts(db: AsyncDatabase, *, near_expiry_days: int = NEAR_EXPIRY_DAYS) -> dict[str, list[dict[str, Any]]]:
    """Live inventory alerts, computed from the current data (never stale)."""
    now = today()
    soon = now + timedelta(days=near_expiry_days)
    fields = {"batch_number": 1, "product_id": 1, "manufacturing_date": 1, "expiry_date": 1, "on_hand": 1, "reserved": 1,
              "quantity_available": 1, "received_quantity": 1, "dispatched": 1, "status": 1, "quality_status": 1, "unit": 1, "stock": 1,
              "received_at": 1, "country_restrictions": 1, "is_demo": 1}
    held = {"on_hand": {"$gt": 0}}

    async def find(query: dict[str, Any]) -> list[dict[str, Any]]:
        return [b async for b in db.batches.find({**held, **query}, fields).sort("expiry_date", 1).limit(200)]

    near = await find({"expiry_date": {"$gt": now, "$lte": soon}})
    expired = await find({"expiry_date": {"$lte": now}})
    unreleased = await find({"status": BatchStatus.QUARANTINE.value})
    blocked = await find({"status": BatchStatus.BLOCKED.value})
    quarantine_locs = {loc["_id"] async for loc in db.locations.find({"type": "quarantine"}, {"_id": 1})}
    released_in_quarantine = [b for b in await find({"status": BatchStatus.RELEASED.value, "stock.location_id": {"$in": list(quarantine_locs)}})
                              if any(s["location_id"] in quarantine_locs and s["on_hand"] > 0 for s in b.get("stock", []))]

    low = []
    async for p in db.products.find({"status": "active", "reorder_level": {"$gt": 0}}, {"name": 1, "strength": 1, "reorder_level": 1}):
        stock = await db.batches.aggregate([
            {"$match": {"product_id": p["_id"], "status": BatchStatus.RELEASED.value, "expiry_date": {"$gt": now}}},
            {"$group": {"_id": None, "available": {"$sum": "$quantity_available"}}},
        ])
        available = next(iter([r["available"] async for r in stock]), 0)
        if available < p["reorder_level"]:
            low.append({"product_id": p["_id"], "name": p["name"], "strength": p["strength"], "available": available,
                        "reorder_level": p["reorder_level"]})

    return {
        "low_stock": low,
        "near_expiry": near,
        "expired": expired,
        "quarantined": blocked + released_in_quarantine,
        "unreleased": unreleased,
        "discrepancies": await discrepancies(db),
    }
