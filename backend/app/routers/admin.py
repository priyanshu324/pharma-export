"""Staff area: buyer verification queue, decisions, suspension and a buyer's audit trail.

Every route requires `admin:access` plus its own permission, checked server-side.
"""

import re
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response

from .. import accounts, audit, audited, documents, followups, mfa, notifications, sessions
from ..deps import Auth, DbDep, SettingsDep, csrf_protect, require_permission
from ..domain import VerificationStatus as VS
from ..errors import ApiError
from ..models import DecisionIn, NoteIn
from ..security.rbac import Permission
from .buyer import file_response

router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(csrf_protect), Depends(require_permission(Permission.ADMIN_ACCESS))],
)


def _perm(*p: Permission):
    return Annotated[Auth, Depends(require_permission(*p))]


ViewBuyers = _perm(Permission.BUYERS_VIEW)
ViewDocuments = _perm(Permission.BUYERS_VIEW, Permission.BUYER_DOCUMENTS_VIEW)
Verify = _perm(Permission.BUYERS_VERIFY)
Suspend = _perm(Permission.BUYERS_SUSPEND)
ViewAudit = _perm(Permission.AUDIT_VIEW)

DECISIONS: dict[str, tuple[set[VS], VS, str]] = {
    "approve": ({VS.PENDING, VS.INFO_REQUESTED}, VS.APPROVED, "buyer.approved"),
    "reject": ({VS.PENDING, VS.INFO_REQUESTED}, VS.REJECTED, "buyer.rejected"),
    "request_info": ({VS.PENDING, VS.INFO_REQUESTED}, VS.INFO_REQUESTED, "buyer.info_requested"),
}

BUYER_MESSAGES = {
    VS.APPROVED: ("Your company is approved", "Your company has been approved. You can now sign in and open the private catalogue."),
    VS.REJECTED: ("Your application was not approved", "We could not approve your company's application."),
    VS.INFO_REQUESTED: ("We need more information", "Our compliance team needs more information before approving your company."),
    VS.SUSPENDED: ("Your access has been suspended", "Access to your buyer account has been suspended."),
}


async def _names(db, ids: set) -> dict:
    ids.discard(None)
    if not ids:
        return {}
    return {u["_id"]: u["full_name"] async for u in db.users.find({"_id": {"$in": list(ids)}}, {"full_name": 1})}


def _user_view(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(user["_id"]),
        "full_name": user["full_name"],
        "email": user["email"],
        "phone": user.get("phone"),
        "role": user["role"],
        "status": user["status"],
        "email_verified": user["email_verified"],
        "last_login_at": accounts.iso(user.get("last_login_at")),
        "created_at": accounts.iso(user.get("created_at")),
        "mfa_enabled": mfa.enabled(user),
    }


async def _org_or_404(db, org_id: str) -> dict[str, Any]:
    org = await db.organizations.find_one({"_id": accounts.parse_id(org_id)})
    if org is None:
        raise ApiError(404, "not_found", "Buyer company not found.")
    return org


# ---------------------------------------------------------------- buyers


@router.get("/buyers")
async def list_buyers(
    db: DbDep,
    _: ViewBuyers,
    status: Annotated[VS | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict:
    query: dict[str, Any] = {}
    if status:
        query["verification.status"] = status.value
    if q and q.strip():
        pattern = re.compile(re.escape(q.strip()), re.IGNORECASE)
        query["$or"] = [{"legal_name": pattern}, {"registration_number": pattern}]
    total = await db.organizations.count_documents(query)
    cursor = (
        db.organizations.find(query)
        .sort([("verification.submitted_at", -1), ("_id", -1)])
        .skip((page - 1) * page_size)
        .limit(page_size)
    )
    orgs = [o async for o in cursor]
    contacts = {
        u["_id"]: u
        async for u in db.users.find({"_id": {"$in": [o.get("primary_user_id") for o in orgs if o.get("primary_user_id")]}})
    }
    counts = {
        c["_id"]: c["n"]
        async for c in await db["buyer_documents.files"].aggregate(
            [{"$match": {"metadata.organization_id": {"$in": [o["_id"] for o in orgs]}}},
             {"$group": {"_id": "$metadata.organization_id", "n": {"$sum": 1}}}]
        )
    }
    status_counts = {
        c["_id"]: c["n"]
        async for c in await db.organizations.aggregate([{"$group": {"_id": "$verification.status", "n": {"$sum": 1}}}])
    }
    items = []
    for o in orgs:
        contact = contacts.get(o.get("primary_user_id"))
        items.append(
            {
                "id": str(o["_id"]),
                "legal_name": o["legal_name"],
                "country": o["country_other"] if o["country"] == "Other" and o.get("country_other") else o["country"],
                "business_category": o["business_category"],
                "status": o["verification"]["status"],
                "submitted_at": accounts.iso(o["verification"].get("submitted_at")),
                "document_count": counts.get(o["_id"], 0),
                "contact": {"full_name": contact["full_name"], "email": contact["email"], "email_verified": contact["email_verified"]}
                if contact
                else None,
            }
        )
    return {"items": items, "total": total, "page": page, "page_size": page_size, "status_counts": status_counts}


@router.get("/buyers/{org_id}")
async def get_buyer(org_id: str, db: DbDep, auth: ViewBuyers) -> dict:
    org = await _org_or_404(db, org_id)
    users = [u async for u in db.users.find({"organization_id": org["_id"]}).sort("created_at", 1)]
    v = org["verification"]
    names = await _names(db, {h.get("actor_id") for h in v["history"]} | {v.get("decided_by")})
    can_docs = Permission.BUYER_DOCUMENTS_VIEW in auth.permissions
    return {
        "organization": {
            "id": str(org["_id"]),
            "legal_name": org["legal_name"],
            "country": org["country"],
            "country_other": org.get("country_other"),
            "address": org["address"],
            "registration_number": org["registration_number"],
            "tax_id": org.get("tax_id"),
            "importer_licence": org.get("importer_licence"),
            "business_category": org["business_category"],
            "product_interests": org["product_interests"],
            "status": v["status"],
            "note": v.get("note"),
            "submitted_at": accounts.iso(v.get("submitted_at")),
            "decided_at": accounts.iso(v.get("decided_at")),
            "decided_by": names.get(v.get("decided_by")),
            "history": [
                {"status": h["status"], "note": h.get("note"), "at": accounts.iso(h["at"]),
                 "actor": names.get(h.get("actor_id"))}
                for h in reversed(v["history"])
            ],
            "created_at": accounts.iso(org["created_at"]),
        },
        "users": [_user_view(u) for u in users],
        "documents": await documents.list_for(db, org["_id"]) if can_docs else None,
        "allowed_actions": _allowed_actions(v["status"], auth),
    }


def _allowed_actions(status: str, auth: Auth) -> list[str]:
    actions: list[str] = []
    if Permission.BUYERS_VERIFY in auth.permissions:
        actions += [name for name, (sources, _, _) in DECISIONS.items() if status in sources]
    if Permission.BUYERS_SUSPEND in auth.permissions:
        if status in {VS.PENDING, VS.INFO_REQUESTED, VS.APPROVED}:
            actions.append("suspend")
        if status == VS.SUSPENDED:
            actions.append("reinstate")
    return actions


@router.get("/buyers/{org_id}/documents/{document_id}")
async def download_buyer_document(org_id: str, document_id: str, request: Request, db: DbDep, auth: ViewDocuments) -> Response:
    org = await _org_or_404(db, org_id)
    doc, data = await documents.open_for(db, org["_id"], document_id)
    await audit.record(db, "document.downloaded", request=request, actor=auth.user, target_type="organization",
                       target_id=org["_id"], document=document_id)
    return file_response(doc, data)


async def _transition(
    db, settings, request: Request, auth: Auth, org: dict[str, Any], *, sources: set[VS], target: VS, action: str,
    note: str | None, extra_set: dict[str, Any] | None = None, message: tuple[str, str] | None = None,
) -> None:
    """A buyer verification decision, stored together with its audit event and the company's notice and email (P6:
    app/audited.py, app/followups.py). Matching on the current status makes concurrent decisions safe: only one wins."""
    now = datetime.now(UTC)
    event = audit.build_event(action, request=request, actor=auth.user, target_type="organization", target_id=org["_id"],
                              from_status=org["verification"]["status"], to_status=target.value, note=note)
    after: list[dict[str, Any]] = []
    message = message or BUYER_MESSAGES.get(target)
    if message:
        subject, intro = message
        body = intro + (f"\n\nMessage from our team:\n{note}" if note else "")
        level = {VS.APPROVED: "info", VS.INFO_REQUESTED: "action"}.get(target, "warning")
        if action == "buyer.reinstated":
            level = "info"
        after = followups.org_notice(org["_id"], kind=action, level=level, title=subject, body=body, link="/account")
    updated = await audited.apply(
        db, "organizations", query={"_id": org["_id"], "verification.status": {"$in": [s.value for s in sources]}},
        update={
            "$set": {"verification.status": target.value, "verification.note": note, "verification.decided_at": now,
                     "verification.decided_by": auth.user["_id"], "updated_at": now, **(extra_set or {})},
            "$push": {"verification.history": {"status": target.value, "note": note, "actor_id": auth.user["_id"], "at": now}},
        },
        event=event, follow_ups=after)
    if updated is None:
        raise ApiError(409, "invalid_transition", "This application has changed. Reload it and try again.")
    await followups.run_due(db, settings, source_id=org["_id"])


@router.post("/buyers/{org_id}/decision")
async def decide(org_id: str, body: DecisionIn, request: Request, db: DbDep, settings: SettingsDep, auth: Verify) -> dict:
    org = await _org_or_404(db, org_id)
    sources, target, action = DECISIONS[body.action]
    if org["verification"]["status"] not in sources:
        raise ApiError(409, "invalid_transition", f"An application that is {org['verification']['status'].replace('_', ' ')} cannot be changed this way.")
    if target == VS.APPROVED:
        primary = await db.users.find_one({"_id": org.get("primary_user_id")})
        if primary is None or not primary["email_verified"]:
            raise ApiError(409, "email_unverified", "The buyer has not confirmed their email address yet.")
    await _transition(db, settings, request, auth, org, sources=sources, target=target, action=action, note=body.note)
    return await get_buyer(org_id, db, auth)


@router.post("/buyers/{org_id}/suspend")
async def suspend(org_id: str, body: NoteIn, request: Request, db: DbDep, settings: SettingsDep, auth: Suspend) -> dict:
    org = await _org_or_404(db, org_id)
    sources = {VS.PENDING, VS.INFO_REQUESTED, VS.APPROVED}
    await _transition(db, settings, request, auth, org, sources=sources, target=VS.SUSPENDED, action="buyer.suspended",
                      note=body.note, extra_set={"verification.suspended_from": org["verification"]["status"]})
    user_ids = [u["_id"] async for u in db.users.find({"organization_id": org["_id"]}, {"_id": 1})]
    await sessions.revoke_all(db, user_ids)  # sign the company's users out everywhere
    return await get_buyer(org_id, db, auth)


@router.post("/buyers/{org_id}/reinstate")
async def reinstate(org_id: str, body: NoteIn, request: Request, db: DbDep, settings: SettingsDep, auth: Suspend) -> dict:
    org = await _org_or_404(db, org_id)
    previous = VS(org["verification"].get("suspended_from") or VS.PENDING)
    await _transition(db, settings, request, auth, org, sources={VS.SUSPENDED}, target=previous, action="buyer.reinstated",
                      note=body.note, extra_set={"verification.suspended_from": None},
                      message=("Your access has been restored", "Access to your buyer account has been restored."))
    return await get_buyer(org_id, db, auth)


@router.get("/buyers/{org_id}/audit")
async def buyer_audit(org_id: str, db: DbDep, _: ViewAudit) -> dict:
    org = await _org_or_404(db, org_id)
    return await _audit_page(db, {"target.type": "organization", "target.id": org["_id"]}, page=1, page_size=100)


# ---------------------------------------------------------------- audit


async def _audit_page(db, query: dict[str, Any], *, page: int, page_size: int) -> dict:
    total = await db.audit_logs.count_documents(query)
    cursor = db.audit_logs.find(query).sort("created_at", -1).skip((page - 1) * page_size).limit(page_size)
    rows = [r async for r in cursor]
    names = await _names(db, {(r.get("actor") or {}).get("id") for r in rows})
    items = [
        {
            "id": str(r["_id"]),
            "action": r["action"],
            "actor": {"name": names.get(r["actor"]["id"]), "role": r["actor"]["role"]} if r.get("actor") else None,
            "target": {"type": r["target"]["type"], "id": str(r["target"]["id"]) if r["target"].get("id") else None}
            if r.get("target")
            else None,
            "ip": r.get("ip"),
            "metadata": {k: v for k, v in (r.get("metadata") or {}).items() if isinstance(v, (str, int, float, bool, list, type(None)))},
            "before": audit.jsonable(r.get("before")),
            "after": audit.jsonable(r.get("after")),
            "reason": r.get("reason"),
            "created_at": accounts.iso(r["created_at"]),
        }
        for r in rows
    ]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


# The audit log list and the staff endpoints live in admin_audit.py and admin_staff.py.
