"""P2: order-level payment concurrency protection. Payments reported or recorded at the same time can never take an
order's reported total (pending + verified) beyond its total, on standalone MongoDB and on a replica set alike.

The lock
* One lock document per order in `payment_locks`, with `_id` = the order's `_id`: the unique `_id` index is the
  per-order constraint, so there can never be two locks for one order.
* Acquired atomically (one find-and-modify with upsert): it is taken only when free or when its lease has expired, and
  each acquisition gets a fresh random ownership token (`owner`) and the next `fence` number (1, 2, 3, ... per order; the
  document is never deleted, so fences never repeat). A second process trying at the same moment gets no match and its
  upsert collides on `_id` (DuplicateKeyError): it waits briefly and tries again, then gives up with
  `409 payment_in_progress`.
* Lease expiry is judged by the database server's clock (`$$NOW`), never the application's, so application servers with
  skewed clocks cannot take a lock over early. An expired lock is simply taken over by the next acquirer: there is no TTL
  index, and correctness does not depend on any cleanup job.
* Release and every other change to the lock match on `owner` and `fence`: a process whose lease expired cannot release,
  renew or write through a lock that someone else now holds.

Fencing (why a stale owner cannot over-reserve)
Capacity is consumed by one fenced single-document write: the holder records its payment as the lock's `intent` (the
full payment, its audit event and its follow-ups) with an update that matches the holder's `owner` and `fence`, an
unexpired lease and no other outstanding intent. A process that paused past its lease finds no match and writes nothing
(`409 payment_conflict`). Once written, an intent is always completed (rolled forward), never discarded: the payment is
inserted with its fixed `_id`, then its follow-ups and audit event (both idempotent), then the intent is cleared. Every
acquirer completes a leftover intent before it counts the order's payments, so a payment whose owner crashed or paused
after writing its intent is always counted. `recover` (run by `audited.recover_all` at startup, by `maintenance` and by
`recover-audits`) completes intents whose lease has expired.

Idempotency
A submission may carry a `client_token` (the payment forms generate one per payment). The same recorder, order and
token always yield the same payment: a repeat (double click, retry after a lost response) returns the stored payment and
stores, audits and announces nothing again; reusing a token for different details is refused (`409
idempotency_conflict`). The check runs under the lock, after leftover intents are completed; a unique index on (order,
recorder, token) backs it.

Payment decisions (verify, reject, void) do not take this lock: verifying moves an amount from pending to verified (the
reported total is unchanged) and rejecting or voiding only frees capacity, so none of them can over-reserve.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

from bson import Decimal128, ObjectId
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from . import audit, followups, money
from .domain import OrderStatus, PaymentStatus
from .errors import ApiError

log = logging.getLogger("app.payment_locks")

LEASE = timedelta(seconds=30)  # far longer than the few database writes made under the lock
WAIT = 5.0  # seconds a submission waits for a busy lock before giving up
POLL = 0.05

CLOSED = {OrderStatus.REJECTED.value, OrderStatus.CANCELLED.value}
COUNTED = [PaymentStatus.PENDING.value, PaymentStatus.VERIFIED.value]  # rejected and voided payments count towards nothing


@dataclass(frozen=True)
class Lease:
    order_id: ObjectId
    token: str
    fence: int


def _held(lease: Lease) -> dict[str, Any]:
    """Matches the lock only while this lease holds it: same owner and fence, lease unexpired by the server clock."""
    return {"_id": lease.order_id, "owner": lease.token, "fence": lease.fence, "$expr": {"$gt": ["$expires_at", "$$NOW"]}}


def _mine(lease: Lease) -> dict[str, Any]:
    return {"_id": lease.order_id, "owner": lease.token, "fence": lease.fence}


async def try_acquire(db: AsyncDatabase, order_id: ObjectId, *, actor_id: ObjectId | None = None,
                      lease: timedelta | None = None) -> tuple[Lease, dict[str, Any]] | None:
    """Take the order's payment lock if it is free or its lease has expired. Returns the lease and the lock document
    (with any `intent` an earlier owner left), or None while someone else holds it."""
    token = secrets.token_hex(16)
    lease = LEASE if lease is None else lease
    try:  # the order's lock document, created free on first use (one per order: `_id` is the order's id)
        await db.payment_locks.update_one({"_id": order_id}, {"$setOnInsert": {"owner": None, "fence": 0, "expires_at": None, "intent": None}},
                                          upsert=True)
    except DuplicateKeyError:
        pass  # created by another process at the same moment
    doc = await db.payment_locks.find_one_and_update(
        {"_id": order_id, "$or": [{"owner": None}, {"$expr": {"$lte": ["$expires_at", "$$NOW"]}}]},
        [{"$set": {
            "previous": {"owner": "$owner", "fence": "$fence", "expires_at": "$expires_at"},
            "owner": {"$literal": token},
            "fence": {"$add": ["$fence", 1]},
            "holder": {"$literal": actor_id},
            "acquired_at": "$$NOW",
            "expires_at": {"$add": ["$$NOW", int(lease.total_seconds() * 1000)]},
        }}],
        return_document=ReturnDocument.AFTER,
    )
    if doc is None:
        return None  # held by someone else, lease not expired
    if doc["previous"]["owner"] is not None:
        log.warning("payment lock for order %s taken over after its lease expired (fence %s -> %s)", order_id,
                    doc["previous"]["fence"], doc["fence"])
    return Lease(order_id, token, doc["fence"]), doc


async def acquire(db: AsyncDatabase, order_id: ObjectId, *, actor_id: ObjectId | None = None, wait: float | None = None,
                  lease: timedelta | None = None) -> tuple[Lease, dict[str, Any]]:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + (WAIT if wait is None else wait)
    lease = LEASE if lease is None else lease
    while True:
        got = await try_acquire(db, order_id, actor_id=actor_id, lease=lease)
        if got is not None:
            return got
        if loop.time() >= deadline:
            raise ApiError(409, "payment_in_progress",
                           "Another payment for this order is being recorded right now. Wait a moment and try again.")
        await asyncio.sleep(POLL)


async def release(db: AsyncDatabase, lease: Lease) -> bool:
    """Release the lock if this lease still owns it (matched on owner and fence, so an expired owner never releases the
    lock of the process that took it over). Returns whether it did."""
    r = await db.payment_locks.update_one(_mine(lease), [{"$set": {"owner": None, "expires_at": None, "released_at": "$$NOW"}}])
    return r.modified_count == 1


async def holds(db: AsyncDatabase, lease: Lease) -> bool:
    return await db.payment_locks.count_documents(_held(lease), limit=1) == 1


async def write_intent(db: AsyncDatabase, lease: Lease, intent: dict[str, Any]) -> bool:
    """The fenced write that consumes capacity: record the payment as the lock's intent, only while this lease holds the
    lock and no other intent is outstanding. False: the lease was lost (expired and taken over); nothing was written."""
    r = await db.payment_locks.update_one({**_held(lease), "intent": None}, {"$set": {"intent": intent}})
    return r.modified_count == 1


async def complete_intent(db: AsyncDatabase, lease: Lease, intent: dict[str, Any]) -> None:
    """Roll an intent forward: insert its payment (fixed `_id`), store its follow-ups and its audit event (both
    idempotent), then clear it from the lock. Safe to repeat, and run by whichever process holds the lock. If the audit
    event cannot be written the intent stays (still counted; completed by the next holder or by recovery) and
    AuditWriteError (503) is raised."""
    payment = intent["payment"]
    try:
        await db.payments.insert_one(payment)
    except DuplicateKeyError:
        if await db.payments.find_one({"_id": payment["_id"]}, {"_id": 1}) is None:
            # Not this payment stored earlier, but a clash on another unique index (reference or submission token).
            await db.payment_locks.update_one({**_mine(lease), "intent.payment._id": payment["_id"]}, {"$set": {"intent": None}})
            raise ApiError(409, "idempotency_conflict",
                           "This payment clashes with one already stored. Reload the order and check its payments.") from None
    await followups.store(db, intent.get("follow_ups") or [])
    await audit.insert_event(db, intent["event"])
    await db.payment_locks.update_one({**_mine(lease), "intent.payment._id": payment["_id"]}, {"$set": {"intent": None}})


async def counted_totals(db: AsyncDatabase, order_id: ObjectId) -> tuple[Decimal, Decimal]:
    """Verified and pending totals, read under the lock immediately before a new payment is accepted."""
    sums = {r["_id"]: money.from_bson(r["amount"]) async for r in await db.payments.aggregate([
        {"$match": {"order_id": order_id, "status": {"$in": COUNTED}}},
        {"$group": {"_id": "$status", "amount": {"$sum": {"$subtract": ["$amount", {"$ifNull": ["$refunded", Decimal128("0")]}]}}}},  # net of refunds paid (P6)
    ])}
    return sums.get(PaymentStatus.VERIFIED.value, Decimal(0)), sums.get(PaymentStatus.PENDING.value, Decimal(0))


Prepare = Callable[[dict[str, Any]], Awaitable[tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]]]


async def record(db: AsyncDatabase, order_id: ObjectId, amount: Decimal, *, recorder_id: ObjectId, client_token: str | None,
                 same_request: Callable[[dict[str, Any]], bool], prepare: Prepare,
                 after_check: Callable[[], Awaitable[None]] | None = None) -> tuple[dict[str, Any], bool]:
    """Record one payment for an order under its payment lock. Returns (payment, created); created is False for a repeat
    of an earlier submission with the same `client_token`.

    Under the lock: complete any leftover intent; return the stored payment for a repeated token (refuse a token reused
    for different details); re-read the order and refuse a rejected or cancelled one; recount the verified and pending
    totals and refuse an amount above what is still unreported; then `prepare(order)` builds the payment (with its
    `_id`), its audit event and its follow-ups, which are written as the fenced intent and completed. `after_check` is a
    test hook: a pause between the capacity check and the fenced write."""
    lease, lock = await acquire(db, order_id, actor_id=recorder_id)
    try:
        if lock.get("intent"):
            await complete_intent(db, lease, lock["intent"])
        if client_token:
            existing = await db.payments.find_one({"order_id": order_id, "recorded_by": recorder_id, "client_token": client_token})
            if existing is not None:
                if not same_request(existing):
                    raise ApiError(409, "idempotency_conflict",
                                   "This submission was already used for a different payment. Reload the order and check its payments.")
                return existing, False
        order = await db.orders.find_one({"_id": order_id})
        if order is None:
            raise ApiError(404, "not_found", "Order not found.")
        if order["status"] in CLOSED:
            raise ApiError(409, "invalid_state", "Payments cannot be recorded for a rejected or cancelled order.")
        verified, pending = await counted_totals(db, order_id)
        unreported = money.from_bson(order["total"]) - verified - pending
        if amount > unreported:
            left = money.money_str(max(unreported, Decimal(0)), order["currency"])
            raise ApiError(422, "validation_error", f"The amount is more than the {left} {order['currency']} not yet reported.",
                           fields={"amount": "More than the amount still outstanding."})
        payment, event, follow_ups = await prepare(order)
        if after_check is not None:
            await after_check()
        intent = {"payment": payment, "event": event, "follow_ups": follow_ups, "fence": lease.fence}
        if not await write_intent(db, lease, intent):
            raise ApiError(409, "payment_conflict",
                           "This payment could not be recorded because the order's payments changed meanwhile. Reload the order and try again.")
        try:
            await complete_intent(db, lease, intent)
        except audit.AuditWriteError:
            # The payment is stored and counted; its audit record follows from the intent (next holder or recovery).
            from . import audited  # local import: audited.recover_all imports this module

            await audited.alert(db, "payments", payment["_id"], {"action": event["action"], "id": event["_id"]},
                                "the payment is stored but its audit record is not yet; kept in the order's payment lock intent")
            raise audited.AuditPendingError() from None
        return payment, True
    finally:
        await release(db, lease)


async def recover(db: AsyncDatabase, *, limit: int = 500) -> dict[str, int]:
    """Complete intents left by holders that stopped (crash, restart) after recording a payment's intent: for each lock
    whose lease has expired with an intent outstanding, take the lock over, roll the intent forward and release it."""
    counts = {"recovered": 0, "failed": 0}
    async for lock in db.payment_locks.find({"intent": {"$ne": None}, "$expr": {"$lte": ["$expires_at", "$$NOW"]}}, {"_id": 1}).limit(limit):
        got = await try_acquire(db, lock["_id"])
        if got is None:
            continue  # a live process holds it and completes the intent itself
        lease, doc = got
        try:
            if doc.get("intent"):
                await complete_intent(db, lease, doc["intent"])
                counts["recovered"] += 1
        except Exception:  # noqa: BLE001  kept for the next run; alerted loudly
            counts["failed"] += 1
            log.critical("PAYMENT INTENT NOT COMPLETED order=%s; it stays counted and is retried", lock["_id"], exc_info=True)
        finally:
            await release(db, lease)
    return counts
