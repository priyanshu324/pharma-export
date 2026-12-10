"""Enquiries from the public website and staff-logged enquiries.

Visitors do not need an account for `POST /api/enquiries`. That public endpoint is protected like the
other anonymous endpoints (origin check, signed double-submit CSRF token, per-IP and per-email rate
limits), rejects automated submissions caught by a honeypot field, and recognises repeats instead of
storing them twice. It answers only with our reference: staff fields (assignment, internal notes,
priority, history, notification outcome) never leave the staff API.

In the back office, every action is gated by granular enquiry permissions (`enquiries:*`) in `rbac.py`
and configurable per staff role via `rbac_policies`. Every change is versioned and audited.
"""

import hashlib
import hmac
import logging
import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any

from bson import ObjectId
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, Request, Response, UploadFile
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from .. import accounts, audit, documents, emailer, ratelimit
from ..config import Settings
from ..db import ENQUIRY_DOCUMENT_BUCKET
from ..deps import Auth, DbDep, SettingsDep, csrf_protect, require_permission
from ..domain import (
    ENQUIRY_ATTACHMENT_TYPES,
    ENQUIRY_KINDS,
    ENQUIRY_PRIORITIES,
    ENQUIRY_STATUS_TRANSITIONS,
    ENQUIRY_STATUSES,
)
from ..errors import ApiError
from ..exports import EXPORT_LIMIT, csv_response
from ..models import (
    EnquiryAdminCreateIn,
    EnquiryAssignIn,
    EnquiryCommunicationIn,
    EnquiryEditIn,
    EnquiryIn,
    EnquiryNoteIn,
    EnquiryPriorityIn,
    EnquiryReasonVersionIn,
    EnquiryReceiptOut,
    EnquiryRolePermissionsIn,
    EnquiryStatusIn,
    EnquiryUndeleteIn,
)
from ..net import client_ip
from ..rfqs import next_reference, notify_staff
from ..security.rbac import (
    ENQUIRY_PERMISSIONS,
    STAFF_ROLES,
    Permission,
    Role,
    resolve_all_role_permissions,
    resolve_permissions,
)
from .buyer import file_response

log = logging.getLogger("app.enquiries")

HOUR = 3600
DUPLICATE_WINDOW = timedelta(hours=24)
ACTIVE_FILTER: dict[str, Any] = {"deleted_at": None}
ROLE_ORDER = (
    Role.SUPER_ADMIN,
    Role.SALES_ADMIN,
    Role.COMPLIANCE_ADMIN,
    Role.INVENTORY_ADMIN,
    Role.FINANCE_ADMIN,
    Role.OPERATIONS_ADMIN,
)

public_router = APIRouter(prefix="/api/enquiries", tags=["enquiries"], dependencies=[Depends(csrf_protect)])
admin_router = APIRouter(
    prefix="/api/admin/enquiries",
    tags=["admin-enquiries"],
    dependencies=[Depends(csrf_protect), Depends(require_permission(Permission.ADMIN_ACCESS))],
)


def _perm(*permissions: Permission):
    return Annotated[Auth, Depends(require_permission(*permissions))]


ViewEnquiries = _perm(Permission.ENQUIRIES_VIEW)
CreateEnquiries = _perm(Permission.ENQUIRIES_CREATE)
EditEnquiries = _perm(Permission.ENQUIRIES_EDIT)
AssignEnquiries = _perm(Permission.ENQUIRIES_ASSIGN)
StatusEnquiries = _perm(Permission.ENQUIRIES_STATUS)
PriorityEnquiries = _perm(Permission.ENQUIRIES_PRIORITY)
NoteEnquiries = _perm(Permission.ENQUIRIES_NOTES_ADD)
ArchiveEnquiries = _perm(Permission.ENQUIRIES_ARCHIVE)
RestoreEnquiries = _perm(Permission.ENQUIRIES_RESTORE)
DeleteEnquiries = _perm(Permission.ENQUIRIES_DELETE)
ExportEnquiries = _perm(Permission.ENQUIRIES_VIEW, Permission.ENQUIRIES_EXPORT)
ManagePermissions = _perm(Permission.ENQUIRIES_PERMISSIONS)

KIND_LABELS = {"contact": "General contact", "business": "Business enquiry", "quote": "Quote request"}
STATUS_LABELS = {
    "new": "New",
    "pending": "Pending",
    "in_progress": "In progress",
    "contacted": "Contacted",
    "qualified": "Qualified",
    "converted": "Converted",
    "rejected": "Rejected",
    "closed": "Closed",
}
PRIORITY_LABELS = {"low": "Low", "medium": "Medium", "high": "High", "urgent": "Urgent"}
CHANNEL_LABELS = {"email": "Email", "phone": "Phone call", "meeting": "Meeting", "video_call": "Video call", "messaging": "Messaging",
                  "other": "Other"}
PERMISSION_LABELS = {
    Permission.ENQUIRIES_VIEW.value: "View enquiries",
    Permission.ENQUIRIES_CREATE.value: "Create enquiries",
    Permission.ENQUIRIES_EDIT.value: "Edit enquiries",
    Permission.ENQUIRIES_DELETE.value: "Delete enquiries",
    Permission.ENQUIRIES_ARCHIVE.value: "Archive enquiries",
    Permission.ENQUIRIES_RESTORE.value: "Restore archived enquiries",
    Permission.ENQUIRIES_ASSIGN.value: "Assign / reassign staff",
    Permission.ENQUIRIES_STATUS.value: "Change status",
    Permission.ENQUIRIES_PRIORITY.value: "Change priority",
    Permission.ENQUIRIES_NOTES_ADD.value: "Add internal notes",
    Permission.ENQUIRIES_NOTES_VIEW.value: "View internal notes",
    Permission.ENQUIRIES_EXPORT.value: "Export CSV",
    Permission.ENQUIRIES_PERMISSIONS.value: "Manage enquiry permissions",
}
SORTS: dict[str, str] = {
    "created_at": "created_at",
    "updated_at": "updated_at",
    "priority": "priority",
    "status": "status",
    "name": "name",
    "company": "company",
    "country": "country",
    "reference": "reference",
}
RECEIVED = "Thank you. Your enquiry has been sent to our team, who will reply by email."
DUPLICATE = "We already have this enquiry, so it was not sent again. Our team will reply by email."
REJECTED = "Your enquiry could not be accepted. Please reload the page and try again."


def _ip_hash(settings: Settings, request: Request) -> str:
    """Keyed hash: lets staff see that several enquiries came from one address without storing the address."""
    return hmac.new(settings.secret_key.encode(), client_ip(request).encode(), hashlib.sha256).hexdigest()[:32]


def _fingerprint_parts(kind: str, email: str, company: str | None, message: str, quantity: str | None,
                       product_interests: list[str]) -> str:
    def norm(value: str | None) -> str:
        return " ".join((value or "").split()).lower()

    parts = [kind, email, norm(company), norm(message), norm(quantity),
             "|".join(sorted(norm(p) for p in product_interests))]
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def _fingerprint(body: EnquiryIn) -> str:
    """The answers that make an enquiry the same enquiry, normalised for case and spacing."""
    return _fingerprint_parts(body.kind, body.email, body.company, body.message, body.quantity, body.product_interests)


def _event(event: str, *, detail: str | None = None, auth: Auth | None = None, at: datetime) -> dict[str, Any]:
    return {"event": event, "detail": detail, "by": auth.user["_id"] if auth else None,
            "by_name": auth.user["full_name"] if auth else None, "at": at}


async def _enquiry_staff(db: AsyncDatabase) -> list[dict[str, Any]]:
    """Active staff who may view/handle enquiries (determined by live role permissions)."""
    resolved = await resolve_all_role_permissions(db)
    roles = [r.value for r in STAFF_ROLES if Permission.ENQUIRIES_VIEW in resolved[r]]
    if not roles:
        return []
    cursor = db.users.find({"role": {"$in": roles}, "status": "active"}, {"full_name": 1, "email": 1, "role": 1}).sort("full_name", 1)
    return [u async for u in cursor]


# ---------------------------------------------------------------- public

@public_router.post("", status_code=201, response_model=EnquiryReceiptOut)
async def submit_enquiry(body: EnquiryIn, request: Request, response: Response, background: BackgroundTasks,
                         db: DbDep, settings: SettingsDep) -> EnquiryReceiptOut:
    missing = body.missing_fields()
    if missing:
        raise ApiError(422, "validation_error", "Some fields need attention.", fields=missing)

    now = datetime.now(UTC)
    fingerprint = _fingerprint(body)
    token = body.client_token
    # A repeat is answered with the stored enquiry's reference, before the rate limits, so a double
    # click or a retry after a dropped connection never counts against the visitor.
    existing = await db.enquiries.find_one({"client_token": token, **ACTIVE_FILTER}, {"reference": 1, "fingerprint": 1}) if token else None
    if existing and existing["fingerprint"] != fingerprint:
        existing, token = None, None
    if existing is None:
        existing = await db.enquiries.find_one(
            {"fingerprint": fingerprint, "created_at": {"$gte": now - DUPLICATE_WINDOW}, **ACTIVE_FILTER},
            {"reference": 1},
        )
    if existing:
        await audit.record(db, "enquiry.duplicate", request=request, target_type="enquiry", target_id=existing["_id"])
        response.status_code = 200
        return EnquiryReceiptOut(reference=existing["reference"], duplicate=True, message=DUPLICATE)

    await ratelimit.enforce(db, "enquiry-ip", client_ip(request), limit=5, window_seconds=HOUR)
    if body.website:
        await audit.record(db, "enquiry.rejected_spam", request=request, reason="honeypot")
        raise ApiError(422, "submission_rejected", REJECTED)
    await ratelimit.enforce(db, "enquiry-email", ratelimit.subject_key(body.email), limit=3, window_seconds=HOUR)

    doc = {
        "reference": await next_reference(db, "ENQ"),
        "kind": body.kind,
        "status": "new",
        "priority": "medium",
        "name": body.name,
        "contact_person": None,
        "email": body.email,
        "phone": body.phone,
        "company": body.company,
        "country": body.country,
        "city": None,
        "address": None,
        "enquiry_type": body.enquiry_type,
        "subject": body.subject,
        "source_page": body.source_page or ("/request-quote" if body.kind == "quote" else "/contact"),
        "product_interests": body.product_interests,
        "quantity": body.quantity,
        "message": body.message,
        "follow_up_date": None,
        "source_ip_hash": _ip_hash(settings, request),
        "fingerprint": fingerprint,
        "client_token": token,
        "assigned_to": None,
        "archived": False,
        "archived_at": None,
        "archived_by": None,
        "archive_reason": None,
        "restored_at": None,
        "restored_by": None,
        "restore_reason": None,
        "deleted_at": None,
        "deleted_by": None,
        "delete_reason": None,
        "created_by": None,
        "updated_by": None,
        "notes": [],
        "history": [_event("received", at=now)],
        "notification": {"status": "pending", "in_app": 0, "emails_sent": 0, "emails_failed": 0, "error": None, "at": None},
        "version": 1,
        "created_at": now,
        "updated_at": now,
    }
    try:
        result = await db.enquiries.insert_one(doc)
    except DuplicateKeyError:
        stored = await db.enquiries.find_one({"client_token": token, **ACTIVE_FILTER}, {"reference": 1})
        if stored is None:
            raise
        response.status_code = 200
        return EnquiryReceiptOut(reference=stored["reference"], duplicate=True, message=DUPLICATE)
    await audit.record(db, "enquiry.received", request=request, target_type="enquiry", target_id=result.inserted_id,
                       kind=body.kind, reference=doc["reference"])
    background.add_task(deliver_notifications, db, settings, result.inserted_id)
    return EnquiryReceiptOut(reference=doc["reference"], duplicate=False, message=RECEIVED)


def _email_text(settings: Settings, e: dict[str, Any]) -> str:
    rows = [("Reference", e["reference"]), ("Type", KIND_LABELS[e["kind"]]), ("Name", e["name"]), ("Email", e["email"]),
            ("Phone", e.get("phone")), ("Company", e.get("company")), ("Country", e.get("country")),
            ("Enquiry type", e.get("enquiry_type")), ("Product interests", ", ".join(e.get("product_interests") or [])),
            ("Quantity", e.get("quantity"))]
    lines = [f"{label}: {value}" for label, value in rows if value]
    link = f"{settings.frontend_origin.rstrip('/')}/admin/enquiries/{e['_id']}"
    return "\n".join(["A new enquiry arrived from the website.", "", *lines, "", "Message:", e["message"] or "(none)", "",
                      f"Open it in the back office: {link}"])


async def deliver_notifications(db: AsyncDatabase, settings: Settings, enquiry_id: ObjectId) -> None:
    """Tell enquiry staff about a stored enquiry and record the outcome on it. Never raises."""
    outcome: dict[str, Any] = {"status": "sent", "in_app": 0, "emails_sent": 0, "emails_failed": 0, "error": None}
    problems: list[str] = []
    try:
        e = await db.enquiries.find_one({"_id": enquiry_id})
        if e is None:
            return
        staff = await _enquiry_staff(db)
        sender = f"{e['name']} ({e['company']})" if e.get("company") else e["name"]
        try:
            outcome["in_app"] = await notify_staff(
                db, [u["_id"] for u in staff], kind="enquiry.received", level="action",
                title=f"New {KIND_LABELS[e['kind']].lower()} {e['reference']}",
                body=f"From {sender}. Reply by email and record the follow-up.",
                link=f"/admin/enquiries/{e['_id']}",
            )
        except Exception as exc:  # noqa: BLE001  (recorded, never raised)
            log.exception("In-app enquiry notification failed (enquiry=%s)", e["reference"])
            problems.append(f"in-app notification failed ({type(exc).__name__})")
        addresses = list(dict.fromkeys([u["email"] for u in staff] + ([settings.enquiry_notify_email] if settings.enquiry_notify_email else [])))
        subject, text = f"New website enquiry {e['reference']}", _email_text(settings, e)
        for address in addresses:
            try:
                await emailer.send(db, settings, to=address, subject=subject, text=text, raise_errors=True)
                outcome["emails_sent"] += 1
            except Exception as exc:  # noqa: BLE001
                log.exception("Enquiry notification email failed (enquiry=%s)", e["reference"])
                outcome["emails_failed"] += 1
                last_error = type(exc).__name__
        if outcome["emails_failed"]:
            problems.append(f"{outcome['emails_failed']} of {len(addresses)} emails failed ({last_error})")
        if not addresses and not outcome["in_app"]:
            problems.append("no staff account can receive enquiry notifications")
    except Exception as exc:  # noqa: BLE001
        log.exception("Enquiry notification failed (enquiry_id=%s)", enquiry_id)
        problems.append(f"notification failed ({type(exc).__name__})")
    if problems:
        delivered = outcome["in_app"] or outcome["emails_sent"]
        outcome["status"] = "partial" if delivered else "failed"
        outcome["error"] = "; ".join(problems)[:300]
    outcome["at"] = datetime.now(UTC)
    try:
        await db.enquiries.update_one({"_id": enquiry_id}, {"$set": {"notification": outcome}})
    except Exception:  # noqa: BLE001
        log.exception("Could not record the notification outcome (enquiry_id=%s)", enquiry_id)


# ---------------------------------------------------------------- helpers

async def _get(db: AsyncDatabase, enquiry_id: str) -> dict[str, Any]:
    e = await db.enquiries.find_one({"_id": ObjectId(enquiry_id), **ACTIVE_FILTER}) if ObjectId.is_valid(enquiry_id) else None
    if e is None:
        raise ApiError(404, "not_found", "Enquiry not found.")
    return e


async def _names(db: AsyncDatabase, ids: set[ObjectId | None]) -> dict[ObjectId, str]:
    ids = {i for i in ids if i is not None}
    return {u["_id"]: u["full_name"] async for u in db.users.find({"_id": {"$in": list(ids)}}, {"full_name": 1})} if ids else {}


def _user_ref(uid: ObjectId | None, names: dict[ObjectId, str]) -> dict[str, str] | None:
    if uid is None:
        return None
    return {"id": str(uid), "name": names.get(uid, "Former staff member")}


def _summary(e: dict[str, Any], names: dict[ObjectId, str]) -> dict[str, Any]:
    assigned = e.get("assigned_to")
    return {
        "id": str(e["_id"]),
        "reference": e["reference"],
        "kind": e["kind"],
        "status": e["status"],
        "priority": e.get("priority") or "medium",
        "name": e["name"],
        "contact_person": e.get("contact_person"),
        "email": e["email"],
        "phone": e.get("phone"),
        "company": e.get("company"),
        "country": e.get("country"),
        "enquiry_type": e.get("enquiry_type"),
        "subject": e.get("subject"),
        "assigned_to": _user_ref(assigned, names),
        "archived": bool(e.get("archived", False)),
        "deleted_at": accounts.iso(e.get("deleted_at")),
        "delete_reason": e.get("delete_reason"),
        "notification_status": e["notification"]["status"],
        "created_at": accounts.iso(e["created_at"]),
        "updated_at": accounts.iso(e["updated_at"]),
    }


def _detail(e: dict[str, Any], names: dict[ObjectId, str], *, attachments: list[dict[str, Any]],
            include_notes: bool) -> dict[str, Any]:
    n = e["notification"]
    archived = bool(e.get("archived", False))
    return {
        **_summary(e, names),
        "city": e.get("city"),
        "address": e.get("address"),
        "source_page": e.get("source_page"),
        "product_interests": e.get("product_interests", []),
        "quantity": e.get("quantity"),
        "message": e["message"],
        "follow_up_date": e.get("follow_up_date"),
        "attachments": attachments,
        "notes": [{"text": x["text"], "by": x.get("by_name"), "at": accounts.iso(x["at"])} for x in reversed(e["notes"])] if include_notes else [],
        "notes_hidden": not include_notes,
        "communications": [{"channel": c["channel"], "direction": c["direction"], "summary": c["summary"], "occurred_on": c["occurred_on"],
                            "by": c.get("by_name"), "at": accounts.iso(c["at"])}
                           for c in reversed(e.get("communications", []))] if include_notes else [],
        "history": [{"event": h["event"], "detail": h.get("detail"), "by": h.get("by_name"), "at": accounts.iso(h["at"])}
                    for h in e["history"]],
        "notification": {"status": n["status"], "in_app": n.get("in_app", 0), "emails_sent": n.get("emails_sent", 0),
                         "emails_failed": n.get("emails_failed", 0), "error": n.get("error"), "at": accounts.iso(n.get("at"))},
        "archived_at": accounts.iso(e.get("archived_at")),
        "archived_by": _user_ref(e.get("archived_by"), names),
        "archive_reason": e.get("archive_reason"),
        "restored_at": accounts.iso(e.get("restored_at")),
        "restored_by": _user_ref(e.get("restored_by"), names),
        "restore_reason": e.get("restore_reason"),
        "created_by": _user_ref(e.get("created_by"), names),
        "updated_by": _user_ref(e.get("updated_by"), names),
        "allowed_transitions": [] if archived else list(ENQUIRY_STATUS_TRANSITIONS.get(e["status"], ())),
        "version": e["version"],
    }


async def _changed(db: AsyncDatabase, e: dict[str, Any], version: int, update: dict[str, Any], auth: Auth) -> dict[str, Any]:
    update.setdefault("$set", {})["updated_at"] = datetime.now(UTC)
    update["$set"]["updated_by"] = auth.user["_id"]
    update["$inc"] = {"version": 1}
    updated = await db.enquiries.find_one_and_update(
        {"_id": e["_id"], "version": version, **ACTIVE_FILTER},
        update,
        return_document=ReturnDocument.AFTER,
    )
    if updated is None:
        raise ApiError(409, "stale_version", "This enquiry was updated by someone else. Reload and try again.")
    return updated


async def _response(db: AsyncDatabase, e: dict[str, Any], auth: Auth) -> dict[str, Any]:
    ids = {e.get("assigned_to"), e.get("archived_by"), e.get("restored_by"), e.get("created_by"), e.get("updated_by")}
    names = await _names(db, ids)
    attachments = await documents.list_files(db, ENQUIRY_DOCUMENT_BUCKET, {"metadata.enquiry_id": e["_id"]})
    return {
        "enquiry": _detail(
            e,
            names,
            attachments=attachments,
            include_notes=Permission.ENQUIRIES_NOTES_VIEW in auth.permissions,
        )
    }


def _require_not_archived(e: dict[str, Any]) -> None:
    if e.get("archived"):
        raise ApiError(409, "archived", "Restore this archived enquiry before editing or updating it.")


def _build_list_filters(
    *,
    auth: Auth,
    status: str | None = None,
    kind: str | None = None,
    priority: str | None = None,
    country: str | None = None,
    assigned: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    archived: str = "active",
    q: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    if status and status not in ENQUIRY_STATUSES:
        raise ApiError(422, "validation_error", "Unknown status.")
    if kind and kind not in ENQUIRY_KINDS:
        raise ApiError(422, "validation_error", "Unknown enquiry type.")
    if priority and priority not in ENQUIRY_PRIORITIES:
        raise ApiError(422, "validation_error", "Unknown priority.")
    if date_from and date_to and date_to < date_from:
        raise ApiError(422, "validation_error", "The end date is before the start date.", fields={"to": "Choose a later date."})

    base: dict[str, Any] = {"deleted_at": {"$ne": None}} if archived == "deleted" else {**ACTIVE_FILTER}
    if kind:
        base["kind"] = kind
    if priority:
        if priority == "medium":
            base["$and"] = [*base.get("$and", []), {"$or": [{"priority": "medium"}, {"priority": None}, {"priority": {"$exists": False}}]}]
        else:
            base["priority"] = priority
    if country and country.strip():
        base["country"] = {"$regex": f"^{re.escape(country.strip())}$", "$options": "i"}
    if assigned:
        base["assigned_to"] = auth.user["_id"] if assigned == "me" else None if assigned == "unassigned" else ObjectId(assigned)
    if date_from or date_to:
        span: dict[str, Any] = {}
        if date_from:
            span["$gte"] = datetime.combine(date_from, time.min, UTC)
        if date_to:
            span["$lt"] = datetime.combine(date_to + timedelta(days=1), time.min, UTC)
        base["created_at"] = span
    if q and q.strip():
        pattern = {"$regex": re.escape(q.strip()), "$options": "i"}
        base["$and"] = [
            *base.get("$and", []),
            {"$or": [
                {"reference": pattern},
                {"name": pattern},
                {"contact_person": pattern},
                {"email": pattern},
                {"company": pattern},
                {"phone": pattern},
                {"subject": pattern},
                {"country": pattern},
            ]},
        ]

    if archived == "archived":
        scope = {**base, "archived": True}
    elif archived in ("all", "deleted"):
        scope = dict(base)
    else:
        scope = {**base, "$and": [*base.get("$and", []), {"$or": [{"archived": False}, {"archived": None}, {"archived": {"$exists": False}}]}]}

    query = {**scope, **({"status": status} if status else {})}
    return base, scope, query


# ---------------------------------------------------------------- staff: list, export, permissions, create

@admin_router.get("")
async def list_enquiries(
    db: DbDep,
    auth: ViewEnquiries,
    status: Annotated[str | None, Query(max_length=20)] = None,
    kind: Annotated[str | None, Query(max_length=20)] = None,
    priority: Annotated[str | None, Query(max_length=20)] = None,
    country: Annotated[str | None, Query(max_length=80)] = None,
    assigned: Annotated[str | None, Query(pattern=r"^(me|unassigned|[0-9a-f]{24})$")] = None,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    archived: Annotated[str, Query(pattern=r"^(active|archived|all|deleted)$")] = "active",
    q: Annotated[str | None, Query(max_length=100)] = None,
    sort: Annotated[str, Query(pattern=r"^(created_at|updated_at|priority|status|name|company|country|reference)$")] = "created_at",
    order: Annotated[str, Query(pattern=r"^(asc|desc)$")] = "desc",
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> dict:
    # Deleted enquiries are listed only for staff who may restore them.
    if archived == "deleted" and Permission.ENQUIRIES_RESTORE not in auth.permissions:
        raise ApiError(403, "forbidden", "You do not have permission to see deleted enquiries.")
    base, scope, query = _build_list_filters(
        auth=auth, status=status, kind=kind, priority=priority, country=country,
        assigned=assigned, date_from=date_from, date_to=date_to, archived=archived, q=q,
    )
    if archived == "deleted":  # the summary cards keep describing the live queue
        base = _build_list_filters(auth=auth, status=status, kind=kind, priority=priority, country=country, assigned=assigned,
                                   date_from=date_from, date_to=date_to, archived="active", q=q)[0]
    counts = {s: 0 for s in ENQUIRY_STATUSES}
    async for row in await db.enquiries.aggregate([{"$match": scope}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}]):
        counts[row["_id"]] = row["n"]

    global_counts = {s: 0 for s in ENQUIRY_STATUSES}
    archived_count = 0
    active_total = 0
    async for row in await db.enquiries.aggregate([
        {"$match": base},
        {"$group": {"_id": {"status": "$status", "archived": {"$eq": ["$archived", True]}}, "n": {"$sum": 1}}},
    ]):
        n = row["n"]
        if row["_id"]["archived"]:
            archived_count += n
        else:
            active_total += n
            global_counts[row["_id"]["status"]] = global_counts.get(row["_id"]["status"], 0) + n

    total = await db.enquiries.count_documents(query)
    direction = 1 if order == "asc" else -1
    rows = [
        e
        async for e in db.enquiries.find(query)
        .sort([(SORTS[sort], direction), ("_id", direction)])
        .skip((page - 1) * page_size)
        .limit(page_size)
    ]
    names = await _names(db, {e.get("assigned_to") for e in rows})
    countries = sorted({c for c in await db.enquiries.distinct("country", ACTIVE_FILTER) if isinstance(c, str) and c.strip()})
    return {
        "items": [_summary(e, names) for e in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "status_counts": counts,
        "summary": {
            "total": active_total + archived_count,
            "active": active_total,
            "archived": archived_count,
            "deleted": await db.enquiries.count_documents({"deleted_at": {"$ne": None}})
            if Permission.ENQUIRIES_RESTORE in auth.permissions else None,
            **global_counts,
        },
        "countries": countries,
    }


async def export_enquiries_csv(
    request: Request,
    db: AsyncDatabase,
    auth: Auth,
    *,
    status: str | None = None,
    kind: str | None = None,
    priority: str | None = None,
    country: str | None = None,
    assigned: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    archived: str = "active",
    q: str | None = None,
    sort: str = "created_at",
    order: str = "desc",
) -> Response:
    # Validate first, so an invalid request never uses up export quota.
    _, _, query = _build_list_filters(
        auth=auth, status=status, kind=kind, priority=priority, country=country,
        assigned=assigned, date_from=date_from, date_to=date_to, archived=archived, q=q,
    )
    await ratelimit.enforce(db, "admin-export", str(auth.user["_id"]), limit=30, window_seconds=3600)
    direction = 1 if order == "asc" else -1
    rows = [
        e
        async for e in db.enquiries.find(query)
        .sort([(SORTS[sort], direction), ("_id", direction)])
        .limit(EXPORT_LIMIT)
    ]
    names = await _names(db, {e.get("assigned_to") for e in rows})
    header = [
        "reference", "kind", "status", "priority", "customer_name", "contact_person", "company",
        "email", "phone", "country", "city", "enquiry_type", "subject", "assigned_staff",
        "archived", "follow_up_date", "submitted_at_utc", "updated_at_utc",
    ]
    lines = []
    for e in rows:
        s = _summary(e, names)
        lines.append([
            s["reference"],
            KIND_LABELS.get(s["kind"], s["kind"]),
            STATUS_LABELS.get(s["status"], s["status"]),
            PRIORITY_LABELS.get(s["priority"], s["priority"]),
            s["name"],
            s["contact_person"] or "",
            s["company"] or "",
            s["email"],
            s["phone"] or "",
            s["country"] or "",
            e.get("city") or "",
            s["enquiry_type"] or "",
            s["subject"] or "",
            (s["assigned_to"] or {}).get("name") or "Unassigned",
            s["archived"],
            e.get("follow_up_date") or "",
            s["created_at"],
            s["updated_at"],
        ])
    filters = {
        k: str(v)
        for k, v in {
            "status": status, "kind": kind, "priority": priority, "country": country,
            "assigned": assigned, "from": date_from, "to": date_to, "archived": archived, "q": q,
        }.items()
        if v not in (None, "", "active")
    }
    await audit.record(db, "enquiry.exported", request=request, actor=auth.user, rows=len(rows), filters=filters)
    return csv_response("enquiries", header, lines)


@admin_router.get("/export")
async def export_enquiries(
    request: Request,
    db: DbDep,
    auth: ExportEnquiries,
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
    return await export_enquiries_csv(
        request, db, auth, status=status, kind=kind, priority=priority, country=country,
        assigned=assigned, date_from=date_from, date_to=date_to, archived=archived, q=q, sort=sort, order=order,
    )


@admin_router.get("/assignees")
async def assignees(db: DbDep, auth: ViewEnquiries) -> dict:
    """Staff an enquiry can be assigned to."""
    return {"items": [{"id": str(u["_id"]), "name": u["full_name"], "role": u["role"]} for u in await _enquiry_staff(db)]}


@admin_router.get("/permissions")
async def get_enquiry_permissions(db: DbDep, auth: ManagePermissions) -> dict:
    """View configurable per-role enquiry permissions."""
    resolved = await resolve_all_role_permissions(db)
    actor_enquiry_perms = sorted(p.value for p in ENQUIRY_PERMISSIONS if p in auth.permissions)
    return {
        "permissions": [{"key": p.value, "label": PERMISSION_LABELS[p.value]} for p in ENQUIRY_PERMISSIONS],
        "actor_permissions": actor_enquiry_perms,
        "roles": [
            {
                "role": r.value,
                "permissions": sorted(p.value for p in ENQUIRY_PERMISSIONS if p in resolved[r]),
                "locked": [Permission.ENQUIRIES_PERMISSIONS.value] if r == Role.SUPER_ADMIN else [],
            }
            for r in ROLE_ORDER
        ],
    }


@admin_router.put("/permissions/{role}")
async def update_enquiry_permissions(
    role: str,
    body: EnquiryRolePermissionsIn,
    request: Request,
    db: DbDep,
    auth: ManagePermissions,
) -> dict:
    """Configure enquiry permissions for a staff role, respecting actor scope and escalation guards."""
    if role not in STAFF_ROLES:
        raise ApiError(422, "validation_error", "Choose a valid staff role.")
    if role == Role.SUPER_ADMIN.value and auth.user["role"] != Role.SUPER_ADMIN.value:
        await audit.record(db, "enquiry.permissions_updated", request=request, actor=auth.user, target_type="rbac_policy",
                           outcome="denied", refused="protected_role", target_role=role)
        raise ApiError(403, "protected_role", "Only a super administrator can change the super administrator role's permissions.")
    valid_values = {p.value for p in ENQUIRY_PERMISSIONS}
    requested = sorted(set(body.permissions))
    invalid = [p for p in requested if p not in valid_values]
    if invalid:
        raise ApiError(422, "validation_error", f"Unknown enquiry permission: {invalid[0]}.", fields={"permissions": "Unknown permission."})

    actor_values = {p.value for p in auth.permissions}
    resolved_role = await resolve_permissions(db, role)
    current_perms = sorted(p.value for p in ENQUIRY_PERMISSIONS if p in resolved_role)
    added = set(requested) - set(current_perms)
    removed = set(current_perms) - set(requested)
    # A staff member cannot grant or revoke enquiry permissions outside their own authorized scope.
    outside_scope = (added | removed) - actor_values
    if outside_scope:
        await audit.record(
            db,
            "enquiry.permissions_updated",
            request=request,
            actor=auth.user,
            target_type="rbac_policy",
            outcome="denied",
            refused="escalation",
            target_role=role,
            attempted=sorted(outside_scope),
        )
        raise ApiError(403, "escalation", "You cannot grant or revoke permissions you do not hold yourself.")

    if role == Role.SUPER_ADMIN.value and Permission.ENQUIRIES_PERMISSIONS.value not in requested:
        raise ApiError(409, "protected_permission", "Super administrator must keep permission management access.")

    now = datetime.now(UTC)
    await db.rbac_policies.update_one(
        {"scope": "enquiries", "role": role},
        {"$set": {"scope": "enquiries", "role": role, "permissions": requested, "updated_by": auth.user["_id"], "updated_at": now}},
        upsert=True,
    )
    await audit.record(
        db,
        "enquiry.permissions_updated",
        request=request,
        actor=auth.user,
        target_type="rbac_policy",
        before={"role": role, "permissions": current_perms},
        after={"role": role, "permissions": requested},
        reason=body.reason,
        role=role,
    )
    return await get_enquiry_permissions(db, auth)


@admin_router.post("", status_code=201)
async def create_enquiry(body: EnquiryAdminCreateIn, request: Request, db: DbDep, auth: CreateEnquiries) -> dict:
    """Create an enquiry manually from the back office."""
    now = datetime.now(UTC)
    assignee_oid: ObjectId | None = None
    if body.assigned_to:
        if Permission.ENQUIRIES_ASSIGN not in auth.permissions:
            raise ApiError(403, "forbidden", "You do not have permission to assign enquiries.")
        assignee = next((u for u in await _enquiry_staff(db) if str(u["_id"]) == body.assigned_to), None)
        if assignee is None:
            raise ApiError(422, "validation_error", "Choose an active staff member who handles enquiries.",
                           fields={"assigned_to": "Choose a staff member who handles enquiries."})
        assignee_oid = assignee["_id"]
    if body.status != "new" and Permission.ENQUIRIES_STATUS not in auth.permissions:
        raise ApiError(403, "forbidden", "You do not have permission to set non-default status.")
    if body.priority != "medium" and Permission.ENQUIRIES_PRIORITY not in auth.permissions:
        raise ApiError(403, "forbidden", "You do not have permission to set priority.")

    fp = _fingerprint_parts(body.kind, body.email, body.company, body.message, body.quantity, body.product_interests)
    doc = {
        "reference": await next_reference(db, "ENQ"),
        "kind": body.kind,
        "status": body.status,
        "priority": body.priority,
        "name": body.name,
        "contact_person": body.contact_person,
        "email": body.email,
        "phone": body.phone,
        "company": body.company,
        "country": body.country,
        "city": body.city,
        "address": body.address,
        "enquiry_type": body.enquiry_type,
        "subject": body.subject,
        "source_page": body.source_page or "admin_panel",
        "product_interests": body.product_interests,
        "quantity": body.quantity,
        "message": body.message,
        "follow_up_date": body.follow_up_date.isoformat() if body.follow_up_date else None,
        "source_ip_hash": None,
        "fingerprint": fp,
        "client_token": None,
        "assigned_to": assignee_oid,
        "archived": False,
        "archived_at": None,
        "archived_by": None,
        "archive_reason": None,
        "restored_at": None,
        "restored_by": None,
        "restore_reason": None,
        "deleted_at": None,
        "deleted_by": None,
        "delete_reason": None,
        "created_by": auth.user["_id"],
        "updated_by": auth.user["_id"],
        "notes": [],
        "history": [_event("created", detail="Created in back office", auth=auth, at=now)],
        "notification": {"status": "not_applicable", "in_app": 0, "emails_sent": 0, "emails_failed": 0, "error": None, "at": now},
        "version": 1,
        "created_at": now,
        "updated_at": now,
    }
    res = await db.enquiries.insert_one(doc)
    doc["_id"] = res.inserted_id
    await audit.record(
        db,
        "enquiry.created",
        request=request,
        actor=auth.user,
        target_type="enquiry",
        target_id=doc["_id"],
        after={"reference": doc["reference"], "kind": doc["kind"], "status": doc["status"], "priority": doc["priority"]},
    )
    if assignee_oid and assignee_oid != auth.user["_id"]:
        await notify_staff(
            db, [assignee_oid], kind="enquiry.assigned", level="action",
            title=f"Enquiry {doc['reference']} assigned to you",
            body=f"{auth.user['full_name']} created and assigned you the enquiry from {doc['name']}.",
            link=f"/admin/enquiries/{doc['_id']}",
        )
    return await _response(db, doc, auth)


# ---------------------------------------------------------------- staff: detail & mutations

@admin_router.get("/{enquiry_id}")
async def get_enquiry(enquiry_id: str, db: DbDep, auth: ViewEnquiries) -> dict:
    return await _response(db, await _get(db, enquiry_id), auth)


@admin_router.patch("/{enquiry_id}")
async def edit_enquiry(enquiry_id: str, body: EnquiryEditIn, request: Request, db: DbDep, auth: EditEnquiries) -> dict:
    e = await _get(db, enquiry_id)
    _require_not_archived(e)
    editable_fields = (
        "kind", "name", "contact_person", "email", "phone", "company", "country", "city", "address",
        "enquiry_type", "subject", "source_page", "product_interests", "quantity", "message",
    )
    given = body.model_fields_set
    changes: dict[str, Any] = {}
    for field in editable_fields:
        if field not in given:
            continue
        val = getattr(body, field)
        if field in ("kind", "name", "email", "message", "product_interests") and val is None:
            continue
        if val != e.get(field):
            changes[field] = val
    if "follow_up_date" in given:
        fdate = body.follow_up_date.isoformat() if body.follow_up_date else None
        if fdate != e.get("follow_up_date"):
            changes["follow_up_date"] = fdate
    if not changes:
        raise ApiError(422, "validation_error", "No changes were made.")

    before = {k: e.get(k) for k in changes}
    now = datetime.now(UTC)
    detail = f"Updated {', '.join(sorted(changes))}"[:300]
    updated = await _changed(
        db,
        e,
        body.version,
        {"$set": changes, "$push": {"history": _event("edited", detail=detail, auth=auth, at=now)}},
        auth,
    )
    await audit.record(
        db,
        "enquiry.edited",
        request=request,
        actor=auth.user,
        target_type="enquiry",
        target_id=e["_id"],
        before=before,
        after=changes,
    )
    return await _response(db, updated, auth)


@admin_router.post("/{enquiry_id}/status")
async def set_status(enquiry_id: str, body: EnquiryStatusIn, request: Request, db: DbDep, auth: StatusEnquiries) -> dict:
    e = await _get(db, enquiry_id)
    _require_not_archived(e)
    if body.status == e["status"]:
        raise ApiError(422, "validation_error", "The enquiry already has this status.", fields={"status": "Choose a different status."})
    allowed = ENQUIRY_STATUS_TRANSITIONS.get(e["status"], ())
    if body.status not in allowed:
        raise ApiError(
            422,
            "invalid_transition",
            f"Cannot move from {STATUS_LABELS[e['status']]} to {STATUS_LABELS[body.status]}.",
            fields={"status": "Choose a valid next status."},
        )
    if body.note and Permission.ENQUIRIES_NOTES_ADD not in auth.permissions:
        raise ApiError(403, "forbidden", "You do not have permission to add internal notes.")

    now = datetime.now(UTC)
    detail = f"{STATUS_LABELS[e['status']]} → {STATUS_LABELS[body.status]}"
    update: dict[str, Any] = {"$set": {"status": body.status}, "$push": {"history": _event("status_changed", detail=detail, auth=auth, at=now)}}
    if body.note:
        update["$push"]["notes"] = {"text": body.note, "by": auth.user["_id"], "by_name": auth.user["full_name"], "at": now}
    updated = await _changed(db, e, body.version, update, auth)
    await audit.record(db, "enquiry.status_changed", request=request, actor=auth.user, target_type="enquiry", target_id=e["_id"],
                       before={"status": e["status"]}, after={"status": body.status}, reason=body.note)
    return await _response(db, updated, auth)


@admin_router.post("/{enquiry_id}/priority")
async def set_priority(enquiry_id: str, body: EnquiryPriorityIn, request: Request, db: DbDep, auth: PriorityEnquiries) -> dict:
    e = await _get(db, enquiry_id)
    _require_not_archived(e)
    current = e.get("priority") or "medium"
    if body.priority == current:
        raise ApiError(422, "validation_error", "The enquiry already has this priority.", fields={"priority": "Choose a different priority."})
    now = datetime.now(UTC)
    detail = f"{PRIORITY_LABELS[current]} → {PRIORITY_LABELS[body.priority]}"
    updated = await _changed(
        db,
        e,
        body.version,
        {"$set": {"priority": body.priority}, "$push": {"history": _event("priority_changed", detail=detail, auth=auth, at=now)}},
        auth,
    )
    await audit.record(
        db,
        "enquiry.priority_changed",
        request=request,
        actor=auth.user,
        target_type="enquiry",
        target_id=e["_id"],
        before={"priority": current},
        after={"priority": body.priority},
        reason=body.reason,
    )
    return await _response(db, updated, auth)


@admin_router.post("/{enquiry_id}/assign")
async def assign(enquiry_id: str, body: EnquiryAssignIn, request: Request, db: DbDep, auth: AssignEnquiries) -> dict:
    e = await _get(db, enquiry_id)
    _require_not_archived(e)
    assignee = None
    if body.user_id:
        assignee = next((u for u in await _enquiry_staff(db) if str(u["_id"]) == body.user_id), None)
        if assignee is None:
            raise ApiError(422, "validation_error", "Choose an active staff member who handles enquiries.",
                           fields={"user_id": "Choose a staff member who handles enquiries."})
    new_id = assignee["_id"] if assignee else None
    if new_id == e.get("assigned_to"):
        raise ApiError(422, "validation_error", "The enquiry is already assigned this way.", fields={"user_id": "Choose someone else."})
    detail = f"Assigned to {assignee['full_name']}" if assignee else "Unassigned"
    updated = await _changed(
        db,
        e,
        body.version,
        {"$set": {"assigned_to": new_id}, "$push": {"history": _event("assigned", detail=detail, auth=auth, at=datetime.now(UTC))}},
        auth,
    )
    await audit.record(db, "enquiry.assigned", request=request, actor=auth.user, target_type="enquiry", target_id=e["_id"],
                       before={"assigned_to": str(e["assigned_to"]) if e.get("assigned_to") else None},
                       after={"assigned_to": str(new_id) if new_id else None})
    if assignee and assignee["_id"] != auth.user["_id"]:
        await notify_staff(db, [assignee["_id"]], kind="enquiry.assigned", level="action",
                           title=f"Enquiry {e['reference']} assigned to you",
                           body=f"{auth.user['full_name']} assigned you the enquiry from {e['name']}.", link=f"/admin/enquiries/{e['_id']}")
    return await _response(db, updated, auth)


@admin_router.post("/{enquiry_id}/notes")
async def add_note(enquiry_id: str, body: EnquiryNoteIn, request: Request, db: DbDep, auth: NoteEnquiries) -> dict:
    """Internal notes are staff-only."""
    e = await _get(db, enquiry_id)
    _require_not_archived(e)
    now = datetime.now(UTC)
    updated = await db.enquiries.find_one_and_update(
        {"_id": e["_id"], **ACTIVE_FILTER},
        {"$push": {"notes": {"text": body.note, "by": auth.user["_id"], "by_name": auth.user["full_name"], "at": now},
                   "history": _event("note_added", auth=auth, at=now)},
         "$set": {"updated_at": now, "updated_by": auth.user["_id"]}, "$inc": {"version": 1}},
        return_document=ReturnDocument.AFTER,
    )
    await audit.record(db, "enquiry.note_added", request=request, actor=auth.user, target_type="enquiry", target_id=e["_id"],
                       note_length=len(body.note))
    return await _response(db, updated, auth)


@admin_router.post("/{enquiry_id}/archive")
async def archive_enquiry(enquiry_id: str, body: EnquiryReasonVersionIn, request: Request, db: DbDep, auth: ArchiveEnquiries) -> dict:
    e = await _get(db, enquiry_id)
    if e.get("archived"):
        raise ApiError(409, "already_archived", "This enquiry is already archived.")
    now = datetime.now(UTC)
    updated = await _changed(
        db,
        e,
        body.version,
        {
            "$set": {"archived": True, "archived_at": now, "archived_by": auth.user["_id"], "archive_reason": body.reason},
            "$push": {"history": _event("archived", detail=body.reason[:200], auth=auth, at=now)},
        },
        auth,
    )
    await audit.record(
        db,
        "enquiry.archived",
        request=request,
        actor=auth.user,
        target_type="enquiry",
        target_id=e["_id"],
        before={"archived": False},
        after={"archived": True},
        reason=body.reason,
    )
    return await _response(db, updated, auth)


@admin_router.post("/{enquiry_id}/restore")
async def restore_enquiry(enquiry_id: str, body: EnquiryReasonVersionIn, request: Request, db: DbDep, auth: RestoreEnquiries) -> dict:
    e = await _get(db, enquiry_id)
    if not e.get("archived"):
        raise ApiError(409, "not_archived", "This enquiry is not archived.")
    now = datetime.now(UTC)
    updated = await _changed(
        db,
        e,
        body.version,
        {
            "$set": {"archived": False, "restored_at": now, "restored_by": auth.user["_id"], "restore_reason": body.reason},
            "$push": {"history": _event("restored", detail=body.reason[:200], auth=auth, at=now)},
        },
        auth,
    )
    await audit.record(
        db,
        "enquiry.restored",
        request=request,
        actor=auth.user,
        target_type="enquiry",
        target_id=e["_id"],
        before={"archived": True},
        after={"archived": False},
        reason=body.reason,
    )
    return await _response(db, updated, auth)


@admin_router.delete("/{enquiry_id}")
async def delete_enquiry(enquiry_id: str, body: EnquiryReasonVersionIn, request: Request, db: DbDep, auth: DeleteEnquiries) -> dict:
    """Soft-delete an enquiry only when permitted by retention rules."""
    e = await _get(db, enquiry_id)
    if e["status"] in ("qualified", "converted"):
        raise ApiError(
            409,
            "retention_protected",
            "Qualified and converted enquiries are part of business history and cannot be deleted.",
        )
    if not e.get("archived") and e["status"] not in ("rejected", "closed"):
        raise ApiError(
            409,
            "retention_protected",
            "Active enquiries cannot be deleted directly. Close, reject, or archive the enquiry first.",
        )
    now = datetime.now(UTC)
    updated = await _changed(
        db,
        e,
        body.version,
        {
            "$set": {"deleted_at": now, "deleted_by": auth.user["_id"], "delete_reason": body.reason},
            "$push": {"history": _event("deleted", detail=body.reason[:200], auth=auth, at=now)},
        },
        auth,
    )
    await audit.record(
        db,
        "enquiry.deleted",
        request=request,
        actor=auth.user,
        target_type="enquiry",
        target_id=e["_id"],
        before={"reference": e["reference"], "status": e["status"], "archived": bool(e.get("archived", False))},
        after={"deleted_at": accounts.iso(now)},
        reason=body.reason,
    )
    return {"deleted": True, "id": str(updated["_id"]), "reference": updated["reference"]}


@admin_router.post("/{enquiry_id}/communications")
async def log_communication(enquiry_id: str, body: EnquiryCommunicationIn, request: Request, db: DbDep, auth: NoteEnquiries) -> dict:
    """Record a call, email or meeting with the enquirer. Staff-only, appended and never edited (like notes)."""
    e = await _get(db, enquiry_id)
    _require_not_archived(e)
    now = datetime.now(UTC)
    occurred = (body.occurred_on or now.date()).isoformat()
    entry = {"channel": body.channel, "direction": body.direction, "summary": body.summary, "occurred_on": occurred,
             "by": auth.user["_id"], "by_name": auth.user["full_name"], "at": now}
    detail = f"{CHANNEL_LABELS[body.channel]} ({body.direction}) on {occurred}"
    updated = await db.enquiries.find_one_and_update(
        {"_id": e["_id"], **ACTIVE_FILTER},
        {"$push": {"communications": entry, "history": _event("communication_logged", detail=detail, auth=auth, at=now)},
         "$set": {"updated_at": now, "updated_by": auth.user["_id"]}, "$inc": {"version": 1}},
        return_document=ReturnDocument.AFTER,
    )
    if updated is None:
        raise ApiError(404, "not_found", "Enquiry not found.")
    # The summary can hold personal details; the audit keeps only what happened, not the text.
    await audit.record(db, "enquiry.communication_logged", request=request, actor=auth.user, target_type="enquiry", target_id=e["_id"],
                       channel=body.channel, direction=body.direction, occurred_on=occurred, summary_length=len(body.summary))
    return await _response(db, updated, auth)


@admin_router.post("/{enquiry_id}/undelete")
async def undelete_enquiry(enquiry_id: str, body: EnquiryUndeleteIn, request: Request, db: DbDep, auth: RestoreEnquiries) -> dict:
    """Bring a soft-deleted enquiry back into the queue it was deleted from (archived ones stay archived)."""
    oid = ObjectId(enquiry_id) if ObjectId.is_valid(enquiry_id) else None
    now = datetime.now(UTC)
    before = await db.enquiries.find_one_and_update(
        {"_id": oid, "deleted_at": {"$ne": None}},
        {"$set": {"deleted_at": None, "deleted_by": None, "updated_at": now, "updated_by": auth.user["_id"]},
         "$push": {"history": _event("undeleted", detail=body.reason[:200], auth=auth, at=now)}, "$inc": {"version": 1}},
    ) if oid else None
    if before is None:
        if oid and await db.enquiries.count_documents({"_id": oid}):
            raise ApiError(409, "not_deleted", "This enquiry is not deleted.")
        raise ApiError(404, "not_found", "Enquiry not found.")
    await audit.record(db, "enquiry.undeleted", request=request, actor=auth.user, target_type="enquiry", target_id=oid,
                       before={"deleted_at": accounts.iso(before["deleted_at"]), "delete_reason": before.get("delete_reason")},
                       after={"deleted_at": None}, reason=body.reason)
    return await _response(db, await _get(db, enquiry_id), auth)


@admin_router.post("/{enquiry_id}/attachments", status_code=201)
async def upload_attachment(
    enquiry_id: str,
    request: Request,
    db: DbDep,
    settings: SettingsDep,
    auth: EditEnquiries,
    documents_: Annotated[list[UploadFile], File(alias="documents")],
    document_types: Annotated[list[str], Form()],
) -> dict:
    e = await _get(db, enquiry_id)
    _require_not_archived(e)
    files = await documents.validate_uploads(settings, documents_, document_types, required=True, allowed_types=ENQUIRY_ATTACHMENT_TYPES)
    ids = await documents.store(
        db,
        files,
        organization_id=None,
        uploaded_by=auth.user["_id"],
        bucket_name=ENQUIRY_DOCUMENT_BUCKET,
        metadata={"enquiry_id": e["_id"]},
    )
    now = datetime.now(UTC)
    updated = await db.enquiries.find_one_and_update(
        {"_id": e["_id"], **ACTIVE_FILTER},
        {
            "$push": {"history": _event("attachment_uploaded", detail=f"{len(ids)} file(s)", auth=auth, at=now)},
            "$set": {"updated_at": now, "updated_by": auth.user["_id"]},
            "$inc": {"version": 1},
        },
        return_document=ReturnDocument.AFTER,
    )
    await audit.record(
        db,
        "enquiry.attachment_uploaded",
        request=request,
        actor=auth.user,
        target_type="enquiry",
        target_id=e["_id"],
        documents=[str(i) for i in ids],
    )
    return await _response(db, updated, auth)


@admin_router.get("/{enquiry_id}/attachments/{document_id}")
async def download_attachment(enquiry_id: str, document_id: str, request: Request, db: DbDep, auth: ViewEnquiries) -> Response:
    e = await _get(db, enquiry_id)
    doc, data = await documents.open_file(db, ENQUIRY_DOCUMENT_BUCKET, {"metadata.enquiry_id": e["_id"]}, document_id)
    await audit.record(
        db,
        "enquiry.attachment_downloaded",
        request=request,
        actor=auth.user,
        target_type="enquiry",
        target_id=e["_id"],
        document_id=document_id,
    )
    return file_response(doc, data)
