"""Staff: sales orders (creation, five-step approval, allocation, cancellation), payments and shipments."""

import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

from bson import ObjectId
from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from .. import (accounts, audit, audited, bank_refs, listing, receivables, refunds, schedule_amendments, compliance, dispatch, documents, followups, inventory, money, orders,
               payment_locks,
               payment_terms, registry)
from ..config import Settings
from ..db import PAYMENT_DOCUMENT_BUCKET, SHIPMENT_DOCUMENT_BUCKET
from ..deps import Auth, DbDep, SettingsDep, csrf_protect, require_permission
from ..domain import (
    APPROVAL_STEPS,
    PAYMENT_DOCUMENT_TYPES,
    REQUIRED_SHIPMENT_DOCUMENTS,
    SHIPMENT_DOCUMENT_TYPES,
    OrderStatus,
    PaymentStatus,
    QuotationStatus,
    ShipmentStatus,
)
from ..errors import ApiError
from ..models import (OptionalNoteIn, ScheduleAmendmentDecisionIn, ScheduleAmendmentIn, InventoryConfirmIn, OrderCreateIn, OrderReviewIn, PaymentIn, PaymentVerifyIn, ReasonIn, RefundDecisionIn, RefundIn,
                      RefundPaidIn, ShipmentCreateIn, ShipmentStatusIn, ShipmentUpdateIn)
from ..rfqs import next_reference, staff_with
from ..security.rbac import Permission
from .buyer import file_response

router = APIRouter(prefix="/api/admin", tags=["admin-orders"],
                   dependencies=[Depends(csrf_protect), Depends(require_permission(Permission.ADMIN_ACCESS))])

OS, PS, SS = OrderStatus, PaymentStatus, ShipmentStatus


def _perm(*p: Permission):
    return Annotated[Auth, Depends(require_permission(*p))]


ViewOrders = _perm(Permission.ORDERS_VIEW)
CreateOrders = _perm(Permission.ORDERS_VIEW, Permission.ORDERS_CREATE)
CancelOrders = _perm(Permission.ORDERS_VIEW, Permission.ORDERS_CANCEL)
ConfirmInventory = _perm(Permission.ORDERS_VIEW, Permission.ORDERS_CONFIRM_INVENTORY)
ViewPayments = _perm(Permission.PAYMENTS_VIEW)
RecordPayments = _perm(Permission.PAYMENTS_VIEW, Permission.PAYMENTS_RECORD)
VerifyPayments = _perm(Permission.PAYMENTS_VIEW, Permission.PAYMENTS_VERIFY)
VoidPayments = _perm(Permission.PAYMENTS_VIEW, Permission.PAYMENTS_VOID)
RefundPayments = _perm(Permission.PAYMENTS_VIEW, Permission.PAYMENTS_REFUND)
ViewShipments = _perm(Permission.SHIPMENTS_VIEW)
AmendSchedules = _perm(Permission.ORDERS_VIEW, Permission.ORDERS_REVIEW_FINANCE)
ManageShipments = _perm(Permission.SHIPMENTS_VIEW, Permission.SHIPMENTS_MANAGE)


def _oid(value: str, what: str) -> ObjectId:
    if not ObjectId.is_valid(value):
        raise ApiError(404, "not_found", f"{what} not found.")
    return ObjectId(value)


async def _get(db, collection: str, value: str, what: str) -> dict[str, Any]:
    doc = await db[collection].find_one({"_id": _oid(value, what)})
    if doc is None:
        raise ApiError(404, "not_found", f"{what} not found.")
    return doc


async def _names(db, ids: set) -> dict[ObjectId, str]:
    ids = {i for i in ids if i is not None}
    return {u["_id"]: u["full_name"] async for u in db.users.find({"_id": {"$in": list(ids)}}, {"full_name": 1})} if ids else {}


def parse_payload(model, payload: str):
    try:
        return model.model_validate_json(payload)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors(include_url=False, include_context=False)) from exc


# ---------------------------------------------------------------- orders


def _order_actions(o: dict[str, Any], auth: Auth, summary: dict[str, Any], open_shipment: bool) -> list[str]:
    actions: list[str] = []
    waiting = orders.STEP_BY_WAITING.get(o["status"])
    if waiting and orders.STEP_PERMISSIONS[waiting[0]] in auth.permissions:
        actions.append(f"review:{waiting[0]}")
    if Permission.ORDERS_CANCEL in auth.permissions and o["status"] in orders.CANCELLABLE:
        actions.append("cancel")
    if Permission.SHIPMENTS_MANAGE in auth.permissions and o["status"] == OS.APPROVED and not open_shipment:
        actions.append("create_shipment")
    if (Permission.PAYMENTS_RECORD in auth.permissions and o["status"] not in {OS.REJECTED, OS.CANCELLED}
            and summary["_total"] > summary["_verified"] + summary["_pending"]):
        actions.append("record_payment")
    return actions


async def _order_detail(db, o: dict[str, Any], auth: Auth) -> dict[str, Any]:
    summary = await orders.payment_summary(db, o)
    shipments = [s async for s in db.shipments.find({"order_id": o["_id"]}).sort("created_at", 1)]
    names = await _names(db, {o["created_by"]} | {a["by"] for a in o["approvals"].values() if a} | {h.get("actor_id") for h in o["history"]})
    view = orders.order_view(o, staff=True, summary=summary, shipments=shipments, names=names)
    view["allowed_actions"] = _order_actions(o, auth, summary, any(s["status"] != SS.CANCELLED for s in shipments))
    view["you_approved_a_step"] = auth.user["_id"] in {a["by"] for a in o["approvals"].values() if a}
    if o["status"] in orders.STEP_BY_WAITING or o["status"] in (OS.APPROVED, OS.IN_FULFILMENT):
        view["compliance_blocks"] = await _compliance_blocks(db, o)
    if Permission.PAYMENTS_VIEW in auth.permissions:
        rows = [p async for p in db.payments.find({"order_id": o["_id"]}).sort("created_at", -1)]
        pnames = await _names(db, {p["recorded_by"] for p in rows})
        view["payment_records"] = [orders.payment_view(p, staff=True, order_ref=o["reference"], names=pnames) for p in rows]
    if Permission.AUDIT_VIEW in auth.permissions:
        logs = [x async for x in db.audit_logs.find({"target.type": "order", "target.id": o["_id"]}).sort("created_at", -1).limit(100)]
        lnames = await _names(db, {(x.get("actor") or {}).get("id") for x in logs})
        view["audit"] = [{"action": x["action"], "actor": lnames.get((x.get("actor") or {}).get("id")), "at": accounts.iso(x["created_at"])} for x in logs]
    return view


async def _compliance_blocks(db, o: dict[str, Any]) -> list[str]:
    """Phase 8: every reason this order cannot pass the compliance or final approval, or be dispatched."""
    return await compliance.blocks_for(db, product_ids=[line["product_id"] for line in o["lines"]], destination=o["destination_country"],
                                       organization_id=o["organization_id"])


async def _documents_on_file(db, shipment_id: ObjectId) -> set[str]:
    """Shipment document types on file: Phase 6 attachments and current controlled documents not rejected."""
    types = {d["document_type"] for d in await shipment_documents(db, shipment_id)}
    async for d in db.controlled_documents.find({"owner_type": "shipment", "owner_id": shipment_id, "status": "active"}):
        if registry.state(d) in ("verified", "pending"):
            types.add(d["document_type"])
    return types


def _destination(o: dict[str, Any]) -> str | None:
    """Orders created before Phase 6 kept the country inside `destination`; list them instead of failing."""
    if o.get("destination_country"):
        return o["destination_country"]
    legacy = o.get("destination")
    return legacy.get("country") if isinstance(legacy, dict) else legacy if isinstance(legacy, str) else None


OrderSort = Literal["updated", "created", "oldest"]
OrderDateField = Literal["created", "updated"]
_ORDER_SORTS = {"updated": listing.sort_spec("updated_at", -1), "created": listing.sort_spec("created_at", -1),
                "oldest": listing.sort_spec("created_at", 1)}
_ORDER_DATES = {"created": "created_at", "updated": "updated_at"}


@router.get("/orders")
async def list_orders(
    db: DbDep, auth: ViewOrders,
    status: Annotated[OrderStatus | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    date_field: Annotated[OrderDateField, Query()] = "created",
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    sort: Annotated[OrderSort, Query()] = "updated",
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict:
    query: dict[str, Any] = {"status": status.value} if status else {}
    if q and q.strip():
        pattern = re.compile(re.escape(q.strip()), re.IGNORECASE)
        query["$or"] = [{"reference": pattern}, {"buyer.legal_name": pattern}, {"quotation_reference": pattern}]
    query.update(listing.day_span(_ORDER_DATES[date_field], date_from, date_to))
    total = await db.orders.count_documents(query)
    rows = [o async for o in db.orders.find(query).sort(_ORDER_SORTS[sort]).skip((page - 1) * page_size).limit(page_size)]
    counts = {c["_id"]: c["n"] async for c in await db.orders.aggregate([{"$group": {"_id": "$status", "n": {"$sum": 1}}}])}
    items = []
    for o in rows:
        waiting = orders.STEP_BY_WAITING.get(o["status"])
        items.append({"id": str(o["_id"]), "reference": o["reference"], "buyer": o["buyer"]["legal_name"], "status": o["status"],
                      "waiting_for": waiting[0] if waiting else None, "currency": o["currency"],
                      "total": money.money_str(money.from_bson(o["total"]), o["currency"]), "destination_country": _destination(o),
                      "created_at": accounts.iso(o["created_at"]), "updated_at": accounts.iso(o["updated_at"])})
    return {"items": items, "total": total, "page": page, "page_size": page_size, "status_counts": counts}


@router.post("/orders", status_code=201)
async def create_order(body: OrderCreateIn, request: Request, db: DbDep, settings: SettingsDep, auth: CreateOrders) -> dict:
    q = await db.quotations.find_one({"_id": ObjectId(body.quotation_id)})
    if q is None:
        raise ApiError(404, "not_found", "Quotation not found.")
    if q["status"] != QuotationStatus.ACCEPTED or not q.get("published"):
        raise ApiError(409, "invalid_transition", "Only an accepted quotation can become a sales order.")
    rfq = await db.rfqs.find_one({"_id": q["rfq_id"]})
    order = await orders.create_from_quotation(db, q, rfq, await next_reference(db, "SO"), auth.user)
    order["_id"] = ObjectId()
    sched = order.get("payment_schedule")
    # P6: the order, its audit event and the notices are stored together (app/audited.py `create`).
    event = audit.build_event("order.created", request=request, actor=auth.user, target_type="order", target_id=order["_id"],
                              reference=order["reference"], quotation=q["reference"], quotation_revision=order["quotation_revision"],
                              payment_policy=sched["policy"] if sched else "legacy",
                              payment_terms=sched["terms"] if sched else order.get("payment_terms"),
                              advance_amount=money.money_str(money.from_bson(sched["advance_amount"]), order["currency"]) if sched else None,
                              balance_amount=money.money_str(money.from_bson(sched["balance_amount"]), order["currency"]) if sched else None)
    after = [*followups.staff_notice(await staff_with(db, Permission.ORDERS_REVIEW_SALES), exclude=auth.user["_id"], kind="order.created",
                                     level="action", title=f"{order['reference']} needs the sales review",
                                     body=f"Created from {q['reference']} for {order['buyer']['legal_name']}.", link=f"/admin/orders/{order['_id']}"),
             *followups.org_notice(order["organization_id"], kind="order.created", title=f"Order {order['reference']} received",
                                   body="Thank you. Your order is being confirmed by our team. We will let you know as soon as it is approved.",
                                   link=f"/portal/orders/{order['_id']}")]
    try:
        await audited.create(db, "orders", order, event=event, follow_ups=after)
    except DuplicateKeyError as exc:
        raise ApiError(409, "order_exists", "A sales order already exists for this quotation.") from exc
    await followups.run_due(db, settings, source_id=order["_id"])
    return {"order": await _order_detail(db, order, auth)}


@router.get("/orders/{order_id}")
async def get_order(order_id: str, db: DbDep, auth: ViewOrders) -> dict:
    return {"order": await _order_detail(db, await _get(db, "orders", order_id, "Order"), auth)}


@router.get("/orders/{order_id}/allocation-plan")
async def allocation_plan(order_id: str, db: DbDep, auth: ConfirmInventory) -> dict:
    o = await _get(db, "orders", order_id, "Order")
    plan = await orders.proposal(db, o)
    return {"lines": [
        {**{k: v for k, v in p.items() if k != "allocations"},
         "allocations": [{"batch_id": str(a["batch_id"]), "batch_number": a["batch_number"], "expiry_date": a["expiry_date"].date().isoformat(),
                          "location_id": str(a["location_id"]), "location_code": a["location_code"], "quantity": a["quantity"]}
                         for a in p["allocations"]]}
        for p in plan]}


async def _after_step(db, o: dict[str, Any], step: str) -> list[dict[str, Any]]:
    """Follow-ups of an approval step (app/followups.py), decided before the step is recorded and stored with it: the next
    reviewers' notice (skipped if the order has moved on by the time it runs) or, after the final approval, the buyer's
    confirmation and the shipping team's notice."""
    status = orders.status_after(step)
    following = next((s for s, w, _ in APPROVAL_STEPS if w.value == status), None)
    link = f"/admin/orders/{o['_id']}"
    if following:
        return followups.staff_notice(await staff_with(db, orders.STEP_PERMISSIONS[following]), kind="order.review", level="action",
                                      title=f"{o['reference']} needs the {following} review", body=f"The {step} review is complete.",
                                      link=link, guard={"collection": "orders", "id": o["_id"], "status": [status]})
    if status == OS.APPROVED:
        return [*followups.org_notice(o["organization_id"], kind="order.approved", title=f"Order {o['reference']} confirmed",
                                      body="Your order has been approved. We will share shipping details and documents as it is prepared.",
                                      link=f"/portal/orders/{o['_id']}"),
                *followups.staff_notice(await staff_with(db, Permission.SHIPMENTS_MANAGE), kind="order.approved", level="action",
                                        title=f"{o['reference']} is approved for shipment", body=o["buyer"]["legal_name"], link=link)]
    return []


@router.post("/orders/{order_id}/review/{step}")
async def review_order(order_id: str, step: str, body: OrderReviewIn, request: Request, db: DbDep, settings: SettingsDep,
                       auth: ViewOrders) -> dict:
    if step not in orders.STEP_PERMISSIONS:
        raise ApiError(404, "not_found", "Unknown approval step.")
    o = await _get(db, "orders", order_id, "Order")
    orders.check_step(o, step, auth.user["_id"], auth.permissions)
    if body.decision == "reject":
        event = audit.build_event("order.rejected", request=request, actor=auth.user, target_type="order", target_id=o["_id"], step=step,
                                  note=body.note, before={"status": o["status"]}, after={"status": OS.REJECTED.value})
        # Stored with the rejection and its audit record, run only once both are stored, and recovered with them: the
        # reserved stock is released (exactly once), then the buyer and the order's creator are told.
        after = [
            followups.spec("order.release_stock", order_id=o["_id"], note=body.note or ""),
            *followups.org_notice(o["organization_id"], kind="order.rejected", level="warning",
                                  title=f"Order {o['reference']} could not be confirmed",
                                  body=f"We are unable to confirm this order.\n\nMessage from our team:\n{body.note}",
                                  link=f"/portal/orders/{o['_id']}"),
            *followups.staff_notice([o["created_by"]], exclude=auth.user["_id"], kind="order.rejected", level="info",
                                    title=f"{o['reference']} was rejected at the {step} review", body=body.note or "",
                                    link=f"/admin/orders/{o['_id']}"),
        ]
        o = await orders.reject(db, o, auth.user, body.note or "", event, follow_ups=after)
        await followups.run_due(db, settings, source_id=o["_id"])
        return {"order": await _order_detail(db, o, auth)}
    if step == "inventory":
        raise ApiError(409, "allocation_required", "Confirm inventory by allocating batches.")
    if step in ("compliance", "final"):
        compliance.raise_if_blocked(await _compliance_blocks(db, o), f"The {step} approval")
    extra: dict[str, Any] = {}
    if step == "finance" and o.get("payment_schedule"):
        # The order's payment schedule fixes the advance; finance still reviews and approves, but cannot set another figure
        # (not 0, not less, not more). Changing contractual terms needs an audited amendment, which does not exist yet.
        advance = money.from_bson(o["payment_schedule"]["advance_amount"])
        if body.prepayment is not None and money.round_money(body.prepayment, o["currency"]) != advance:
            raise ApiError(422, "validation_error",
                           f"This order's payment schedule requires {money.money_str(advance, o['currency'])} {o['currency']} "
                           f"({payment_terms.advance_label(o['payment_schedule'])}) before dispatch.",
                           fields={"prepayment_required": f"Must be {money.money_str(advance, o['currency'])} (the scheduled advance), or left empty."})
        extra["prepayment_required"] = money.to_bson(advance)
    elif step == "finance":
        # Legacy policy (documented): an order without a structured schedule (created before P5, or from a quotation
        # sent before P5) keeps the pre-P5 rule, where finance sets the figure between 0 and the order total.
        if body.prepayment is None:
            raise ApiError(422, "validation_error", "Set the verified payment required before dispatch (0 if none).",
                           fields={"prepayment_required": "Enter an amount, or 0."})
        if body.prepayment > money.from_bson(o["total"]):
            raise ApiError(422, "validation_error", "The required payment cannot exceed the order total.",
                           fields={"prepayment_required": "Cannot exceed the order total."})
        extra["prepayment_required"] = money.to_bson(money.round_money(body.prepayment, o["currency"]))
    event = audit.build_event(f"order.{step}_approved", request=request, actor=auth.user, target_type="order", target_id=o["_id"], note=body.note,
                              before={"status": o["status"]}, after={"status": orders.status_after(step)},
                              **({"prepayment_required": money.money_str(money.from_bson(extra["prepayment_required"]), o["currency"]),
                                 "payment_schedule": (o.get("payment_schedule") or {}).get("policy"),
                                 "payment_policy": "schedule" if o.get("payment_schedule") else "legacy"} if step == "finance" else {}))
    o = await orders.advance(db, o, step, auth.user, body.note, extra, event=event, follow_ups=await _after_step(db, o, step))
    await followups.run_due(db, settings, source_id=o["_id"])
    return {"order": await _order_detail(db, o, auth)}


@router.post("/orders/{order_id}/allocate")
async def allocate_order(order_id: str, body: InventoryConfirmIn, request: Request, db: DbDep, settings: SettingsDep, auth: ConfirmInventory) -> dict:
    o = await _get(db, "orders", order_id, "Order")
    orders.check_step(o, "inventory", auth.user["_id"], auth.permissions)
    requested = [a.model_dump() for a in body.allocations] if body.allocations is not None else None

    def make_event(allocations: int) -> dict[str, Any]:
        return audit.build_event("order.inventory_confirmed", request=request, actor=auth.user, target_type="order", target_id=o["_id"],
                                 fefo=requested is None, allocations=allocations, note=body.note,
                                 before={"status": o["status"]}, after={"status": orders.status_after("inventory")})

    # The confirmation is recorded together with its audit event and its follow-ups (app/audited.py); reservations that
    # cannot be recorded with it are released again (orders.allocate).
    o = await orders.allocate(db, o, requested, body.note, auth.user, make_event=make_event, follow_ups=await _after_step(db, o, "inventory"))
    await followups.run_due(db, settings, source_id=o["_id"])
    return {"order": await _order_detail(db, o, auth)}


# ---------------------------------------------------------------- P7: receivables (balance after delivery)

@router.get("/receivables")
async def list_receivables(db: DbDep, settings: SettingsDep, auth: ViewPayments,
                           status: Annotated[Literal["outstanding", "partial", "paid", "overdue"] | None, Query()] = None,
                           q: Annotated[str | None, Query(max_length=100)] = None,
                           format: Annotated[Literal["csv"] | None, Query()] = None) -> Any:
    data = await receivables.report(db, due_days=settings.receivable_due_days, status=status, q=q)
    if format == "csv":
        import csv
        import io

        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["Order", "Buyer", "Currency", "Total", "Balance", "Verified", "Outstanding", "Status", "Delivered", "Due", "Days overdue",
                    "Reminders"])
        for x in data["items"]:
            buyer = x["buyer"]
            if buyer[:1] in ("=", "+", "-", "@"):
                buyer = "'" + buyer  # spreadsheet formula injection
            w.writerow([x["reference"], buyer, x["currency"], x["total"], x["balance"], x["verified"], x["outstanding"], x["status"],
                        (x["delivered_at"] or "")[:10], (x["due_at"] or "")[:10], x["days_overdue"], x["reminders"]])
        return Response(out.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="receivables-{date.today().isoformat()}.csv"'})
    return {**data, "can_remind": Permission.PAYMENTS_VERIFY in auth.permissions}


@router.post("/orders/{order_id}/balance-reminder")
async def send_balance_reminder(order_id: str, body: OptionalNoteIn, request: Request, db: DbDep, settings: SettingsDep,
                                auth: VerifyPayments) -> dict:
    o = await _get(db, "orders", order_id, "Order")
    pos = await receivables.remind(db, settings, o, note=body.note, actor=auth.user, req=request)
    return {"receivable": {k: v for k, v in pos.items() if not k.startswith("_")}}


# ---------------------------------------------------------------- P7: payment-schedule amendments

def _schedule_view(s: dict[str, Any], code: str) -> dict[str, Any]:
    return {"terms": payment_terms.schedule_terms(s), "advance_amount": money.money_str(money.from_bson(s["advance_amount"]), code),
            "balance_amount": money.money_str(money.from_bson(s["balance_amount"]), code), "source": s.get("source"),
            "set_at": accounts.iso(s.get("set_at")), "replaced_at": accounts.iso(s.get("replaced_at"))}


@router.get("/orders/{order_id}/schedule-amendments")
async def list_schedule_amendments(order_id: str, db: DbDep, auth: ViewOrders) -> dict:
    o = await _get(db, "orders", order_id, "Order")
    rows = [a async for a in db.schedule_amendments.find({"order_id": o["_id"]}).sort("created_at", -1)]
    names = await _names(db, {a["requested_by"] for a in rows} | {a.get("decided_by") for a in rows})
    open_one = any(a["status"] in ("requested", "approving") for a in rows)
    can_amend = Permission.ORDERS_REVIEW_FINANCE in auth.permissions
    return {"items": [schedule_amendments.view(a, names) for a in rows],
            "revisions": [_schedule_view(s, o["currency"]) for s in o.get("payment_schedule_history", [])],
            "can_request": can_amend and not open_one and bool(o.get("payment_schedule")) and o["status"] in schedule_amendments.AMENDABLE,
            "can_decide": can_amend, "me": str(auth.user["_id"])}


@router.post("/orders/{order_id}/schedule-amendments", status_code=201)
async def request_schedule_amendment(order_id: str, body: ScheduleAmendmentIn, request: Request, db: DbDep, auth: AmendSchedules) -> dict:
    o = await _get(db, "orders", order_id, "Order")
    a = await schedule_amendments.request(db, o, body.plan.inputs(), reason=body.reason, buyer_agreement=body.buyer_agreement,
                                          actor=auth.user, req=request)
    return {"amendment": schedule_amendments.view(a, {auth.user["_id"]: auth.user["full_name"]})}


@router.post("/schedule-amendments/{amendment_id}/decision")
async def decide_schedule_amendment(amendment_id: str, body: ScheduleAmendmentDecisionIn, request: Request, db: DbDep,
                                    settings: SettingsDep, auth: AmendSchedules) -> dict:
    a = await _get(db, "schedule_amendments", amendment_id, "Amendment")
    await schedule_amendments.decide(db, a, approve=body.decision == "approve", note=body.note, actor=auth.user, req=request)
    await followups.run_due(db, settings, source_id=a["order_id"])
    a = await db.schedule_amendments.find_one({"_id": a["_id"]})
    return {"amendment": schedule_amendments.view(a, await _names(db, {a["requested_by"], a.get("decided_by")}))}


@router.post("/schedule-amendments/{amendment_id}/cancel")
async def cancel_schedule_amendment(amendment_id: str, body: ReasonIn, request: Request, db: DbDep, auth: AmendSchedules) -> dict:
    a = await _get(db, "schedule_amendments", amendment_id, "Amendment")
    a = await schedule_amendments.cancel(db, a, reason=body.reason, actor=auth.user, req=request)
    return {"amendment": schedule_amendments.view(a, await _names(db, {a["requested_by"]}))}


@router.post("/orders/{order_id}/cancel")
async def cancel_order(order_id: str, body: ReasonIn, request: Request, db: DbDep, settings: SettingsDep, auth: CancelOrders) -> dict:
    """Cancel an order that has not shipped (P6). Stored together with its audit event (app/audited.py); the stock is
    released and the buyer told as durable follow-ups. Payments awaiting verification must be settled first (verified,
    rejected or voided). Verified payments are never touched: their money goes back through the refund workflow
    (app/refunds.py), and finance is told a refund is due."""
    o = await _get(db, "orders", order_id, "Order")
    if o["status"] not in orders.CANCELLABLE:
        raise ApiError(409, "invalid_transition", "This order can no longer be cancelled this way (a shipped order, or one in fulfilment: "
                                                  "cancel its shipment first).")
    pending = await db.payments.count_documents({"order_id": o["_id"], "status": PS.PENDING.value})
    if pending:
        await audit.record(db, "order.cancel_refused", request=request, actor=auth.user, target_type="order", target_id=o["_id"],
                           reason="payments_pending", pending=pending)
        raise ApiError(409, "payments_pending", f"{pending} payment(s) on this order await verification. Verify, reject or void them "
                                                "before cancelling the order.")
    verified, _ = await orders.payment_totals(db, o)
    now = datetime.now(UTC)
    held = money.money_str(verified, o["currency"])
    event = audit.build_event("order.cancelled", request=request, actor=auth.user, target_type="order", target_id=o["_id"], reason=body.reason,
                              before={"status": o["status"]}, after={"status": OS.CANCELLED.value}, verified_payments=held)
    text = body.reason + (f"\n\nPayments received ({held} {o['currency']}) will be refunded; you will be told when the refund is sent."
                          if verified > 0 else "")
    after = [followups.spec("order.release_stock", order_id=o["_id"], note=body.reason),
             *followups.org_notice(o["organization_id"], kind="order.cancelled", level="warning", title=f"Order {o['reference']} was cancelled",
                                   body=text, link=f"/portal/orders/{o['_id']}")]
    if verified > 0:
        after += followups.staff_notice(await staff_with(db, Permission.PAYMENTS_REFUND), exclude=auth.user["_id"], kind="order.refund_due",
                                        level="action", title=f"Refund due: {o['reference']} was cancelled",
                                        body=f"Verified payments of {held} {o['currency']} are held for a cancelled order.",
                                        link=f"/admin/payments?order_id={o['_id']}")
    updated = await audited.apply(
        db, "orders", query={"_id": o["_id"], "status": {"$in": sorted(orders.CANCELLABLE)}},
        update={"$set": {"status": OS.CANCELLED.value, "closed_at": now, "updated_at": now}, "$inc": {"version": 1},
                "$push": {"history": {"status": OS.CANCELLED.value, "note": body.reason, "actor_id": auth.user["_id"], "at": now}}},
        event=event, follow_ups=after)
    if updated is None:
        raise ApiError(409, "invalid_transition", "This order has changed. Reload it.")
    await followups.run_due(db, settings, source_id=o["_id"])
    return {"order": await _order_detail(db, updated, auth), "refund_due": held if verified > 0 else None}


# ---------------------------------------------------------------- payments (shared with the buyer portal)


async def record_payment(db, settings: Settings, request: Request, order: dict[str, Any], body: PaymentIn, files: list[UploadFile],
                         types: list[str], actor: dict[str, Any], *, source: str) -> tuple[dict[str, Any], bool]:
    """Record (staff) or report (buyer) a payment under the order's payment lock (app/payment_locks.py): the order's
    status and unreported amount are checked again under the lock, so payments sent at the same time can never take the
    reported total beyond the order total. Returns (payment, created); created is False when the submission repeats an
    earlier one with the same `client_token` (the stored payment is returned and nothing is stored again)."""
    if order["status"] in {OS.REJECTED, OS.CANCELLED}:
        raise ApiError(409, "invalid_state", "Payments cannot be recorded for a rejected or cancelled order.")
    validated = await documents.validate_uploads(settings, files, types, required=source == "buyer", allowed_types=PAYMENT_DOCUMENT_TYPES)
    amount = money.round_money(body.value, order["currency"])

    def same_request(p: dict[str, Any]) -> bool:
        return (money.from_bson(p["amount"]) == amount and p["payment_date"].date() == body.payment_date and p["method"] == body.method
                and p["transaction_reference"] == body.transaction_reference)

    token_query = {"order_id": order["_id"], "recorded_by": actor["_id"], "client_token": body.client_token}
    if body.client_token and (existing := await db.payments.find_one(token_query)) is not None:
        # A repeat that finds its payment stored uploads nothing; the same check runs again under the lock.
        if not same_request(existing):
            raise ApiError(409, "idempotency_conflict",
                           "This submission was already used for a different payment. Reload the order and check its payments.")
        return existing, False
    payment_id = ObjectId()
    stored = []
    if validated:
        stored = await documents.store(db, validated, organization_id=order["organization_id"], uploaded_by=actor["_id"],
                                       bucket_name=PAYMENT_DOCUMENT_BUCKET, metadata={"payment_id": payment_id})

    async def prepare(current: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
        now = datetime.now(UTC)
        payment = {
            "_id": payment_id, "reference": await next_reference(db, "PAY"), "order_id": current["_id"],
            "organization_id": current["organization_id"], "amount": money.to_bson(amount), "currency": current["currency"],
            "payment_date": orders.as_datetime(body.payment_date), "method": body.method, "transaction_reference": body.transaction_reference,
            "transaction_reference_key": bank_refs.key(body.transaction_reference), "status": PS.PENDING.value, "source": source, "recorded_by": actor["_id"], "note": body.note, "verification": None, "rejection": None,
            "client_token": body.client_token,
            "history": [{"status": PS.PENDING.value, "note": body.note, "actor_id": actor["_id"], "at": now}], "created_at": now, "updated_at": now,
        }
        event = audit.build_event("payment.recorded", request=request, actor=actor, target_type="payment", target_id=payment_id,
                                  order=current["reference"], amount=str(payment["amount"]), source=source, documents=[str(i) for i in stored])
        notice = followups.staff_notice(await staff_with(db, Permission.PAYMENTS_VERIFY), exclude=actor["_id"], kind="payment.recorded",
                                        level="action", title=f"Payment {payment['reference']} to verify",
                                        body=f"{current['reference']} · {payment['amount']} {payment['currency']}",
                                        link="/admin/payments?status=pending_verification")
        return payment, event, followups.build(event, "payments", now, notice)

    try:
        payment, created = await payment_locks.record(db, order["_id"], amount, recorder_id=actor["_id"], client_token=body.client_token,
                                                      same_request=same_request, prepare=prepare)
    except BaseException:
        await _discard_unused_documents(db, payment_id, stored)
        raise
    if not created:
        await _discard_unused_documents(db, payment_id, stored)
    await followups.run_due(db, settings, source_id=payment["_id"])
    return payment, created


async def _discard_unused_documents(db, payment_id: ObjectId, stored: list[ObjectId]) -> None:
    """Remove documents uploaded for a payment that was not created (refused, or a repeat of a stored one). Kept when the
    payment exists or is still to be completed from the order's payment-lock intent."""
    if not stored or await db.payments.find_one({"_id": payment_id}, {"_id": 1}) is not None:
        return
    if await db.payment_locks.find_one({"intent.payment._id": payment_id}, {"_id": 1}) is not None:
        return
    bucket = documents.document_bucket(db, PAYMENT_DOCUMENT_BUCKET)
    for file_id in stored:
        try:
            await bucket.delete(file_id)
        except Exception:  # noqa: BLE001  an orphan file is harmless: it is only ever listed through its payment
            pass


async def payment_documents(db, payment_id: ObjectId) -> list[dict[str, Any]]:
    return await documents.list_files(db, PAYMENT_DOCUMENT_BUCKET, {"metadata.payment_id": payment_id})


@router.post("/orders/{order_id}/payments", status_code=201)
async def staff_record_payment(
    order_id: str, request: Request, response: Response, db: DbDep, settings: SettingsDep, auth: RecordPayments,
    payload: Annotated[str, Form(max_length=10_000)],
    documents_: Annotated[list[UploadFile], File(alias="documents")] = [],  # noqa: B006
    document_types: Annotated[list[str], Form()] = [],  # noqa: B006
) -> dict:
    o = await _get(db, "orders", order_id, "Order")
    p, created = await record_payment(db, settings, request, o, parse_payload(PaymentIn, payload), documents_, document_types, auth.user,
                                      source="staff")
    if not created:
        response.status_code = 200  # a repeat of a stored submission: the same payment, nothing stored again
    names = await _names(db, {auth.user["_id"]})
    return {"payment": orders.payment_view(p, staff=True, order_ref=o["reference"], names=names, documents=await payment_documents(db, p["_id"])),
            "duplicate": not created}


# ------------------------------------------------------------------ payment and shipment search
# Search runs in the database: filters become one query, the page is skip/limit over an indexed sort, and the order and
# buyer lookups return ids only (capped). Nothing loads the whole collection.

LOOKUP_CAP = 500  # most orders or buyer companies one search term may match; the guide documents the cap
PaymentSort = Literal["recent", "oldest", "paid_desc", "paid_asc"]
PaymentDateField = Literal["paid", "recorded"]
ShipmentSort = Literal["updated", "created", "eta"]
ShipmentDateField = Literal["created", "dispatched", "eta", "delivered"]
_PAYMENT_SORTS: dict[str, list[tuple[str, int]]] = {
    "recent": [("created_at", -1), ("_id", -1)], "oldest": [("created_at", 1), ("_id", 1)],
    "paid_desc": [("payment_date", -1), ("_id", -1)], "paid_asc": [("payment_date", 1), ("_id", 1)],
}
_PAYMENT_DATES = {"paid": "payment_date", "recorded": "created_at"}
_SHIPMENT_SORTS: dict[str, list[tuple[str, int]]] = {
    "updated": [("updated_at", -1), ("_id", -1)], "created": [("created_at", -1), ("_id", -1)], "eta": [("eta", 1), ("_id", 1)],
}
_SHIPMENT_DATES = {"created": "created_at", "dispatched": "dispatch_date", "eta": "eta", "delivered": "delivered_at"}


def _contains(text: str) -> re.Pattern[str]:
    """Case-insensitive substring match of the literal text (regex characters are escaped, so input cannot inject a pattern)."""
    return re.compile(re.escape(text.strip()), re.IGNORECASE)


def check_date_range(date_from: date | None, date_to: date | None) -> None:
    """The one search rule FastAPI cannot check on its own (types, lengths and whitelists are checked before the
    handler runs). Exports call it before counting the request against the export rate limit."""
    if date_from and date_to and date_to < date_from:
        raise ApiError(422, "validation_error", "The end date is before the start date.", fields={"to": "Choose a later date."})


async def _search_query(db, *, q: str | None, order: str | None, buyer: str | None, date_field: str, date_from: date | None,
                        date_to: date | None, own_fields: tuple[str, ...]) -> dict[str, Any]:
    """The filter shared by the payment and shipment lists (and their CSV exports).
    q: the record's own references (`own_fields`), its order reference or its buyer's name. order: the order reference.
    buyer: the buyer company's legal name. Dates are whole days in UTC, both ends inclusive."""
    check_date_range(date_from, date_to)
    parts: list[dict[str, Any]] = []
    if q and q.strip():
        pattern = _contains(q)
        order_ids = [o["_id"] async for o in db.orders.find({"$or": [{"reference": pattern}, {"buyer.legal_name": pattern}]}, {"_id": 1}).limit(LOOKUP_CAP)]
        parts.append({"$or": [*({f: pattern} for f in own_fields), {"order_id": {"$in": order_ids}}]})
    if order and order.strip():
        parts.append({"order_id": {"$in": [o["_id"] async for o in db.orders.find({"reference": _contains(order)}, {"_id": 1}).limit(LOOKUP_CAP)]}})
    if buyer and buyer.strip():
        org_ids = [o["_id"] async for o in db.organizations.find({"legal_name": _contains(buyer)}, {"_id": 1}).limit(LOOKUP_CAP)]
        parts.append({"organization_id": {"$in": org_ids}})
    if date_from or date_to:
        span: dict[str, datetime] = {}
        if date_from:
            span["$gte"] = datetime.combine(date_from, time.min, UTC)
        if date_to:
            span["$lt"] = datetime.combine(date_to + timedelta(days=1), time.min, UTC)
        parts.append({date_field: span})
    return {"$and": parts} if parts else {}


async def _status_counts(collection, query: dict[str, Any]) -> dict[str, int]:
    """Counts per status for the current search (ignoring the status filter itself), for the status chips."""
    return {c["_id"]: c["n"] async for c in await collection.aggregate([{"$match": query}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}])}


@router.get("/payments")
async def list_payments(
    db: DbDep, auth: ViewPayments,
    status: Annotated[PaymentStatus | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    order: Annotated[str | None, Query(max_length=40)] = None,
    buyer: Annotated[str | None, Query(max_length=100)] = None,
    date_field: Annotated[PaymentDateField, Query()] = "paid",
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    sort: Annotated[PaymentSort, Query()] = "recent",
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict:
    """Payments, newest first by default. q matches the payment reference, the buyer's transaction reference, the bank
    reference recorded at verification, the order reference or the buyer's name."""
    base = await _search_query(db, q=q, order=order, buyer=buyer, date_field=_PAYMENT_DATES[date_field], date_from=date_from,
                               date_to=date_to, own_fields=("reference", "transaction_reference", "verification.bank_reference"))
    query = {**base, "status": status.value} if status else base
    total = await db.payments.count_documents(query)
    rows = [p async for p in db.payments.find(query).sort(_PAYMENT_SORTS[sort]).skip((page - 1) * page_size).limit(page_size)]
    refs = {o["_id"]: o async for o in db.orders.find({"_id": {"$in": [p["order_id"] for p in rows]}}, {"reference": 1, "buyer.legal_name": 1})}
    names = await _names(db, {p["recorded_by"] for p in rows} | {(p.get("verification") or {}).get("by") for p in rows})
    counts = await _status_counts(db.payments, base)
    items = []
    for p in rows:
        o = refs.get(p["order_id"], {})
        view = orders.payment_view(p, staff=True, order_ref=o.get("reference"), names=names)
        view["buyer"] = (o.get("buyer") or {}).get("legal_name")
        review = _review_blocked(p, auth)
        view["can_verify"] = view["can_reject"] = review is None
        view["review_blocked"] = review if Permission.PAYMENTS_VERIFY in auth.permissions and p["status"] == PS.PENDING else None
        items.append(view)
    return {"items": items, "total": total, "page": page, "page_size": page_size, "status_counts": counts}


@router.get("/payments/{payment_id}/documents/{document_id}")
async def payment_document(payment_id: str, document_id: str, request: Request, db: DbDep, auth: ViewPayments) -> Response:
    p = await _get(db, "payments", payment_id, "Payment")
    doc, data = await documents.open_file(db, PAYMENT_DOCUMENT_BUCKET, {"metadata.payment_id": p["_id"]}, document_id)
    await audit.record(db, "payment.document_downloaded", request=request, actor=auth.user, target_type="payment", target_id=p["_id"], document=document_id)
    return file_response(doc, data)


FOUR_EYES_REVIEW = ("You recorded this payment, so you cannot verify it or mark it as not received. Another finance user, or a "
                    "super administrator who did not record it, has to review it.")


def _review_blocked(p: dict[str, Any], auth: Auth) -> str | None:
    """Why this person cannot verify or reject (mark as not received) this payment now (None: they can). P4 four-eyes: the
    person who recorded a payment never reviews it, whatever their role (super administrators included; there is no
    bypass). The verify and reject endpoints enforce the same rules."""
    if Permission.PAYMENTS_VERIFY not in auth.permissions:
        return "You do not have permission to review payments."
    if p["status"] != PS.PENDING:
        return "Only a payment awaiting verification can be reviewed; verified, rejected and voided payments are final."
    if p["recorded_by"] == auth.user["_id"]:
        return FOUR_EYES_REVIEW
    return None


async def _refuse_own_review(db, request: Request, auth: Auth, p: dict[str, Any], attempted: str) -> None:
    """P4: refuse the recorder's own verification or rejection, after recording the refused attempt in the audit log
    (`payment.verify_refused` / `payment.reject_refused`, outcome `denied`). The refusal stands even if that audit
    record cannot be written: refusing is the safe outcome, so it is never turned into a 503."""
    if p["recorded_by"] != auth.user["_id"]:
        return
    try:
        await audit.record(db, attempted, request=request, actor=auth.user, target_type="payment", target_id=p["_id"], outcome="denied",
                           refused="four_eyes", reference=p["reference"], status=p["status"])
    except audit.AuditWriteError:
        pass  # logged critically by audit.insert_event; the attempt is still refused
    raise ApiError(403, "four_eyes", FOUR_EYES_REVIEW)


def _void_blocked(p: dict[str, Any], auth: Auth) -> str | None:
    """Why this person cannot void this payment now (None: they can). The void endpoint enforces the same rules."""
    if Permission.PAYMENTS_VOID not in auth.permissions:
        return "You do not have permission to void payments."
    if p["status"] != PS.PENDING:
        return "Only a payment awaiting verification can be voided; verified, rejected and voided payments are final."
    if p["recorded_by"] == auth.user["_id"]:
        return "You recorded this payment, so another person has to void it."
    return None


@router.get("/payments/{payment_id}")
async def get_payment(payment_id: str, db: DbDep, auth: ViewPayments) -> dict:
    p = await _get(db, "payments", payment_id, "Payment")
    o = await db.orders.find_one({"_id": p["order_id"]})
    names = await _names(db, {p["recorded_by"], (p.get("verification") or {}).get("by"), (p.get("rejection") or {}).get("by"),
                              (p.get("void") or {}).get("by")} | {h.get("actor_id") for h in p["history"]})
    view = orders.payment_view(p, staff=True, order_ref=o["reference"] if o else None, names=names, documents=await payment_documents(db, p["_id"]))
    review = _review_blocked(p, auth)
    view["can_verify"] = view["can_reject"] = review is None
    view["review_blocked"] = review if Permission.PAYMENTS_VERIFY in auth.permissions and p["status"] == PS.PENDING else None
    blocked = _void_blocked(p, auth)
    view["can_void"] = blocked is None
    view["void_blocked"] = blocked if Permission.PAYMENTS_VOID in auth.permissions and p["status"] == PS.PENDING else None
    # P5-D: other payments quoting the same transaction reference, for the verifier to check (a warning, not a block).
    view["duplicate_warnings"] = await bank_refs.warnings(db, p) if p["status"] == PS.PENDING else []
    # P6: refunds against this payment (the payment itself is never changed by them).
    rows = [r async for r in db.refunds.find({"payment_id": p["_id"]}).sort("created_at", -1)]
    rnames = await _names(db, {x for r in rows for x in (r["requested_by"], r.get("decided_by"), (r.get("paid") or {}).get("by"),
                                                       *(h.get("actor_id") for h in r.get("history", [])))})
    view["refunds"] = [refunds.view(r, rnames) for r in rows]
    view["refund_eligible"] = money.money_str(refunds.eligible(p), p["currency"])
    view["refunded"] = money.money_str(refunds.refunded(p), p["currency"])
    view["can_refund"] = Permission.PAYMENTS_REFUND in auth.permissions and refunds.eligible(p) > 0
    view["history"] = [{"status": h["status"], "note": h.get("note"), "actor": names.get(h.get("actor_id")), "at": accounts.iso(h["at"]),
                        "refund_status": h.get("refund_status")} for h in p["history"]]
    if o:
        view["buyer"] = (o.get("buyer") or {}).get("legal_name")
        view["order"].update(status=o["status"], total=money.money_str(money.from_bson(o["total"]), o["currency"]))
        siblings = [x async for x in db.payments.find({"order_id": o["_id"]}, {"amount": 1, "status": 1, "verification.at": 1, "created_at": 1})]
        view["order_payments"] = orders.public_summary(await orders.payment_summary(db, o))
        view["schedule_position"] = orders.payment_position(o, siblings, p)
    if Permission.AUDIT_VIEW in auth.permissions:
        logs = [x async for x in db.audit_logs.find({"target.type": "payment", "target.id": p["_id"]}).sort("created_at", -1).limit(100)]
        lnames = await _names(db, {(x.get("actor") or {}).get("id") for x in logs})
        view["audit"] = [{"action": x["action"], "actor": lnames.get((x.get("actor") or {}).get("id")), "at": accounts.iso(x["created_at"]),
                          "reason": x.get("reason")} for x in logs]
    return {"payment": view}


async def _payment_transition(db, p: dict[str, Any], target: PaymentStatus, actor: dict[str, Any], set_fields: dict[str, Any], note: str | None,
                              *, now: datetime, event: dict[str, Any], follow_ups: list[dict[str, Any]]) -> dict[str, Any]:
    """Decide a pending payment, saved together with its audit `event` and its `follow_ups` (the buyer's notice and
    email; app/audited.py, app/followups.py): the change never stands without its audit record, and the buyer hears of
    it only once both are stored. Matching on the pending status makes concurrent decisions safe, and matching on a
    different recorder makes the four-eyes rule part of the same atomic update (the routes check it first)."""
    updated = await audited.apply(
        db, "payments", query={"_id": p["_id"], "status": PS.PENDING.value, "recorded_by": {"$ne": actor["_id"]}},
        update={"$set": {"status": target.value, "updated_at": now, **set_fields},
                "$push": {"history": {"status": target.value, "note": note, "actor_id": actor["_id"], "at": now}}},
        event=event, follow_ups=follow_ups,
    )
    if updated is None:
        if p["recorded_by"] == actor["_id"]:
            raise ApiError(403, "four_eyes", "You recorded this payment, so another person has to decide it.")
        raise ApiError(409, "invalid_transition", "This payment has already been decided.")
    return updated


@router.post("/payments/{payment_id}/verify")
async def verify_payment(payment_id: str, body: PaymentVerifyIn, request: Request, db: DbDep, settings: SettingsDep, auth: VerifyPayments) -> dict:
    p = await _get(db, "payments", payment_id, "Payment")
    await _refuse_own_review(db, request, auth, p, "payment.verify_refused")
    o = await db.orders.find_one({"_id": p["order_id"]})
    if p["status"] == PS.PENDING and o and o["status"] in {OS.CANCELLED, OS.REJECTED}:
        await audit.record(db, "payment.verify_refused", request=request, actor=auth.user, target_type="payment", target_id=p["_id"],
                           reason="order_closed", order=o["reference"], order_status=o["status"])
        raise ApiError(409, "order_closed", f"Order {o['reference']} is {o['status']}: its payments can no longer be verified. Reject or void "
                                            "this payment instead.")
    if p["status"] == PS.PENDING:
        await _refuse_duplicate_transfer(db, request, auth, p, body.bank_reference)
    now = datetime.now(UTC)
    event = audit.build_event("payment.verified", request=request, actor=auth.user, target_type="payment", target_id=p["_id"],
                              before={"status": PS.PENDING.value}, after={"status": PS.VERIFIED.value},
                              order=o["reference"], bank_reference=body.bank_reference)
    # The buyer's notice is decided now and sent once the verification and its audit record are stored: the order's
    # position with this payment counted as verified.
    value = money.from_bson(p["amount"])
    verified, pending = await orders.payment_totals(db, o)
    paid = orders.summarize_payments(o, verified + value, max(pending - value, Decimal(0)))["status"] == "paid"
    amount = money.money_str(value, p["currency"])
    after = followups.org_notice(p["organization_id"], kind="payment.verified", title=f"Payment received for {o['reference']}",
                                 body=f"We have confirmed your payment of {amount} {p['currency']} (reference {p['reference']})."
                                      + (" The order is now fully paid." if paid else ""),
                                 link=f"/portal/orders/{o['_id']}")
    try:
        p = await _payment_transition(db, p, PS.VERIFIED, auth.user, {"verification": {
            "by": auth.user["_id"], "at": now, "bank_reference": body.bank_reference, "bank_reference_key": bank_refs.key(body.bank_reference),
            "received_on": orders.as_datetime(body.received_on), "note": body.note}}, body.note, now=now, event=event, follow_ups=after)
    except DuplicateKeyError:  # another verification with the same bank reference won the race (unique index): nothing stored
        await _refuse_duplicate_transfer(db, request, auth, p, body.bank_reference)
        raise ApiError(409, "duplicate_bank_transfer", "This bank reference was just used to verify another payment.") from None
    await followups.run_due(db, settings, source_id=p["_id"])
    return await get_payment(payment_id, db, auth)


async def _refuse_duplicate_transfer(db, request: Request, auth: Auth, p: dict[str, Any], bank_reference: str) -> None:
    """P5-D: one bank transfer verifies one payment. Refuse (and audit) a verification whose bank reference already
    verified another payment. No override exists: that authority is a business decision not yet made (app/bank_refs.py)."""
    holders = await bank_refs.verified_with_bank_reference(db, bank_reference, exclude=p["_id"])
    if not holders:
        return
    held = holders[0]
    await audit.record(db, "payment.verify_refused", request=request, actor=auth.user, target_type="payment", target_id=p["_id"],
                       reason="duplicate_bank_reference", bank_reference=bank_reference, already_verifies=held["reference"],
                       other_payment_id=str(held["_id"]))
    raise ApiError(409, "duplicate_bank_transfer",
                   f"Bank reference {bank_reference} already verifies payment {held['reference']}. One bank transfer can verify only "
                   "one payment: check the bank statement for this payment's own transfer.",
                   reasons=[f"{h['reference']}: {(h.get('verification') or {}).get('bank_reference')}" for h in holders])


@router.post("/payments/{payment_id}/reject")
async def reject_payment(payment_id: str, body: ReasonIn, request: Request, db: DbDep, settings: SettingsDep, auth: VerifyPayments) -> dict:
    p = await _get(db, "payments", payment_id, "Payment")
    await _refuse_own_review(db, request, auth, p, "payment.reject_refused")
    now = datetime.now(UTC)
    event = audit.build_event("payment.rejected", request=request, actor=auth.user, target_type="payment", target_id=p["_id"], reason=body.reason,
                              before={"status": PS.PENDING.value}, after={"status": PS.REJECTED.value})
    after = followups.org_notice(p["organization_id"], kind="payment.rejected", level="warning",
                                 title=f"Payment {p['reference']} could not be confirmed",
                                 body=f"We could not match this payment to a receipt in our bank account.\n\n{body.reason}",
                                 link=f"/portal/orders/{p['order_id']}")
    p = await _payment_transition(db, p, PS.REJECTED, auth.user, {"rejection": {"by": auth.user["_id"], "at": now, "reason": body.reason}}, body.reason,
                                  now=now, event=event, follow_ups=after)
    await followups.run_due(db, settings, source_id=p["_id"])
    return await get_payment(payment_id, db, auth)


@router.post("/payments/{payment_id}/void")
async def void_payment(payment_id: str, body: ReasonIn, request: Request, db: DbDep, settings: SettingsDep, auth: VoidPayments) -> dict:
    """Void a payment that is still awaiting verification (recorded in error, a duplicate, or a report the buyer
    withdrew). Verified, rejected and already voided payments are final and cannot be voided. Nothing is deleted:
    the payment keeps its amount, references, documents and history, and stops counting as reported."""
    p = await _get(db, "payments", payment_id, "Payment")
    if p["status"] != PS.PENDING:
        raise ApiError(409, "invalid_transition", "Only a payment awaiting verification can be voided; this one is final.")
    if p["recorded_by"] == auth.user["_id"]:
        raise ApiError(403, "four_eyes", "You recorded this payment, so another person has to void it.")
    now = datetime.now(UTC)
    o = await db.orders.find_one({"_id": p["order_id"]}, {"reference": 1})
    event = audit.build_event("payment.voided", request=request, actor=auth.user, target_type="payment", target_id=p["_id"], reason=body.reason,
                              before={"status": PS.PENDING.value}, after={"status": PS.CANCELLED.value},
                              order=o["reference"] if o else None, reference=p["reference"],
                              amount=money.money_str(money.from_bson(p["amount"]), p["currency"]), currency=p["currency"],
                              transaction_reference=p["transaction_reference"], source=p["source"])
    after = followups.org_notice(
        p["organization_id"], kind="payment.voided", level="warning", title=f"Payment {p['reference']} was voided",
        body=f"The payment report {p['reference']} ({money.money_str(money.from_bson(p['amount']), p['currency'])} {p['currency']}, "
             f"reference {p['transaction_reference']}) was voided and no longer counts towards the order.\n\n{body.reason}",
        link=f"/portal/orders/{p['order_id']}")
    p = await _payment_transition(db, p, PS.CANCELLED, auth.user, {"void": {"by": auth.user["_id"], "at": now, "reason": body.reason}}, body.reason,
                                  now=now, event=event, follow_ups=after)
    await followups.run_due(db, settings, source_id=p["_id"])
    return await get_payment(payment_id, db, auth)


# ---------------------------------------------------------------- refunds (P6, app/refunds.py)


async def _refund(db, refund_id: str) -> dict[str, Any]:
    return await _get(db, "refunds", refund_id, "Refund")


async def _refund_detail(db, r: dict[str, Any]) -> dict[str, Any]:
    names = await _names(db, {r["requested_by"], r.get("decided_by"), (r.get("paid") or {}).get("by"),
                              *(h.get("actor_id") for h in r.get("history", []))})
    return {"refund": refunds.view(r, names)}


@router.get("/refunds")
async def list_refunds(db: DbDep, auth: ViewPayments, status: Annotated[str | None, Query(pattern="^(requested|approved|rejected|cancelled|paid)$")] = None,
                       order_id: Annotated[str | None, Query(pattern="^[0-9a-f]{24}$")] = None) -> dict:
    query: dict[str, Any] = {}
    if status:
        query["status"] = status
    if order_id:
        query["order_id"] = ObjectId(order_id)
    rows = [r async for r in db.refunds.find(query).sort("created_at", -1).limit(200)]
    names = await _names(db, {x for r in rows for x in (r["requested_by"], r.get("decided_by"))})
    return {"items": [refunds.view(r, names) for r in rows]}


@router.get("/refunds/{refund_id}")
async def get_refund(refund_id: str, db: DbDep, auth: ViewPayments) -> dict:
    return await _refund_detail(db, await _refund(db, refund_id))


@router.post("/payments/{payment_id}/refunds", status_code=201)
async def request_refund(payment_id: str, body: RefundIn, request: Request, db: DbDep, settings: SettingsDep, auth: RefundPayments) -> dict:
    p = await _get(db, "payments", payment_id, "Payment")
    o = await db.orders.find_one({"_id": p["order_id"]}, {"reference": 1})
    doc = await refunds.request(db, p, o, amount=body.value, reason=body.reason, actor=auth.user, req=request)
    await followups.run_due(db, settings, source_id=p["_id"])
    stored = await db.refunds.find_one({"_id": doc["_id"]})
    return await _refund_detail(db, stored or doc)


async def _after_refund_step(db, settings, r: dict[str, Any]) -> dict:
    await followups.run_due(db, settings, source_id=r["payment_id"])
    return await _refund_detail(db, await _refund(db, str(r["_id"])))


@router.post("/refunds/{refund_id}/decision")
async def decide_refund(refund_id: str, body: RefundDecisionIn, request: Request, db: DbDep, settings: SettingsDep, auth: RefundPayments) -> dict:
    r = await _refund(db, refund_id)
    await refunds.decide(db, r, approve=body.decision == "approve", note=body.note, actor=auth.user, req=request)
    return await _after_refund_step(db, settings, r)


@router.post("/refunds/{refund_id}/cancel")
async def cancel_refund(refund_id: str, body: ReasonIn, request: Request, db: DbDep, settings: SettingsDep, auth: RefundPayments) -> dict:
    r = await _refund(db, refund_id)
    await refunds.cancel(db, r, reason=body.reason, actor=auth.user, req=request)
    return await _after_refund_step(db, settings, r)


@router.post("/refunds/{refund_id}/paid")
async def refund_paid(refund_id: str, body: RefundPaidIn, request: Request, db: DbDep, settings: SettingsDep, auth: RefundPayments) -> dict:
    r = await _refund(db, refund_id)
    await refunds.mark_paid(db, r, bank_reference=body.bank_reference, paid_on=body.paid_on, note=body.note, actor=auth.user, req=request)
    return await _after_refund_step(db, settings, r)


# ---------------------------------------------------------------- shipments


async def shipment_documents(db, shipment_id: ObjectId) -> list[dict[str, Any]]:
    return await documents.list_files(db, SHIPMENT_DOCUMENT_BUCKET, {"metadata.shipment_id": shipment_id})


TRANSITIONS: dict[str, set[str]] = {
    SS.PENDING: {SS.PREPARING, SS.CANCELLED},
    SS.PREPARING: {SS.READY, SS.CANCELLED},
    SS.READY: {SS.DISPATCHED, SS.PREPARING, SS.CANCELLED},
    SS.DISPATCHED: {SS.IN_TRANSIT, SS.DELAYED, SS.DELIVERED},
    SS.IN_TRANSIT: {SS.DELAYED, SS.DELIVERED},
    SS.DELAYED: {SS.IN_TRANSIT, SS.DELIVERED},
}
STATUS_TEXT = {
    SS.PREPARING: "Being prepared", SS.READY: "Ready for dispatch", SS.DISPATCHED: "Dispatched", SS.IN_TRANSIT: "In transit",
    SS.DELIVERED: "Delivered", SS.DELAYED: "Delayed", SS.CANCELLED: "Cancelled", SS.PENDING: "Shipment created",
}


async def _shipment_detail(db, s: dict[str, Any], auth: Auth) -> dict[str, Any]:
    o = await db.orders.find_one({"_id": s["order_id"]})
    names = await _names(db, {e.get("actor_id") for e in s["events"]})
    view = orders.shipment_view(s, staff=True, order_ref=o["reference"] if o else None, documents=await shipment_documents(db, s["_id"]), names=names)
    manage = Permission.SHIPMENTS_MANAGE in auth.permissions
    view["next_statuses"] = sorted(TRANSITIONS.get(s["status"], set())) if manage else []
    view["can_edit"] = manage and s["status"] not in {SS.DELIVERED, SS.CANCELLED}
    view["payment"] = orders.public_summary(await orders.payment_summary(db, o)) if o else None
    view["missing_documents"] = sorted(set(REQUIRED_SHIPMENT_DOCUMENTS) - await _documents_on_file(db, s["_id"]))
    return view


@router.post("/orders/{order_id}/shipments", status_code=201)
async def create_shipment(order_id: str, body: ShipmentCreateIn, request: Request, db: DbDep, settings: SettingsDep,
                          auth: ManageShipments) -> dict:
    """Prepare the order's shipment (P5-E: crash-safe and idempotent). The order's move into fulfilment is the deciding,
    audited change (app/audited.py); the shipment, with a fixed id, and its audit event are its follow-up
    (app/followups.py), stored together with it and created right after, or by recovery if the request stops in between.
    A unique index allows one open shipment per order, and a repeat finds the order already in fulfilment."""
    o = await _get(db, "orders", order_id, "Order")
    existing = await db.shipments.find_one({"order_id": o["_id"], "status": {"$ne": SS.CANCELLED.value}}, {"_id": 1})
    if existing:
        raise ApiError(409, "shipment_exists", f"This order already has an open shipment ({existing['_id']}).")
    if o["status"] != OS.APPROVED:
        raise ApiError(409, "not_approved", "A shipment can only be prepared for an order with every approval given.")
    now = datetime.now(UTC)
    lines = [{"product_id": line["product_id"], "product": line["product"], "batch_id": a["batch_id"], "batch_number": a["batch_number"],
              "expiry_date": a["expiry_date"], "quantity": a["quantity"], "unit": line["unit"], "reservation_id": a["reservation_id"]}
             for line in o["lines"] for a in line["allocations"]]
    s = {
        "_id": ObjectId(), "organization_id": o["organization_id"], "order_id": o["_id"], "open_order_id": o["_id"],
        "reference": await next_reference(db, "SH"), "status": SS.PENDING.value,
        "destination": {"country": o["destination_country"], "location": o.get("delivery_location")},
        "shipping_method": body.shipping_method, "carrier": body.carrier, "tracking_reference": None, "dispatch_date": None,
        "eta": orders.as_datetime(body.eta) if body.eta else None, "delivered_at": None, "delay_reason": None, "lines": lines,
        "events": [{"status": SS.PENDING.value, "at": now, "note": None, "location": None, "actor_id": auth.user["_id"]}],
        "last_event": {"description": STATUS_TEXT[SS.PENDING], "location": None, "at": now},
        "created_by": auth.user["_id"], "version": 1, "created_at": now, "updated_at": now,
    }
    ev_order = audit.build_event("order.in_fulfilment", request=request, actor=auth.user, target_type="order", target_id=o["_id"],
                                 before={"status": OS.APPROVED.value}, after={"status": OS.IN_FULFILMENT.value}, shipment=s["reference"])
    ev_ship = audit.build_event("shipment.created", request=request, actor=auth.user, target_type="shipment", target_id=s["_id"],
                                order=o["reference"])
    await shipment_checkpoint("before_order_update")
    moved = await audited.apply(
        db, "orders", query={"_id": o["_id"], "status": OS.APPROVED.value},
        update={"$set": {"status": OS.IN_FULFILMENT.value, "updated_at": now}, "$inc": {"version": 1},
                "$push": {"history": {"status": OS.IN_FULFILMENT.value, "note": "Shipment created.", "actor_id": auth.user["_id"], "at": now}}},
        event=ev_order, follow_ups=[followups.spec("record.insert", collection="shipments", document=s, event=ev_ship)])
    if moved is None:
        raise ApiError(409, "invalid_transition", "This order has changed (another shipment may have been created). Reload it.")
    await shipment_checkpoint("after_order_update")
    await followups.run_due(db, settings, source_id=o["_id"])
    created = await db.shipments.find_one({"_id": s["_id"]})
    if created is None:
        raise ApiError(503, "shipment_pending", "The order is now in fulfilment and its shipment is being created. It will appear "
                                                "shortly; do not create another one.")
    return {"shipment": await _shipment_detail(db, created, auth)}


async def shipment_checkpoint(point: str) -> None:
    """A named point in shipment creation. Does nothing; tests replace it to simulate a crash there."""
    return None


@router.get("/shipments")
async def list_shipments(
    db: DbDep, auth: ViewShipments,
    status: Annotated[ShipmentStatus | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    order: Annotated[str | None, Query(max_length=40)] = None,
    buyer: Annotated[str | None, Query(max_length=100)] = None,
    date_field: Annotated[ShipmentDateField, Query()] = "created",
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    sort: Annotated[ShipmentSort, Query()] = "updated",
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict:
    """Shipments, most recently updated first by default. q matches the shipment reference, the carrier's tracking
    reference, the carrier, the order reference or the buyer's name."""
    base = await _search_query(db, q=q, order=order, buyer=buyer, date_field=_SHIPMENT_DATES[date_field], date_from=date_from,
                               date_to=date_to, own_fields=("reference", "tracking_reference", "carrier"))
    query = {**base, "status": status.value} if status else base
    total = await db.shipments.count_documents(query)
    rows = [s async for s in db.shipments.find(query).sort(_SHIPMENT_SORTS[sort]).skip((page - 1) * page_size).limit(page_size)]
    refs = {o["_id"]: o async for o in db.orders.find({"_id": {"$in": [s["order_id"] for s in rows]}}, {"reference": 1, "buyer.legal_name": 1})}
    counts = await _status_counts(db.shipments, base)
    items = [{"id": str(s["_id"]), "reference": s["reference"], "status": s["status"], "order": (refs.get(s["order_id"]) or {}).get("reference"),
              "buyer": ((refs.get(s["order_id"]) or {}).get("buyer") or {}).get("legal_name"), "destination": s["destination"],
              "carrier": s.get("carrier"), "tracking_reference": s.get("tracking_reference"),
              "eta": s["eta"].date().isoformat() if s.get("eta") else None, "updated_at": accounts.iso(s["updated_at"])} for s in rows]
    return {"items": items, "total": total, "page": page, "page_size": page_size, "status_counts": counts}


@router.get("/shipments/{shipment_id}")
async def get_shipment(shipment_id: str, db: DbDep, auth: ViewShipments) -> dict:
    return {"shipment": await _shipment_detail(db, await _get(db, "shipments", shipment_id, "Shipment"), auth)}


@router.patch("/shipments/{shipment_id}")
async def update_shipment(shipment_id: str, body: ShipmentUpdateIn, request: Request, db: DbDep, auth: ManageShipments) -> dict:
    s = await _get(db, "shipments", shipment_id, "Shipment")
    if s["status"] in {SS.DELIVERED, SS.CANCELLED}:
        raise ApiError(409, "invalid_state", "This shipment is closed.")
    changes = body.model_dump(exclude={"version"}, exclude_unset=True)
    if changes.get("eta") is not None:
        changes["eta"] = orders.as_datetime(changes["eta"])
    if s["status"] in {SS.DISPATCHED, SS.IN_TRANSIT, SS.DELAYED} and ({"shipping_method", "carrier"} & set(changes)):
        raise ApiError(409, "invalid_state", "The carrier and method cannot change after dispatch.")
    if s.get("dispatch_intent"):
        raise ApiError(409, "dispatch_in_progress", "This shipment is being dispatched. Reload it in a moment.")
    updated = await db.shipments.find_one_and_update({"_id": s["_id"], "version": body.version, **dispatch.NO_INTENT},
                                                     {"$set": {**changes, "updated_at": datetime.now(UTC)}, "$inc": {"version": 1}},
                                                     return_document=ReturnDocument.AFTER)
    if updated is None:
        raise ApiError(409, "stale_version", "Someone else changed this shipment. Reload it.")
    await audit.record(db, "shipment.updated", request=request, actor=auth.user, target_type="shipment", target_id=s["_id"], fields=sorted(changes))
    return {"shipment": await _shipment_detail(db, updated, auth)}


@router.post("/shipments/{shipment_id}/status")
async def shipment_status(shipment_id: str, body: ShipmentStatusIn, request: Request, db: DbDep, settings: SettingsDep, auth: ManageShipments) -> dict:
    """Move a shipment along its lifecycle. Every change is stored with its audit event (app/audited.py); the order's own
    change (shipped, delivered, back to approved) and the buyer's notice follow durably (app/followups.py). Dispatch is
    atomic and recoverable (app/dispatch.py)."""
    s = await _get(db, "shipments", shipment_id, "Shipment")
    target = SS(body.status)
    if target == SS.DISPATCHED and s.get("dispatch_intent"):
        s = await dispatch.settle_before_dispatch(db, s)
    if target == SS.DISPATCHED and s["status"] == SS.DISPATCHED and body.client_token and s.get("dispatch_client_token") == body.client_token:
        return {"shipment": await _shipment_detail(db, s, auth), "replayed": True}  # a repeated request: already done
    if target not in TRANSITIONS.get(s["status"], set()):
        raise ApiError(409, "invalid_transition", f"A shipment that is {s['status'].replace('_', ' ')} cannot become {target.value.replace('_', ' ')}.")
    if s.get("dispatch_intent"):
        raise ApiError(409, "dispatch_in_progress", "This shipment is being dispatched. Reload it in a moment.")
    o = await db.orders.find_one({"_id": s["order_id"]})
    docs = await _documents_on_file(db, s["_id"])
    now = datetime.now(UTC)
    set_fields: dict[str, Any] = {"status": target.value, "updated_at": now}
    if target == SS.READY:
        if any(d not in docs for d in REQUIRED_SHIPMENT_DOCUMENTS) or not s.get("carrier") or not s.get("shipping_method"):
            raise ApiError(409, "not_ready", "Add the carrier, shipping method, commercial invoice and packing list first.")
    if target in (SS.READY, SS.DISPATCHED):
        reasons = compliance.export_problems(await compliance.export_checklist(db, s, o))
        if target == SS.DISPATCHED:
            reasons = await _compliance_blocks(db, o) + reasons
        compliance.raise_if_blocked(reasons, "Dispatch" if target == SS.DISPATCHED else "Marking the shipment ready")
    if target == SS.DISPATCHED:
        if o["status"] != OS.IN_FULFILMENT:
            raise ApiError(409, "not_approved", "The order is not approved for dispatch.")
        summary = await orders.payment_summary(db, o)
        # Server-side, whatever the screen shows: only verified payments count, and an order with a payment schedule
        # needs at least its scheduled advance (orders.required_before_dispatch takes the higher of the two figures).
        if not summary["prepayment_met"]:
            what = (f"{payment_terms.advance_label(o['payment_schedule'])} of {summary['prepayment_required']} {o['currency']}"
                    if o.get("payment_schedule") else f"{summary['prepayment_required']} {o['currency']}")
            raise ApiError(409, "payment_required", f"Verified payments must reach {what} before dispatch.")
        if not s.get("tracking_reference"):
            raise ApiError(409, "not_ready", "Add the tracking reference (air waybill, bill of lading or consignment number) first.")
        day = body.dispatch_date or now.date()
        blocked = await dispatch.problems(db, s, o, on=day)
        if blocked:
            # The checks read stock that a concurrent dispatch of this shipment may be moving right now: if the shipment
            # changed since it was read, that dispatch (not a stock problem) is the answer, and no refusal is audited.
            fresh = await db.shipments.find_one({"_id": s["_id"]}, {"status": 1, "version": 1, "dispatch_intent": 1})
            if fresh is None or fresh.get("dispatch_intent") or fresh["status"] != s["status"] or fresh.get("version") != s.get("version"):
                raise ApiError(409, "dispatch_in_progress", "This shipment is being dispatched by another request. Reload it.")
            await audit.record(db, "shipment.dispatch_refused", request=request, actor=auth.user, target_type="shipment",
                               target_id=s["_id"], order=o["reference"], reasons=blocked[:20])
            noun = "check fails" if len(blocked) == 1 else "checks fail"
            raise ApiError(409, "dispatch_blocked", f"Dispatch is blocked: {len(blocked)} stock {noun}.", reasons=blocked)
        set_fields["dispatch_date"] = orders.as_datetime(day)
        set_fields["dispatch_client_token"] = body.client_token
    if body.eta:
        set_fields["eta"] = orders.as_datetime(body.eta)
    if target == SS.DELAYED:
        set_fields["delay_reason"] = body.note
    if target == SS.DELIVERED:
        set_fields["delivered_at"] = now
    if target == SS.CANCELLED:
        set_fields["open_order_id"] = None  # frees the order for a new shipment
    description = STATUS_TEXT[target] + (f": {body.note}" if body.note else "")
    set_fields["last_event"] = {"description": description[:300], "location": body.location, "at": now}
    entry = {"status": target.value, "at": now, "note": body.note, "location": body.location, "actor_id": auth.user["_id"]}
    event = audit.build_event(f"shipment.{target.value}", request=request, actor=auth.user, target_type="shipment", target_id=s["_id"],
                              before={"status": s["status"]}, after={"status": target.value}, note=body.note, order=o["reference"])
    after: list[dict[str, Any]] = []
    order_change = {SS.DISPATCHED: (OS.SHIPPED, OS.IN_FULFILMENT), SS.DELIVERED: (OS.DELIVERED, OS.SHIPPED),
                    SS.CANCELLED: (OS.APPROVED, OS.IN_FULFILMENT)}.get(target)
    if order_change:
        new, old = order_change
        ev_order = audit.build_event(f"order.{new.value}", request=request, actor=auth.user, target_type="order", target_id=o["_id"],
                                     before={"status": old.value}, after={"status": new.value}, shipment=s["reference"])
        after.append(followups.spec(
            "record.transition", collection="orders", id=o["_id"], expect=[old.value], to=new.value, history_field="history",
            set={"closed_at": now} if new == OS.DELIVERED else {},
            entry={"status": new.value, "note": f"Shipment {s['reference']}: {STATUS_TEXT[target].lower()}.", "actor_id": auth.user["_id"],
                   "at": now, "audit_id": ev_order["_id"]},
            event=ev_order))
    if target in {SS.DISPATCHED, SS.IN_TRANSIT, SS.DELAYED, SS.DELIVERED}:
        tracking = f"\nTracking: {s.get('carrier')} {s.get('tracking_reference')}" if s.get("tracking_reference") else ""
        after += followups.org_notice(s["organization_id"], kind=f"shipment.{target.value}", level="warning" if target == SS.DELAYED else "info",
                                      title=f"Shipment {s['reference']}: {STATUS_TEXT[target].lower()}", body=description + tracking,
                                      link=f"/portal/shipments/{s['_id']}")
    if target == SS.DISPATCHED:
        updated = await dispatch.run(db, s, actor=auth.user, client_token=body.client_token, set_fields=set_fields, entry=entry,
                                     event=event, follow_ups=after)
    else:
        updated = await audited.apply(
            db, "shipments", query={"_id": s["_id"], "status": s["status"], **dispatch.NO_INTENT},
            update={"$set": set_fields, "$inc": {"version": 1}, "$push": {"events": entry}}, event=event, follow_ups=after)
        if updated is None:
            raise ApiError(409, "invalid_transition", "This shipment has changed. Reload it.")
    await followups.run_due(db, settings, source_id=s["_id"])
    return {"shipment": await _shipment_detail(db, updated, auth)}


@router.post("/shipments/{shipment_id}/documents", status_code=201)
async def upload_shipment_documents(
    shipment_id: str, request: Request, db: DbDep, settings: SettingsDep, auth: ManageShipments,
    documents_: Annotated[list[UploadFile], File(alias="documents")],
    document_types: Annotated[list[str], Form()],
) -> dict:
    s = await _get(db, "shipments", shipment_id, "Shipment")
    if s["status"] == SS.CANCELLED:
        raise ApiError(409, "invalid_state", "This shipment is cancelled.")
    files = await documents.validate_uploads(settings, documents_, document_types, required=True, allowed_types=SHIPMENT_DOCUMENT_TYPES)
    ids = await documents.store(db, files, organization_id=s["organization_id"], uploaded_by=auth.user["_id"],
                                bucket_name=SHIPMENT_DOCUMENT_BUCKET, metadata={"shipment_id": s["_id"]})
    await audit.record(db, "shipment.document_uploaded", request=request, actor=auth.user, target_type="shipment", target_id=s["_id"],
                       documents=[str(i) for i in ids])
    return {"shipment": await _shipment_detail(db, s, auth)}


@router.get("/shipments/{shipment_id}/documents/{document_id}")
async def shipment_document(shipment_id: str, document_id: str, request: Request, db: DbDep, auth: ViewShipments) -> Response:
    s = await _get(db, "shipments", shipment_id, "Shipment")
    doc, data = await documents.open_file(db, SHIPMENT_DOCUMENT_BUCKET, {"metadata.shipment_id": s["_id"]}, document_id)
    await audit.record(db, "shipment.document_downloaded", request=request, actor=auth.user, target_type="shipment", target_id=s["_id"], document=document_id)
    return file_response(doc, data)
