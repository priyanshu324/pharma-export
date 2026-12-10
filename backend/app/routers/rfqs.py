"""Buyer portal: requests for quotation and the company's quotations.

Approved buyers only (`require_catalogue_access`), always scoped to the company
in the session. Submitting needs `rfqs:create`; accepting, rejecting or
negotiating a quotation needs `quotations:respond` (the buyer administrator).
Buyers only ever see a quotation's published revision.
"""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from bson import ObjectId
from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from pymongo import ReturnDocument

from .. import accounts, audit, documents, followups, notifications, ratelimit
from ..catalogue import PRODUCT_FIELDS, viewer_for
from ..config import Settings
from ..db import RFQ_DOCUMENT_BUCKET
from ..deps import Auth, DbDep, SettingsDep, csrf_protect, require_catalogue_access
from ..domain import INCOTERMS, MARKETS, OPEN_QUOTATION_STATUSES, QUANTITY_UNITS, RFQ_DOCUMENT_TYPES, QuotationStatus, RfqStatus
from ..errors import ApiError
from ..models import AcceptQuotationIn, MessageIn, OptionalNoteIn, RejectQuotationIn, RfqIn
from ..quotations import buyer_summary, buyer_view, close_rfq, expire_due, team_for, transition
from ..rfqs import (
    default_unit,
    destination_batches,
    next_reference,
    notify_staff,
    packaging_options,
    product_snapshot,
    rfq_buyer_detail,
    rfq_documents,
    rfq_summary,
    staff_with,
)
from ..security.rbac import Permission
from .buyer import file_response

router = APIRouter(prefix="/api/portal", tags=["rfqs"], dependencies=[Depends(csrf_protect)])

RS, QS = RfqStatus, QuotationStatus
HOUR = 3600
MAX_DOCUMENTS_PER_RFQ = 12
CANCELLABLE = {RS.SUBMITTED, RS.UNDER_REVIEW, RS.INFO_REQUESTED, RS.APPROVED}
NOT_FOUND_RFQ = "Request for quotation not found."
NOT_FOUND_QUOTATION = "Quotation not found."


async def require_buyer_portal(auth: Annotated[Auth, Depends(require_catalogue_access)]) -> Auth:
    if auth.is_staff:
        raise ApiError(403, "buyer_only", "RFQs and quotations here are for buyer accounts. Staff use the admin area.")
    return auth


BuyerAuth = Annotated[Auth, Depends(require_buyer_portal)]


def _need(auth: Auth, permission: Permission, message: str) -> None:
    if permission not in auth.permissions:
        raise ApiError(403, "forbidden", message)


def _oid(value: str, message: str) -> ObjectId:
    if not ObjectId.is_valid(value):
        raise ApiError(404, "not_found", message)
    return ObjectId(value)


async def _own_rfq(db, auth: Auth, rfq_id: str) -> dict[str, Any]:
    rfq = await db.rfqs.find_one({"_id": _oid(rfq_id, NOT_FOUND_RFQ), "organization_id": auth.user["organization_id"]})
    if rfq is None:
        raise ApiError(404, "not_found", NOT_FOUND_RFQ)
    return rfq


async def _own_quotation(db, auth: Auth, quotation_id: str) -> dict[str, Any]:
    # Unpublished quotations (first drafts) do not exist as far as the buyer is concerned.
    q = await db.quotations.find_one({"_id": _oid(quotation_id, NOT_FOUND_QUOTATION), "organization_id": auth.user["organization_id"],
                                      "published": {"$ne": None}})
    if q is None:
        raise ApiError(404, "not_found", NOT_FOUND_QUOTATION)
    return q


async def _detail(db, auth: Auth, rfq: dict[str, Any]) -> dict[str, Any]:
    quotation = await db.quotations.find_one({"rfq_id": rfq["_id"]}) if rfq.get("quotation_id") else None
    return rfq_buyer_detail(rfq, quotation, await rfq_documents(db, rfq["_id"]),
                            can_manage=Permission.RFQS_CREATE in auth.permissions)


async def _store_files(db, settings: Settings, auth: Auth, rfq: dict[str, Any], files: list[UploadFile], types: list[str]) -> list[str]:
    validated = await documents.validate_uploads(settings, files, types, required=False, allowed_types=RFQ_DOCUMENT_TYPES)
    if not validated:
        return []
    existing = await db[f"{RFQ_DOCUMENT_BUCKET}.files"].count_documents({"metadata.rfq_id": rfq["_id"]})
    if existing + len(validated) > MAX_DOCUMENTS_PER_RFQ:
        raise ApiError(409, "too_many_documents", f"A request can have at most {MAX_DOCUMENTS_PER_RFQ} documents.")
    ids = await documents.store(db, validated, organization_id=rfq["organization_id"], uploaded_by=auth.user["_id"],
                                bucket_name=RFQ_DOCUMENT_BUCKET, metadata={"rfq_id": rfq["_id"]})
    return [str(i) for i in ids]


async def _rfq_ref(db, q: dict[str, Any]) -> dict[str, Any] | None:
    return await db.rfqs.find_one({"_id": q["rfq_id"]}, {"reference": 1, "buyer_reference": 1})


# ---------------------------------------------------------------- RFQ form and submission


@router.get("/rfq-form")
async def rfq_form(db: DbDep, auth: BuyerAuth, destination: Literal[MARKETS] | None = None) -> dict:  # type: ignore[valid-type]
    viewer = await viewer_for(db, auth)
    dest = destination or (viewer.market if viewer.market in MARKETS else MARKETS[0])
    cursor = db.products.find({"status": "active", "eligible_countries": dest}, PRODUCT_FIELDS).sort([("name", 1), ("strength", 1)])
    products = [p async for p in cursor.limit(500)]
    batches = await destination_batches(db, dest, [p["_id"] for p in products])
    return {
        "destination": dest,
        "your_market": viewer.market,
        "markets": list(MARKETS),
        "units": list(QUANTITY_UNITS),
        "incoterms": list(INCOTERMS),
        "document_types": list(RFQ_DOCUMENT_TYPES),
        "can_submit": Permission.RFQS_CREATE in auth.permissions,
        "products": [
            {**{k: p[k] for k in ("slug", "name", "generic_name", "strength", "dosage_form")}, "id": str(p["_id"]),
             "packaging_options": packaging_options(p, batches[p["_id"]]), "default_unit": default_unit(batches[p["_id"]]),
             "batches_available": bool(batches[p["_id"]])}
            for p in products
        ],
    }


@router.post("/rfqs", status_code=201)
async def submit_rfq(
    request: Request,
    db: DbDep,
    settings: SettingsDep,
    auth: BuyerAuth,
    payload: Annotated[str, Form(max_length=40_000)],
    documents_: Annotated[list[UploadFile], File(alias="documents")] = [],  # noqa: B006
    document_types: Annotated[list[str], Form()] = [],  # noqa: B006
) -> dict:
    _need(auth, Permission.RFQS_CREATE, "Your account cannot submit requests for quotation.")
    await ratelimit.enforce(db, "rfq-create", str(auth.user["_id"]), limit=20, window_seconds=HOUR)
    try:
        data = RfqIn.model_validate_json(payload)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors(include_url=False, include_context=False)) from exc
    # Validate every file before anything is written.
    validated = await documents.validate_uploads(settings, documents_, document_types, required=False, allowed_types=RFQ_DOCUMENT_TYPES)

    ids = [ObjectId(i.product_id) for i in data.items]
    products = {p["_id"]: p async for p in db.products.find({"_id": {"$in": ids}, "status": "active"}, PRODUCT_FIELDS)}
    fields: dict[str, str] = {}
    for index, item in enumerate(data.items):
        product = products.get(ObjectId(item.product_id))
        if product is None:
            fields[f"items.{index}.product_id"] = "This product is not available."
        elif data.destination_country not in product["eligible_countries"]:
            fields[f"items.{index}.product_id"] = f"{product['name']} is not offered for {data.destination_country}."
    if fields:
        raise ApiError(422, "validation_error", "Some products cannot be requested for this destination.", fields=fields)

    org = await db.organizations.find_one({"_id": auth.user["organization_id"]}, {"legal_name": 1})
    now = datetime.now(UTC)
    required_by = data.required_by
    rfq: dict[str, Any] = {
        "organization_id": auth.user["organization_id"],
        "reference": await next_reference(db, "RFQ"),
        "status": RS.SUBMITTED.value,
        "created_by": auth.user["_id"],
        "buyer_reference": data.buyer_reference,
        "destination_country": data.destination_country,
        "delivery_location": data.delivery_location,
        "required_by": datetime(required_by.year, required_by.month, required_by.day, tzinfo=UTC) if required_by else None,
        "preferred_incoterm": data.preferred_incoterm,
        "delivery_requirements": data.delivery_requirements,
        "items": [
            {"product_id": ObjectId(i.product_id), "product": product_snapshot(products[ObjectId(i.product_id)]), "quantity": i.quantity,
             "unit": i.unit, "packaging": i.packaging, "notes": i.notes}
            for i in data.items
        ],
        "item_count": len(data.items),
        "assigned_to": None,
        "assigned_at": None,
        "messages": [],
        "internal_notes": [],
        "history": [{"status": RS.SUBMITTED.value, "note": None, "actor_id": auth.user["_id"], "at": now}],
        "quotation_id": None,
        "outcome": None,
        "submitted_at": now,
        "decided_at": None,
        "created_at": now,
        "updated_at": now,
    }
    rfq["_id"] = (await db.rfqs.insert_one(rfq)).inserted_id
    stored: list[str] = []
    if validated:
        stored = [str(i) for i in await documents.store(db, validated, organization_id=rfq["organization_id"], uploaded_by=auth.user["_id"],
                                                        bucket_name=RFQ_DOCUMENT_BUCKET, metadata={"rfq_id": rfq["_id"]})]
    await audit.record(db, "rfq.submitted", request=request, actor=auth.user, target_type="rfq", target_id=rfq["_id"],
                       reference=rfq["reference"], items=len(data.items), documents=stored)
    await notify_staff(
        db, await staff_with(db, Permission.RFQS_ASSIGN), kind="rfq.submitted", level="action",
        title=f"New RFQ {rfq['reference']}", body=f"{org['legal_name']} requested {len(data.items)} product(s) for {data.destination_country}.",
        link=f"/admin/rfqs/{rfq['_id']}",
    )
    await notifications.notify_organization(
        db, rfq["organization_id"], kind="rfq.submitted", level="info", title=f"We received {rfq['reference']}",
        body="Our sales team will review your request and reply in the portal.", link=f"/portal/rfqs/{rfq['_id']}",
    )
    await accounts.notify(db, settings, auth.user, f"We received your request {rfq['reference']}",
                          "Thank you. Our sales team will review your request for quotation and reply in the buyer portal.")
    return {"rfq": await _detail(db, auth, rfq)}


# ---------------------------------------------------------------- RFQ list and detail


@router.get("/rfqs")
async def list_rfqs(
    db: DbDep,
    auth: BuyerAuth,
    status: Annotated[RfqStatus | None, Query()] = None,
    page: Annotated[int, Query(ge=1, le=500)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
) -> dict:
    await expire_due(db)
    scope: dict[str, Any] = {"organization_id": auth.user["organization_id"]}
    query = {**scope, **({"status": status.value} if status else {})}
    total = await db.rfqs.count_documents(query)
    cursor = db.rfqs.find(query).sort([("submitted_at", -1), ("_id", -1)]).skip((page - 1) * page_size).limit(page_size)
    rows = [r async for r in cursor]
    quotes = {q["rfq_id"]: q async for q in db.quotations.find({"rfq_id": {"$in": [r["_id"] for r in rows]}})}
    counts = {c["_id"]: c["n"] async for c in await db.rfqs.aggregate([{"$match": scope}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}])}
    return {
        "items": [rfq_summary(r, quotes.get(r["_id"])) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, -(-total // page_size)),
        "status_counts": counts,
        "can_submit": Permission.RFQS_CREATE in auth.permissions,
    }


@router.get("/rfqs/{rfq_id}")
async def get_rfq(rfq_id: str, db: DbDep, auth: BuyerAuth) -> dict:
    await expire_due(db)
    return {"rfq": await _detail(db, auth, await _own_rfq(db, auth, rfq_id))}


@router.get("/rfqs/{rfq_id}/documents/{document_id}")
async def download_rfq_document(rfq_id: str, document_id: str, request: Request, db: DbDep, auth: BuyerAuth) -> Response:
    rfq = await _own_rfq(db, auth, rfq_id)
    doc, data = await documents.open_file(db, RFQ_DOCUMENT_BUCKET, {"metadata.rfq_id": rfq["_id"]}, document_id)
    await audit.record(db, "rfq.document_downloaded", request=request, actor=auth.user, target_type="rfq", target_id=rfq["_id"],
                       document=document_id)
    return file_response(doc, data)


@router.post("/rfqs/{rfq_id}/respond")
async def respond_to_rfq(
    rfq_id: str,
    request: Request,
    db: DbDep,
    settings: SettingsDep,
    auth: BuyerAuth,
    message: Annotated[str, Form(min_length=10, max_length=2000)],
    documents_: Annotated[list[UploadFile], File(alias="documents")] = [],  # noqa: B006
    document_types: Annotated[list[str], Form()] = [],  # noqa: B006
) -> dict:
    _need(auth, Permission.RFQS_CREATE, "Your account cannot update requests for quotation.")
    await ratelimit.enforce(db, "rfq-respond", str(auth.user["_id"]), limit=30, window_seconds=HOUR)
    rfq = await _own_rfq(db, auth, rfq_id)
    if rfq["status"] != RS.INFO_REQUESTED:
        raise ApiError(409, "invalid_transition", "This request is not waiting for information from you.")
    stored = await _store_files(db, settings, auth, rfq, documents_, document_types)
    now = datetime.now(UTC)
    body = message.strip()
    result = await db.rfqs.update_one(
        {"_id": rfq["_id"], "status": RS.INFO_REQUESTED.value},
        {"$set": {"status": RS.UNDER_REVIEW.value, "updated_at": now},
         "$push": {"messages": {"side": "buyer", "author_id": auth.user["_id"], "body": body, "at": now},
                   "history": {"status": RS.UNDER_REVIEW.value, "note": "Buyer replied.", "actor_id": auth.user["_id"], "at": now}}},
    )
    if result.matched_count == 0:
        raise ApiError(409, "invalid_transition", "This request has changed. Reload it and try again.")
    await audit.record(db, "rfq.buyer_responded", request=request, actor=auth.user, target_type="rfq", target_id=rfq["_id"], documents=stored)
    recipients = [rfq["assigned_to"]] if rfq.get("assigned_to") else await staff_with(db, Permission.RFQS_ASSIGN)
    await notify_staff(db, recipients, kind="rfq.buyer_responded", level="action", title=f"{rfq['reference']}: buyer replied",
                       body=body[:300], link=f"/admin/rfqs/{rfq['_id']}")
    return {"rfq": await _detail(db, auth, await _own_rfq(db, auth, rfq_id))}


@router.post("/rfqs/{rfq_id}/cancel")
async def cancel_rfq(rfq_id: str, body: OptionalNoteIn, request: Request, db: DbDep, auth: BuyerAuth) -> dict:
    _need(auth, Permission.RFQS_CREATE, "Your account cannot cancel requests for quotation.")
    rfq = await _own_rfq(db, auth, rfq_id)
    now = datetime.now(UTC)
    result = await db.rfqs.update_one(
        {"_id": rfq["_id"], "status": {"$in": [s.value for s in CANCELLABLE]}},
        {"$set": {"status": RS.CANCELLED.value, "decided_at": now, "updated_at": now},
         "$push": {"history": {"status": RS.CANCELLED.value, "note": body.note, "actor_id": auth.user["_id"], "at": now}}},
    )
    if result.matched_count == 0:
        raise ApiError(409, "invalid_transition", "This request can no longer be cancelled.")
    await audit.record(db, "rfq.cancelled", request=request, actor=auth.user, target_type="rfq", target_id=rfq["_id"])
    recipients: list[ObjectId | None] = [rfq.get("assigned_to")]
    if rfq.get("quotation_id"):
        q = await db.quotations.find_one({"_id": rfq["quotation_id"]})
        if q:
            recipients += await team_for(db, q)
    await notify_staff(db, recipients, kind="rfq.cancelled", level="info", title=f"{rfq['reference']} was cancelled by the buyer",
                       body=body.note or "No reason given.", link=f"/admin/rfqs/{rfq['_id']}")
    return {"rfq": await _detail(db, auth, await _own_rfq(db, auth, rfq_id))}


# ---------------------------------------------------------------- quotations


@router.get("/quotations")
async def list_quotations(
    db: DbDep,
    auth: BuyerAuth,
    page: Annotated[int, Query(ge=1, le=500)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
) -> dict:
    await expire_due(db)
    query = {"organization_id": auth.user["organization_id"], "published": {"$ne": None}}
    total = await db.quotations.count_documents(query)
    cursor = db.quotations.find(query).sort([("sent_at", -1), ("_id", -1)]).skip((page - 1) * page_size).limit(page_size)
    rows = [q async for q in cursor]
    refs = {r["_id"]: r["reference"] async for r in db.rfqs.find({"_id": {"$in": [q["rfq_id"] for q in rows]}}, {"reference": 1})}
    return {"items": [buyer_summary(q, refs) for q in rows], "total": total, "page": page, "page_size": page_size,
            "pages": max(1, -(-total // page_size))}


@router.get("/quotations/{quotation_id}")
async def get_quotation(quotation_id: str, request: Request, db: DbDep, settings: SettingsDep, auth: BuyerAuth) -> dict:
    await expire_due(db)
    q = await _own_quotation(db, auth, quotation_id)
    if q["status"] == QS.SENT:
        try:
            q = await transition(db, q, sources={QS.SENT}, target=QS.VIEWED, actor_id=auth.user["_id"],
                                 set_fields={"viewed_at": datetime.now(UTC)})
            await audit.record(db, "quotation.viewed", request=request, actor=auth.user, target_type="quotation", target_id=q["_id"],
                               revision=q["published"]["revision"])
        except ApiError:
            q = await _own_quotation(db, auth, quotation_id)
    can_respond = Permission.QUOTATIONS_RESPOND in auth.permissions
    return {"quotation": buyer_view(q, await _rfq_ref(db, q), issuer=settings.brand_name, can_respond=can_respond)}


async def _open_for_response(db, auth: Auth, quotation_id: str, revision: int | None) -> dict[str, Any]:
    _need(auth, Permission.QUOTATIONS_RESPOND, "Only your company's buyer administrator can respond to quotations.")
    await expire_due(db)
    q = await _own_quotation(db, auth, quotation_id)
    if q["status"] == QS.EXPIRED:
        raise ApiError(409, "quotation_expired", "This quotation has expired. Submit a new request for quotation.")
    if q["status"] == QS.WITHDRAWN:
        raise ApiError(409, "quotation_withdrawn", "This quotation was withdrawn and can no longer be accepted. Submit a new request for quotation.")
    if q["status"] in {QS.DRAFT, QS.PENDING_APPROVAL}:
        raise ApiError(409, "revision_in_progress", "Our team is preparing a revised quotation. You can respond once it is sent.")
    if q["status"] not in OPEN_QUOTATION_STATUSES:
        raise ApiError(409, "invalid_transition", "This quotation has already been answered.")
    if revision is not None and revision != q["published"]["revision"]:
        raise ApiError(409, "stale_revision", "A newer revision of this quotation is available. Review it before responding.")
    return q


async def _response_followups(db, auth: Auth, q: dict[str, Any], *, decision: str, note: str | None) -> list[dict[str, Any]]:
    """What follows the buyer's answer, stored with it (P6): the RFQ closes, the company and the responder are told, and
    the staff who handled the quotation are asked to act."""
    title = f"Quotation {q['reference']} {decision}"
    org_body = (
        "Thank you. Our team will contact you to confirm the order and issue a proforma invoice."
        if decision == "accepted"
        else "Thank you for letting us know. You can submit a new request for quotation at any time."
    )
    staff_body = f"{q['buyer']['legal_name']} {decision} revision {q['published']['revision']}." + (f"\n\n{note}" if note else "")
    return [followups.spec("rfq.close", rfq_id=q["rfq_id"], outcome=decision),
            *followups.org_notice(q["organization_id"], kind=f"quotation.{decision}", level="info", title=title, body=org_body,
                                  link=f"/portal/quotations/{q['_id']}", email=False),
            *followups.user_email([auth.user["_id"]], subject=title, body=org_body),
            *followups.staff_notice(await team_for(db, q), kind=f"quotation.{decision}", level="action", title=title, body=staff_body,
                                    link=f"/admin/quotations/{q['_id']}")]


@router.post("/quotations/{quotation_id}/accept")
async def accept_quotation(quotation_id: str, body: AcceptQuotationIn, request: Request, db: DbDep, settings: SettingsDep, auth: BuyerAuth) -> dict:
    q = await _open_for_response(db, auth, quotation_id, body.revision)
    now = datetime.now(UTC)
    event = audit.build_event("quotation.accepted", request=request, actor=auth.user, target_type="quotation", target_id=q["_id"],
                              revision=body.revision, purchase_order_reference=body.purchase_order_reference)
    q = await transition(
        db, q, sources={QS(q["status"])}, target=QS.ACCEPTED, actor_id=auth.user["_id"], note=body.note,
        set_fields={"buyer_response": {"decision": "accepted", "note": body.note, "purchase_order_reference": body.purchase_order_reference,
                                       "by": auth.user["_id"], "at": now}},
        # Still valid at the moment of acceptance, and still the revision the buyer reviewed.
        extra_query={"valid_until": {"$gte": now}, "published.revision": body.revision},
        event=event, follow_ups=await _response_followups(db, auth, q, decision="accepted", note=body.note),
    )
    await followups.run_due(db, settings, source_id=q["_id"])
    return {"quotation": buyer_view(q, await _rfq_ref(db, q), issuer=settings.brand_name, can_respond=True)}


@router.post("/quotations/{quotation_id}/reject")
async def reject_quotation(quotation_id: str, body: RejectQuotationIn, request: Request, db: DbDep, settings: SettingsDep, auth: BuyerAuth) -> dict:
    q = await _open_for_response(db, auth, quotation_id, body.revision)
    now = datetime.now(UTC)
    event = audit.build_event("quotation.rejected", request=request, actor=auth.user, target_type="quotation", target_id=q["_id"],
                              revision=body.revision)
    q = await transition(
        db, q, sources={QS(q["status"])}, target=QS.REJECTED, actor_id=auth.user["_id"], note=body.reason,
        set_fields={"buyer_response": {"decision": "rejected", "note": body.reason, "purchase_order_reference": None,
                                       "by": auth.user["_id"], "at": now}},
        extra_query={"published.revision": body.revision},
        event=event, follow_ups=await _response_followups(db, auth, q, decision="rejected", note=body.reason),
    )
    await followups.run_due(db, settings, source_id=q["_id"])
    return {"quotation": buyer_view(q, await _rfq_ref(db, q), issuer=settings.brand_name, can_respond=True)}


@router.post("/quotations/{quotation_id}/negotiate")
async def negotiate_quotation(quotation_id: str, body: MessageIn, request: Request, db: DbDep, settings: SettingsDep, auth: BuyerAuth) -> dict:
    q = await _open_for_response(db, auth, quotation_id, None)
    now = datetime.now(UTC)
    message = {"side": "buyer", "author_id": auth.user["_id"], "body": body.message, "at": now}
    if q["status"] == QS.NEGOTIATION:
        updated = await db.quotations.find_one_and_update(
            {"_id": q["_id"], "status": QS.NEGOTIATION.value},
            {"$push": {"messages": message}, "$set": {"updated_at": now}, "$inc": {"version": 1}},
            return_document=ReturnDocument.AFTER,
        )
        if updated is None:
            raise ApiError(409, "invalid_transition", "This quotation has changed. Reload it and try again.")
        q = updated
    else:
        q = await transition(db, q, sources={QS(q["status"])}, target=QS.NEGOTIATION, actor_id=auth.user["_id"],
                             push={"messages": message})
    await audit.record(db, "quotation.negotiation_requested", request=request, actor=auth.user, target_type="quotation", target_id=q["_id"])
    await notify_staff(db, await team_for(db, q), kind="quotation.negotiation", level="action",
                       title=f"{q['reference']}: buyer wants to negotiate", body=body.message[:300], link=f"/admin/quotations/{q['_id']}")
    return {"quotation": buyer_view(q, await _rfq_ref(db, q), issuer=settings.brand_name, can_respond=True)}
