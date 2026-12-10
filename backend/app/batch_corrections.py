"""Controlled correction of batch details (P7; docs/ADMIN_PANEL_GAP_ANALYSIS.md 3.5).

A typo in a batch's lot number, manufacturing date or expiry date can be corrected, narrowly, because FEFO allocation and
shelf-life checks depend on these values and every shipment document repeats them:

* only while the batch is in quarantine with nothing reserved, and only if it has never been allocated to an order or
  put on a shipment (once a batch number has travelled on paperwork it is never rewritten);
* inventory asks (``inventory:manage``), with a reason; a quality user (``inventory:release``) who is not the requester
  approves or rejects it;
* the correction is applied only if the batch still has the values the request was based on; the audit event records
  before and after, and an audit write failure undoes the correction.

Quantities are never corrected here: they change only through the stock ledger (receipts, transfers, adjustments).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from . import audit
from .errors import ApiError

FIELDS = ("batch_number", "manufacturing_date", "expiry_date")


def _day(value: Any) -> str | None:
    if value is None:
        return None
    return value.date().isoformat() if isinstance(value, datetime) else str(value)


def _as_dt(value: date) -> datetime:
    return datetime(value.year, value.month, value.day, tzinfo=UTC)  # same as orders.as_datetime (the client is tz-aware)


def view(c: dict[str, Any], names: dict[ObjectId, str]) -> dict[str, Any]:
    return {"id": str(c["_id"]), "batch_id": str(c["batch_id"]), "status": c["status"],
            "before": {k: _day(v) if k != "batch_number" else v for k, v in c["before"].items()},
            "after": {k: _day(v) if k != "batch_number" else v for k, v in c["after"].items()},
            "reason": c["reason"], "requested_by": names.get(c["requested_by"]), "requested_by_id": str(c["requested_by"]),
            "requested_at": c["requested_at"].isoformat(), "decided_by": names.get(c.get("decided_by")),
            "decided_at": c["decided_at"].isoformat() if c.get("decided_at") else None, "decision_note": c.get("decision_note"),
            "failure": c.get("failure")}


async def _check_batch(db: AsyncDatabase, b: dict[str, Any]) -> None:
    if b["status"] != "quarantine":
        raise ApiError(409, "not_quarantined", "Batch details can only be corrected while the batch is in quarantine.")
    if b.get("reserved", 0) > 0:
        raise ApiError(409, "reserved_stock", "Release the batch's reservations before correcting its details.")
    used = await db.orders.count_documents({"lines.allocations.batch_id": b["_id"]}, limit=1) or \
        await db.shipments.count_documents({"lines.batch_id": b["_id"]}, limit=1)
    if used:
        raise ApiError(409, "batch_in_use", "This batch has been allocated to an order or a shipment. Its details are on that paperwork "
                                            "and cannot be rewritten; block it and receive a new batch with the right details instead.")


async def request(db: AsyncDatabase, b: dict[str, Any], changes: dict[str, Any], *, reason: str, actor: dict[str, Any], req: Any) -> dict[str, Any]:
    await _check_batch(db, b)
    after: dict[str, Any] = {}
    for field, value in changes.items():
        if value is None:
            continue
        new = _as_dt(value) if field != "batch_number" else value
        if new != b.get(field):
            after[field] = new
    if not after:
        raise ApiError(422, "validation_error", "Nothing would change.", fields={"batch_number": "Enter the corrected value."})
    mfg = after.get("manufacturing_date", b["manufacturing_date"])
    exp = after.get("expiry_date", b["expiry_date"])
    if exp <= mfg:
        raise ApiError(422, "validation_error", "The expiry date must be after the manufacturing date.", fields={"expiry_date": "After manufacturing."})
    if mfg.date() > datetime.now(UTC).date():
        raise ApiError(422, "validation_error", "The manufacturing date cannot be in the future.", fields={"manufacturing_date": "Not in the future."})
    if "batch_number" in after and await db.batches.count_documents({"product_id": b["product_id"], "batch_number": after["batch_number"],
                                                                      "_id": {"$ne": b["_id"]}}, limit=1):
        raise ApiError(409, "batch_exists", "This product already has a batch with that number.")
    now = datetime.now(UTC)
    doc = {"_id": ObjectId(), "batch_id": b["_id"], "product_id": b["product_id"], "status": "requested",
           "before": {k: b.get(k) for k in after}, "after": after, "reason": reason, "requested_by": actor["_id"], "requested_at": now,
           "decided_by": None, "decided_at": None, "decision_note": None,
           "history": [{"status": "requested", "note": reason, "actor_id": actor["_id"], "at": now}], "created_at": now, "updated_at": now}
    try:
        await db.batch_corrections.insert_one(doc)
    except DuplicateKeyError:
        raise ApiError(409, "correction_pending", "A correction of this batch is already waiting for a decision.") from None
    try:
        await audit.record(db, "batch.correction_requested", request=req, actor=actor, target_type="batch", target_id=b["_id"],
                           before={k: _day(v) if k != "batch_number" else v for k, v in doc["before"].items()},
                           after={k: _day(v) if k != "batch_number" else v for k, v in after.items()}, reason=reason, correction=str(doc["_id"]))
    except audit.AuditWriteError:
        await db.batch_corrections.delete_one({"_id": doc["_id"], "status": "requested"})
        raise
    from .rfqs import notify_staff, staff_with
    from .security.rbac import Permission

    await notify_staff(db, await staff_with(db, Permission.INVENTORY_RELEASE), exclude=actor["_id"], kind="batch.correction", level="action",
                       title=f"Batch {b['batch_number']}: correction to approve", body=reason, link=f"/admin/inventory/batches/{b['_id']}")
    return doc


async def _close(db: AsyncDatabase, c: dict[str, Any], status: str, *, actor: dict[str, Any], note: str, expect: str = "requested",
                 extra: dict[str, Any] | None = None, decided: bool = True) -> dict[str, Any] | None:
    now = datetime.now(UTC)
    fields: dict[str, Any] = {"status": status, "updated_at": now, **(extra or {})}
    if decided:
        fields.update({"decided_by": actor["_id"], "decided_at": now, "decision_note": note})
    return await db.batch_corrections.find_one_and_update(
        {"_id": c["_id"], "status": expect}, {"$set": fields, "$push": {"history": {"status": status, "note": note, "actor_id": actor["_id"], "at": now}}},
        return_document=ReturnDocument.AFTER)


async def decide(db: AsyncDatabase, c: dict[str, Any], *, approve: bool, note: str, actor: dict[str, Any], req: Any) -> dict[str, Any]:
    if c["requested_by"] == actor["_id"]:
        await audit.record(db, "batch.correction_refused", request=req, actor=actor, target_type="batch", target_id=c["batch_id"],
                           outcome="denied", refused="four_eyes", correction=str(c["_id"]))
        raise ApiError(403, "four_eyes", "You asked for this correction, so another quality user has to decide it.")
    if c["status"] != "requested":
        raise ApiError(409, "invalid_transition", "This correction has already been decided.")
    if not approve:
        done = await _close(db, c, "rejected", actor=actor, note=note)
        if done is None:
            raise ApiError(409, "invalid_transition", "This correction has already been decided.")
        await audit.record(db, "batch.correction_rejected", request=req, actor=actor, target_type="batch", target_id=c["batch_id"],
                           reason=note, correction=str(c["_id"]))
        return done
    claimed = await _close(db, c, "approving", actor=actor, note=note)
    if claimed is None:
        raise ApiError(409, "invalid_transition", "This correction has already been decided.")
    b = await db.batches.find_one({"_id": c["batch_id"]})
    try:
        if b is None:
            raise ApiError(404, "not_found", "Batch not found.")
        await _check_batch(db, b)
    except ApiError as exc:
        await _close(db, c, "failed", actor=actor, note=exc.message, expect="approving", extra={"failure": exc.message}, decided=False)
        raise
    now = datetime.now(UTC)
    guard = {"_id": b["_id"], "status": "quarantine", "reserved": 0, **{k: v for k, v in c["before"].items()}}
    try:
        moved = await db.batches.update_one(guard, {"$set": {**c["after"], "updated_at": now}})
    except DuplicateKeyError:
        msg = "This product already has a batch with the corrected number."
        await _close(db, c, "failed", actor=actor, note=msg, expect="approving", extra={"failure": msg}, decided=False)
        raise ApiError(409, "batch_exists", msg) from None
    if moved.modified_count == 0:
        msg = "The batch changed after this correction was requested."
        await _close(db, c, "failed", actor=actor, note=msg, expect="approving", extra={"failure": msg}, decided=False)
        raise ApiError(409, "correction_stale", msg + " Nothing was changed; ask again if still needed.")
    try:
        await audit.record(db, "batch.details_corrected", request=req, actor=actor, target_type="batch", target_id=b["_id"],
                           before={k: _day(v) if k != "batch_number" else v for k, v in c["before"].items()},
                           after={k: _day(v) if k != "batch_number" else v for k, v in c["after"].items()},
                           reason=c["reason"], approval_note=note, requested_by=str(c["requested_by"]), correction=str(c["_id"]))
    except audit.AuditWriteError:
        await db.batches.update_one({"_id": b["_id"], "updated_at": now, **c["after"]}, {"$set": {**c["before"], "updated_at": b["updated_at"]}})
        await db.batch_corrections.update_one({"_id": c["_id"], "status": "approving"},
                                              {"$set": {"status": "requested", "decided_by": None, "decided_at": None, "decision_note": None},
                                               "$pop": {"history": 1}})
        raise
    return await _close(db, c, "approved", actor=actor, note=note, expect="approving") or claimed


async def cancel(db: AsyncDatabase, c: dict[str, Any], *, reason: str, actor: dict[str, Any], req: Any) -> dict[str, Any]:
    if c["requested_by"] != actor["_id"]:
        raise ApiError(409, "invalid_transition", "Only your own correction request can be cancelled, while it awaits a decision.")
    done = await _close(db, c, "cancelled", actor=actor, note=reason, decided=False)
    if done is None:
        raise ApiError(409, "invalid_transition", "Only your own correction request can be cancelled, while it awaits a decision.")
    await audit.record(db, "batch.correction_cancelled", request=req, actor=actor, target_type="batch", target_id=c["batch_id"],
                       reason=reason, correction=str(c["_id"]))
    return done
