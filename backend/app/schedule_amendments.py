"""Payment-schedule amendments (P7).

An order's payment schedule is copied from the accepted quotation and never changes silently. When the buyer and the
company agree other terms, finance asks for an amendment: the new split (a named policy or a custom one, recalculated
against the order total exactly like a quotation plan), the reason, and the reference of the buyer's written agreement.
A different finance user approves or rejects it (four eyes: never the requester). Only an approved amendment changes the
order, and the change is stored together with its audit event (app/audited.py): the previous schedule is pushed onto
``payment_schedule_history`` (every revision is kept) and the order's history notes the amendment.

Amendments are possible only before dispatch (the advance gates dispatch; after it the schedule is history) and only on
orders that have a structured schedule: a legacy order keeps the legacy finance review rule (app/payment_terms.py).
One open request per order. A request is checked again at approval: the order must still have the schedule the request
was based on, otherwise the amendment fails and nothing changes.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from . import audit, audited, followups, money, payment_terms
from .errors import ApiError
from .security.rbac import Permission

AMENDABLE = ("pending_sales_review", "pending_compliance_review", "pending_inventory_confirmation", "pending_finance_review",
             "pending_final_approval", "approved", "in_fulfilment")
STATUSES = ("requested", "approving", "approved", "rejected", "cancelled", "failed")
ACTION = "order.payment_schedule_amended"


def _plan_view(plan: dict[str, Any] | None) -> dict[str, Any] | None:
    if not plan:
        return None
    return {"policy": plan["policy"], "basis": plan.get("basis", "percent"), "advance_percent": plan.get("advance_percent"),
            "balance_percent": plan.get("balance_percent"), "advance_amount": money.money_str(money.from_bson(plan["advance_amount"]), plan.get("currency") or "USD"),
            "balance_amount": money.money_str(money.from_bson(plan["balance_amount"]), plan.get("currency") or "USD"),
            "terms": payment_terms.schedule_terms(plan), "set_at": plan.get("set_at").isoformat() if plan.get("set_at") else None,
            "source": plan.get("source")}


def view(a: dict[str, Any], names: dict[ObjectId, str]) -> dict[str, Any]:
    return {"id": str(a["_id"]), "order_id": str(a["order_id"]), "order_reference": a["order_reference"], "status": a["status"],
            "proposed": _plan_view(a["proposed"]), "previous": _plan_view(a["previous"]), "reason": a["reason"],
            "buyer_agreement": a["buyer_agreement"], "requested_by": names.get(a["requested_by"]), "requested_by_id": str(a["requested_by"]),
            "requested_at": a["requested_at"].isoformat(), "decided_by": names.get(a.get("decided_by")),
            "decided_at": a["decided_at"].isoformat() if a.get("decided_at") else None, "decision_note": a.get("decision_note"),
            "failure": a.get("failure"), "version": a["version"]}


def _order_total(o: dict[str, Any]) -> Any:
    return money.from_bson(o["total"])


async def request(db: AsyncDatabase, o: dict[str, Any], plan_inputs: dict[str, Any], *, reason: str, buyer_agreement: str,
                  actor: dict[str, Any], req: Any) -> dict[str, Any]:
    if o["status"] not in AMENDABLE:
        raise ApiError(409, "not_amendable", "The payment schedule can only be amended before the order is dispatched.")
    current = o.get("payment_schedule")
    if not current:
        raise ApiError(409, "legacy_order", "This order has no structured payment schedule. Finance sets the amount due before "
                                            "dispatch at the finance review instead.")
    try:
        proposed = payment_terms.build(plan_inputs, _order_total(o), o["currency"])
    except ValueError as exc:
        raise ApiError(422, "validation_error", str(exc), fields={"advance_amount": str(exc)}) from None
    if problems := payment_terms.problems(proposed, _order_total(o), o["currency"]):
        raise ApiError(422, "validation_error", "The new split does not add up to the order total.", fields=problems)
    if all(payment_terms._same(f, proposed[f], current.get(f)) for f in ("policy", "basis", "advance_amount", "balance_amount")):
        raise ApiError(422, "validation_error", "The new split is the same as the current schedule.", fields={"policy": "Choose a different split."})
    now = datetime.now(UTC)
    doc = {"_id": ObjectId(), "order_id": o["_id"], "order_reference": o["reference"], "organization_id": o["organization_id"],
           "status": "requested", "proposed": proposed, "previous": current, "base_set_at": current["set_at"], "reason": reason,
           "buyer_agreement": buyer_agreement, "requested_by": actor["_id"], "requested_at": now, "decided_by": None, "decided_at": None,
           "decision_note": None, "history": [{"status": "requested", "note": reason, "actor_id": actor["_id"], "at": now}],
           "version": 1, "created_at": now, "updated_at": now}
    try:
        await db.schedule_amendments.insert_one(doc)
    except DuplicateKeyError:
        raise ApiError(409, "amendment_pending", "An amendment of this order's payment schedule is already waiting for a decision.") from None
    try:
        await audit.record(db, "order.payment_schedule_amendment_requested", request=req, actor=actor, target_type="order", target_id=o["_id"],
                           before={"terms": payment_terms.schedule_terms(current)}, after={"terms": proposed["terms"]}, reason=reason,
                           amendment=str(doc["_id"]), buyer_agreement=buyer_agreement)
    except audit.AuditWriteError:
        await db.schedule_amendments.delete_one({"_id": doc["_id"], "status": "requested", "version": 1})
        raise
    from .rfqs import notify_staff, staff_with  # local import: avoids an import cycle through the routers

    await notify_staff(db, await staff_with(db, Permission.ORDERS_REVIEW_FINANCE), exclude=actor["_id"], kind="order.schedule_amendment",
                       level="action", title=f"Payment schedule amendment for {o['reference']} to approve",
                       body=f"{payment_terms.schedule_terms(current)} → {proposed['terms']}", link=f"/admin/orders/{o['_id']}")
    return doc


async def _refuse(db: AsyncDatabase, a: dict[str, Any], actor: dict[str, Any], req: Any, code: str, message: str, status: int = 403) -> None:
    await audit.record(db, "order.payment_schedule_amendment_refused", request=req, actor=actor, target_type="order", target_id=a["order_id"],
                       outcome="denied", refused=code, amendment=str(a["_id"]))
    raise ApiError(status, code, message)


async def decide(db: AsyncDatabase, a: dict[str, Any], *, approve: bool, note: str, actor: dict[str, Any], req: Any) -> dict[str, Any]:
    if a["requested_by"] == actor["_id"]:
        await _refuse(db, a, actor, req, "four_eyes", "You asked for this amendment, so another finance user has to decide it.")
    if a["status"] != "requested":
        raise ApiError(409, "invalid_transition", "This amendment has already been decided.")
    now = datetime.now(UTC)
    if not approve:
        done = await db.schedule_amendments.find_one_and_update(
            {"_id": a["_id"], "status": "requested", "requested_by": {"$ne": actor["_id"]}},
            {"$set": {"status": "rejected", "decided_by": actor["_id"], "decided_at": now, "decision_note": note, "updated_at": now},
             "$inc": {"version": 1}, "$push": {"history": {"status": "rejected", "note": note, "actor_id": actor["_id"], "at": now}}},
            return_document=ReturnDocument.AFTER)
        if done is None:
            raise ApiError(409, "invalid_transition", "This amendment has already been decided.")
        try:
            await audit.record(db, "order.payment_schedule_amendment_rejected", request=req, actor=actor, target_type="order",
                               target_id=a["order_id"], reason=note, amendment=str(a["_id"]))
        except audit.AuditWriteError:
            await db.schedule_amendments.update_one({"_id": a["_id"], "status": "rejected", "version": done["version"]},
                                                    {"$set": {"status": "requested", "decided_by": None, "decided_at": None,
                                                              "decision_note": None, "updated_at": a["updated_at"]},
                                                     "$inc": {"version": -1}, "$pop": {"history": 1}})
            raise
        return done
    # Approve: claim the request first (a concurrent cancel or decision then finds it taken), then change the order.
    claimed = await db.schedule_amendments.find_one_and_update(
        {"_id": a["_id"], "status": "requested", "requested_by": {"$ne": actor["_id"]}},
        {"$set": {"status": "approving", "decided_by": actor["_id"], "decided_at": now, "decision_note": note, "updated_at": now},
         "$inc": {"version": 1}}, return_document=ReturnDocument.AFTER)
    if claimed is None:
        raise ApiError(409, "invalid_transition", "This amendment has already been decided.")

    async def release(status: str, failure: str | None = None) -> None:
        if status == "requested":
            await db.schedule_amendments.update_one({"_id": a["_id"], "status": "approving"},
                                                    {"$set": {"status": "requested", "decided_by": None, "decided_at": None, "decision_note": None,
                                                              "updated_at": datetime.now(UTC)}, "$inc": {"version": 1}})
        else:
            at = datetime.now(UTC)
            await db.schedule_amendments.update_one({"_id": a["_id"], "status": "approving"},
                                                    {"$set": {"status": status, "failure": failure, "updated_at": at}, "$inc": {"version": 1},
                                                     "$push": {"history": {"status": status, "note": failure, "actor_id": actor["_id"], "at": at}}})

    o = await db.orders.find_one({"_id": a["order_id"]})
    current = (o or {}).get("payment_schedule")
    if o is None or o["status"] not in AMENDABLE or not current or current.get("set_at") != a["base_set_at"]:
        reason = ("The order was dispatched or closed meanwhile." if o is None or o["status"] not in AMENDABLE
                  else "The order's payment schedule changed after this request was made.")
        await release("failed", reason)
        raise ApiError(409, "amendment_stale", f"{reason} Nothing was changed; ask again if still needed.")
    schedule = {**a["proposed"], "set_at": now, "set_by": actor["_id"], "source": "amendment", "amendment_id": a["_id"],
                "quotation_revision": current.get("quotation_revision")}
    if schedule["quotation_revision"] is None:
        schedule.pop("quotation_revision")
    event = audit.build_event(ACTION, request=req, actor=actor, target_type="order", target_id=o["_id"],
                              before={"terms": payment_terms.schedule_terms(current), "advance_amount": money.money_str(money.from_bson(current["advance_amount"]), o["currency"])},
                              after={"terms": schedule["terms"], "advance_amount": money.money_str(money.from_bson(schedule["advance_amount"]), o["currency"])},
                              reason=note, amendment=str(a["_id"]), requested_by=str(a["requested_by"]), buyer_agreement=a["buyer_agreement"])
    rec_event = audit.build_event("order.payment_schedule_amendment_approved", request=req, actor=actor, target_type="order", target_id=o["_id"],
                                  amendment=str(a["_id"]), reason=note)
    after = [followups.spec("record.transition", collection="schedule_amendments", id=a["_id"], expect=["approving"], to="approved",
                            history_field="history", set={},
                            entry={"status": "approved", "note": note, "actor_id": actor["_id"], "at": now, "audit_id": rec_event["_id"]},
                            event=rec_event),
             *followups.org_notice(o["organization_id"], kind="order.payment_schedule_amended", title=f"Payment terms of {o['reference']} updated",
                                   body=f"As agreed ({a['buyer_agreement']}), the payment terms of order {o['reference']} are now: {schedule['terms']}",
                                   link=f"/portal/orders/{o['_id']}"),
             *followups.staff_notice([a["requested_by"]], exclude=actor["_id"], kind="order.schedule_amendment", level="info",
                                     title=f"Payment schedule amendment for {o['reference']} approved", body=schedule["terms"],
                                     link=f"/admin/orders/{o['_id']}")]
    try:
        updated = await audited.apply(
            db, "orders",
            query={"_id": o["_id"], "status": o["status"], "version": o["version"], "payment_schedule.set_at": a["base_set_at"]},
            update={"$set": {"payment_schedule": schedule, "payment_terms": schedule["terms"], "status": o["status"], "updated_at": now},
                    "$inc": {"version": 1},
                    "$push": {"history": {"status": o["status"], "note": f"Payment schedule amended: {schedule['terms']}", "actor_id": actor["_id"],
                                          "at": now},
                              "payment_schedule_history": {**current, "replaced_at": now, "replaced_by_amendment": a["_id"]}}},
            event=event, follow_ups=after)
    except BaseException:
        await release("requested")
        raise
    if updated is None:
        await release("failed", "The order changed while the amendment was being applied.")
        raise ApiError(409, "amendment_stale", "The order changed while the amendment was being applied. Nothing was changed; ask again.")
    return claimed  # the caller runs the follow-ups (the amendment record becomes "approved") and reads it again


async def cancel(db: AsyncDatabase, a: dict[str, Any], *, reason: str, actor: dict[str, Any], req: Any) -> dict[str, Any]:
    now = datetime.now(UTC)
    done = await db.schedule_amendments.find_one_and_update(
        {"_id": a["_id"], "status": "requested", "requested_by": actor["_id"]},
        {"$set": {"status": "cancelled", "updated_at": now}, "$inc": {"version": 1},
         "$push": {"history": {"status": "cancelled", "note": reason, "actor_id": actor["_id"], "at": now}}},
        return_document=ReturnDocument.AFTER)
    if done is None:
        raise ApiError(409, "invalid_transition", "Only your own amendment request can be cancelled, while it awaits a decision.")
    try:
        await audit.record(db, "order.payment_schedule_amendment_cancelled", request=req, actor=actor, target_type="order",
                           target_id=a["order_id"], reason=reason, amendment=str(a["_id"]))
    except audit.AuditWriteError:
        await db.schedule_amendments.update_one({"_id": a["_id"], "status": "cancelled", "version": done["version"]},
                                                {"$set": {"status": "requested", "updated_at": a["updated_at"]}, "$inc": {"version": -1},
                                                 "$pop": {"history": 1}})
        raise
    return done
