"""Atomic, recoverable dispatch of a shipment (P5-B), with batch revalidation (P5-C).

Dispatch moves every reserved line of a shipment out of stock (one `dispatch` movement per reservation in the ledger),
marks the shipment dispatched and the order shipped, and records both audit events. It must never leave part of the
stock moved, a shipment or order in the wrong state, or a ledger movement twice.

Validation first (`problems`): every line's reservation still exists, is active, belongs to this order and matches the
line (batch, quantity); the batch still holds it at that location; the batch is released, quality-approved, not
restricted for the destination, not expired on the dispatch date and meets the approved minimum shelf life (P5-C,
app/shelf_life.py); the shipment lines add up to the order lines. Payment, documents, tracking and compliance checks stay
in the route (unchanged).

Then one of two paths:

* **Transactions available** (replica set, Atlas): the whole procedure below runs in one transaction. Any failure,
  including a crash, aborts it: nothing is saved.
* **Standalone MongoDB**: a durable *dispatch intent* on the shipment (owner token, fence, lease) drives it:
  1. *claim*: the intent is set on the ready shipment (only one at a time: a concurrent dispatch is refused), then each
     reservation is claimed (`active` -> `dispatching`). If any claim fails, every claim is undone and the intent cleared:
     no stock has moved.
  2. *apply* (fenced phase change; from here the dispatch is only ever completed): per reservation, one batch update
     (guarded by the batch's ledger sequence, carrying a `pending_dispatch` entry with the movement's fixed id, sequence
     and balances), the ledger insert (fixed id), the reservation (`dispatched`), then the entry is cleared. Every step
     is idempotent, so repeating it after a crash never moves stock twice.
  3. *finish*: the shipment becomes dispatched together with its audit event and follow-ups (app/audited.py: the
     order's change to shipped with its own audit event, and the buyer's notice and email; app/followups.py), then the
     intent is removed.
  If a batch no longer holds a claimed reservation (an inconsistency found while applying), the lines already applied
  are reversed with recorded `dispatch_reversal` movements (phase *reverting*), the reservations become active again and
  the dispatch is refused: the ledger shows what happened and the stock is back where it was.

Recovery (`recover_all`, also inline when a dispatch meets an expired intent) takes over an intent whose lease has
expired (new owner, fence + 1, so the old owner's next phase change fails): *claiming* is undone, *applying* and
*finishing* are completed, *reverting* is completed. Reservations left `dispatching` by an owner that lost its intent are
returned to `active`.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from typing import Any

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError, PyMongoError

from . import audited, followups, shelf_life
from .domain import BatchStatus, OrderStatus, QualityStatus, ShipmentStatus
from .errors import ApiError

log = logging.getLogger("app.dispatch")

LEASE = timedelta(seconds=120)
NO_INTENT = {"dispatch_intent": {"$exists": False}}


class DispatchInterrupted(ApiError):
    def __init__(self) -> None:
        super().__init__(503, "dispatch_pending",
                         "The dispatch was interrupted. It is kept and will be completed (or undone) automatically; "
                         "administrators have been alerted. Do not repeat it; reload the shipment in a minute.")


async def checkpoint(point: str) -> None:
    """A named point in the procedure. Does nothing; tests replace it to simulate a crash at that point."""
    return None


# ---------------------------------------------------------------- validation


async def problems(db: AsyncDatabase, s: dict[str, Any], o: dict[str, Any], *, on: date) -> list[str]:
    """Everything that stops this shipment's stock from leaving on `on` (empty when it may)."""
    found: list[str] = []
    market = o["destination_country"]
    seen: set[ObjectId] = set()
    shipped: dict[ObjectId, int] = {}
    products: dict[ObjectId, dict[str, Any]] = {}
    for line in s["lines"]:
        label = f"{line['product']['name']}, batch {line['batch_number']}"
        rid = line["reservation_id"]
        if rid in seen:
            found.append(f"{label}: the same reservation appears twice on the shipment.")
            continue
        seen.add(rid)
        shipped[line["product_id"]] = shipped.get(line["product_id"], 0) + line["quantity"]
        res = await db.stock_reservations.find_one({"_id": rid})
        if res is None:
            found.append(f"{label}: its stock reservation no longer exists.")
            continue
        if res["status"] != "active":
            found.append(f"{label}: its stock reservation is {res['status']}, not active.")
            continue
        if res.get("order_id") != o["_id"]:
            found.append(f"{label}: its stock reservation belongs to another order.")
            continue
        if res["batch_id"] != line["batch_id"] or res["quantity"] != line["quantity"]:
            found.append(f"{label}: its stock reservation does not match the shipment line.")
            continue
        b = await db.batches.find_one({"_id": res["batch_id"]})
        if b is None or "on_hand" not in b:
            found.append(f"{label}: the batch is missing from the inventory ledger.")
            continue
        slot = next((x for x in b.get("stock", []) if x["location_id"] == res["location_id"]), None)
        if slot is None or slot["reserved"] < res["quantity"] or slot["on_hand"] < res["quantity"]:
            found.append(f"{label}: the batch no longer holds this reservation at its location.")
        if b["status"] != BatchStatus.RELEASED:
            found.append(f"{label}: the batch is {b['status']}, not released.")
        elif b.get("quality_status", QualityStatus.APPROVED) != QualityStatus.APPROVED:
            found.append(f"{label}: the batch's quality decision is {b.get('quality_status')}.")
        if shelf_life.remaining_days(b["expiry_date"], on) <= 0:
            found.append(f"{label}: the batch expires on {b['expiry_date'].date().isoformat()}, so it cannot leave on {on.isoformat()}.")
        else:
            product = products.get(b["product_id"]) or await db.products.find_one({"_id": b["product_id"]}, {"name": 1, "therapeutic_category": 1})
            products[b["product_id"]] = product or {"_id": b["product_id"]}
            reason = await shelf_life.batch_problem(db, market=market, batch=b, on=on, require_rule=True, product=products[b["product_id"]])
            if reason:
                found.append(f"{label}: {reason}")
        if b.get("country_restrictions") and market not in b["country_restrictions"]:
            found.append(f"{label}: the batch is restricted to other markets.")
    for line in o["lines"]:
        if shipped.get(line["product_id"], 0) != line["quantity"]:
            found.append(f"{line['product']['name']}: the shipment carries {shipped.get(line['product_id'], 0)} {line['unit']}, "
                         f"the order {line['quantity']}.")
    return found


# ---------------------------------------------------------------- the procedure


def _intent(s: dict[str, Any], *, now: datetime, actor_id: ObjectId, client_token: str | None, finish: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": ObjectId(), "owner": ObjectId(), "fence": 1, "lease_until": now + LEASE, "phase": "claiming", "started_at": now,
        "actor_id": actor_id, "client_token": client_token, "finish": finish,
        "lines": [{"reservation_id": ln["reservation_id"], "batch_id": ln["batch_id"], "quantity": ln["quantity"],
                   "movement_id": ObjectId(), "reversal_id": ObjectId()} for ln in s["lines"]],
    }


async def run(db: AsyncDatabase, s: dict[str, Any], *, actor: dict[str, Any], client_token: str | None,
              set_fields: dict[str, Any], entry: dict[str, Any], event: dict[str, Any],
              follow_ups: list[dict[str, Any]]) -> dict[str, Any]:
    """Dispatch a validated, ready shipment. Returns the dispatched shipment (409 when it cannot be dispatched now)."""
    now = set_fields["updated_at"]
    finish = {"set": set_fields, "entry": entry, "event": event, "follow_ups": follow_ups}
    intent = _intent(s, now=now, actor_id=actor["_id"], client_token=client_token, finish=finish)
    if await audited.supports_transactions(db):
        return await _run_in_transaction(db, s, intent)
    await checkpoint("before_intent")
    await _claim_intent(db, s, intent)
    await checkpoint("after_intent")
    try:
        await _claim_reservations(db, s, intent)
    except ApiError:
        await _undo_claims(db, s["_id"], intent)
        raise
    except PyMongoError:
        log.error("dispatch claim failed; undoing shipment=%s intent=%s", s["_id"], intent["id"], exc_info=True)
        try:
            await _undo_claims(db, s["_id"], intent)
        except PyMongoError:
            raise DispatchInterrupted() from None
        raise ApiError(503, "database_unavailable", "The dispatch could not be started. Nothing was moved; try again.") from None
    if not await _phase(db, s["_id"], intent, "applying"):
        await _release_own_claims(db, intent)
        raise ApiError(409, "dispatch_taken_over", "This dispatch was taken over by recovery. Reload the shipment.")
    return await _forward(db, s["_id"], intent)


async def _run_in_transaction(db: AsyncDatabase, s: dict[str, Any], intent: dict[str, Any]) -> dict[str, Any]:
    async def body(session: Any) -> dict[str, Any]:
        await checkpoint("before_intent")
        await _claim_intent(db, s, intent, session)
        await checkpoint("after_intent")
        await _claim_reservations(db, s, intent, session)
        for i, line in enumerate(intent["lines"]):
            await _apply_line(db, s["_id"], s["reference"], intent, line, session)
            await checkpoint("after_first_line" if i == 0 else "after_line")
        await checkpoint("before_shipment_update")
        return await _finish_in_transaction(db, s["_id"], intent, session)

    async with db.client.start_session() as session:
        return await session.with_transaction(body)


async def _claim_intent(db: AsyncDatabase, s: dict[str, Any], intent: dict[str, Any], session: Any = None) -> None:
    claimed = await db.shipments.update_one({"_id": s["_id"], "status": ShipmentStatus.READY.value, **NO_INTENT,
                                             "pending_audit": {"$exists": False}},
                                            {"$set": {"dispatch_intent": intent}}, session=session)
    if claimed.modified_count:
        return
    cur = await db.shipments.find_one({"_id": s["_id"]}, {"status": 1, "dispatch_intent": 1, "pending_audit": 1}, session=session)
    if cur and cur.get("dispatch_intent"):
        raise ApiError(409, "dispatch_in_progress", "This shipment is already being dispatched. Reload it in a moment.")
    if cur and cur.get("pending_audit"):
        raise audited.RecoveryBlockedError()
    raise ApiError(409, "invalid_transition", "This shipment has changed. Reload it.")


async def _claim_reservations(db: AsyncDatabase, s: dict[str, Any], intent: dict[str, Any], session: Any = None) -> None:
    for i, line in enumerate(intent["lines"]):
        got = await db.stock_reservations.update_one(
            {"_id": line["reservation_id"], "status": "active", "order_id": s["order_id"], "batch_id": line["batch_id"],
             "quantity": line["quantity"]},
            {"$set": {"status": "dispatching", "dispatch_intent_id": intent["id"]}}, session=session)
        if not got.modified_count:
            raise ApiError(409, "reservation_changed", "A stock reservation of this shipment changed while it was being dispatched "
                                                       "(released or already dispatched). Nothing was moved; reload the shipment.")
        if i == 0:
            await checkpoint("after_first_claim")


async def _undo_claims(db: AsyncDatabase, shipment_id: ObjectId, intent: dict[str, Any]) -> None:
    """Abort before any stock moved: claimed reservations become active again, then the intent is removed."""
    await _release_own_claims(db, intent)
    await db.shipments.update_one({"_id": shipment_id, "dispatch_intent.id": intent["id"]}, {"$unset": {"dispatch_intent": ""}})


async def _release_own_claims(db: AsyncDatabase, intent: dict[str, Any]) -> None:
    await db.stock_reservations.update_many({"dispatch_intent_id": intent["id"], "status": "dispatching"},
                                            {"$set": {"status": "active"}, "$unset": {"dispatch_intent_id": ""}})


async def _phase(db: AsyncDatabase, shipment_id: ObjectId, intent: dict[str, Any], phase: str) -> bool:
    """Fenced phase change: only the current owner of the intent can make it."""
    done = await db.shipments.update_one(
        {"_id": shipment_id, "dispatch_intent.id": intent["id"], "dispatch_intent.owner": intent["owner"],
         "dispatch_intent.fence": intent["fence"]},
        {"$set": {"dispatch_intent.phase": phase, "dispatch_intent.lease_until": datetime.now(UTC) + LEASE}})
    if done.modified_count:
        intent["phase"] = phase
    return bool(done.modified_count)


# ---------------------------------------------------------------- one line, idempotently


async def _move(db: AsyncDatabase, line: dict[str, Any], *, op: ObjectId, sign: int, movement: dict[str, Any],
                session: Any = None) -> dict[str, Any]:
    """Apply one dispatch (sign -1) or reversal (sign +1) to the batch exactly once, keyed by `op`. Returns the pending
    entry (with the movement's sequence and balances) whether this call or an earlier one applied it."""
    q = line["quantity"]
    for _ in range(10):
        b = await db.batches.find_one({"_id": line["batch_id"]}, session=session)
        if b is None:
            raise ApiError(409, "stock_discrepancy", "A batch of this shipment is missing.")
        pend = next((p for p in b.get("pending_dispatch", []) if p["op"] == op), None)
        if pend is not None:
            return pend
        res = await db.stock_reservations.find_one({"_id": line["reservation_id"]}, {"location_id": 1}, session=session)
        loc = res["location_id"]
        slot = next((x for x in b.get("stock", []) if x["location_id"] == loc), None)
        if sign < 0 and (slot is None or slot["reserved"] < q or slot["on_hand"] < q):
            raise ApiError(409, "stock_discrepancy", f"Batch {b['batch_number']} no longer holds this shipment's reservation. "
                                                     "Check the inventory discrepancies report.")
        if sign > 0 and (slot is None or b.get("dispatched", 0) < q):
            raise ApiError(409, "stock_discrepancy", f"Batch {b['batch_number']} cannot take back this shipment's quantity.")
        seq = b["ledger_seq"] + 1
        now = datetime.now(UTC)
        pend = {"op": op, "seq": seq, "movement_id": movement["_id"], "at": now,
                "balance_after": {"on_hand": b["on_hand"] + sign * q, "reserved": b["reserved"] + sign * q,
                                  "available": b["quantity_available"]}}
        guard: dict[str, Any] = {"_id": b["_id"], "ledger_seq": b["ledger_seq"], "pending_dispatch.op": {"$ne": op}}
        if sign < 0:
            guard["stock"] = {"$elemMatch": {"location_id": loc, "reserved": {"$gte": q}, "on_hand": {"$gte": q}}}
        done = await db.batches.update_one(
            guard,
            {"$inc": {"on_hand": sign * q, "reserved": sign * q, "dispatched": -sign * q, "stock.$[s].on_hand": sign * q,
                      "stock.$[s].reserved": sign * q},
             "$set": {"ledger_seq": seq, "last_movement_id": movement["_id"], "updated_at": now},
             "$push": {"pending_dispatch": pend}},
            array_filters=[{"s.location_id": loc}], session=session)
        if done.modified_count:
            return pend
    raise ApiError(409, "stock_busy", "The batch is changing too quickly to dispatch safely. Try again.")


async def _ledger(db: AsyncDatabase, b_id: ObjectId, pend: dict[str, Any], movement: dict[str, Any], session: Any = None) -> None:
    b = await db.batches.find_one({"_id": b_id}, {"product_id": 1, "is_demo": 1}, session=session)
    entry = {**movement, "batch_id": b_id, "product_id": b["product_id"], "seq": pend["seq"], "balance_after": pend["balance_after"],
             "is_demo": b.get("is_demo", False), "created_at": pend["at"]}
    try:
        await db.stock_movements.insert_one(entry, session=session)
    except DuplicateKeyError:
        if session is not None:
            raise
        # Stored by an earlier attempt: identical movement (fixed id), nothing to do.


async def _apply_line(db: AsyncDatabase, shipment_id: ObjectId, reference: str, intent: dict[str, Any], line: dict[str, Any],
                      session: Any = None) -> None:
    res = await db.stock_reservations.find_one({"_id": line["reservation_id"]}, session=session)
    if res is None or res.get("dispatch_intent_id") != intent["id"] or res["status"] not in ("dispatching", "dispatched"):
        raise ApiError(409, "stock_discrepancy", "A reservation of this shipment is no longer held by the dispatch.")
    movement = {"_id": line["movement_id"], "type": "dispatch", "quantity": line["quantity"], "delta_on_hand": -line["quantity"],
                "delta_reserved": -line["quantity"], "location_id": res["location_id"], "to_location_id": None, "reason": None,
                "note": None, "reference": {"type": "shipment", "id": shipment_id, "label": reference}, "actor_id": intent["actor_id"]}
    if res["status"] == "dispatching":
        pend = await _move(db, line, op=line["reservation_id"], sign=-1, movement=movement, session=session)
        await checkpoint("during_ledger")
        await _ledger(db, line["batch_id"], pend, movement, session)
        await db.stock_reservations.update_one(
            {"_id": res["_id"], "status": "dispatching", "dispatch_intent_id": intent["id"]},
            {"$set": {"status": "dispatched", "shipment_id": shipment_id, "closed_by": intent["actor_id"], "closed_at": pend["at"]}},
            session=session)
    else:  # dispatched by an earlier attempt: make sure its ledger entry exists, then clear the pending entry
        b = await db.batches.find_one({"_id": line["batch_id"], "pending_dispatch.op": line["reservation_id"]},
                                      {"pending_dispatch.$": 1}, session=session)
        if b is not None:
            await _ledger(db, line["batch_id"], b["pending_dispatch"][0], movement, session)
    await db.batches.update_one({"_id": line["batch_id"]}, {"$pull": {"pending_dispatch": {"op": line["reservation_id"]}}},
                                session=session)


async def _revert_line(db: AsyncDatabase, shipment_id: ObjectId, reference: str, intent: dict[str, Any], line: dict[str, Any]) -> None:
    """Undo one line of a dispatch that cannot complete: a recorded reversal if its stock moved, then active again."""
    res = await db.stock_reservations.find_one({"_id": line["reservation_id"]})
    if res is None or res.get("dispatch_intent_id") != intent["id"] or res["status"] == "active":
        await db.batches.update_one({"_id": line["batch_id"]}, {"$pull": {"pending_dispatch": {"op": line["reversal_id"]}}})
        return
    moved = res["status"] == "dispatched" or bool(await db.batches.count_documents(
        {"_id": line["batch_id"], "pending_dispatch.op": line["reservation_id"]}))
    if moved:
        await _apply_line(db, shipment_id, reference, intent, line)  # finish its forward bookkeeping first (idempotent)
        movement = {"_id": line["reversal_id"], "type": "dispatch_reversal", "quantity": line["quantity"],
                    "delta_on_hand": line["quantity"], "delta_reserved": line["quantity"], "location_id": res["location_id"],
                    "to_location_id": None, "reason": None, "note": "Dispatch could not complete; reversed.",
                    "reference": {"type": "shipment", "id": shipment_id, "label": reference}, "actor_id": intent["actor_id"]}
        pend = await _move(db, line, op=line["reversal_id"], sign=1, movement=movement)
        await _ledger(db, line["batch_id"], pend, movement)
    await db.stock_reservations.update_one(
        {"_id": res["_id"], "dispatch_intent_id": intent["id"]},
        {"$set": {"status": "active", "shipment_id": None, "closed_by": None, "closed_at": None}, "$unset": {"dispatch_intent_id": ""}})
    await db.batches.update_one({"_id": line["batch_id"]}, {"$pull": {"pending_dispatch": {"op": line["reversal_id"]}}})


# ---------------------------------------------------------------- completing


async def _forward(db: AsyncDatabase, shipment_id: ObjectId, intent: dict[str, Any]) -> dict[str, Any]:
    s = await db.shipments.find_one({"_id": shipment_id}, {"reference": 1})
    try:
        for i, line in enumerate(intent["lines"]):
            await _apply_line(db, shipment_id, s["reference"], intent, line)
            await checkpoint("after_first_line" if i == 0 else "after_line")
    except ApiError as exc:
        if exc.code not in ("stock_discrepancy", "stock_busy"):
            raise
        log.error("dispatch cannot complete (%s); reversing shipment=%s intent=%s", exc.message, shipment_id, intent["id"])
        if await _phase(db, shipment_id, intent, "reverting"):
            await _revert(db, shipment_id, intent)
        await _alert(db, shipment_id, f"Dispatch of shipment {s['reference']} was refused and reversed: {exc.message}")
        raise
    except PyMongoError:
        log.error("dispatch interrupted; recovery completes it shipment=%s intent=%s", shipment_id, intent["id"], exc_info=True)
        raise DispatchInterrupted() from None
    await checkpoint("before_shipment_update")
    return await _finish(db, shipment_id, intent)


async def _revert(db: AsyncDatabase, shipment_id: ObjectId, intent: dict[str, Any]) -> None:
    s = await db.shipments.find_one({"_id": shipment_id}, {"reference": 1})
    for line in intent["lines"]:
        await _revert_line(db, shipment_id, s["reference"], intent, line)
    await db.shipments.update_one({"_id": shipment_id, "dispatch_intent.id": intent["id"]}, {"$unset": {"dispatch_intent": ""}})


async def _finish(db: AsyncDatabase, shipment_id: ObjectId, intent: dict[str, Any]) -> dict[str, Any]:
    """The shipment becomes dispatched with its audit event and follow-ups (app/audited.py), then the intent goes."""
    f = intent["finish"]
    try:
        doc = await audited.apply(
            db, "shipments",
            query={"_id": shipment_id, "status": ShipmentStatus.READY.value, "dispatch_intent.id": intent["id"]},
            update={"$set": {**f["set"], "dispatch_intent.phase": "finished"}, "$inc": {"version": 1}, "$push": {"events": f["entry"]}},
            event=f["event"], follow_ups=f["follow_ups"])
    except audited.AuditPendingError:
        raise  # dispatched; its audit event follows by recovery
    except ApiError:
        # The audit record could not be written and the change was undone: the stock has moved, so the dispatch must
        # still be completed. The intent stays (phase applying) and recovery finishes it once the audit log is back.
        await _alert(db, shipment_id, "Dispatch stock movements are recorded but the shipment could not be marked dispatched "
                                      "with its audit record yet; recovery will complete it.")
        raise DispatchInterrupted() from None
    if doc is None:
        doc = await db.shipments.find_one({"_id": shipment_id})
        if doc is None or doc["status"] != ShipmentStatus.DISPATCHED:
            raise DispatchInterrupted()
    await checkpoint("before_intent_cleared")
    await db.shipments.update_one({"_id": shipment_id, "dispatch_intent.id": intent["id"]}, {"$unset": {"dispatch_intent": ""}})
    doc.pop("dispatch_intent", None)
    return doc


async def _finish_in_transaction(db: AsyncDatabase, shipment_id: ObjectId, intent: dict[str, Any], session: Any) -> dict[str, Any]:
    f = intent["finish"]
    doc = await db.shipments.find_one_and_update(
        {"_id": shipment_id, "status": ShipmentStatus.READY.value, "dispatch_intent.id": intent["id"]},
        {"$set": f["set"], "$unset": {"dispatch_intent": ""}, "$inc": {"version": 1}, "$push": {"events": f["entry"]}},
        session=session, return_document=ReturnDocument.AFTER)
    if doc is None:
        raise ApiError(409, "invalid_transition", "This shipment has changed. Reload it.")
    await checkpoint("before_audit")
    await db.audit_logs.insert_one(f["event"], session=session)
    await followups.store(db, followups.build(f["event"], "shipments", f["set"]["updated_at"], f["follow_ups"]), session)
    return doc


# ---------------------------------------------------------------- recovery


async def _alert(db: AsyncDatabase, shipment_id: ObjectId, problem: str) -> None:
    log.critical("DISPATCH: %s shipment=%s", problem, shipment_id)
    try:
        from .rfqs import notify_staff, staff_with  # local import: avoids an import cycle through the routers
        from .security.rbac import Permission

        users = set(await staff_with(db, Permission.SHIPMENTS_MANAGE)) | set(await staff_with(db, Permission.AUDIT_VIEW))
        await notify_staff(db, list(users), kind="dispatch.alert", level="action", title="Dispatch needs attention",
                           body=problem, link=f"/admin/shipments/{shipment_id}")
    except Exception:  # noqa: BLE001  the alert must never make things worse
        log.exception("could not send the dispatch alert")


async def recover_one(db: AsyncDatabase, shipment_id: ObjectId, *, force: bool = False) -> str:
    """Take over an expired intent and settle it. Returns "none", "busy", "undone", "completed", "reversed" or "failed"."""
    now = datetime.now(UTC)
    s = await db.shipments.find_one({"_id": shipment_id, "dispatch_intent": {"$exists": True}})
    if s is None:
        return "none"
    old = s["dispatch_intent"]
    guard: dict[str, Any] = {"_id": shipment_id, "dispatch_intent.id": old["id"], "dispatch_intent.fence": old["fence"]}
    if not force:
        guard["dispatch_intent.lease_until"] = {"$lt": now}
    took = await db.shipments.find_one_and_update(
        guard, {"$set": {"dispatch_intent.owner": ObjectId(), "dispatch_intent.lease_until": now + LEASE},
                "$inc": {"dispatch_intent.fence": 1}}, return_document=ReturnDocument.AFTER)
    if took is None:
        return "busy"
    intent = took["dispatch_intent"]
    try:
        if took["status"] == ShipmentStatus.DISPATCHED:  # finished; only the intent was left behind
            await db.shipments.update_one({"_id": shipment_id, "dispatch_intent.id": intent["id"]}, {"$unset": {"dispatch_intent": ""}})
            return "completed"
        if intent["phase"] == "claiming":
            await _undo_claims(db, shipment_id, intent)
            log.warning("dispatch recovery undid an unfinished claim shipment=%s intent=%s", shipment_id, intent["id"])
            return "undone"
        if intent["phase"] == "reverting":
            await _revert(db, shipment_id, intent)
            return "reversed"
        await _forward(db, shipment_id, intent)
        log.warning("dispatch recovery completed shipment=%s intent=%s", shipment_id, intent["id"])
        return "completed"
    except ApiError as exc:
        if exc.code in ("stock_discrepancy", "stock_busy"):
            return "reversed"
        await _alert(db, shipment_id, f"Dispatch recovery could not settle the shipment: {exc.message}")
        return "failed"
    except PyMongoError:
        log.error("dispatch recovery failed shipment=%s", shipment_id, exc_info=True)
        return "failed"


async def recover_all(db: AsyncDatabase, *, limit: int = 200, force: bool = False) -> dict[str, int]:
    counts = {"completed": 0, "undone": 0, "reversed": 0, "failed": 0, "busy": 0, "orphans": 0}
    async for s in db.shipments.find({"dispatch_intent": {"$exists": True}}, {"_id": 1}).limit(limit):
        outcome = await recover_one(db, s["_id"], force=force)
        if outcome in counts:
            counts[outcome] += 1
    # Claims made by an owner whose intent is gone (it lost the lease and its dispatch was undone): never moved, so active again.
    async for r in db.stock_reservations.find({"status": "dispatching"}, {"dispatch_intent_id": 1, "batch_id": 1}).limit(limit):
        held = await db.shipments.count_documents({"dispatch_intent.id": r.get("dispatch_intent_id")}, limit=1)
        moved = await db.batches.count_documents({"_id": r["batch_id"], "pending_dispatch.op": r["_id"]}, limit=1)
        if not held and not moved:
            done = await db.stock_reservations.update_one({"_id": r["_id"], "status": "dispatching",
                                                           "dispatch_intent_id": r.get("dispatch_intent_id")},
                                                          {"$set": {"status": "active"}, "$unset": {"dispatch_intent_id": ""}})
            counts["orphans"] += done.modified_count
    return counts


async def settle_before_dispatch(db: AsyncDatabase, s: dict[str, Any]) -> dict[str, Any]:
    """Inline recovery when a dispatch meets an intent whose owner's lease expired. Returns the current shipment."""
    intent = s.get("dispatch_intent")
    if intent and intent["lease_until"] < datetime.now(UTC):
        await recover_one(db, s["_id"])
    return await db.shipments.find_one({"_id": s["_id"]}) or s


def order_shipped_followup(o: dict[str, Any], s: dict[str, Any], *, actor: dict[str, Any], now: datetime,
                           event: dict[str, Any]) -> dict[str, Any]:
    """The order's change to shipped, with its own audit event: applied once by the follow-up runner (idempotent)."""
    return followups.spec("record.transition", collection="orders", id=o["_id"], expect=[OrderStatus.IN_FULFILMENT.value],
                          to=OrderStatus.SHIPPED.value, set={}, history_field="history",
                          entry={"status": OrderStatus.SHIPPED.value, "note": f"Shipment {s['reference']}: dispatched.",
                                 "actor_id": actor["_id"], "at": now, "audit_id": event["_id"]},
                          event=event)
