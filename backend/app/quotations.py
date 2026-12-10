"""Quotations: content and pricing, the status lifecycle, views and expiry.

Lifecycle (staff side):
    draft -> pending_approval -> sent -> viewed -> negotiation -> accepted / rejected / expired
    pending_approval -> draft            (approver returns it with a note)
    sent / viewed / negotiation -> draft (revision: a new revision is prepared in place)

Buyers only ever see `published`: the last approved and sent revision. While a
revision is being prepared or approved they keep seeing the previous one, shown
as "negotiation", and cannot accept it until the new revision is sent.
"""

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from . import audit, audited, money, notifications, payment_terms
from .accounts import iso
from .deps import Auth
from .domain import OPEN_QUOTATION_STATUSES, QuotationStatus, RfqStatus
from .errors import ApiError
from .models import QuotationContentIn
from .rfqs import buyer_quotation_status, message_view, notify_staff
from .security.rbac import Permission

QS = QuotationStatus

DEFAULT_VALIDITY_DAYS = 30

DEFAULT_TERMS = """1. Prices are per unit, in the currency shown, for the quantities stated and on the Incoterms® 2020 rule and named place shown.
2. This quotation is valid until the date shown. An acceptance received after that date is not binding on us.
3. Stock is not reserved by this quotation. Availability, batch numbers and expiry dates are confirmed in the proforma invoice issued after acceptance.
4. The buyer is responsible for the import permits, product registrations and other approvals required in the destination country.
5. Quality documents are supplied as listed for each batch, subject to availability from the manufacturer.
6. Payment is due according to the payment terms shown. Bank charges outside the seller's country are for the buyer's account.
7. Delivery estimates run from order confirmation and receipt of payment (or a workable letter of credit) and depend on export and import clearance.
8. A binding sale is concluded only by a confirmed proforma invoice or sales contract."""

BUYER_HISTORY = {QS.SENT, QS.VIEWED, QS.NEGOTIATION, QS.ACCEPTED, QS.REJECTED, QS.EXPIRED, QS.WITHDRAWN}
# Final states: the buyer has answered, the validity ended, or staff withdrew the quotation.
CLOSED_QUOTATION_STATUSES = {QS.ACCEPTED, QS.REJECTED, QS.EXPIRED, QS.WITHDRAWN}


def end_of_day(day: datetime) -> datetime:
    return datetime.combine(day.date(), time(23, 59, 59, 999000), tzinfo=UTC)


def buyer_snapshot(org: dict[str, Any], contact: dict[str, Any] | None) -> dict[str, Any]:
    a = org["address"]
    country = org.get("country_other") or org["country"] if org["country"] == "Other" else org["country"]
    return {
        "legal_name": org["legal_name"],
        "country": country,
        "address": ", ".join(p for p in [a.get("line1"), a.get("line2"), a.get("city"), a.get("region"), a.get("postal_code")] if p),
        "registration_number": org["registration_number"],
        "tax_id": org.get("tax_id"),
        "contact_name": contact["full_name"] if contact else None,
        "contact_email": contact["email"] if contact else None,
    }


def _zero(code: str) -> Any:
    return money.to_bson(money.round_money(Decimal(0), code))


def initial_content(rfq: dict[str, Any], code: str, payment_policy: str) -> dict[str, Any]:
    """A new draft: the requested lines unpriced, and the default structured payment policy (P5-A)."""
    plan = payment_terms.build(payment_terms.default_inputs(payment_policy), money.round_money(Decimal(0), code), code)
    return {
        "lines": [
            {"product_id": i["product_id"], "product": i["product"], "quantity": i["quantity"], "unit": i["unit"],
             "packaging": i["packaging"], "unit_price": None, "line_total": None, "batch_id": None, "batch_number": None,
             "notes": None}
            for i in rfq["items"]
        ],
        "charges": [],
        "subtotal": _zero(code),
        "charges_total": _zero(code),
        "total": _zero(code),
        "incoterm": rfq.get("preferred_incoterm"),
        "incoterm_place": rfq["delivery_location"],
        "payment_plan": plan,
        "payment_terms": plan["terms"],
        "delivery_estimate": None,
        "validity_days": DEFAULT_VALIDITY_DAYS,
        "terms": DEFAULT_TERMS,
        "notes": None,
    }


def build_content(body: QuotationContentIn, rfq: dict[str, Any], batches: dict[ObjectId, list[dict[str, Any]]],
                  plan_inputs: dict[str, Any]) -> dict[str, Any]:
    """Validate a draft against its RFQ and compute every amount on the server, the payment plan included."""
    code = body.currency
    items = {i["product_id"]: i for i in rfq["items"]}
    lines: list[dict[str, Any]] = []
    line_totals: list[Decimal] = []
    for index, line in enumerate(body.lines):
        pid = ObjectId(line.product_id)
        item = items.get(pid)
        if item is None:
            raise ApiError(422, "validation_error", "Quote only products the buyer requested.",
                           fields={f"lines.{index}.product_id": "This product is not in the RFQ."})
        batch_number = None
        batch_id = ObjectId(line.batch_id) if line.batch_id else None
        if batch_id is not None:
            batch = next((b for b in batches.get(pid, []) if b["_id"] == batch_id), None)
            if batch is None:
                raise ApiError(422, "validation_error", "Choose a batch that is released, in date and available for the destination.",
                               fields={f"lines.{index}.batch_id": "This batch is not available for the destination."})
            batch_number = batch["batch_number"]
        price = line.price
        total = money.line_total(line.quantity, price, code) if price is not None else None
        if total is not None:
            line_totals.append(total)
        lines.append({
            "product_id": pid, "product": item["product"], "quantity": line.quantity, "unit": line.unit,
            "packaging": line.packaging, "unit_price": money.to_bson(price), "line_total": money.to_bson(total),
            "batch_id": batch_id, "batch_number": batch_number, "notes": line.notes,
        })
    charges = [{"label": c.label, "amount": money.round_money(c.value, code)} for c in body.charges]
    sums = money.totals(line_totals, [c["amount"] for c in charges], code)
    plan = payment_terms.build(plan_inputs, sums["total"], code)
    return {
        "lines": lines,
        "charges": [{"label": c["label"], "amount": money.to_bson(c["amount"])} for c in charges],
        "subtotal": money.to_bson(sums["subtotal"]),
        "charges_total": money.to_bson(sums["charges_total"]),
        "total": money.to_bson(sums["total"]),
        "incoterm": body.incoterm,
        "incoterm_place": body.incoterm_place,
        "payment_plan": plan,
        "payment_terms": plan["terms"],
        "delivery_estimate": body.delivery_estimate,
        "validity_days": body.validity_days,
        "terms": body.terms,
        "notes": body.notes,
    }


def readiness_problems(content: dict[str, Any], code: str) -> dict[str, str]:
    """What must be completed before a draft can go for approval."""
    problems: dict[str, str] = {}
    for index, line in enumerate(content["lines"]):
        price = money.from_bson(line["unit_price"])
        if price is None or price <= 0:
            problems[f"lines.{index}.unit_price"] = f"Enter a unit price for {line['product']['name']}."
    if not content.get("incoterm"):
        problems["incoterm"] = "Choose an Incoterms rule."
    if not content.get("incoterm_place"):
        problems["incoterm_place"] = "Name the place for the Incoterms rule."
    # P5-A: the structured plan is required (a draft prepared before P5 has none until it is saved again).
    problems.update(payment_terms.problems(content.get("payment_plan"), money.from_bson(content["total"]), code))
    if not content.get("delivery_estimate"):
        problems["delivery_estimate"] = "Enter a delivery estimate."
    if len((content.get("terms") or "").strip()) < 20:
        problems["terms"] = "Enter the terms and conditions."
    return problems


def content_view(c: dict[str, Any], code: str, *, for_buyer: bool = False) -> dict[str, Any]:
    lines = []
    for line in c["lines"]:
        view = {
            "product_id": str(line["product_id"]), "product": line["product"], "quantity": line["quantity"], "unit": line["unit"],
            "packaging": line["packaging"], "unit_price": money.price_str(money.from_bson(line["unit_price"]), code),
            "line_total": money.money_str(money.from_bson(line["line_total"]), code), "batch_number": line.get("batch_number"),
            "notes": line.get("notes"),
        }
        if not for_buyer:
            view["batch_id"] = str(line["batch_id"]) if line.get("batch_id") else None
        lines.append(view)
    return {
        "lines": lines,
        "charges": [{"label": ch["label"], "amount": money.money_str(money.from_bson(ch["amount"]), code)} for ch in c["charges"]],
        "subtotal": money.money_str(money.from_bson(c["subtotal"]), code),
        "charges_total": money.money_str(money.from_bson(c["charges_total"]), code),
        "total": money.money_str(money.from_bson(c["total"]), code),
        "incoterm": c.get("incoterm"),
        "incoterm_place": c.get("incoterm_place"),
        "payment_terms": c.get("payment_terms"),
        "payment_plan": payment_terms.view(c.get("payment_plan"), code),
        "delivery_estimate": c.get("delivery_estimate"),
        "validity_days": c["validity_days"],
        "terms": c["terms"],
        "notes": c.get("notes"),
    }


def _response_view(r: dict[str, Any] | None) -> dict[str, Any] | None:
    if not r:
        return None
    return {"decision": r["decision"], "note": r.get("note"), "purchase_order_reference": r.get("purchase_order_reference"),
            "at": iso(r["at"])}


# ---------------------------------------------------------------- staff views

def staff_actions(q: dict[str, Any], auth: Auth) -> tuple[list[str], str | None]:
    perms, status = auth.permissions, q["status"]
    actions: list[str] = []
    blocked = None
    if Permission.QUOTATIONS_PREPARE in perms:
        if status == QS.DRAFT:
            actions += ["edit", "submit"]
        if status in OPEN_QUOTATION_STATUSES:
            actions.append("revise")
        if q.get("published") and status not in CLOSED_QUOTATION_STATUSES:
            actions.append("message")
    if status in OPEN_QUOTATION_STATUSES and Permission.QUOTATIONS_WITHDRAW in perms:
        actions.append("withdraw")
    if status == QS.PENDING_APPROVAL and Permission.QUOTATIONS_APPROVE in perms:
        if q.get("submitted_by") == auth.user["_id"] or q.get("prepared_by") == auth.user["_id"]:
            blocked = "You prepared or submitted this quotation, so another approver has to review it."
        else:
            actions += ["approve", "return"]
    return actions, blocked


def staff_view(q: dict[str, Any], auth: Auth, names: dict[ObjectId, str], rfq: dict[str, Any] | None) -> dict[str, Any]:
    code = q["currency"]
    actions, blocked = staff_actions(q, auth)
    published = q.get("published")
    return {
        "id": str(q["_id"]),
        "reference": q["reference"],
        "rfq": {"id": str(q["rfq_id"]), "reference": rfq["reference"] if rfq else None,
                "destination_country": rfq["destination_country"] if rfq else None},
        "organization_id": str(q["organization_id"]),
        "status": q["status"],
        "buyer_status": buyer_quotation_status(q) if published else None,
        "revision": q["revision"],
        "version": q["version"],
        "currency": code,
        "content": content_view(q["content"], code),
        "buyer": q["buyer"],
        "published": {
            "revision": published["revision"], "sent_at": iso(published["sent_at"]), "valid_until": iso(published["valid_until"]),
            "content": content_view(published["content"], code),
        } if published else None,
        "valid_until": iso(q.get("valid_until")),
        "sent_at": iso(q.get("sent_at")),
        "viewed_at": iso(q.get("viewed_at")),
        "prepared_by": names.get(q["prepared_by"]),
        "submitted_by": names.get(q.get("submitted_by")),
        "submitted_at": iso(q.get("submitted_at")),
        "approved_by": names.get(q.get("approved_by")),
        "approved_at": iso(q.get("approved_at")),
        "approval_note": q.get("approval_note"),
        "withdrawal": {"by": names.get(q["withdrawal"]["by"]), "at": iso(q["withdrawal"]["at"]), "reason": q["withdrawal"]["reason"],
                       "revision": q["withdrawal"]["revision"]} if q.get("withdrawal") else None,
        "messages": [message_view(m, names=names) for m in q["messages"]],
        "buyer_response": _response_view(q.get("buyer_response")),
        "history": [{"status": h["status"], "note": h.get("note"), "revision": h.get("revision"), "at": iso(h["at"]),
                     "actor": names.get(h.get("actor_id"))} for h in reversed(q["history"])],
        "problems": readiness_problems(q["content"], q["currency"]) if q["status"] == QS.DRAFT else {},
        "allowed_actions": actions,
        "approval_blocked_reason": blocked,
        "created_at": iso(q["created_at"]),
        "updated_at": iso(q["updated_at"]),
    }


def staff_summary(q: dict[str, Any], names: dict[ObjectId, str], rfq_refs: dict[ObjectId, str]) -> dict[str, Any]:
    return {
        "id": str(q["_id"]),
        "reference": q["reference"],
        "rfq_reference": rfq_refs.get(q["rfq_id"]),
        "buyer": q["buyer"]["legal_name"],
        "status": q["status"],
        "revision": q["revision"],
        "currency": q["currency"],
        "total": money.money_str(money.from_bson(q["content"]["total"]), q["currency"]),
        "valid_until": iso(q.get("valid_until")),
        "prepared_by": names.get(q["prepared_by"]),
        "updated_at": iso(q["updated_at"]),
    }


# ---------------------------------------------------------------- buyer views

def buyer_actions(q: dict[str, Any], *, can_respond: bool) -> list[str]:
    if not can_respond or q["status"] not in OPEN_QUOTATION_STATUSES:
        return []
    if q.get("valid_until") and q["valid_until"] < datetime.now(UTC):
        return []
    return ["accept", "reject", "negotiate"]


def buyer_view(q: dict[str, Any], rfq: dict[str, Any] | None, *, issuer: str, can_respond: bool) -> dict[str, Any]:
    p = q["published"]
    code = q["currency"]
    return {
        "id": str(q["_id"]),
        "reference": q["reference"],
        "revision": p["revision"],
        "status": buyer_quotation_status(q),
        "revision_in_progress": q["status"] in {QS.DRAFT, QS.PENDING_APPROVAL},
        "currency": code,
        "issuer": {"name": issuer},
        "buyer": p["buyer"],
        "content": content_view(p["content"], code, for_buyer=True),
        "sent_at": iso(p["sent_at"]),
        "valid_until": iso(p["valid_until"]),
        "rfq": {"id": str(q["rfq_id"]), "reference": rfq["reference"] if rfq else None,
                "buyer_reference": rfq.get("buyer_reference") if rfq else None},
        "messages": [message_view(m) for m in q["messages"]],
        "buyer_response": _response_view(q.get("buyer_response")),
        # The buyer sees when the offer was withdrawn; the internal reason stays with staff.
        "withdrawn_at": iso(q["withdrawal"]["at"]) if q.get("withdrawal") else None,
        "history": [{"status": h["status"], "revision": h.get("revision"), "at": iso(h["at"])}
                    for h in q["history"] if h["status"] in BUYER_HISTORY],
        "allowed_actions": buyer_actions(q, can_respond=can_respond),
    }


def buyer_summary(q: dict[str, Any], rfq_refs: dict[ObjectId, str]) -> dict[str, Any]:
    p = q["published"]
    return {
        "id": str(q["_id"]),
        "reference": q["reference"],
        "revision": p["revision"],
        "rfq_reference": rfq_refs.get(q["rfq_id"]),
        "status": buyer_quotation_status(q),
        "currency": q["currency"],
        "total": money.money_str(money.from_bson(p["content"]["total"]), q["currency"]),
        "line_count": len(p["content"]["lines"]),
        "sent_at": iso(p["sent_at"]),
        "valid_until": iso(p["valid_until"]),
    }


# ---------------------------------------------------------------- transitions

async def transition(
    db: AsyncDatabase, q: dict[str, Any], *, sources: set[QS], target: QS, actor_id: ObjectId | None, note: str | None = None,
    set_fields: dict[str, Any] | None = None, push: dict[str, Any] | None = None, expect_version: int | None = None,
    extra_query: dict[str, Any] | None = None, event: dict[str, Any] | None = None,
    follow_ups: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Change status atomically. Matching on the current status (and version) makes concurrent actions safe.
    With an audit `event` (withdrawal) the change is saved together with its audit record and its `follow_ups`
    (app/audited.py, app/followups.py)."""
    now = datetime.now(UTC)
    query: dict[str, Any] = {"_id": q["_id"], "status": {"$in": [s.value for s in sources]}}
    if expect_version is not None:
        query["version"] = expect_version
    query.update(extra_query or {})
    revision = (set_fields or {}).get("revision", q["revision"])
    update = {
        "$set": {"status": target.value, "updated_at": now, **(set_fields or {})},
        "$inc": {"version": 1},
        "$push": {"history": {"status": target.value, "note": note, "actor_id": actor_id, "revision": revision, "at": now},
                  **(push or {})},
    }
    if event is not None:
        updated = await audited.apply(db, "quotations", query=query, update=update, event=event, follow_ups=follow_ups)
    else:
        updated = await db.quotations.find_one_and_update(query, update, return_document=ReturnDocument.AFTER)
    if updated is None:
        raise ApiError(409, "invalid_transition", "This quotation has changed. Reload it and try again.")
    return updated


async def close_rfq(db: AsyncDatabase, rfq_id: ObjectId, outcome: str, actor_id: ObjectId | None, *, at: datetime | None = None) -> None:
    """Close the RFQ of a quotation that ended, only while it is still quoted (so a repeat, or a later decision, wins).
    `at`: the time of the quotation change this follows (a follow-up run later keeps the original time)."""
    now = at or datetime.now(UTC)
    await db.rfqs.update_one(
        {"_id": rfq_id, "status": RfqStatus.QUOTED.value},
        {"$set": {"status": RfqStatus.CLOSED.value, "outcome": outcome, "updated_at": now},
         "$push": {"history": {"status": RfqStatus.CLOSED.value, "note": f"Quotation {outcome}.", "actor_id": actor_id, "at": now}}},
    )


async def team_for(db: AsyncDatabase, q: dict[str, Any]) -> list[ObjectId | None]:
    """Staff who handled a quotation: the RFQ assignee, the preparer, the submitter and the approver."""
    rfq = await db.rfqs.find_one({"_id": q["rfq_id"]}, {"assigned_to": 1})
    return [rfq.get("assigned_to") if rfq else None, q.get("prepared_by"), q.get("submitted_by"), q.get("approved_by")]


async def expire_due(db: AsyncDatabase, *, limit: int = 200) -> int:
    """Mark open quotations past their validity as expired. Runs lazily on reads and from `app.cli expire-quotations`."""
    now = datetime.now(UTC)
    expired = 0
    cursor = db.quotations.find({"status": {"$in": list(OPEN_QUOTATION_STATUSES)}, "valid_until": {"$lt": now}}).limit(limit)
    async for q in cursor:
        if await expire_one(db, q):
            expired += 1
    return expired


def is_past_validity(q: dict[str, Any], now: datetime | None = None) -> bool:
    """True once the validity period has ended: the quotation is valid up to and including `valid_until` (the end of
    its last valid day, UTC), the same boundary `expire_due` uses."""
    valid_until = q.get("valid_until")
    return valid_until is not None and valid_until < (now or datetime.now(UTC))


async def expire_one(db: AsyncDatabase, q: dict[str, Any]) -> bool:
    """Mark one open quotation as expired (matching on its current status, so a concurrent change wins), with its audit
    record and notifications. Returns False if it had already changed."""
    try:
        q = await transition(db, q, sources={QS(q["status"])}, target=QS.EXPIRED, actor_id=None, note="Validity period ended.")
    except ApiError:
        return False  # someone else changed it first
    await close_rfq(db, q["rfq_id"], "expired", None)
    await audit.record(db, "quotation.expired", target_type="quotation", target_id=q["_id"], reference=q["reference"])
    title = f"Quotation {q['reference']} has expired"
    await notifications.notify_organization(
        db, q["organization_id"], kind="quotation.expired", level="warning", title=title,
        body="The validity period of this quotation has ended. Submit a new request for quotation if you still need these products.",
        link=f"/portal/quotations/{q['_id']}",
    )
    await notify_staff(db, await team_for(db, q), kind="quotation.expired", level="info", title=title,
                       body=f"{q['buyer']['legal_name']} did not respond before the quotation expired.",
                       link=f"/admin/quotations/{q['_id']}")
    return True


def valid_until_from(sent_at: datetime, validity_days: int) -> datetime:
    return end_of_day(sent_at + timedelta(days=validity_days))
