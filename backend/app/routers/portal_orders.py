"""Buyer portal: the company's sales orders, payments and shipments.

Approved buyers only, always scoped to the session's company. Buyers see approval progress but
not who approved, internal notes, reservation or location identifiers. Reporting a payment needs
`payments:submit_own` (the buyer administrator); a reported payment is never treated as paid until
finance verifies it.
"""

from typing import Annotated, Any

from bson import ObjectId
from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile

from .. import audit, documents, orders, registry
from ..db import PAYMENT_DOCUMENT_BUCKET, SHIPMENT_DOCUMENT_BUCKET
from ..deps import Auth, DbDep, SettingsDep, csrf_protect
from ..domain import OrderStatus, ShipmentStatus
from ..errors import ApiError
from ..models import PaymentIn
from ..security.rbac import Permission
from .admin_orders import parse_payload, payment_documents, record_payment, shipment_documents
from .buyer import file_response
from .rfqs import BuyerAuth

router = APIRouter(prefix="/api/portal", tags=["portal-orders"], dependencies=[Depends(csrf_protect)])


def _scope(auth: Auth) -> dict[str, Any]:
    return {"organization_id": auth.user["organization_id"]}


async def _own(db, collection: str, auth: Auth, value: str, what: str) -> dict[str, Any]:
    if not ObjectId.is_valid(value):
        raise ApiError(404, "not_found", f"{what} not found.")
    doc = await db[collection].find_one({"_id": ObjectId(value), **_scope(auth)})
    if doc is None:
        raise ApiError(404, "not_found", f"{what} not found.")
    return doc


def _page(page: int, page_size: int, total: int) -> dict[str, int]:
    return {"total": total, "page": page, "page_size": page_size, "pages": max(1, -(-total // page_size))}


@router.get("/orders")
async def list_orders(db: DbDep, auth: BuyerAuth, page: Annotated[int, Query(ge=1, le=500)] = 1,
                      page_size: Annotated[int, Query(ge=1, le=50)] = 20) -> dict:
    query = _scope(auth)
    total = await db.orders.count_documents(query)
    rows = [o async for o in db.orders.find(query).sort([("created_at", -1)]).skip((page - 1) * page_size).limit(page_size)]
    items = []
    for o in rows:
        summary = await orders.payment_summary(db, o)
        items.append({"id": str(o["_id"]), "reference": o["reference"], "status": o["status"], "currency": o["currency"],
                      "total": summary["total"], "payment_status": summary["status"], "line_count": len(o["lines"]),
                      "quotation_reference": o.get("quotation_reference"), "buyer_po_reference": o.get("buyer_po_reference"),
                      "created_at": o["created_at"].isoformat(), "updated_at": o["updated_at"].isoformat()})
    return {"items": items, **_page(page, page_size, total)}


@router.get("/orders/{order_id}")
async def get_order(order_id: str, db: DbDep, auth: BuyerAuth) -> dict:
    o = await _own(db, "orders", auth, order_id, "Order")
    summary = await orders.payment_summary(db, o)
    shipments = [s async for s in db.shipments.find({"order_id": o["_id"], "status": {"$ne": ShipmentStatus.CANCELLED.value}}).sort("created_at", 1)]
    view = orders.order_view(o, staff=False, summary=summary, shipments=shipments)
    view["payment_records"] = [orders.payment_view(p, staff=False, order_ref=o["reference"], documents=await payment_documents(db, p["_id"]))
                               async for p in db.payments.find({"order_id": o["_id"]}).sort("created_at", -1)]
    can_pay = (Permission.PAYMENTS_SUBMIT_OWN in auth.permissions and o["status"] not in {OrderStatus.REJECTED, OrderStatus.CANCELLED}
               and summary["_total"] > summary["_verified"] + summary["_pending"])
    view["allowed_actions"] = ["report_payment"] if can_pay else []
    return {"order": view}


@router.post("/orders/{order_id}/payments", status_code=201)
async def report_payment(
    order_id: str, request: Request, response: Response, db: DbDep, settings: SettingsDep, auth: BuyerAuth,
    payload: Annotated[str, Form(max_length=10_000)],
    documents_: Annotated[list[UploadFile], File(alias="documents")] = [],  # noqa: B006
    document_types: Annotated[list[str], Form()] = [],  # noqa: B006
) -> dict:
    if Permission.PAYMENTS_SUBMIT_OWN not in auth.permissions:
        raise ApiError(403, "forbidden", "Only your company's buyer administrator can report payments.")
    o = await _own(db, "orders", auth, order_id, "Order")
    p, created = await record_payment(db, settings, request, o, parse_payload(PaymentIn, payload), documents_, document_types, auth.user,
                                      source="buyer")
    if not created:
        response.status_code = 200  # a repeat of a stored submission: the same payment, nothing stored again
    return {"payment": orders.payment_view(p, staff=False, order_ref=o["reference"], documents=await payment_documents(db, p["_id"])),
            "duplicate": not created}


@router.get("/payments")
async def list_payments(db: DbDep, auth: BuyerAuth, page: Annotated[int, Query(ge=1, le=500)] = 1,
                        page_size: Annotated[int, Query(ge=1, le=50)] = 20) -> dict:
    query = _scope(auth)
    total = await db.payments.count_documents(query)
    rows = [p async for p in db.payments.find(query).sort([("created_at", -1)]).skip((page - 1) * page_size).limit(page_size)]
    refs = {o["_id"]: o["reference"] async for o in db.orders.find({"_id": {"$in": [p["order_id"] for p in rows]}}, {"reference": 1})}
    return {"items": [orders.payment_view(p, staff=False, order_ref=refs.get(p["order_id"])) for p in rows], **_page(page, page_size, total)}


@router.get("/payments/{payment_id}/documents/{document_id}")
async def payment_document(payment_id: str, document_id: str, request: Request, db: DbDep, auth: BuyerAuth) -> Response:
    p = await _own(db, "payments", auth, payment_id, "Payment")
    doc, data = await documents.open_file(db, PAYMENT_DOCUMENT_BUCKET, {"metadata.payment_id": p["_id"]}, document_id)
    await audit.record(db, "payment.document_downloaded", request=request, actor=auth.user, target_type="payment", target_id=p["_id"], document=document_id)
    return file_response(doc, data)


@router.get("/shipments")
async def list_shipments(db: DbDep, auth: BuyerAuth, page: Annotated[int, Query(ge=1, le=500)] = 1,
                         page_size: Annotated[int, Query(ge=1, le=50)] = 20) -> dict:
    query = {**_scope(auth), "status": {"$ne": ShipmentStatus.CANCELLED.value}}
    total = await db.shipments.count_documents(query)
    rows = [s async for s in db.shipments.find(query).sort([("updated_at", -1)]).skip((page - 1) * page_size).limit(page_size)]
    refs = {o["_id"]: o["reference"] async for o in db.orders.find({"_id": {"$in": [s["order_id"] for s in rows]}}, {"reference": 1})}
    items = [{k: v for k, v in orders.shipment_view(s, staff=False, order_ref=refs.get(s["order_id"]), documents=[]).items()
              if k in {"id", "reference", "status", "order", "destination", "carrier", "tracking_reference", "dispatch_date", "eta", "updated_at"}}
             for s in rows]
    return {"items": items, **_page(page, page_size, total)}


@router.get("/shipments/{shipment_id}")
async def get_shipment(shipment_id: str, db: DbDep, auth: BuyerAuth) -> dict:
    s = await _own(db, "shipments", auth, shipment_id, "Shipment")
    if s["status"] == ShipmentStatus.CANCELLED:
        raise ApiError(404, "not_found", "Shipment not found.")
    o = await db.orders.find_one({"_id": s["order_id"]}, {"reference": 1})
    return {"shipment": orders.shipment_view(s, staff=False, order_ref=o["reference"] if o else None, documents=await shipment_documents(db, s["_id"]))}


@router.get("/shipments/{shipment_id}/documents/{document_id}")
async def shipment_document(shipment_id: str, document_id: str, request: Request, db: DbDep, auth: BuyerAuth) -> Response:
    s = await _own(db, "shipments", auth, shipment_id, "Shipment")
    doc, data = await documents.open_file(db, SHIPMENT_DOCUMENT_BUCKET, {"metadata.shipment_id": s["_id"]}, document_id)
    await audit.record(db, "shipment.document_downloaded", request=request, actor=auth.user, target_type="shipment", target_id=s["_id"], document=document_id)
    return file_response(doc, data)


# ---------------------------------------------------------------- shared controlled documents (Phase 8)


def _shared(auth: Auth) -> dict[str, Any]:
    """Only current documents staff chose to share, about this buyer's own company or its orders, shipments or payments."""
    return {"organization_id": auth.user["organization_id"], "buyer_visible": True, "status": "active"}


@router.get("/documents")
async def shared_documents(db: DbDep, auth: BuyerAuth) -> dict:
    rows = [d async for d in db.controlled_documents.find(_shared(auth)).sort([("uploaded_at", -1), ("_id", -1)]).limit(200)]
    labels = await registry.owner_labels(db, rows)
    return {"items": [registry.view(d, staff=False, label=labels.get((d["owner_type"], d["owner_id"]))) for d in rows]}


@router.get("/documents/{document_id}/file")
async def shared_document_file(document_id: str, request: Request, db: DbDep, auth: BuyerAuth) -> Response:
    doc = await db.controlled_documents.find_one({"_id": ObjectId(document_id), **_shared(auth)}) if ObjectId.is_valid(document_id) else None
    if doc is None:
        raise ApiError(404, "not_found", "Document not found.")
    data = await registry.read_file(db, doc)
    await audit.record(db, "document.downloaded", request=request, actor=auth.user, target_type="document", target_id=doc["_id"],
                       version=doc["version"], owner_type=doc["owner_type"], via="portal")
    return file_response({"filename": doc["filename"], "metadata": {"content_type": doc["content_type"]}}, data)
