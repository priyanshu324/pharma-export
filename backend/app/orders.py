"""Sales orders, their controlled approvals, batch allocation, payments and shipments.

Approval sequence (app.domain.APPROVAL_STEPS): sales -> compliance -> inventory -> finance -> final.
* Each step has its own permission and can only be given while the order waits for it.
* Segregation of duties: nobody can give two steps of the same order, and the person who created
  the order cannot give the final approval.
* The inventory step allocates batches (FEFO by default) and reserves them through app.inventory.
* Finance sets how much verified payment is required before dispatch. An order with a payment schedule
  (for example 70% advance before dispatch, 30% after delivery) needs at least its scheduled advance,
  verified, before dispatch; finance cannot set a different advance for it.
* Shipments exist only for approved orders; dispatch consumes the reservations.
* Payments count as paid only once finance has verified them against the bank (a different person
  from whoever recorded them).
"""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from collections.abc import Callable
from typing import Any

from bson import Decimal128, ObjectId
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from . import audited, inventory, money, payment_terms, shelf_life
from .accounts import iso
from .domain import APPROVAL_STEPS, PAYMENT_POLICIES, OrderStatus, PaymentStatus
from .errors import ApiError
from .security.rbac import Permission

OS = OrderStatus
STEP_PERMISSIONS = {
    "sales": Permission.ORDERS_REVIEW_SALES,
    "compliance": Permission.ORDERS_REVIEW_COMPLIANCE,
    "inventory": Permission.ORDERS_CONFIRM_INVENTORY,
    "finance": Permission.ORDERS_REVIEW_FINANCE,
    "final": Permission.ORDERS_APPROVE,
}
STEP_BY_WAITING = {waiting.value: (step, after) for step, waiting, after in APPROVAL_STEPS}
CANCELLABLE = {*(w.value for _, w, _ in APPROVAL_STEPS), OS.APPROVED.value}


def as_datetime(day: date) -> datetime:
    return datetime.combine(day, time(0), tzinfo=UTC)


def _date(value: datetime | None) -> str | None:
    return value.date().isoformat() if value else None


# ---------------------------------------------------------------- creation


async def create_from_quotation(db: AsyncDatabase, q: dict[str, Any], rfq: dict[str, Any], reference: str, actor: dict[str, Any]) -> dict[str, Any]:
    p = q["published"]
    c = p["content"]
    now = datetime.now(UTC)
    response = q.get("buyer_response") or {}
    # P5-A: the order keeps its own copy of the payment terms the buyer accepted, checked to the cent against the order
    # total. A quotation sent before P5 has no structured plan: the order follows the documented legacy policy
    # (finance sets the amount required before dispatch) and its free-text terms are never interpreted.
    schedule = None
    if c.get("payment_plan"):
        try:
            schedule = payment_terms.order_schedule(c["payment_plan"], money.from_bson(c["total"]), q["currency"], now=now,
                                                    set_by=actor["_id"], quotation_revision=p["revision"])
        except payment_terms.PlanMismatch as exc:
            raise ApiError(409, "payment_terms_invalid", "The accepted payment terms do not add up to the quotation total. "
                           "Ask sales to revise the quotation.") from exc
    return {
        "organization_id": q["organization_id"], "quotation_id": q["_id"], "rfq_id": q["rfq_id"],
        "quotation_reference": q["reference"], "quotation_revision": p["revision"], "reference": reference,
        "status": OS.PENDING_SALES.value, "currency": q["currency"], "buyer": p["buyer"],
        "buyer_po_reference": response.get("purchase_order_reference"),
        "lines": [
            {"product_id": line["product_id"], "product": line["product"], "quantity": line["quantity"], "unit": line["unit"],
             "packaging": line["packaging"], "unit_price": line["unit_price"], "line_total": line["line_total"], "allocations": []}
            for line in c["lines"]
        ],
        "charges": c["charges"], "subtotal": c["subtotal"], "charges_total": c["charges_total"], "total": c["total"],
        "payment_terms": c.get("payment_terms"), "incoterm": c.get("incoterm"), "incoterm_place": c.get("incoterm_place"),
        "delivery_estimate": c.get("delivery_estimate"), "destination_country": rfq["destination_country"],
        "delivery_location": rfq.get("delivery_location"), "prepayment_required": None, "payment_schedule": schedule,
        "approvals": {step: None for step, _, _ in APPROVAL_STEPS}, "allocation_lock": None,
        "history": [{"status": OS.PENDING_SALES.value, "note": "Created from the accepted quotation.", "actor_id": actor["_id"], "at": now}],
        "created_by": actor["_id"], "version": 1, "closed_at": None, "created_at": now, "updated_at": now,
    }


# ---------------------------------------------------------------- approvals


def status_after(step: str) -> str:
    """The order status an approval step leads to."""
    return next(a for s, _, a in APPROVAL_STEPS if s == step).value


def check_step(order: dict[str, Any], step: str, actor_id: ObjectId, permissions: frozenset) -> None:
    waiting = next(w for s, w, _ in APPROVAL_STEPS if s == step)
    if order["status"] != waiting:
        raise ApiError(409, "invalid_transition", f"This order is not waiting for the {step} review.")
    if STEP_PERMISSIONS[step] not in permissions:
        raise ApiError(403, "forbidden", f"Your role cannot give the {step} approval.")
    given = {a["by"] for a in order["approvals"].values() if a}
    if actor_id in given:
        raise ApiError(403, "segregation_of_duties", "You already approved another step of this order; a different person must give this one.")
    if step == "final" and actor_id == order["created_by"]:
        raise ApiError(403, "segregation_of_duties", "The person who created the order cannot give the final approval.")


async def advance(db: AsyncDatabase, order: dict[str, Any], step: str, actor: dict[str, Any], note: str | None,
                  extra: dict[str, Any] | None = None, *, event: dict[str, Any] | None = None,
                  follow_ups: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Record one approval step. With an audit `event` (every step: the review steps and the inventory confirmation)
    the change is saved together with its audit record and its `follow_ups` (app/audited.py, app/followups.py)."""
    waiting, after = next((w, a) for s, w, a in APPROVAL_STEPS if s == step)
    now = datetime.now(UTC)
    query = {"_id": order["_id"], "status": waiting.value, "version": order["version"]}
    update = {"$set": {"status": after.value, f"approvals.{step}": {"by": actor["_id"], "at": now, "note": note}, "updated_at": now, **(extra or {})},
              "$inc": {"version": 1},
              "$push": {"history": {"status": after.value, "step": step, "note": note, "actor_id": actor["_id"], "at": now}}}
    if event is not None:
        updated = await audited.apply(db, "orders", query=query, update=update, event=event, follow_ups=follow_ups)
    else:
        updated = await db.orders.find_one_and_update(query, update, return_document=ReturnDocument.AFTER)
    if updated is None:
        raise ApiError(409, "invalid_transition", "This order has changed. Reload it and try again.")
    return updated


async def release_stock(db: AsyncDatabase, order: dict[str, Any], actor: dict[str, Any] | None, note: str) -> int:
    released = 0
    async for res in db.stock_reservations.find({"order_id": order["_id"], "status": "active"}):
        await inventory.release_reservation(db, res["_id"], actor=actor, note=note)
        released += 1
    return released


async def reject(db: AsyncDatabase, order: dict[str, Any], actor: dict[str, Any], note: str, event: dict[str, Any],
                 follow_ups: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Reject an order at its current review step, saved together with its audit `event` and `follow_ups`
    (app/audited.py). Matches on the status and version the reviewer saw. Stock is not released here: the caller passes
    an `order.release_stock` follow-up, which runs once the rejection and its audit record are stored."""
    now = datetime.now(UTC)
    updated = await audited.apply(
        db, "orders", query={"_id": order["_id"], "status": order["status"], "version": order["version"]},
        update={"$set": {"status": OrderStatus.REJECTED.value, "closed_at": now, "updated_at": now}, "$inc": {"version": 1},
                "$push": {"history": {"status": OrderStatus.REJECTED.value, "note": note, "actor_id": actor["_id"], "at": now}}},
        event=event, follow_ups=follow_ups,
    )
    if updated is None:
        raise ApiError(409, "invalid_transition", "This order has changed. Reload it and try again.")
    return updated


async def close(db: AsyncDatabase, order: dict[str, Any], target: OrderStatus, actor: dict[str, Any], note: str,
                sources: set[str]) -> dict[str, Any]:
    now = datetime.now(UTC)
    updated = await db.orders.find_one_and_update(
        {"_id": order["_id"], "status": {"$in": list(sources)}},
        {"$set": {"status": target.value, "closed_at": now, "updated_at": now}, "$inc": {"version": 1},
         "$push": {"history": {"status": target.value, "note": note, "actor_id": actor["_id"], "at": now}}},
        return_document=ReturnDocument.AFTER,
    )
    if updated is None:
        raise ApiError(409, "invalid_transition", "This order can no longer be changed this way.")
    await release_stock(db, updated, actor, note)
    return updated


# ---------------------------------------------------------------- allocation (inventory confirmation)


async def proposal(db: AsyncDatabase, order: dict[str, Any]) -> list[dict[str, Any]]:
    lines = []
    today = datetime.now(UTC).date()
    for index, line in enumerate(order["lines"]):
        rule = await shelf_life.applicable_rule(db, market=order["destination_country"], product_id=line["product_id"], on=today)
        floor = shelf_life.as_datetime(today + timedelta(days=rule["min_remaining_days"])) if rule else None
        plan, short = await inventory.fefo_plan(db, product_id=line["product_id"], unit=line["unit"], quantity=line["quantity"],
                                                market=order["destination_country"], min_expiry=floor)
        lines.append({"line_index": index, "product": line["product"], "quantity": line["quantity"], "unit": line["unit"],
                      "allocations": plan, "shortfall": short,
                      "shelf_life": {"configured": rule is not None, "min_remaining_days": rule["min_remaining_days"] if rule else None,
                                     "rule": shelf_life.describe(rule) if rule else
                                     "No approved minimum shelf-life rule: stock can be reserved, but dispatch stays blocked until "
                                     "Compliance approves one."}})
    return lines


async def allocate(db: AsyncDatabase, order: dict[str, Any], requested: list[dict[str, Any]] | None, note: str | None,
                   actor: dict[str, Any], *, make_event: Callable[[int], dict[str, Any]],
                   follow_ups: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Confirm inventory: reserve the chosen batches, then record the step together with its audit event
    (`make_event(number of allocations)`) and `follow_ups` (app/audited.py). If the step cannot be recorded with its audit
    event (audit unavailable, the order changed, a pending audit blocks it) every reservation made here is released and
    the lock cleared, so no reservation stands without a recorded confirmation. Only when the confirmation itself was
    stored and only its audit record is pending (`audit_pending`) do the reservations stay, with the confirmation."""
    plan = await proposal(db, order)
    if requested is None:
        short = [f"{p['product']['name']}: {p['shortfall']} {p['unit']} short" for p in plan if p["shortfall"]]
        if short:
            raise ApiError(409, "insufficient_stock", "Not enough released, in-date stock to allocate this order: " + "; ".join(short) + ".")
        chosen = [dict(a, line_index=p["line_index"]) for p in plan for a in p["allocations"]]
    else:
        chosen = requested
        for index, line in enumerate(order["lines"]):
            total = sum(a["quantity"] for a in chosen if a["line_index"] == index)
            if total != line["quantity"]:
                raise ApiError(422, "validation_error", f"Allocate exactly {line['quantity']} {line['unit']} of {line['product']['name']}.",
                               fields={f"lines.{index}": "Allocated quantity does not match the order."})
        fefo = sorted((p["line_index"], str(a["batch_id"]), str(a["location_id"]), a["quantity"]) for p in plan for a in p["allocations"])
        mine = sorted((a["line_index"], str(a["batch_id"]), str(a["location_id"]), a["quantity"]) for a in chosen)
        if fefo != mine and not note:
            raise ApiError(422, "validation_error", "These allocations differ from first-expiry-first-out. Explain why in the note.",
                           fields={"note": "Explain why FEFO is not followed."})

    # Lock the order so two people cannot allocate it at the same time.
    now = datetime.now(UTC)
    locked = await db.orders.find_one_and_update(
        {"_id": order["_id"], "status": OS.PENDING_INVENTORY.value, "version": order["version"], "allocation_lock": None},
        {"$set": {"allocation_lock": now}}, return_document=ReturnDocument.AFTER,
    )
    if locked is None:
        raise ApiError(409, "invalid_transition", "This order is already being allocated or has changed. Reload it.")
    done: list[dict[str, Any]] = []
    try:
        for a in chosen:
            line = order["lines"][a["line_index"]]
            batch = await db.batches.find_one({"_id": ObjectId(a["batch_id"])}, {"product_id": 1, "unit": 1, "batch_number": 1, "expiry_date": 1})
            if batch is None or batch["product_id"] != line["product_id"] or batch["unit"] != line["unit"]:
                raise ApiError(422, "validation_error", "Allocate batches of the ordered product, in the ordered unit.")
            short_life = await shelf_life.batch_problem(db, market=order["destination_country"], batch=batch,
                                                        on=datetime.now(UTC).date(), require_rule=False)
            if short_life:
                raise ApiError(409, "shelf_life", short_life)
            res = await inventory.reserve(db, batch["_id"], ObjectId(a["location_id"]), a["quantity"], purpose="order", actor=actor,
                                          order_id=order["_id"], reference=order["reference"], market=order["destination_country"])
            done.append({"line_index": a["line_index"], "reservation_id": res["_id"], "batch_id": batch["_id"],
                         "batch_number": batch["batch_number"], "expiry_date": batch["expiry_date"],
                         "location_id": res["location_id"], "quantity": a["quantity"]})
    except ApiError:
        await _abandon_allocation(db, locked, done, actor, "Allocation abandoned.")
        raise
    extra = {f"lines.{i}.allocations": [{k: v for k, v in d.items() if k != "line_index"} for d in done if d["line_index"] == i]
             for i in range(len(order["lines"]))}
    extra["allocation_lock"] = None
    try:
        return await advance(db, locked, "inventory", actor, note, extra, event=make_event(len(done)), follow_ups=follow_ups)
    except audited.AuditPendingError:
        raise  # the confirmation is stored (its audit record follows by recovery): the reservations belong to it
    except ApiError:
        await _abandon_allocation(db, locked, done, actor, "Allocation abandoned: the confirmation could not be recorded.")
        raise


async def _abandon_allocation(db: AsyncDatabase, locked: dict[str, Any], done: list[dict[str, Any]], actor: dict[str, Any],
                              note: str) -> None:
    """Compensate an allocation that was not recorded: release (and record in the ledger) every reservation it made, then
    clear its own lock. A reservation already released by someone else (an order cancellation) is left as it is."""
    for d in done:
        try:
            await inventory.release_reservation(db, d["reservation_id"], actor=actor, note=note)
        except ApiError as exc:
            if exc.code != "invalid_transition":
                raise
    await db.orders.update_one({"_id": locked["_id"], "allocation_lock": locked["allocation_lock"]}, {"$set": {"allocation_lock": None}})


# ---------------------------------------------------------------- payments


def build_payment_schedule(total: Decimal, code: str, policy: str, *, now: datetime, set_by: ObjectId | None,
                           source: str) -> dict[str, Any]:
    """Split the order's confirmed total by a payment policy. The advance is rounded to the currency; the balance is
    what remains, so advance + balance always equals the total exactly."""
    rule = PAYMENT_POLICIES[policy]
    if total is None or total <= 0:
        raise ValueError("A payment schedule needs a confirmed, positive order total.")
    advance = money.round_money(total * Decimal(rule["advance_percent"]) / Decimal(100), code)
    return {
        "policy": policy, "advance_percent": rule["advance_percent"], "balance_percent": rule["balance_percent"],
        "advance_amount": money.to_bson(advance), "balance_amount": money.to_bson(total - advance), "basis_total": money.to_bson(total),
        "advance_due": rule["advance_due"], "balance_due": rule["balance_due"], "set_at": now, "set_by": set_by, "source": source,
    }


def required_before_dispatch(order: dict[str, Any]) -> Decimal | None:
    """Verified payment needed before dispatch: the scheduled advance and finance's figure, whichever is higher."""
    schedule = order.get("payment_schedule")
    figures = [money.from_bson(order.get("prepayment_required")), money.from_bson(schedule["advance_amount"]) if schedule else None]
    figures = [f for f in figures if f is not None]
    return max(figures) if figures else None


async def payment_totals(db: AsyncDatabase, order: dict[str, Any]) -> tuple[Decimal, Decimal]:
    """The order's verified and pending payment totals."""
    sums = {r["_id"]: money.from_bson(r["amount"]) async for r in await db.payments.aggregate([
        {"$match": {"order_id": order["_id"], "status": {"$in": [PaymentStatus.VERIFIED.value, PaymentStatus.PENDING.value]}}},
        # P6: a verified payment counts net of the refunds paid out against it (app/refunds.py).
        {"$group": {"_id": "$status", "amount": {"$sum": {"$subtract": ["$amount", {"$ifNull": ["$refunded", Decimal128("0")]}]}}}},
    ])}
    return sums.get(PaymentStatus.VERIFIED.value, Decimal(0)), sums.get(PaymentStatus.PENDING.value, Decimal(0))


async def payment_summary(db: AsyncDatabase, order: dict[str, Any]) -> dict[str, Any]:
    # Only payments finance confirmed with the bank count as received; pending ones are shown, never counted.
    return summarize_payments(order, *await payment_totals(db, order))


def summarize_payments(order: dict[str, Any], verified: Decimal, pending: Decimal) -> dict[str, Any]:
    """The payment position of an order from its verified and pending totals (what payment_summary reads from the
    database); also used by the migration dry run to show how dispatch would be judged."""
    code = order["currency"]
    total = money.from_bson(order["total"])
    required = required_before_dispatch(order)
    summary = {
        "total": money.money_str(total, code), "verified": money.money_str(verified, code), "pending": money.money_str(pending, code),
        "outstanding": money.money_str(max(total - verified, Decimal(0)), code),
        "unreported": money.money_str(max(total - verified - pending, Decimal(0)), code),
        "status": "paid" if verified >= total else ("partially_paid" if verified > 0 else "unpaid"),
        "prepayment_required": money.money_str(required, code) if required is not None else None,
        "prepayment_met": required is None or verified >= required,
        "schedule": None,
        "_verified": verified, "_pending": pending, "_total": total,
    }
    schedule = order.get("payment_schedule")
    if schedule:
        advance, balance = money.from_bson(schedule["advance_amount"]), money.from_bson(schedule["balance_amount"])
        # Verified money pays the advance first, then the balance.
        advance_outstanding = max(advance - verified, Decimal(0))
        balance_outstanding = max(total - max(verified, advance), Decimal(0))
        delivered = order["status"] == OS.DELIVERED.value
        summary["schedule"] = {
            "policy": schedule["policy"], "terms": payment_terms.schedule_terms(schedule),
            "basis": schedule.get("basis", "percent"), "advance_description": schedule.get("advance_description"),
            "balance_description": schedule.get("balance_description"),
            "advance_percent": schedule["advance_percent"], "advance_amount": money.money_str(advance, code),
            "advance_due": schedule["advance_due"], "advance_outstanding": money.money_str(advance_outstanding, code),
            "advance_met": advance_outstanding == 0,
            "balance_percent": schedule["balance_percent"], "balance_amount": money.money_str(balance, code),
            "balance_due": schedule["balance_due"], "balance_outstanding": money.money_str(balance_outstanding, code),
            "balance_status": "paid" if balance_outstanding == 0 else ("due" if delivered else "not_yet_due"),
        }
    return summary


def public_summary(summary: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in summary.items() if not k.startswith("_")}


# ---------------------------------------------------------------- views


def _allocation_view(a: dict[str, Any], *, staff: bool) -> dict[str, Any]:
    view = {"batch_number": a["batch_number"], "expiry_date": _date(a["expiry_date"]), "quantity": a["quantity"]}
    if staff:
        view.update({"batch_id": str(a["batch_id"]), "location_id": str(a["location_id"]), "reservation_id": str(a["reservation_id"])})
    return view


def order_view(o: dict[str, Any], *, staff: bool, summary: dict[str, Any], shipments: list[dict[str, Any]],
               names: dict[ObjectId, str] | None = None) -> dict[str, Any]:
    code = o["currency"]
    names = names or {}
    approvals = {
        step: ({"at": iso(a["at"]), **({"by": names.get(a["by"]), "note": a.get("note")} if staff else {})} if a else None)
        for step, a in o["approvals"].items()
    }
    view = {
        "id": str(o["_id"]), "reference": o["reference"], "status": o["status"], "currency": code, "buyer": o["buyer"],
        "quotation": {"id": str(o["quotation_id"]), "reference": o.get("quotation_reference"), "revision": o.get("quotation_revision")},
        "buyer_po_reference": o.get("buyer_po_reference"),
        "lines": [
            {"product_id": str(line["product_id"]), "product": line["product"], "quantity": line["quantity"], "unit": line["unit"],
             "packaging": line["packaging"], "unit_price": money.price_str(money.from_bson(line["unit_price"]), code),
             "line_total": money.money_str(money.from_bson(line["line_total"]), code),
             "allocations": [_allocation_view(a, staff=staff) for a in line["allocations"]]}
            for line in o["lines"]
        ],
        "charges": [{"label": c["label"], "amount": money.money_str(money.from_bson(c["amount"]), code)} for c in o["charges"]],
        "subtotal": money.money_str(money.from_bson(o["subtotal"]), code),
        "charges_total": money.money_str(money.from_bson(o["charges_total"]), code),
        "total": money.money_str(money.from_bson(o["total"]), code),
        "payment_terms": o.get("payment_terms"), "incoterm": o.get("incoterm"), "incoterm_place": o.get("incoterm_place"),
        "delivery_estimate": o.get("delivery_estimate"), "destination_country": o["destination_country"],
        "delivery_location": o.get("delivery_location"), "approvals": approvals, "payments": public_summary(summary),
        "shipments": [{"id": str(s["_id"]), "reference": s["reference"], "status": s["status"], "eta": _date(s.get("eta"))} for s in shipments],
        "history": [
            {"status": h["status"], "step": h.get("step"), "at": iso(h["at"]),
             **({"note": h.get("note"), "actor": names.get(h.get("actor_id"))} if staff else
                {"note": h.get("note") if h["status"] in {OS.REJECTED, OS.CANCELLED} else None})}
            for h in reversed(o["history"])
        ],
        "created_at": iso(o["created_at"]), "updated_at": iso(o["updated_at"]),
    }
    if staff:
        view["version"] = o["version"]
        view["created_by"] = names.get(o["created_by"])
    return view


def payment_view(p: dict[str, Any], *, staff: bool, order_ref: str | None, names: dict[ObjectId, str] | None = None,
                 documents: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    names = names or {}
    v = p.get("verification")
    r = p.get("rejection")
    void = p.get("void")
    view = {
        "id": str(p["_id"]), "reference": p["reference"], "order": {"id": str(p["order_id"]), "reference": order_ref},
        "amount": money.money_str(money.from_bson(p["amount"]), p["currency"]), "currency": p["currency"],
        "payment_date": _date(p["payment_date"]), "method": p["method"], "transaction_reference": p["transaction_reference"],
        "status": p["status"], "source": p["source"], "note": p.get("note"),
        "verified_at": iso(v["at"]) if v else None, "received_on": _date(v["received_on"]) if v else None,
        "rejection_reason": r["reason"] if r else None, "documents": documents or [],
        "voided_at": iso(void["at"]) if void else None, "void_reason": void["reason"] if void else None,
        "created_at": iso(p["created_at"]),
    }
    if staff:
        view.update({
            "recorded_by": names.get(p["recorded_by"]),
            "verification": {"by": names.get(v["by"]), "bank_reference": v["bank_reference"], "note": v.get("note")} if v else None,
            "rejected_by": names.get(r["by"]) if r else None,
            "rejected_at": iso(r["at"]) if r else None,
            "voided_by": names.get(void["by"]) if void else None,
            "updated_at": iso(p["updated_at"]),
        })
    return view


def payment_position(order: dict[str, Any], payments: list[dict[str, Any]], p: dict[str, Any]) -> dict[str, Any] | None:
    """How one payment sits against the order's payment schedule. Verified money pays the advance first, then the
    balance, in the order finance verified it. A payment awaiting verification is shown as it would count once
    verified (after everything already verified); rejected and voided payments count towards nothing."""
    schedule = order.get("payment_schedule")
    if not schedule:
        return None
    code = order["currency"]
    total, advance = money.from_bson(order["total"]), money.from_bson(schedule["advance_amount"])
    verified = sorted((x for x in payments if x["status"] == PaymentStatus.VERIFIED.value),
                      key=lambda x: ((x.get("verification") or {}).get("at") or x["created_at"], x["_id"]))
    amount = money.from_bson(p["amount"])
    if p["status"] == PaymentStatus.VERIFIED.value:
        start, basis = sum((money.from_bson(x["amount"]) for x in verified[:[x["_id"] for x in verified].index(p["_id"])]), Decimal(0)), "verified"
    elif p["status"] == PaymentStatus.PENDING.value:
        start, basis = sum((money.from_bson(x["amount"]) for x in verified), Decimal(0)), "if_verified"
    else:
        return {"basis": "not_counted", "advance_portion": money.money_str(Decimal(0), code), "balance_portion": money.money_str(Decimal(0), code)}
    end = min(start + amount, total)
    to_advance = max(min(end, advance) - start, Decimal(0))
    to_balance = max(end - max(start, advance), Decimal(0))
    return {"basis": basis, "advance_portion": money.money_str(to_advance, code), "balance_portion": money.money_str(to_balance, code)}


def shipment_view(s: dict[str, Any], *, staff: bool, order_ref: str | None, documents: list[dict[str, Any]],
                  names: dict[ObjectId, str] | None = None) -> dict[str, Any]:
    names = names or {}
    return {
        "id": str(s["_id"]), "reference": s["reference"], "status": s["status"],
        "order": {"id": str(s["order_id"]), "reference": order_ref}, "destination": s["destination"],
        "shipping_method": s.get("shipping_method"), "carrier": s.get("carrier"), "tracking_reference": s.get("tracking_reference"),
        "dispatch_date": _date(s.get("dispatch_date")), "eta": _date(s.get("eta")), "delivered_at": iso(s.get("delivered_at")),
        "delay_reason": s.get("delay_reason"),
        "lines": [{"product": line["product"], "batch_number": line["batch_number"], "expiry_date": _date(line.get("expiry_date")),
                   "quantity": line["quantity"], "unit": line["unit"]} for line in s["lines"]],
        "events": [{"status": e["status"], "at": iso(e["at"]), "note": e.get("note"), "location": e.get("location"),
                    **({"actor": names.get(e.get("actor_id"))} if staff else {})} for e in reversed(s["events"])],
        "documents": documents,
        **({"version": s["version"]} if staff else {}),
        "created_at": iso(s["created_at"]), "updated_at": iso(s["updated_at"]),
    }
