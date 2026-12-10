"""Post-delivery receivables (P7): the balance still owed on delivered orders.

The balance (30% under the standard policy) falls due after successful delivery. For every delivered order this module
works out what is still owed from verified payments only (net of refunds paid out, as everywhere else):

  paid         nothing left to pay;
  partial      part of the balance has been paid (verified money beyond the advance);
  outstanding  none of the balance has been paid yet;
  overdue      outstanding or partial, and past the due date.

The due date is the delivery date plus a payment period. That period is a commercial decision that has not been made:
it is read from the optional setting ``RECEIVABLE_DUE_DAYS`` and has no default. While it is unset, nothing is ever
reported as overdue and the report says that the due period is not configured. Legacy orders (no structured schedule)
are included too: whatever of the order total is not yet verified is owed after delivery.

Reminders: finance can send the buyer a reminder of the open balance (audited; at most one per order per day, a guard
against repeated clicks, not a business rule). The buyer notice and email are durable follow-ups. Staff get a daily
summary of overdue balances from the maintenance command, only when a due period is configured.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from bson import Decimal128
from pymongo.asynchronous.database import AsyncDatabase

from . import audit, followups, money
from .errors import ApiError

STATUSES = ("outstanding", "partial", "paid", "overdue")
REMINDER_GAP = timedelta(hours=24)


def _aware(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=UTC) if value is not None and value.tzinfo is None else value


def delivered_at(order: dict[str, Any]) -> datetime | None:
    """When the order became delivered (its latest history entry with that status)."""
    times = [_aware(h["at"]) for h in order.get("history", []) if h.get("status") == "delivered" and h.get("at")]
    return max(times) if times else None


def position(order: dict[str, Any], verified: Decimal, *, due_days: int | None, now: datetime | None = None) -> dict[str, Any]:
    """The receivable of one delivered order."""
    now = now or datetime.now(UTC)
    code = order["currency"]
    total = money.from_bson(order["total"])
    schedule = order.get("payment_schedule")
    advance = money.from_bson(schedule["advance_amount"]) if schedule else Decimal(0)
    balance = total - advance
    outstanding = max(total - verified, Decimal(0))
    paid_towards_balance = max(min(verified - advance, balance), Decimal(0))
    delivered = delivered_at(order)
    due = delivered + timedelta(days=due_days) if delivered and due_days else None
    if outstanding == 0:
        status = "paid"
    elif due is not None and now > due:
        status = "overdue"
    elif paid_towards_balance > 0:
        status = "partial"
    else:
        status = "outstanding"
    return {
        "order_id": str(order["_id"]), "reference": order["reference"], "buyer": order["buyer"]["legal_name"],
        "organization_id": str(order["organization_id"]), "currency": code, "total": money.money_str(total, code),
        "balance": money.money_str(balance, code), "verified": money.money_str(verified, code),
        "paid_towards_balance": money.money_str(paid_towards_balance, code), "outstanding": money.money_str(outstanding, code),
        "delivered_at": delivered.isoformat() if delivered else None, "due_at": due.isoformat() if due else None,
        "days_overdue": (now - due).days if status == "overdue" and due else 0, "status": status, "legacy": schedule is None,
        "last_reminder_at": _aware(order["balance_reminders"][-1]["at"]).isoformat() if order.get("balance_reminders") else None,
        "reminders": len(order.get("balance_reminders", [])),
        "_outstanding": outstanding,
    }


async def _verified_by_order(db: AsyncDatabase, ids: list[Any]) -> dict[Any, Decimal]:
    rows = await db.payments.aggregate([
        {"$match": {"order_id": {"$in": ids}, "status": "verified"}},
        {"$group": {"_id": "$order_id", "amount": {"$sum": {"$subtract": ["$amount", {"$ifNull": ["$refunded", Decimal128("0")]}]}}}},
    ])
    return {r["_id"]: money.from_bson(r["amount"]) async for r in rows}


async def report(db: AsyncDatabase, *, due_days: int | None, status: str | None = None, q: str | None = None,
                 limit: int = 1000) -> dict[str, Any]:
    query: dict[str, Any] = {"status": "delivered"}
    if q:
        import re

        pattern = {"$regex": re.escape(q.strip()), "$options": "i"}
        query["$or"] = [{"reference": pattern}, {"buyer.legal_name": pattern}]
    orders = [o async for o in db.orders.find(query).sort("updated_at", -1).limit(limit)]
    verified = await _verified_by_order(db, [o["_id"] for o in orders])
    rows = [position(o, verified.get(o["_id"], Decimal(0)), due_days=due_days) for o in orders]
    totals: dict[str, dict[str, Any]] = {}
    for r in rows:
        t = totals.setdefault(r["currency"], {"outstanding": Decimal(0), "overdue": Decimal(0), "orders_open": 0})
        if r["status"] != "paid":
            t["outstanding"] += r["_outstanding"]
            t["orders_open"] += 1
        if r["status"] == "overdue":
            t["overdue"] += r["_outstanding"]
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in STATUSES}
    if status:
        rows = [r for r in rows if r["status"] == status]
    return {
        "items": [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows],
        "counts": counts,
        "totals": {c: {"outstanding": money.money_str(t["outstanding"], c), "overdue": money.money_str(t["overdue"], c),
                       "orders_open": t["orders_open"]} for c, t in totals.items()},
        "due_days": due_days,
        "due_period_configured": due_days is not None,
    }


async def remind(db: AsyncDatabase, settings: Any, order: dict[str, Any], *, note: str | None, actor: dict[str, Any], req: Any) -> dict[str, Any]:
    """Send the buyer a reminder of the open balance of a delivered order (audited; durable notice and email)."""
    if order["status"] != "delivered":
        raise ApiError(409, "not_delivered", "A balance reminder can only be sent once the order has been delivered.")
    verified = (await _verified_by_order(db, [order["_id"]])).get(order["_id"], Decimal(0))
    pos = position(order, verified, due_days=settings.receivable_due_days)
    if pos["status"] == "paid":
        raise ApiError(409, "nothing_owed", "This order has been paid in full.")
    now = datetime.now(UTC)
    last = order.get("balance_reminders", [])[-1]["at"] if order.get("balance_reminders") else None
    if last is not None and now - _aware(last) < REMINDER_GAP:
        raise ApiError(429, "reminder_recent", "A reminder for this order was sent less than a day ago.")
    code = order["currency"]
    body = (f"Order {order['reference']} was delivered on {pos['delivered_at'][:10]}. The open balance is {code} "
            f"{money.round_money(pos['_outstanding'], code):,}." + (f" It was due on {pos['due_at'][:10]}." if pos["due_at"] else "")
            + (f" {note}" if note else "") + " If you have already paid, please disregard this message or send us the payment advice.")
    event = audit.build_event("order.balance_reminder_sent", request=req, actor=actor, target_type="order", target_id=order["_id"],
                              outstanding=pos["outstanding"], receivable_status=pos["status"], note=note)
    entry = {"at": now, "by": actor["_id"], "outstanding": money.to_bson(pos["_outstanding"]), "audit_id": event["_id"], "note": note}
    # Atomic guard: no reminder within the gap (two clicks at once send one reminder).
    query = {"_id": order["_id"], "status": "delivered", "balance_reminders": {"$not": {"$elemMatch": {"at": {"$gte": now - REMINDER_GAP}}}}}
    moved = await db.orders.update_one(query, {"$push": {"balance_reminders": entry}})
    if moved.modified_count == 0:
        raise ApiError(429, "reminder_recent", "A reminder for this order was just sent.")
    try:
        await audit.insert_event(db, event)
    except audit.AuditWriteError:
        await db.orders.update_one({"_id": order["_id"], "balance_reminders.audit_id": event["_id"]},
                                   {"$pull": {"balance_reminders": {"audit_id": event["_id"]}}})
        raise
    specs = followups.org_notice(order["organization_id"], kind="order.balance_reminder", level="action",
                                 title=f"Balance due for order {order['reference']}", body=body, link=f"/portal/orders/{order['_id']}")
    await db.follow_ups.insert_many(followups.build(event, "orders", now, specs))
    await followups.run_due(db, settings, source_id=order["_id"])
    return pos


async def staff_digest(db: AsyncDatabase, settings: Any) -> int:
    """Once a day (maintenance): tell finance how many delivered orders are overdue. Nothing while no due period is set."""
    if settings.receivable_due_days is None:
        return 0
    data = await report(db, due_days=settings.receivable_due_days, status="overdue")
    if not data["items"]:
        return 0
    today = datetime.now(UTC).date().isoformat()
    try:
        await db.maintenance_marks.insert_one({"_id": f"receivables-digest:{today}", "at": datetime.now(UTC)})
    except Exception:  # noqa: BLE001  (already sent today)
        return 0
    from .rfqs import notify_staff, staff_with
    from .security.rbac import Permission

    amounts = "; ".join(f"{c} {t['overdue']}" for c, t in data["totals"].items() if t["overdue"] != money.money_str(Decimal(0), c))
    return await notify_staff(db, await staff_with(db, Permission.PAYMENTS_VERIFY), kind="receivables.overdue", level="action",
                              title=f"{len(data['items'])} delivered order(s) with an overdue balance",
                              body=f"Overdue: {amounts}.", link="/admin/receivables?status=overdue")
