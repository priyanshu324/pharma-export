"""CSV exports of admin lists.

Each export reuses its module's list endpoint (same filters, same staff view, nothing extra), so an
export never shows more than the list does. The permission comes from the module/action matrix in
security/capabilities.py; the list's own permission still applies on top. Every export is
rate limited and recorded in the audit log with its filters and row count.
"""

from collections.abc import Awaitable, Callable
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response

from .. import audit, listing, ratelimit
from ..deps import Auth, DbDep, csrf_protect, require_any_permission, require_permission
from ..domain import BatchStatus, OrderStatus, PaymentStatus, QualityStatus, QuotationStatus, RfqStatus, ShipmentStatus, VerificationStatus
from ..exports import EXPORT_LIMIT, csv_response
from ..security.capabilities import MODULE_ACTIONS
from ..security.rbac import Permission
from . import admin, admin_catalogue, admin_inventory, admin_orders, admin_rfqs, enquiries

router = APIRouter(prefix="/api/admin/exports", tags=["admin-exports"],
                   dependencies=[Depends(csrf_protect), Depends(require_permission(Permission.ADMIN_ACCESS))])


def _may_export(module: str):
    return Annotated[Auth, Depends(require_any_permission(*MODULE_ACTIONS[module]["export"]))]


def _get(row: dict[str, Any], path: str) -> Any:
    node: Any = row
    for key in path.split("."):
        node = node.get(key) if isinstance(node, dict) else None
    return node


async def _collect(fetch: Callable[[int], Awaitable[dict]]) -> list[dict]:
    items: list[dict] = []
    page = 1
    while len(items) < EXPORT_LIMIT:
        data = await fetch(page)
        items.extend(data["items"])
        if not data["items"] or page * data["page_size"] >= data["total"]:
            break
        page += 1
    return items[:EXPORT_LIMIT]


async def _export(request: Request, db, auth: Auth, entity: str, name: str, columns: list[tuple[str, str]], items: list[dict],
                  filters: dict[str, Any]) -> Response:
    await audit.record(db, f"{entity}.exported", request=request, actor=auth.user, rows=len(items),
                       filters={k: v for k, v in filters.items() if v not in (None, "", False)})
    return csv_response(name, [h for h, _ in columns], ([_get(r, path) for _, path in columns] for r in items))


async def _limit(db, auth: Auth) -> None:
    await ratelimit.enforce(db, "admin-export", str(auth.user["_id"]), limit=30, window_seconds=3600)


@router.get("/buyers")
async def export_buyers(request: Request, db: DbDep, auth: _may_export("buyers"),
                        status: Annotated[VerificationStatus | None, Query()] = None,
                        q: Annotated[str | None, Query(max_length=100)] = None,
                        date_field: Annotated[admin.BuyerDateField, Query()] = "submitted",
                        date_from: Annotated[date | None, Query(alias="from")] = None,
                        date_to: Annotated[date | None, Query(alias="to")] = None,
                        sort: Annotated[admin.BuyerSort, Query()] = "submitted") -> Response:
    listing.check_range(date_from, date_to)
    await _limit(db, auth)
    items = await _collect(lambda page: admin.list_buyers(db=db, _=auth, status=status, q=q, date_field=date_field, date_from=date_from,
                                                          date_to=date_to, sort=sort, page=page, page_size=100))
    return await _export(request, db, auth, "buyer", "buyers", [
        ("company", "legal_name"), ("country", "country"), ("business_category", "business_category"), ("verification_status", "status"),
        ("submitted_at_utc", "submitted_at"), ("documents", "document_count"), ("contact_name", "contact.full_name"),
        ("contact_email", "contact.email"), ("email_verified", "contact.email_verified")], items,
        {"status": status and status.value, "q": q, "date_field": date_field, "from": date_from and date_from.isoformat(),
         "to": date_to and date_to.isoformat(), "sort": sort})


@router.get("/rfqs")
async def export_rfqs(request: Request, db: DbDep, auth: _may_export("rfqs"),
                      status: Annotated[RfqStatus | None, Query()] = None,
                      assigned: Annotated[str | None, Query(pattern="^(me|unassigned)$")] = None,
                      q: Annotated[str | None, Query(max_length=100)] = None,
                      date_field: Annotated[admin_rfqs.RfqDateField, Query()] = "submitted",
                      date_from: Annotated[date | None, Query(alias="from")] = None,
                      date_to: Annotated[date | None, Query(alias="to")] = None,
                      sort: Annotated[admin_rfqs.RfqSort, Query()] = "submitted") -> Response:
    """The RFQs matching the same search as the list (P7)."""
    listing.check_range(date_from, date_to)
    await _limit(db, auth)
    items = await _collect(lambda page: admin_rfqs.list_rfqs(db=db, auth=auth, status=status, assigned=assigned, q=q, date_field=date_field,
                                                             date_from=date_from, date_to=date_to, sort=sort, page=page, page_size=100))
    return await _export(request, db, auth, "rfq", "rfqs", [
        ("reference", "reference"), ("buyer", "buyer.legal_name"), ("buyer_country", "buyer.country"), ("status", "status"),
        ("destination", "destination_country"), ("item_count", "item_count"), ("assigned_to", "assigned_to"),
        ("quotation", "quotation.reference"), ("quotation_status", "quotation.status"), ("submitted_at_utc", "submitted_at"),
        ("updated_at_utc", "updated_at")], items,
        {"status": status and status.value, "assigned": assigned, "q": q, "date_field": date_field,
         "from": date_from and date_from.isoformat(), "to": date_to and date_to.isoformat(), "sort": sort})


@router.get("/quotations")
async def export_quotations(request: Request, db: DbDep, auth: _may_export("quotations"),
                            status: Annotated[QuotationStatus | None, Query()] = None,
                            q: Annotated[str | None, Query(max_length=100)] = None,
                            date_field: Annotated[admin_rfqs.QuotationDateField, Query()] = "updated",
                            date_from: Annotated[date | None, Query(alias="from")] = None,
                            date_to: Annotated[date | None, Query(alias="to")] = None,
                            sort: Annotated[admin_rfqs.QuotationSort, Query()] = "updated") -> Response:
    """The quotations matching the same search as the list (P7)."""
    listing.check_range(date_from, date_to)
    await _limit(db, auth)
    items = await _collect(lambda page: admin_rfqs.list_quotations(db=db, auth=auth, status=status, q=q, date_field=date_field,
                                                                   date_from=date_from, date_to=date_to, sort=sort, page=page, page_size=100))
    return await _export(request, db, auth, "quotation", "quotations", [
        ("reference", "reference"), ("rfq", "rfq_reference"), ("buyer", "buyer"), ("status", "status"), ("revision", "revision"),
        ("currency", "currency"), ("total", "total"), ("valid_until_utc", "valid_until"), ("prepared_by", "prepared_by"),
        ("updated_at_utc", "updated_at")], items,
        {"status": status and status.value, "q": q, "date_field": date_field, "from": date_from and date_from.isoformat(),
         "to": date_to and date_to.isoformat(), "sort": sort})


@router.get("/products")
async def export_products(request: Request, db: DbDep, auth: _may_export("products"),
                          status: Annotated[str | None, Query(pattern="^(active|inactive|archived)$")] = None,
                          q: Annotated[str | None, Query(max_length=80)] = None) -> Response:
    await _limit(db, auth)
    items = await _collect(lambda page: admin_catalogue.list_products(db=db, auth=auth, status=status, q=q, page=page, page_size=100))
    return await _export(request, db, auth, "product", "products", [
        ("slug", "slug"), ("name", "name"), ("generic_name", "generic_name"), ("strength", "strength"), ("dosage_form", "dosage_form"),
        ("therapeutic_category", "therapeutic_category"), ("category", "category"), ("status", "status"), ("manufacturer", "manufacturer.name"),
        ("offered_for", "eligible_countries"), ("on_hand", "on_hand"), ("available", "available"), ("batches", "batches"),
        ("low_stock_level", "reorder_level")], items, {"status": status, "q": q})


@router.get("/manufacturers")
async def export_manufacturers(request: Request, db: DbDep, auth: _may_export("manufacturers"),
                               status: Annotated[str | None, Query(pattern="^(active|archived)$")] = None,
                               verification: Annotated[str | None, Query(max_length=20)] = None,
                               q: Annotated[str | None, Query(max_length=80)] = None) -> Response:
    await _limit(db, auth)
    data = await admin_catalogue.list_manufacturers(db=db, auth=auth, include_archived=False, status=status, verification=verification, q=q)
    return await _export(request, db, auth, "manufacturer", "manufacturers", [
        ("name", "name"), ("legal_name", "legal_name"), ("country", "country"), ("status", "status"), ("verification", "verification.status"),
        ("shown_to_buyers", "disclosure"), ("products", "product_count")], data["items"],
        {"status": status, "verification": verification, "q": q})


@router.get("/inventory")
async def export_inventory(request: Request, db: DbDep, auth: _may_export("inventory"),
                           status: Annotated[BatchStatus | None, Query()] = None,
                           quality: Annotated[QualityStatus | None, Query()] = None,
                           q: Annotated[str | None, Query(max_length=60)] = None,
                           in_stock: bool = False) -> Response:
    await _limit(db, auth)
    items = await _collect(lambda page: admin_inventory.list_batches(db=db, auth=auth, product_id=None, status=status, quality=quality,
                                                                     expiring_within=None, q=q, in_stock=in_stock, page=page, page_size=100))
    return await _export(request, db, auth, "batch", "inventory-batches", [
        ("batch_number", "batch_number"), ("product", "product.name"), ("strength", "product.strength"), ("manufactured", "manufacturing_date"),
        ("expiry", "expiry_date"), ("status", "status"), ("quality", "quality_status"), ("unit", "unit"), ("received", "received_quantity"),
        ("on_hand", "on_hand"), ("reserved", "reserved"), ("available", "available"), ("dispatched", "dispatched")], items,
        {"status": status and status.value, "quality": quality and quality.value, "q": q, "in_stock": in_stock})


@router.get("/orders")
async def export_orders(request: Request, db: DbDep, auth: _may_export("orders"),
                        status: Annotated[OrderStatus | None, Query()] = None,
                        q: Annotated[str | None, Query(max_length=100)] = None,
                        date_field: Annotated[admin_orders.OrderDateField, Query()] = "created",
                        date_from: Annotated[date | None, Query(alias="from")] = None,
                        date_to: Annotated[date | None, Query(alias="to")] = None,
                        sort: Annotated[admin_orders.OrderSort, Query()] = "updated") -> Response:
    listing.check_range(date_from, date_to)
    await _limit(db, auth)
    items = await _collect(lambda page: admin_orders.list_orders(db=db, auth=auth, status=status, q=q, date_field=date_field,
                                                                 date_from=date_from, date_to=date_to, sort=sort, page=page, page_size=100))
    return await _export(request, db, auth, "order", "orders", [
        ("reference", "reference"), ("buyer", "buyer"), ("status", "status"), ("waiting_for", "waiting_for"), ("currency", "currency"),
        ("total", "total"), ("destination", "destination_country"), ("created_at_utc", "created_at"), ("updated_at_utc", "updated_at")], items,
        {"status": status and status.value, "q": q, "date_field": date_field, "from": date_from and date_from.isoformat(),
         "to": date_to and date_to.isoformat(), "sort": sort})


@router.get("/payments")
async def export_payments(request: Request, db: DbDep, auth: _may_export("payments"),
                          status: Annotated[PaymentStatus | None, Query()] = None,
                          q: Annotated[str | None, Query(max_length=100)] = None,
                          order: Annotated[str | None, Query(max_length=40)] = None,
                          buyer: Annotated[str | None, Query(max_length=100)] = None,
                          date_field: Annotated[admin_orders.PaymentDateField, Query()] = "paid",
                          date_from: Annotated[date | None, Query(alias="from")] = None,
                          date_to: Annotated[date | None, Query(alias="to")] = None,
                          sort: Annotated[admin_orders.PaymentSort, Query()] = "recent") -> Response:
    """The payments matching the same search as the list (same filters, same order)."""
    admin_orders.check_date_range(date_from, date_to)  # invalid requests never use up export quota
    await _limit(db, auth)
    items = await _collect(lambda page: admin_orders.list_payments(
        db=db, auth=auth, status=status, q=q, order=order, buyer=buyer, date_field=date_field, date_from=date_from, date_to=date_to,
        sort=sort, page=page, page_size=100))
    return await _export(request, db, auth, "payment", "payments", [
        ("reference", "reference"), ("order", "order.reference"), ("buyer", "buyer"), ("currency", "currency"), ("amount", "amount"),
        ("payment_date", "payment_date"), ("method", "method"), ("transaction_reference", "transaction_reference"), ("status", "status"),
        ("source", "source"), ("recorded_by", "recorded_by"), ("verified_by", "verification.by"), ("verified_at_utc", "verified_at"),
        ("received_on", "received_on"), ("rejected_by", "rejected_by"), ("rejection_reason", "rejection_reason"),
        ("created_at_utc", "created_at")], items,
        {"status": status and status.value, "q": q, "order": order, "buyer": buyer, "date_field": date_field,
         "from": date_from and date_from.isoformat(), "to": date_to and date_to.isoformat(), "sort": sort})


@router.get("/shipments")
async def export_shipments(request: Request, db: DbDep, auth: _may_export("shipments"),
                           status: Annotated[ShipmentStatus | None, Query()] = None,
                           q: Annotated[str | None, Query(max_length=100)] = None,
                           order: Annotated[str | None, Query(max_length=40)] = None,
                           buyer: Annotated[str | None, Query(max_length=100)] = None,
                           date_field: Annotated[admin_orders.ShipmentDateField, Query()] = "created",
                           date_from: Annotated[date | None, Query(alias="from")] = None,
                           date_to: Annotated[date | None, Query(alias="to")] = None,
                           sort: Annotated[admin_orders.ShipmentSort, Query()] = "updated") -> Response:
    """The shipments matching the same search as the list (same filters, same order)."""
    admin_orders.check_date_range(date_from, date_to)  # invalid requests never use up export quota
    await _limit(db, auth)
    items = await _collect(lambda page: admin_orders.list_shipments(
        db=db, auth=auth, status=status, q=q, order=order, buyer=buyer, date_field=date_field, date_from=date_from, date_to=date_to,
        sort=sort, page=page, page_size=100))
    return await _export(request, db, auth, "shipment", "shipments", [
        ("reference", "reference"), ("order", "order"), ("buyer", "buyer"), ("status", "status"), ("destination", "destination"),
        ("carrier", "carrier"), ("tracking_reference", "tracking_reference"), ("eta", "eta"), ("updated_at_utc", "updated_at")], items,
        {"status": status and status.value, "q": q, "order": order, "buyer": buyer, "date_field": date_field,
         "from": date_from and date_from.isoformat(), "to": date_to and date_to.isoformat(), "sort": sort})


@router.get("/enquiries")
async def export_enquiries(
    request: Request,
    db: DbDep,
    auth: _may_export("enquiries"),
    status: Annotated[str | None, Query(max_length=20)] = None,
    kind: Annotated[str | None, Query(max_length=20)] = None,
    priority: Annotated[str | None, Query(max_length=20)] = None,
    country: Annotated[str | None, Query(max_length=80)] = None,
    assigned: Annotated[str | None, Query(pattern=r"^(me|unassigned|[0-9a-f]{24})$")] = None,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    archived: Annotated[str, Query(pattern=r"^(active|archived|all)$")] = "active",
    q: Annotated[str | None, Query(max_length=100)] = None,
    sort: Annotated[str, Query(pattern=r"^(created_at|updated_at|priority|status|name|company|country|reference)$")] = "created_at",
    order: Annotated[str, Query(pattern=r"^(asc|desc)$")] = "desc",
) -> Response:
    if Permission.ENQUIRIES_VIEW not in auth.permissions:
        from ..errors import ApiError
        raise ApiError(403, "forbidden", "You do not have permission to view enquiries.")
    return await enquiries.export_enquiries_csv(
        request, db, auth, status=status, kind=kind, priority=priority, country=country,
        assigned=assigned, date_from=date_from, date_to=date_to, archived=archived, q=q, sort=sort, order=order,
    )
