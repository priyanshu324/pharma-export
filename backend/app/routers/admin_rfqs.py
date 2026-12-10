"""Staff: RFQ review, assignment and internal notes; quotation drafting, approval and sending; staff notifications.

Permissions (checked on every route):
- rfqs:view            read RFQs and quotations, add internal notes (sales, inventory, finance)
- rfqs:assign          assign RFQs to sales staff
- rfqs:manage          start review, approve, reject, request information
- quotations:prepare   create, edit, submit, revise quotations and message the buyer
- quotations:approve   approve (and so send) or return quotations; never one you prepared or submitted
"""

import re
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

from bson import ObjectId
from fastapi import APIRouter, Depends, Query, Request, Response
from pymongo.errors import DuplicateKeyError

from .. import accounts, audit, compliance, documents, followups, listing, notifications, payment_terms
from ..config import Settings
from ..db import RFQ_DOCUMENT_BUCKET
from ..deps import Auth, DbDep, SettingsDep, csrf_protect, require_permission
from ..domain import OPEN_QUOTATION_STATUSES, QuotationStatus, RfqStatus
from ..errors import ApiError
from ..models import (
    AssignIn,
    InternalNoteIn,
    MessageIn,
    NoteIn,
    OptionalNoteIn,
    QuotationContentIn,
    QuotationWithdrawIn,
    RfqDecisionIn,
    VersionIn,
)
from ..money import DEFAULT_CURRENCY
from ..quotations import (
    CLOSED_QUOTATION_STATUSES,
    build_content,
    buyer_snapshot,
    expire_due,
    expire_one,
    initial_content,
    is_past_validity,
    readiness_problems,
    staff_summary,
    staff_view,
    team_for,
    transition,
    valid_until_from,
)
from ..rfqs import destination_batches, message_view, next_reference, notify_staff, rfq_checks, rfq_documents, staff_with
from ..security.rbac import Permission, is_staff, permissions_for
from .buyer import file_response

router = APIRouter(
    prefix="/api/admin",
    tags=["admin-rfqs"],
    dependencies=[Depends(csrf_protect), Depends(require_permission(Permission.ADMIN_ACCESS))],
)


def _perm(*p: Permission):
    return Annotated[Auth, Depends(require_permission(*p))]


ViewRfqs = _perm(Permission.RFQS_VIEW)
AssignRfqs = _perm(Permission.RFQS_VIEW, Permission.RFQS_ASSIGN)
ManageRfqs = _perm(Permission.RFQS_VIEW, Permission.RFQS_MANAGE)
Prepare = _perm(Permission.RFQS_VIEW, Permission.QUOTATIONS_PREPARE)
Approve = _perm(Permission.RFQS_VIEW, Permission.QUOTATIONS_APPROVE)
Withdraw = _perm(Permission.RFQS_VIEW, Permission.QUOTATIONS_WITHDRAW)
StaffAuth = _perm(Permission.ADMIN_ACCESS)

RS, QS = RfqStatus, QuotationStatus
OPEN_RFQ = {RS.SUBMITTED, RS.UNDER_REVIEW, RS.INFO_REQUESTED, RS.APPROVED, RS.QUOTED}

DECISIONS: dict[str, tuple[set[RfqStatus], RfqStatus, str]] = {
    "start_review": ({RS.SUBMITTED}, RS.UNDER_REVIEW, "rfq.review_started"),
    "approve": ({RS.SUBMITTED, RS.UNDER_REVIEW}, RS.APPROVED, "rfq.approved"),
    "request_info": ({RS.SUBMITTED, RS.UNDER_REVIEW}, RS.INFO_REQUESTED, "rfq.info_requested"),
    "reject": ({RS.SUBMITTED, RS.UNDER_REVIEW, RS.INFO_REQUESTED, RS.APPROVED}, RS.REJECTED, "rfq.rejected"),
}

BUYER_MESSAGES = {
    RS.APPROVED: ("Your request {ref} is being quoted", "Our sales team has reviewed your request and is preparing a quotation."),
    RS.INFO_REQUESTED: ("We need more information about {ref}", "Our sales team needs more information before quoting your request."),
    RS.REJECTED: ("We cannot quote {ref}", "We are unable to provide a quotation for this request."),
}


async def _names(db, ids: set) -> dict[ObjectId, str]:
    ids = {i for i in ids if i is not None}
    if not ids:
        return {}
    return {u["_id"]: u["full_name"] async for u in db.users.find({"_id": {"$in": list(ids)}}, {"full_name": 1})}


def _oid(value: str, message: str) -> ObjectId:
    if not ObjectId.is_valid(value):
        raise ApiError(404, "not_found", message)
    return ObjectId(value)


async def _rfq_or_404(db, rfq_id: str) -> dict[str, Any]:
    rfq = await db.rfqs.find_one({"_id": _oid(rfq_id, "RFQ not found.")})
    if rfq is None:
        raise ApiError(404, "not_found", "RFQ not found.")
    return rfq


async def _quotation_or_404(db, quotation_id: str) -> dict[str, Any]:
    q = await db.quotations.find_one({"_id": _oid(quotation_id, "Quotation not found.")})
    if q is None:
        raise ApiError(404, "not_found", "Quotation not found.")
    return q


async def _assignable(db) -> list[dict[str, Any]]:
    """Sales staff an RFQ can be assigned to: active staff who can review RFQs and prepare quotations."""
    roles = [r for r in ("sales_admin", "super_admin") if {Permission.RFQS_MANAGE, Permission.QUOTATIONS_PREPARE} <= permissions_for(r)]
    cursor = db.users.find({"role": {"$in": roles}, "status": "active"}, {"full_name": 1, "role": 1}).sort("full_name", 1)
    return [{"id": str(u["_id"]), "full_name": u["full_name"], "role": u["role"]} async for u in cursor]


def _country(org: dict[str, Any]) -> str:
    return org["country_other"] if org["country"] == "Other" and org.get("country_other") else org["country"]


async def _buyer_info(db, org: dict[str, Any] | None, rfq: dict[str, Any], auth: Auth) -> dict[str, Any] | None:
    if org is None:
        return None
    info: dict[str, Any] = {"id": str(org["_id"]), "legal_name": org["legal_name"], "country": _country(org),
                            "verification_status": org["verification"]["status"]}
    if Permission.BUYERS_VIEW in auth.permissions:
        contact = await db.users.find_one({"_id": rfq["created_by"]}, {"full_name": 1, "email": 1, "phone": 1, "role": 1})
        a = org["address"]
        history_count = await db.rfqs.count_documents({"organization_id": org["_id"]})
        info.update({
            "registration_number": org["registration_number"],
            "tax_id": org.get("tax_id"),
            "address": ", ".join(p for p in [a.get("line1"), a.get("line2"), a.get("city"), a.get("region"), a.get("postal_code")] if p),
            "business_category": org["business_category"],
            "importer_licence": org.get("importer_licence"),
            "approved_at": accounts.iso(org["verification"].get("decided_at")),
            "requested_by": {"full_name": contact["full_name"], "email": contact["email"], "phone": contact.get("phone")} if contact else None,
            "rfq_count": history_count,
        })
    return info


def _rfq_actions(rfq: dict[str, Any], auth: Auth, quotation: dict[str, Any] | None) -> list[str]:
    status, perms = rfq["status"], auth.permissions
    actions: list[str] = ["note"]
    if Permission.RFQS_ASSIGN in perms and status in OPEN_RFQ:
        actions.append("assign")
    if Permission.RFQS_MANAGE in perms:
        actions += [name for name, (sources, _, _) in DECISIONS.items() if status in sources]
        if status == RS.APPROVED and quotation is not None and quotation.get("published"):
            actions.remove("reject")
    if Permission.QUOTATIONS_PREPARE in perms and status == RS.APPROVED and quotation is None:
        actions.append("create_quotation")
    return actions


async def _rfq_detail(db, rfq: dict[str, Any], auth: Auth) -> dict[str, Any]:
    org = await db.organizations.find_one({"_id": rfq["organization_id"]})
    quotation = await db.quotations.find_one({"rfq_id": rfq["_id"]})
    names = await _names(db, {rfq.get("assigned_to"), rfq["created_by"]} | {m["author_id"] for m in rfq["messages"]}
                         | {n["author_id"] for n in rfq["internal_notes"]} | {h.get("actor_id") for h in rfq["history"]})
    return {
        "id": str(rfq["_id"]),
        "reference": rfq["reference"],
        "status": rfq["status"],
        "outcome": rfq.get("outcome"),
        "buyer": await _buyer_info(db, org, rfq, auth),
        "buyer_reference": rfq.get("buyer_reference"),
        "destination_country": rfq["destination_country"],
        "delivery_location": rfq["delivery_location"],
        "required_by": rfq["required_by"].date().isoformat() if rfq.get("required_by") else None,
        "preferred_incoterm": rfq.get("preferred_incoterm"),
        "delivery_requirements": rfq.get("delivery_requirements"),
        "items": [{"product_id": str(i["product_id"]), "product": i["product"], "quantity": i["quantity"], "unit": i["unit"],
                   "packaging": i["packaging"], "notes": i.get("notes")} for i in rfq["items"]],
        "documents": await rfq_documents(db, rfq["_id"]),
        "checks": await rfq_checks(db, rfq, org),
        "assigned_to": {"id": str(rfq["assigned_to"]), "full_name": names.get(rfq["assigned_to"])} if rfq.get("assigned_to") else None,
        "assigned_at": accounts.iso(rfq.get("assigned_at")),
        "messages": [message_view(m, names=names) for m in rfq["messages"]],
        "internal_notes": [{"author": names.get(n["author_id"]), "body": n["body"], "at": accounts.iso(n["at"])}
                           for n in reversed(rfq["internal_notes"])],
        "history": [{"status": h["status"], "note": h.get("note"), "at": accounts.iso(h["at"]), "actor": names.get(h.get("actor_id"))}
                    for h in reversed(rfq["history"])],
        "quotation": {"id": str(quotation["_id"]), "reference": quotation["reference"], "status": quotation["status"],
                      "revision": quotation["revision"]} if quotation else None,
        "submitted_at": accounts.iso(rfq.get("submitted_at")),
        "updated_at": accounts.iso(rfq["updated_at"]),
        "allowed_actions": _rfq_actions(rfq, auth, quotation),
        "assignable_staff": await _assignable(db) if Permission.RFQS_ASSIGN in auth.permissions else [],
    }


# ---------------------------------------------------------------- RFQs


RfqSort = Literal["submitted", "oldest", "updated"]
RfqDateField = Literal["submitted", "updated"]
_RFQ_SORTS = {"submitted": listing.sort_spec("submitted_at", -1), "oldest": listing.sort_spec("submitted_at", 1),
              "updated": listing.sort_spec("updated_at", -1)}
_RFQ_DATES = {"submitted": "submitted_at", "updated": "updated_at"}
QuotationSort = Literal["updated", "created", "valid_until"]
QuotationDateField = Literal["created", "updated", "valid_until"]
_QUOTATION_SORTS = {"updated": listing.sort_spec("updated_at", -1), "created": listing.sort_spec("created_at", -1),
                    "valid_until": listing.sort_spec("valid_until", 1)}
_QUOTATION_DATES = {"created": "created_at", "updated": "updated_at", "valid_until": "valid_until"}


@router.get("/rfqs")
async def list_rfqs(
    db: DbDep,
    auth: ViewRfqs,
    status: Annotated[RfqStatus | None, Query()] = None,
    assigned: Annotated[str | None, Query(pattern="^(me|unassigned)$")] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    date_field: Annotated[RfqDateField, Query()] = "submitted",
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    sort: Annotated[RfqSort, Query()] = "submitted",
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict:
    await expire_due(db)
    query: dict[str, Any] = {}
    if status:
        query["status"] = status.value
    if assigned == "me":
        query["assigned_to"] = auth.user["_id"]
    elif assigned == "unassigned":
        query["assigned_to"] = None
    if q and q.strip():
        pattern = re.compile(re.escape(q.strip()), re.IGNORECASE)
        org_ids = await db.organizations.distinct("_id", {"legal_name": pattern})
        query["$or"] = [{"reference": pattern}, {"organization_id": {"$in": org_ids}}, {"buyer_reference": pattern}]
    query.update(listing.day_span(_RFQ_DATES[date_field], date_from, date_to))
    total = await db.rfqs.count_documents(query)
    cursor = db.rfqs.find(query).sort(_RFQ_SORTS[sort]).skip((page - 1) * page_size).limit(page_size)
    rows = [r async for r in cursor]
    orgs = {o["_id"]: o async for o in db.organizations.find({"_id": {"$in": [r["organization_id"] for r in rows]}},
                                                                 {"legal_name": 1, "country": 1, "country_other": 1})}
    quotes = {x["rfq_id"]: x async for x in db.quotations.find({"rfq_id": {"$in": [r["_id"] for r in rows]}},
                                                                 {"rfq_id": 1, "reference": 1, "status": 1})}
    names = await _names(db, {r.get("assigned_to") for r in rows})
    counts = {c["_id"]: c["n"] async for c in await db.rfqs.aggregate([{"$group": {"_id": "$status", "n": {"$sum": 1}}}])}
    items = []
    for r in rows:
        org = orgs.get(r["organization_id"])
        quote = quotes.get(r["_id"])
        items.append({
            "id": str(r["_id"]),
            "reference": r["reference"],
            "status": r["status"],
            "buyer": {"id": str(r["organization_id"]), "legal_name": org["legal_name"] if org else "—", "country": _country(org) if org else None},
            "destination_country": r["destination_country"],
            "item_count": r["item_count"],
            "items": [f"{i['product']['name']} {i['product']['strength']}" for i in r["items"]],
            "assigned_to": names.get(r.get("assigned_to")),
            "quotation": {"id": str(quote["_id"]), "reference": quote["reference"], "status": quote["status"]} if quote else None,
            "submitted_at": accounts.iso(r.get("submitted_at")),
            "updated_at": accounts.iso(r["updated_at"]),
        })
    return {"items": items, "total": total, "page": page, "page_size": page_size, "status_counts": counts,
            "unassigned_open": await db.rfqs.count_documents({"assigned_to": None, "status": {"$in": [RS.SUBMITTED.value, RS.UNDER_REVIEW.value]}}),
            "assigned_to_me": await db.rfqs.count_documents({"assigned_to": auth.user["_id"], "status": {"$in": [s.value for s in OPEN_RFQ]}})}


@router.get("/rfqs/{rfq_id}")
async def get_rfq(rfq_id: str, db: DbDep, auth: ViewRfqs) -> dict:
    await expire_due(db)
    return {"rfq": await _rfq_detail(db, await _rfq_or_404(db, rfq_id), auth)}


@router.get("/rfqs/{rfq_id}/documents/{document_id}")
async def download_rfq_document(rfq_id: str, document_id: str, request: Request, db: DbDep, auth: ViewRfqs) -> Response:
    rfq = await _rfq_or_404(db, rfq_id)
    doc, data = await documents.open_file(db, RFQ_DOCUMENT_BUCKET, {"metadata.rfq_id": rfq["_id"]}, document_id)
    await audit.record(db, "rfq.document_downloaded", request=request, actor=auth.user, target_type="rfq", target_id=rfq["_id"],
                       document=document_id)
    return file_response(doc, data)


@router.post("/rfqs/{rfq_id}/assign")
async def assign_rfq(rfq_id: str, body: AssignIn, request: Request, db: DbDep, auth: AssignRfqs) -> dict:
    rfq = await _rfq_or_404(db, rfq_id)
    assignee = await db.users.find_one({"_id": ObjectId(body.user_id), "status": "active"})
    if assignee is None or not is_staff(assignee["role"]) or not (
        {Permission.RFQS_MANAGE, Permission.QUOTATIONS_PREPARE} <= permissions_for(assignee["role"])
    ):
        raise ApiError(422, "validation_error", "Choose an active member of the sales team.", fields={"user_id": "Choose a sales team member."})
    now = datetime.now(UTC)
    update: dict[str, Any] = {"$set": {"assigned_to": assignee["_id"], "assigned_at": now, "updated_at": now}}
    if rfq["status"] == RS.SUBMITTED:
        update["$set"]["status"] = RS.UNDER_REVIEW.value
        update["$push"] = {"history": {"status": RS.UNDER_REVIEW.value, "note": f"Assigned to {assignee['full_name']}.",
                                       "actor_id": auth.user["_id"], "at": now}}
    result = await db.rfqs.update_one({"_id": rfq["_id"], "status": {"$in": [s.value for s in OPEN_RFQ]}}, update)
    if result.matched_count == 0:
        raise ApiError(409, "invalid_transition", "Closed requests cannot be reassigned.")
    await audit.record(db, "rfq.assigned", request=request, actor=auth.user, target_type="rfq", target_id=rfq["_id"],
                       assigned_to=str(assignee["_id"]), previous=str(rfq["assigned_to"]) if rfq.get("assigned_to") else None)
    await notify_staff(db, [assignee["_id"]], exclude=auth.user["_id"], kind="rfq.assigned", level="action",
                       title=f"{rfq['reference']} was assigned to you", body=f"Assigned by {auth.user['full_name']}.",
                       link=f"/admin/rfqs/{rfq['_id']}")
    return {"rfq": await _rfq_detail(db, await _rfq_or_404(db, rfq_id), auth)}


@router.post("/rfqs/{rfq_id}/notes", status_code=201)
async def add_note(rfq_id: str, body: InternalNoteIn, request: Request, db: DbDep, auth: ViewRfqs) -> dict:
    rfq = await _rfq_or_404(db, rfq_id)
    now = datetime.now(UTC)
    await db.rfqs.update_one({"_id": rfq["_id"]}, {"$push": {"internal_notes": {"author_id": auth.user["_id"], "body": body.body, "at": now}},
                                                   "$set": {"updated_at": now}})
    await audit.record(db, "rfq.note_added", request=request, actor=auth.user, target_type="rfq", target_id=rfq["_id"])
    return {"rfq": await _rfq_detail(db, await _rfq_or_404(db, rfq_id), auth)}


@router.post("/rfqs/{rfq_id}/decision")
async def decide_rfq(rfq_id: str, body: RfqDecisionIn, request: Request, db: DbDep, settings: SettingsDep, auth: ManageRfqs) -> dict:
    rfq = await _rfq_or_404(db, rfq_id)
    sources, target, action = DECISIONS[body.action]
    if rfq["status"] not in sources:
        raise ApiError(409, "invalid_transition", f"An RFQ that is {rfq['status'].replace('_', ' ')} cannot be changed this way.")
    quotation = await db.quotations.find_one({"rfq_id": rfq["_id"]}, {"published": 1})
    if body.action == "reject" and quotation and quotation.get("published"):
        raise ApiError(409, "invalid_transition", "A quotation has already been sent for this RFQ.")
    if target == RS.APPROVED:
        org = await db.organizations.find_one({"_id": rfq["organization_id"]})
        checks = await rfq_checks(db, rfq, org)
        if not checks["buyer"]["approved"]:
            raise ApiError(409, "buyer_not_approved", "The buyer company is not approved.")
        if not checks["all_products_eligible"]:
            raise ApiError(409, "not_eligible", "Every product must be active and eligible for the destination before the RFQ is approved.")
    now = datetime.now(UTC)
    set_fields: dict[str, Any] = {"status": target.value, "updated_at": now}
    if target != RS.UNDER_REVIEW:
        set_fields["decided_at"] = now
    if not rfq.get("assigned_to"):
        set_fields.update({"assigned_to": auth.user["_id"], "assigned_at": now})  # whoever decides takes ownership
    push: dict[str, Any] = {"history": {"status": target.value, "note": body.note, "actor_id": auth.user["_id"], "at": now}}
    if body.note and target in BUYER_MESSAGES:
        push["messages"] = {"side": "staff", "author_id": auth.user["_id"], "body": body.note, "at": now}
    result = await db.rfqs.update_one({"_id": rfq["_id"], "status": rfq["status"]}, {"$set": set_fields, "$push": push})
    if result.matched_count == 0:
        raise ApiError(409, "invalid_transition", "This RFQ has changed. Reload it and try again.")
    await audit.record(db, action, request=request, actor=auth.user, target_type="rfq", target_id=rfq["_id"],
                       from_status=rfq["status"], to_status=target.value, note=body.note)
    if target in BUYER_MESSAGES:
        title, intro = BUYER_MESSAGES[target]
        title = title.format(ref=rfq["reference"])
        text = intro + (f"\n\nMessage from our team:\n{body.note}" if body.note else "")
        level = {RS.APPROVED: "info", RS.INFO_REQUESTED: "action"}.get(target, "warning")
        await notifications.notify_organization(db, rfq["organization_id"], kind=action, level=level, title=title, body=text,
                                                link=f"/portal/rfqs/{rfq['_id']}")
        await _email_buyers(db, settings, rfq["organization_id"], title, text)
    return {"rfq": await _rfq_detail(db, await _rfq_or_404(db, rfq_id), auth)}


async def _email_buyers(db, settings: Settings, organization_id: ObjectId, subject: str, body: str) -> None:
    async for user in db.users.find({"organization_id": organization_id, "status": "active"}):
        await accounts.notify(db, settings, user, subject, body)


@router.post("/rfqs/{rfq_id}/quotation", status_code=201)
async def create_quotation(rfq_id: str, request: Request, db: DbDep, settings: SettingsDep, auth: Prepare) -> dict:
    rfq = await _rfq_or_404(db, rfq_id)
    if rfq["status"] != RS.APPROVED:
        raise ApiError(409, "invalid_transition", "Approve the RFQ before preparing a quotation.")
    org = await db.organizations.find_one({"_id": rfq["organization_id"]})
    contact = await db.users.find_one({"_id": rfq["created_by"]}, {"full_name": 1, "email": 1})
    now = datetime.now(UTC)
    q: dict[str, Any] = {
        "organization_id": rfq["organization_id"], "rfq_id": rfq["_id"], "reference": await next_reference(db, "QT"),
        "status": QS.DRAFT.value, "revision": 1, "version": 1, "currency": DEFAULT_CURRENCY,
        "content": initial_content(rfq, DEFAULT_CURRENCY, settings.default_payment_policy), "buyer": buyer_snapshot(org, contact), "published": None,
        "valid_until": None, "sent_at": None, "viewed_at": None, "prepared_by": auth.user["_id"], "submitted_by": None,
        "submitted_at": None, "approved_by": None, "approved_at": None, "approval_note": None, "messages": [],
        "buyer_response": None, "history": [{"status": QS.DRAFT.value, "note": None, "actor_id": auth.user["_id"], "revision": 1, "at": now}],
        "created_at": now, "updated_at": now,
    }
    try:
        q["_id"] = (await db.quotations.insert_one(q)).inserted_id
    except DuplicateKeyError as exc:
        raise ApiError(409, "quotation_exists", "A quotation already exists for this RFQ.") from exc
    await db.rfqs.update_one({"_id": rfq["_id"]}, {"$set": {"quotation_id": q["_id"], "updated_at": now}})
    await audit.record(db, "quotation.created", request=request, actor=auth.user, target_type="quotation", target_id=q["_id"],
                       reference=q["reference"], rfq=rfq["reference"])
    return {"quotation": await _quotation_detail(db, q, auth)}


# ---------------------------------------------------------------- quotations


async def _quotation_detail(db, q: dict[str, Any], auth: Auth) -> dict[str, Any]:
    rfq = await db.rfqs.find_one({"_id": q["rfq_id"]})
    names = await _names(db, {q["prepared_by"], q.get("submitted_by"), q.get("approved_by")}
                         | {m["author_id"] for m in q["messages"]} | {h.get("actor_id") for h in q["history"]})
    view = staff_view(q, auth, names, rfq)
    view["rfq_status"] = rfq["status"] if rfq else None
    if q["status"] in (QS.DRAFT, QS.PENDING_APPROVAL):
        view["compliance_blocks"] = await _quotation_blocks(db, q, rfq)
    if q["status"] == QS.DRAFT and Permission.QUOTATIONS_PREPARE in auth.permissions and rfq:
        found = await destination_batches(db, rfq["destination_country"], [line["product_id"] for line in q["content"]["lines"]])
        view["batch_options"] = {
            str(pid): [{"id": str(b["_id"]), "batch_number": b["batch_number"], "expiry_date": b["expiry_date"].date().isoformat(),
                        "quantity_available": b["quantity_available"], "unit": b["unit"]} for b in batches]
            for pid, batches in found.items()
        }
        view["requested"] = [{"product_id": str(i["product_id"]), "quantity": i["quantity"], "unit": i["unit"], "packaging": i["packaging"]}
                             for i in rfq["items"]]
    return view


async def _quotation_blocks(db, q: dict[str, Any], rfq: dict[str, Any] | None) -> list[str]:
    """Phase 8: what stops this quotation from being approved, in plain language (empty when nothing does)."""
    return await compliance.blocks_for(db, product_ids=[line["product_id"] for line in q["content"]["lines"]],
                                       destination=rfq["destination_country"] if rfq else None, organization_id=q["organization_id"])


def _rfq_open_for_quotation(rfq: dict[str, Any] | None) -> None:
    if rfq is None or rfq["status"] not in {RS.APPROVED, RS.QUOTED}:
        raise ApiError(409, "rfq_closed", "The RFQ for this quotation is no longer open.")


@router.get("/quotations")
async def list_quotations(
    db: DbDep,
    auth: ViewRfqs,
    status: Annotated[QuotationStatus | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    date_field: Annotated[QuotationDateField, Query()] = "updated",
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    sort: Annotated[QuotationSort, Query()] = "updated",
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict:
    await expire_due(db)
    query: dict[str, Any] = {}
    if status:
        query["status"] = status.value
    if q and q.strip():
        pattern = re.compile(re.escape(q.strip()), re.IGNORECASE)
        query["$or"] = [{"reference": pattern}, {"buyer.legal_name": pattern}]
    query.update(listing.day_span(_QUOTATION_DATES[date_field], date_from, date_to))
    total = await db.quotations.count_documents(query)
    cursor = db.quotations.find(query).sort(_QUOTATION_SORTS[sort]).skip((page - 1) * page_size).limit(page_size)
    rows = [x async for x in cursor]
    names = await _names(db, {x["prepared_by"] for x in rows})
    refs = {r["_id"]: r["reference"] async for r in db.rfqs.find({"_id": {"$in": [x["rfq_id"] for x in rows]}}, {"reference": 1})}
    counts = {c["_id"]: c["n"] async for c in await db.quotations.aggregate([{"$group": {"_id": "$status", "n": {"$sum": 1}}}])}
    return {"items": [staff_summary(x, names, refs) for x in rows], "total": total, "page": page, "page_size": page_size,
            "status_counts": counts}


@router.get("/quotations/{quotation_id}")
async def get_quotation(quotation_id: str, db: DbDep, auth: ViewRfqs) -> dict:
    await expire_due(db)
    return {"quotation": await _quotation_detail(db, await _quotation_or_404(db, quotation_id), auth)}


@router.put("/quotations/{quotation_id}")
async def update_quotation(quotation_id: str, body: QuotationContentIn, request: Request, db: DbDep, settings: SettingsDep,
                           auth: Prepare) -> dict:
    q = await _quotation_or_404(db, quotation_id)
    if q["status"] != QS.DRAFT:
        raise ApiError(409, "invalid_transition", "Only a draft can be edited. Start a revision first.")
    rfq = await db.rfqs.find_one({"_id": q["rfq_id"]})
    _rfq_open_for_quotation(rfq)
    batches = await destination_batches(db, rfq["destination_country"], [i["product_id"] for i in rfq["items"]])
    # P5-A: the payment plan sent with the draft; omitted, the draft keeps its current plan (a draft prepared before P5
    # has none and takes the default policy). Amounts are always recalculated from the new total.
    current = q["content"].get("payment_plan")
    plan_inputs = (body.payment_plan.inputs() if body.payment_plan is not None
                   else payment_terms.inputs_from_plan(current) if current
                   else payment_terms.default_inputs(settings.default_payment_policy))
    content = build_content(body, rfq, batches, plan_inputs)
    org = await db.organizations.find_one({"_id": q["organization_id"]})
    contact = await db.users.find_one({"_id": rfq["created_by"]}, {"full_name": 1, "email": 1})
    now = datetime.now(UTC)
    updated = await db.quotations.find_one_and_update(
        {"_id": q["_id"], "status": QS.DRAFT.value, "version": body.version},
        {"$set": {"content": content, "currency": body.currency, "buyer": buyer_snapshot(org, contact), "updated_at": now},
         "$inc": {"version": 1}},
        return_document=True,
    )
    if updated is None:
        raise ApiError(409, "stale_version", "Someone else changed this quotation. Reload it to see their changes.")
    await audit.record(db, "quotation.updated", request=request, actor=auth.user, target_type="quotation", target_id=q["_id"],
                       revision=q["revision"], total=str(content["total"]), payment_policy=content["payment_plan"]["policy"],
                       payment_terms=content["payment_terms"],
                       payment_terms_changed=(current or {}).get("terms") != content["payment_terms"])
    return {"quotation": await _quotation_detail(db, updated, auth)}


@router.post("/quotations/{quotation_id}/submit")
async def submit_quotation(quotation_id: str, body: VersionIn, request: Request, db: DbDep, auth: Prepare) -> dict:
    q = await _quotation_or_404(db, quotation_id)
    _rfq_open_for_quotation(await db.rfqs.find_one({"_id": q["rfq_id"]}))
    if q["status"] == QS.DRAFT:
        problems = readiness_problems(q["content"], q["currency"])
        if problems:
            raise ApiError(422, "incomplete_quotation", "Complete the quotation before submitting it for approval.", fields=problems)
    now = datetime.now(UTC)
    q = await transition(db, q, sources={QS.DRAFT}, target=QS.PENDING_APPROVAL, actor_id=auth.user["_id"], expect_version=body.version,
                         set_fields={"submitted_by": auth.user["_id"], "submitted_at": now, "approval_note": None})
    await audit.record(db, "quotation.submitted", request=request, actor=auth.user, target_type="quotation", target_id=q["_id"], revision=q["revision"])
    await notify_staff(db, await staff_with(db, Permission.QUOTATIONS_APPROVE), exclude=auth.user["_id"], kind="quotation.submitted",
                       level="action", title=f"{q['reference']} is waiting for approval",
                       body=f"Revision {q['revision']} for {q['buyer']['legal_name']}, submitted by {auth.user['full_name']}.",
                       link=f"/admin/quotations/{q['_id']}")
    return {"quotation": await _quotation_detail(db, q, auth)}


def _four_eyes(q: dict[str, Any], auth: Auth) -> None:
    if auth.user["_id"] in {q.get("submitted_by"), q.get("prepared_by")}:
        raise ApiError(403, "four_eyes", "You prepared or submitted this quotation, so another approver has to review it.")


@router.post("/quotations/{quotation_id}/approve")
async def approve_quotation(quotation_id: str, body: OptionalNoteIn, request: Request, db: DbDep, settings: SettingsDep, auth: Approve) -> dict:
    q = await _quotation_or_404(db, quotation_id)
    if q["status"] != QS.PENDING_APPROVAL:
        raise ApiError(409, "invalid_transition", "Only a quotation waiting for approval can be approved.")
    _four_eyes(q, auth)
    rfq = await db.rfqs.find_one({"_id": q["rfq_id"]})
    _rfq_open_for_quotation(rfq)
    problems = readiness_problems(q["content"], q["currency"])
    if problems:
        raise ApiError(422, "incomplete_quotation", "This quotation is incomplete. Return it to the preparer.", fields=problems)
    compliance.raise_if_blocked(await _quotation_blocks(db, q, rfq), "Approving this quotation")
    now = datetime.now(UTC)
    valid_until = valid_until_from(now, q["content"]["validity_days"])
    first = q.get("published") is None
    # P6: the approval (which sends the quotation), its two audit events, the RFQ moving to quoted and the notices are
    # stored together (app/audited.py, app/followups.py).
    ev_sent = audit.build_event("quotation.sent", request=request, actor=auth.user, target_type="quotation", target_id=q["_id"],
                                revision=q["revision"], valid_until=valid_until.isoformat())
    event = audit.build_event("quotation.approved", request=request, actor=auth.user, target_type="quotation", target_id=q["_id"],
                              revision=q["revision"], note=body.note, payment_policy=q["content"]["payment_plan"]["policy"],
                              payment_terms=q["content"]["payment_terms"], sent_event=str(ev_sent["_id"]))
    if first:
        title = f"Your quotation {q['reference']} is ready"
        text = f"We have sent a quotation for your request {rfq['reference']}. Review it in the buyer portal before {valid_until.date().isoformat()}."
    else:
        title = f"Quotation {q['reference']} was updated"
        text = f"Revision {q['revision']} of your quotation is ready. Review it in the buyer portal before {valid_until.date().isoformat()}."
    after = [followups.audit_event(ev_sent),
             followups.spec("rfq.quoted", rfq_id=rfq["_id"], note=f"Quotation {q['reference']} sent."),
             *followups.org_notice(q["organization_id"], kind="quotation.sent" if first else "quotation.updated", level="action",
                                   title=title, body=text, link=f"/portal/quotations/{q['_id']}"),
             *followups.staff_notice(await team_for(db, q), exclude=auth.user["_id"], kind="quotation.approved", level="info",
                                     title=f"{q['reference']} approved and sent",
                                     body=f"Approved by {auth.user['full_name']}." + (f"\n\n{body.note}" if body.note else ""),
                                     link=f"/admin/quotations/{q['_id']}")]
    q = await transition(
        db, q, sources={QS.PENDING_APPROVAL}, target=QS.SENT, actor_id=auth.user["_id"], note=body.note,
        set_fields={
            "approved_by": auth.user["_id"], "approved_at": now, "approval_note": body.note, "sent_at": now, "valid_until": valid_until,
            "viewed_at": None, "buyer_response": None,
            "published": {"revision": q["revision"], "content": q["content"], "buyer": q["buyer"], "sent_at": now, "valid_until": valid_until},
        },
        event=event, follow_ups=after,
    )
    await followups.run_due(db, settings, source_id=q["_id"])
    return {"quotation": await _quotation_detail(db, q, auth)}


@router.post("/quotations/{quotation_id}/return")
async def return_quotation(quotation_id: str, body: NoteIn, request: Request, db: DbDep, auth: Approve) -> dict:
    q = await _quotation_or_404(db, quotation_id)
    _four_eyes(q, auth)
    q = await transition(db, q, sources={QS.PENDING_APPROVAL}, target=QS.DRAFT, actor_id=auth.user["_id"], note=body.note,
                         set_fields={"approval_note": body.note})
    await audit.record(db, "quotation.returned", request=request, actor=auth.user, target_type="quotation", target_id=q["_id"], revision=q["revision"])
    await notify_staff(db, [q["prepared_by"], q.get("submitted_by")], exclude=auth.user["_id"], kind="quotation.returned", level="action",
                       title=f"{q['reference']} was returned for changes", body=body.note, link=f"/admin/quotations/{q['_id']}")
    return {"quotation": await _quotation_detail(db, q, auth)}


@router.post("/quotations/{quotation_id}/revise")
async def revise_quotation(quotation_id: str, body: VersionIn, request: Request, db: DbDep, auth: Prepare) -> dict:
    q = await _quotation_or_404(db, quotation_id)
    _rfq_open_for_quotation(await db.rfqs.find_one({"_id": q["rfq_id"]}))
    if q["status"] not in OPEN_QUOTATION_STATUSES:
        raise ApiError(409, "invalid_transition", "Only a sent quotation that the buyer has not answered can be revised.")
    q = await transition(db, q, sources={QS(s) for s in OPEN_QUOTATION_STATUSES}, target=QS.DRAFT, actor_id=auth.user["_id"],
                         expect_version=body.version,
                         set_fields={"revision": q["revision"] + 1, "prepared_by": auth.user["_id"], "submitted_by": None,
                                     "submitted_at": None, "approved_by": None, "approved_at": None, "approval_note": None})
    await audit.record(db, "quotation.revised", request=request, actor=auth.user, target_type="quotation", target_id=q["_id"], revision=q["revision"])
    return {"quotation": await _quotation_detail(db, q, auth)}


@router.post("/quotations/{quotation_id}/withdraw")
async def withdraw_quotation(quotation_id: str, body: QuotationWithdrawIn, request: Request, db: DbDep, settings: SettingsDep,
                             auth: Withdraw) -> dict:
    """Withdraw a sent quotation the buyer has not answered (sent, viewed or in negotiation). Accepted quotations, and
    any quotation an order was created from, are never touched. The quotation keeps every revision, its published
    copy, messages and history; it becomes final ("withdrawn"), the RFQ closes, and the buyer can no longer accept it."""
    q = await _quotation_or_404(db, quotation_id)
    if q["status"] not in OPEN_QUOTATION_STATUSES:
        raise ApiError(409, "invalid_transition", "Only a sent quotation that the buyer has not answered can be withdrawn.")
    if await db.orders.find_one({"quotation_id": q["_id"]}, {"_id": 1}):
        raise ApiError(409, "order_exists", "An order was created from this quotation, so it cannot be withdrawn.")
    now = datetime.now(UTC)
    if is_past_validity(q, now):
        # Its validity has already ended: it expired on its own and is recorded as expired (with the usual audit record
        # and notices), not as withdrawn. Nothing is withdrawn and the staff member is told why.
        await expire_one(db, q)
        raise ApiError(409, "quotation_expired",
                       f"This quotation's validity ended on {q['valid_until']:%d %b %Y}, so it has been marked expired instead of withdrawn. "
                       "The buyer can no longer accept it.")
    event = audit.build_event("quotation.withdrawn", request=request, actor=auth.user, target_type="quotation", target_id=q["_id"],
                              reason=body.reason, before={"status": q["status"]}, after={"status": QS.WITHDRAWN.value},
                              reference=q["reference"], revision=q["revision"], published_revision=(q.get("published") or {}).get("revision"))
    # Matching on the status and the version the person saw: a buyer acceptance or another change in between wins.
    # The withdrawal is saved together with its audit record; the RFQ and the notices follow only once both are stored.
    # Dependent actions, stored with the withdrawal and its audit record and run only once both are stored (recovered with
    # them): the RFQ closes (only while still quoted), the buyer gets a notice and an email, the quotation's team a notice.
    title = f"Quotation {q['reference']} was withdrawn"
    text = (f"We have withdrawn quotation {q['reference']}; it can no longer be accepted. "
            "Contact your sales representative or submit a new request for quotation if you still need these products.")
    after = [
        followups.spec("rfq.close", rfq_id=q["rfq_id"], outcome="withdrawn"),
        *followups.org_notice(q["organization_id"], kind="quotation.withdrawn", level="warning", title=title, body=text,
                              link=f"/portal/quotations/{q['_id']}"),
        *followups.staff_notice(await team_for(db, q), exclude=auth.user["_id"], kind="quotation.withdrawn", level="info", title=title,
                                body=f"Withdrawn by {auth.user['full_name']}.\n\n{body.reason}", link=f"/admin/quotations/{q['_id']}"),
    ]
    q = await transition(db, q, sources={QS(s) for s in OPEN_QUOTATION_STATUSES}, target=QS.WITHDRAWN, actor_id=auth.user["_id"],
                         note=body.reason, expect_version=body.version, event=event, follow_ups=after,
                         set_fields={"withdrawal": {"by": auth.user["_id"], "at": now, "reason": body.reason, "revision": q["revision"]}})
    await followups.run_due(db, settings, source_id=q["_id"])
    return {"quotation": await _quotation_detail(db, q, auth)}


@router.post("/quotations/{quotation_id}/messages", status_code=201)
async def message_buyer(quotation_id: str, body: MessageIn, request: Request, db: DbDep, settings: SettingsDep, auth: Prepare) -> dict:
    q = await _quotation_or_404(db, quotation_id)
    if not q.get("published") or q["status"] in CLOSED_QUOTATION_STATUSES:
        raise ApiError(409, "invalid_transition", "Messages can be sent while the buyer is reviewing a quotation.")
    now = datetime.now(UTC)
    updated = await db.quotations.find_one_and_update(
        {"_id": q["_id"], "status": q["status"]},
        {"$push": {"messages": {"side": "staff", "author_id": auth.user["_id"], "body": body.message, "at": now}},
         "$set": {"updated_at": now}, "$inc": {"version": 1}},
        return_document=True,
    )
    if updated is None:
        raise ApiError(409, "invalid_transition", "This quotation has changed. Reload it and try again.")
    await audit.record(db, "quotation.message_added", request=request, actor=auth.user, target_type="quotation", target_id=q["_id"])
    title = f"New message about quotation {q['reference']}"
    await notifications.notify_organization(db, q["organization_id"], kind="quotation.message", level="info", title=title,
                                            body=body.message, link=f"/portal/quotations/{q['_id']}")
    await _email_buyers(db, settings, q["organization_id"], title, body.message)
    return {"quotation": await _quotation_detail(db, updated, auth)}


# ---------------------------------------------------------------- staff notifications


@router.get("/notifications")
async def list_notifications(db: DbDep, auth: StaffAuth, page: Annotated[int, Query(ge=1, le=500)] = 1,
                             page_size: Annotated[int, Query(ge=1, le=50)] = 20) -> dict:
    query = {"user_id": auth.user["_id"]}
    total = await db.notifications.count_documents(query)
    cursor = db.notifications.find(query).sort("created_at", -1).skip((page - 1) * page_size).limit(page_size)
    return {"items": [notifications.view(n) async for n in cursor], "total": total, "page": page, "page_size": page_size,
            "unread": await db.notifications.count_documents({**query, "read_at": None})}


@router.post("/notifications/read-all")
async def read_all(db: DbDep, auth: StaffAuth) -> dict:
    result = await db.notifications.update_many({"user_id": auth.user["_id"], "read_at": None}, {"$set": {"read_at": datetime.now(UTC)}})
    return {"updated": result.modified_count}


@router.post("/notifications/{notification_id}/read")
async def read_one(notification_id: str, db: DbDep, auth: StaffAuth) -> dict:
    oid = _oid(notification_id, "Notification not found.")
    note = await db.notifications.find_one_and_update({"_id": oid, "user_id": auth.user["_id"]},
                                                      {"$set": {"read_at": datetime.now(UTC)}}, return_document=True)
    if note is None:
        raise ApiError(404, "not_found", "Notification not found.")
    return {"notification": notifications.view(note)}
