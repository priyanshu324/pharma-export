"""Staff accounts: invitations, profiles, roles and account status.

Only staff with `staff:manage` (super administrators) use these endpoints; every route checks it
server-side. Permissions come from the role alone (backend/app/security/rbac.py); there are no
per-user grants, so a role change is the permission change and is audited with both permission sets.

Rules enforced here:
- Invitations: the account is created with status "invited" and an unusable random password; it can
  sign in only after the invitee accepts the single-use, time-limited link (POST /api/auth/accept-invitation)
  and chooses their own password. Resending issues a new link and voids the old one; revoking voids it.
- Nobody changes their own role or status, and nobody grants a role with permissions they do not hold.
- The last active super administrator cannot be demoted or deactivated.
- Every change is audited. If the audit record cannot be written the change is undone and the request
  fails (503), so a staff change never happens without its audit record.
- Refused attempts (self-change, escalation, last super administrator) are audited with outcome "denied".

Responses keep the `{"user": ...}` shape the staff endpoints have always used.
"""

import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from bson import ObjectId
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from .. import accounts, audit, mfa, ratelimit, sessions
from ..deps import Auth, DbDep, SettingsDep, csrf_protect, require_permission
from ..domain import DEPARTMENTS, TokenPurpose
from ..errors import ApiError
from ..models import AccessReviewIn, InvitationRevokeIn, NoteIn, PrivilegedDecisionIn, StaffCreateIn, StaffRoleIn, StaffStatusIn, StaffUpdateIn
from ..rfqs import notify_staff
from ..security.capabilities import ACTIONS, MODULE_LABELS, capabilities
from ..security.passwords import hash_password
from ..security.rbac import STAFF_ROLES, Permission, Role, resolve_all_role_permissions, resolve_permissions

router = APIRouter(
    prefix="/api/admin/staff",
    tags=["admin-staff"],
    dependencies=[Depends(csrf_protect), Depends(require_permission(Permission.ADMIN_ACCESS, Permission.STAFF_MANAGE))],
)
ManageStaff = Annotated[Auth, Depends(require_permission(Permission.STAFF_MANAGE))]

SORTS = {"name": "full_name", "email": "email", "role": "role", "department": "department", "status": "status",
         "created_at": "created_at", "last_login_at": "last_login_at"}
DETAIL_FIELDS = ("full_name", "phone", "department")
ROLE_ORDER = (Role.SUPER_ADMIN, Role.SALES_ADMIN, Role.COMPLIANCE_ADMIN, Role.INVENTORY_ADMIN, Role.FINANCE_ADMIN, Role.OPERATIONS_ADMIN)


# ---------------------------------------------------------------- views

def invitation_status(user: dict[str, Any], now: datetime | None = None) -> str | None:
    inv = user.get("invitation")
    if not inv:
        return None
    if inv["status"] == "pending" and inv["expires_at"] <= (now or datetime.now(UTC)):
        return "expired"
    return inv["status"]


def staff_view(user: dict[str, Any], names: dict[ObjectId, str] | None = None) -> dict[str, Any]:
    inv = user.get("invitation") or None
    names = names or {}
    return {
        "id": str(user["_id"]),
        "full_name": user["full_name"],
        "email": user["email"],
        "phone": user.get("phone"),
        "department": user.get("department"),
        "role": user["role"],
        "status": user["status"],
        "invitation_status": invitation_status(user),
        "invitation": {
            "invited_by": names.get(inv.get("invited_by")) if inv.get("invited_by") else None,
            "invited_at": accounts.iso(inv["invited_at"]),
            "expires_at": accounts.iso(inv["expires_at"]),
            "sent_count": inv.get("sent_count", 1),
            "last_sent_at": accounts.iso(inv.get("last_sent_at")),
            "accepted_at": accounts.iso(inv.get("accepted_at")),
            "revoked_at": accounts.iso(inv.get("revoked_at")),
        } if inv else None,
        "email_verified": user["email_verified"],
        "mfa_enabled": mfa.enabled(user),
        "last_login_at": accounts.iso(user.get("last_login_at")),
        "created_at": accounts.iso(user.get("created_at")),
        "updated_at": accounts.iso(user.get("updated_at")),
    }


def _permissions(perms: frozenset[Permission]) -> list[str]:
    return sorted(p.value for p in perms)


async def _names(db: AsyncDatabase, ids: set[Any]) -> dict[ObjectId, str]:
    ids = {i for i in ids if i is not None}
    return {u["_id"]: u["full_name"] async for u in db.users.find({"_id": {"$in": list(ids)}}, {"full_name": 1})} if ids else {}


async def _staff_or_404(db: AsyncDatabase, user_id: str) -> dict[str, Any]:
    user = await db.users.find_one({"_id": accounts.parse_id(user_id)})
    if user is None or user["role"] not in STAFF_ROLES:
        raise ApiError(404, "not_found", "Staff member not found.")
    return user


# ---------------------------------------------------------------- guards

async def _deny(db: AsyncDatabase, request: Request, auth: Auth, user: dict[str, Any] | None, attempted: str, status: int,
                code: str, message: str) -> None:
    await audit.record(db, attempted, request=request, actor=auth.user, target_type="user" if user else None,
                       target_id=user["_id"] if user else None, outcome="denied", refused=code)
    raise ApiError(status, code, message)


async def _guard_privileged_change(db: AsyncDatabase, request: Request, auth: Auth, user: dict[str, Any], attempted: str, *,
                                   new_role: str | None = None, disabling: bool = False) -> None:
    if user["_id"] == auth.user["_id"]:
        await _deny(db, request, auth, user, attempted, 409, "self_change", "You cannot change your own role or status.")
    if not await resolve_permissions(db, user["role"]) <= auth.permissions:
        await _deny(db, request, auth, user, attempted, 403, "forbidden", "You cannot manage an account with more permissions than you have.")
    if new_role is not None and not await resolve_permissions(db, new_role) <= auth.permissions:
        await _deny(db, request, auth, user, attempted, 403, "escalation", "You cannot grant permissions you do not have.")
    leaves_super = user["role"] == Role.SUPER_ADMIN and user["status"] == "active" and (
        disabling or (new_role is not None and new_role != Role.SUPER_ADMIN))
    if leaves_super:
        others = await db.users.count_documents({"role": Role.SUPER_ADMIN.value, "status": "active", "_id": {"$ne": user["_id"]}})
        if others == 0:
            await _deny(db, request, auth, user, attempted, 409, "last_super_admin",
                        "This is the last active super administrator. Make another account a super administrator first.")


# ---------------------------------------------------------------- audited change with undo

async def _apply(db: AsyncDatabase, request: Request, auth: Auth, user: dict[str, Any], set_fields: dict[str, Any], action: str, *,
                 before: dict[str, Any], after: dict[str, Any], reason: str | None = None, revoke_sessions: bool = False,
                 **metadata: Any) -> dict[str, Any]:
    """Change the account only if it is unchanged since it was read, audit it, and undo it if the audit write fails."""
    now = datetime.now(UTC)
    result = await db.users.update_one({"_id": user["_id"], "updated_at": user["updated_at"]}, {"$set": {**set_fields, "updated_at": now}})
    if result.matched_count == 0:
        raise ApiError(409, "stale_version", "This staff account was changed by someone else. Reload and try again.")
    try:
        await audit.record(db, action, request=request, actor=auth.user, target_type="user", target_id=user["_id"],
                           before=before, after=after, reason=reason, **metadata)
    except audit.AuditWriteError:
        undo = {key: user.get(key) for key in set_fields}
        await db.users.update_one({"_id": user["_id"], "updated_at": now}, {"$set": {**undo, "updated_at": user["updated_at"]}})
        raise
    if revoke_sessions:
        await sessions.revoke_all(db, [user["_id"]])  # new privileges apply from the next sign-in
    return await db.users.find_one({"_id": user["_id"]})


class ElevationRequested(Exception):  # noqa: N818  (control flow: the route answers 202 with the request)
    def __init__(self, req: dict[str, Any]) -> None:
        self.req = req


async def _change_role(db: AsyncDatabase, request: Request, auth: Auth, user: dict[str, Any], role: str, reason: str | None, *,
                       approved_by: dict[str, Any] | None = None, privileged_request: Any = None) -> dict[str, Any]:
    if role == user["role"]:
        raise ApiError(422, "validation_error", "The staff member already has this role.", fields={"role": "Choose a different role."})
    await _guard_privileged_change(db, request, auth, user, "staff.role_changed", new_role=role)
    if role == Role.SUPER_ADMIN and not approved_by:
        # P7: elevation to super administrator needs a second super administrator's approval.
        raise ElevationRequested(await _request_privileged(db, request, auth, "elevate", reason=reason, target=user))
    before_perms = await resolve_permissions(db, user["role"])
    after_perms = await resolve_permissions(db, role)
    return await _apply(db, request, auth, user, {"role": role}, "staff.role_changed",
                        before={"role": user["role"], "permissions": _permissions(before_perms)},
                        after={"role": role, "permissions": _permissions(after_perms)}, reason=reason, revoke_sessions=True,
                        **({"approved_by": str(approved_by["_id"]), "privileged_request": str(privileged_request)} if approved_by else {}))


async def _change_status(db: AsyncDatabase, request: Request, auth: Auth, user: dict[str, Any], status: str, reason: str | None) -> dict[str, Any]:
    if user["status"] == "invited":
        raise ApiError(409, "invitation_pending", "This person has not accepted the invitation yet. Resend or revoke the invitation instead.")
    if status == user["status"]:
        raise ApiError(422, "validation_error", f"The account is already {status}.", fields={"status": "Choose a different status."})
    action = "auth.account_deactivated" if status == "disabled" else "auth.account_activated"
    await _guard_privileged_change(db, request, auth, user, action, disabling=status == "disabled")
    return await _apply(db, request, auth, user, {"status": status}, action, before={"status": user["status"]},
                        after={"status": status}, reason=reason, revoke_sessions=status == "disabled", via="administrator")


# ---------------------------------------------------------------- list, detail, roles

@router.get("")
async def list_staff(
    db: DbDep, auth: ManageStaff,
    q: Annotated[str | None, Query(max_length=100)] = None,
    role: Annotated[str | None, Query(max_length=40)] = None,
    department: Annotated[str | None, Query(max_length=40)] = None,
    status: Annotated[str | None, Query(pattern=r"^(active|disabled|invited)$")] = None,
    invitation: Annotated[str | None, Query(pattern=r"^(pending|expired|accepted|revoked)$")] = None,
    sort: Annotated[str, Query(pattern=r"^(name|email|role|department|status|created_at|last_login_at)$")] = "name",
    order: Annotated[str, Query(pattern=r"^(asc|desc)$")] = "asc",
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> dict:
    if role and role not in STAFF_ROLES:
        raise ApiError(422, "validation_error", "Unknown role.")
    if department and department not in DEPARTMENTS:
        raise ApiError(422, "validation_error", "Unknown department.")
    now = datetime.now(UTC)
    base: dict[str, Any] = {"role": role} if role else {"role": {"$in": sorted(STAFF_ROLES)}}
    if department:
        base["department"] = department
    if q and q.strip():
        pattern = {"$regex": re.escape(q.strip()), "$options": "i"}
        base["$or"] = [{"full_name": pattern}, {"email": pattern}, {"phone": pattern}]
    if invitation == "pending":
        base |= {"invitation.status": "pending", "invitation.expires_at": {"$gt": now}}
    elif invitation == "expired":
        base |= {"invitation.status": "pending", "invitation.expires_at": {"$lte": now}}
    elif invitation:
        base["invitation.status"] = invitation
    query = {**base, **({"status": status} if status else {})}
    counts = {"active": 0, "disabled": 0, "invited": 0}
    async for row in await db.users.aggregate([{"$match": base}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}]):
        counts[row["_id"]] = row["n"]
    total = await db.users.count_documents(query)
    direction = 1 if order == "asc" else -1
    cursor = db.users.find(query).sort([(SORTS[sort], direction), ("_id", 1)]).skip((page - 1) * page_size).limit(page_size)
    rows = [u async for u in cursor]
    return {"items": [staff_view(u) for u in rows], "total": total, "page": page, "page_size": page_size, "status_counts": counts}


@router.get("/roles")
async def roles(db: DbDep, auth: ManageStaff) -> dict:
    """The role and permission matrix (read from rbac.py + saved policies) and the departments, for forms and the profile page."""
    resolved = await resolve_all_role_permissions(db)
    return {"roles": [{"role": r.value, "permissions": _permissions(resolved[r]), "grantable": resolved[r] <= auth.permissions,
                       "capabilities": capabilities(resolved[r])} for r in ROLE_ORDER],
            "modules": [{"key": k, "label": v} for k, v in MODULE_LABELS.items()], "actions": list(ACTIONS),
            "departments": list(DEPARTMENTS)}


# ---------------------------------------------------------------- P7: dual approval of super administrator accounts

PRIVILEGED_DAYS = 7


async def _super_admins(db: AsyncDatabase) -> list[ObjectId]:
    return [u["_id"] async for u in db.users.find({"role": Role.SUPER_ADMIN.value, "status": "active"}, {"_id": 1})]


async def _request_privileged(db: AsyncDatabase, request: Request, auth: Auth, kind: str, *, reason: str | None,
                              invite: dict[str, Any] | None = None, target: dict[str, Any] | None = None) -> dict[str, Any]:
    """Open a request for a second super administrator to approve (never the requester). One open request per account."""
    now = datetime.now(UTC)
    key = f"invite:{invite['email']}" if invite else f"elevate:{target['_id']}"
    doc = {"kind": kind, "key": key, "invite": invite, "target_user_id": target["_id"] if target else None, "role": Role.SUPER_ADMIN.value,
           "reason": reason, "status": "pending", "requested_by": auth.user["_id"], "requested_at": now,
           "expires_at": now + timedelta(days=PRIVILEGED_DAYS), "decided_by": None, "decided_at": None, "decision_note": None,
           "history": [{"status": "pending", "actor_id": auth.user["_id"], "at": now, "note": reason}], "created_at": now, "updated_at": now}
    try:
        doc["_id"] = (await db.privileged_requests.insert_one(doc)).inserted_id
    except DuplicateKeyError:
        raise ApiError(409, "request_pending", "A request for this account is already waiting for approval.") from None
    label = invite["email"] if invite else target["email"]
    await audit.record(db, "staff.privileged_requested", request=request, actor=auth.user, target_type="user",
                       target_id=target["_id"] if target else None, kind=kind, account=label, privileged_request=str(doc["_id"]), reason=reason)
    verb = f"invite {label} as" if invite else f"make {label}"
    await notify_staff(db, await _super_admins(db), exclude=auth.user["_id"], kind="staff.privileged_requested", level="action",
                       title="Super administrator approval needed",
                       body=f"{auth.user['full_name']} asks to {verb} a super administrator. A second super administrator has to approve it.",
                       link="/admin/staff/privileged")
    return doc


async def _privileged_view(db: AsyncDatabase, r: dict[str, Any]) -> dict[str, Any]:
    target = await db.users.find_one({"_id": r["target_user_id"]}, {"email": 1, "full_name": 1, "role": 1}) if r.get("target_user_id") else None
    names = await _names(db, {r["requested_by"], r.get("decided_by")})
    expired = r["status"] == "pending" and r["expires_at"].replace(tzinfo=UTC) < datetime.now(UTC)
    return {"id": str(r["_id"]), "kind": r["kind"], "status": "expired" if expired else r["status"], "role": r["role"],
            "account": (r.get("invite") or {}).get("email") or (target or {}).get("email"),
            "full_name": (r.get("invite") or {}).get("full_name") or (target or {}).get("full_name"),
            "current_role": (target or {}).get("role"), "target_user_id": str(r["target_user_id"]) if r.get("target_user_id") else None,
            "reason": r.get("reason"), "requested_by": names.get(r["requested_by"]), "requested_by_id": str(r["requested_by"]),
            "requested_at": accounts.iso(r["requested_at"]), "expires_at": accounts.iso(r["expires_at"]),
            "decided_by": names.get(r.get("decided_by")), "decided_at": accounts.iso(r.get("decided_at")), "decision_note": r.get("decision_note")}


@router.get("/privileged-requests")
async def list_privileged(db: DbDep, auth: ManageStaff,
                          status: Annotated[str | None, Query(pattern="^(pending|approved|rejected|cancelled|failed)$")] = None) -> dict:
    query = {"status": status} if status else {}
    rows = [r async for r in db.privileged_requests.find(query).sort("created_at", -1).limit(200)]
    return {"items": [await _privileged_view(db, r) for r in rows], "can_decide": auth.user["role"] == Role.SUPER_ADMIN.value,
            "me": str(auth.user["_id"])}


async def _approve_elevation(db: AsyncDatabase, request: Request, approver: Auth, target: dict[str, Any], r: dict[str, Any]) -> dict[str, Any]:
    """Apply an approved elevation, checked again now (the approver may not elevate themselves)."""
    if target["_id"] == approver.user["_id"]:
        await _deny(db, request, approver, target, "staff.role_changed", 409, "self_change", "You cannot approve your own elevation.")
    if target["role"] == Role.SUPER_ADMIN.value:
        raise ApiError(409, "invalid_transition", "This account is already a super administrator.")
    return await _change_role(db, request, approver, target, Role.SUPER_ADMIN.value, r.get("reason"), approved_by=approver.user,
                              privileged_request=r["_id"])


@router.post("/privileged-requests/{request_id}/decision")
async def decide_privileged(request_id: str, body: PrivilegedDecisionIn, request: Request, db: DbDep, settings: SettingsDep,
                            auth: ManageStaff) -> dict:
    r = await db.privileged_requests.find_one({"_id": accounts.parse_id(request_id)})
    if r is None:
        raise ApiError(404, "not_found", "Request not found.")
    if auth.user["role"] != Role.SUPER_ADMIN.value:
        await _deny(db, request, auth, None, "staff.privileged_decision", 403, "forbidden", "Only a super administrator can decide this request.")
    if r["requested_by"] == auth.user["_id"]:
        await _deny(db, request, auth, None, "staff.privileged_decision", 403, "four_eyes",
                    "You made this request, so another super administrator has to decide it.")
    now = datetime.now(UTC)
    if r["status"] != "pending":
        raise ApiError(409, "invalid_transition", "This request has already been decided.")
    if r["expires_at"].replace(tzinfo=UTC) < now:
        await db.privileged_requests.update_one({"_id": r["_id"], "status": "pending"}, {"$set": {"status": "cancelled", "updated_at": now},
                                                "$push": {"history": {"status": "cancelled", "actor_id": None, "at": now, "note": "Expired."}}})
        raise ApiError(409, "request_expired", "This request has expired. Ask for it again.")
    to = "approved" if body.decision == "approve" else "rejected"
    claimed = await db.privileged_requests.find_one_and_update(
        {"_id": r["_id"], "status": "pending", "requested_by": {"$ne": auth.user["_id"]}},
        {"$set": {"status": to, "decided_by": auth.user["_id"], "decided_at": now, "decision_note": body.note, "updated_at": now},
         "$push": {"history": {"status": to, "actor_id": auth.user["_id"], "at": now, "note": body.note}}})
    if claimed is None:
        raise ApiError(409, "invalid_transition", "This request has already been decided.")
    result: dict[str, Any] = {}
    if to == "approved":
        try:
            requester = await db.users.find_one({"_id": r["requested_by"]})
            if requester is None or requester["status"] != "active":
                raise ApiError(409, "requester_inactive", "The person who asked for this is no longer active. Reject the request.")
            meta = {"approved_by": str(auth.user["_id"]), "privileged_request": str(r["_id"])}
            if r["kind"] == "invite":
                if await db.users.find_one({"email": r["invite"]["email"]}, {"_id": 1}):
                    raise ApiError(409, "email_taken", "An account with this email address already exists.")
                user = await _create_invited(db, request, settings, requester, {**r["invite"], "role": Role.SUPER_ADMIN.value},
                                             await resolve_permissions(db, Role.SUPER_ADMIN.value), **meta)
            else:
                user = await _approve_elevation(db, request, auth, await _staff_or_404(db, str(r["target_user_id"])), r)
            result["user"] = staff_view(user)
        except Exception as exc:
            failed_at = datetime.now(UTC)
            await db.privileged_requests.update_one({"_id": r["_id"], "status": "approved"},
                                                    {"$set": {"status": "failed", "updated_at": failed_at},
                                                     "$push": {"history": {"status": "failed", "actor_id": auth.user["_id"], "at": failed_at,
                                                                           "note": getattr(exc, "message", None) or "The change could not be made."}}})
            raise
    target_id = r.get("target_user_id") or (ObjectId(result["user"]["id"]) if result.get("user") else None)
    await audit.record(db, f"staff.privileged_{to}", request=request, actor=auth.user, target_type="user", target_id=target_id,
                       kind=r["kind"], privileged_request=str(r["_id"]), requested_by=str(r["requested_by"]), reason=body.note)
    view = await _privileged_view(db, await db.privileged_requests.find_one({"_id": r["_id"]}))
    await notify_staff(db, [r["requested_by"], *await _super_admins(db)], exclude=auth.user["_id"], kind=f"staff.privileged_{to}", level="info",
                       title=f"Super administrator request {to}", body=f"{auth.user['full_name']} {to} the request for {view['account']}.",
                       link="/admin/staff/privileged")
    return {"request": view, **result}


@router.post("/privileged-requests/{request_id}/cancel")
async def cancel_privileged(request_id: str, request: Request, db: DbDep, auth: ManageStaff) -> dict:
    now = datetime.now(UTC)
    r = await db.privileged_requests.find_one_and_update(
        {"_id": accounts.parse_id(request_id), "status": "pending", "requested_by": auth.user["_id"]},
        {"$set": {"status": "cancelled", "updated_at": now},
         "$push": {"history": {"status": "cancelled", "actor_id": auth.user["_id"], "at": now, "note": None}}})
    if r is None:
        raise ApiError(409, "invalid_transition", "Only your own pending request can be cancelled.")
    await audit.record(db, "staff.privileged_cancelled", request=request, actor=auth.user, target_type="user", target_id=r.get("target_user_id"),
                       privileged_request=str(r["_id"]))
    return {"request": await _privileged_view(db, await db.privileged_requests.find_one({"_id": r["_id"]}))}


# ---------------------------------------------------------------- P7: access review

STALE_LOGIN_DAYS = 90


async def _review_rows(db: AsyncDatabase) -> list[dict[str, Any]]:
    now = datetime.now(UTC)
    rows = []
    async for u in db.users.find({"role": {"$in": [r.value for r in STAFF_ROLES]}}).sort([("role", 1), ("full_name", 1)]):
        last = u.get("last_login_at")
        flags = []
        if u["status"] == "active" and not mfa.enabled(u):
            flags.append("Two-step sign-in not set up")
        if u["status"] == "active" and (last is None or (now - last.replace(tzinfo=UTC)).days >= STALE_LOGIN_DAYS):
            flags.append(f"No sign-in for {STALE_LOGIN_DAYS} days or more")
        if invitation_status(u) == "expired":
            flags.append("Invitation expired")
        rows.append({"id": str(u["_id"]), "full_name": u["full_name"], "email": u["email"], "role": u["role"], "status": u["status"],
                     "department": u.get("department"), "mfa_enabled": mfa.enabled(u), "last_login_at": accounts.iso(last),
                     "privileged": u["role"] == Role.SUPER_ADMIN.value, "permissions": len(await resolve_permissions(db, u["role"])),
                     "created_at": accounts.iso(u.get("created_at")), "flags": flags})
    return rows


def _csv_cell(v: Any) -> Any:
    # Spreadsheet formula injection: text cells never start with = + - @.
    return ("'" + v) if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v


@router.get("/access-review")
async def access_review(db: DbDep, auth: ManageStaff, format: Annotated[str | None, Query(pattern="^csv$")] = None) -> Any:
    rows = await _review_rows(db)
    if format == "csv":
        import csv
        import io

        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["Name", "Email", "Role", "Status", "Department", "Two-step sign-in", "Last sign-in", "Permissions", "Flags"])
        for x in rows:
            w.writerow([_csv_cell(v) for v in (x["full_name"], x["email"], x["role"], x["status"], x["department"] or "",
                                                "yes" if x["mfa_enabled"] else "no", x["last_login_at"] or "never", x["permissions"],
                                                "; ".join(x["flags"]))])
        return Response(out.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="staff-access-review-{datetime.now(UTC).date()}.csv"'})
    last = await db.access_reviews.find_one({}, sort=[("created_at", -1)])
    names = await _names(db, {last["reviewed_by"]}) if last else {}
    return {"items": rows, "summary": {"staff": len(rows), "super_admins": sum(1 for x in rows if x["privileged"] and x["status"] == "active"),
                                       "flagged": sum(1 for x in rows if x["flags"])},
            "last_review": {"at": accounts.iso(last["created_at"]), "by": names.get(last["reviewed_by"]), "note": last["note"],
                            "flagged": last["flagged"]} if last else None,
            "review_days": STALE_LOGIN_DAYS}


@router.post("/access-review", status_code=201)
async def record_access_review(body: AccessReviewIn, request: Request, db: DbDep, auth: ManageStaff) -> dict:
    """Record that the staff access list was reviewed (who, when, what was flagged). Changes themselves are made one by
    one with the usual role and status actions."""
    rows = await _review_rows(db)
    now = datetime.now(UTC)
    doc = {"reviewed_by": auth.user["_id"], "note": body.note, "staff": len(rows), "flagged": sum(1 for x in rows if x["flags"]),
           "snapshot": [{"id": x["id"], "role": x["role"], "status": x["status"], "flags": x["flags"]} for x in rows], "created_at": now}
    doc["_id"] = (await db.access_reviews.insert_one(doc)).inserted_id
    await audit.record(db, "staff.access_reviewed", request=request, actor=auth.user, target_type=None, target_id=None,
                       staff=doc["staff"], flagged=doc["flagged"], review=str(doc["_id"]), note=body.note)
    return {"review": {"id": str(doc["_id"]), "at": accounts.iso(now), "staff": doc["staff"], "flagged": doc["flagged"]}}


@router.get("/{user_id}")
async def get_staff(user_id: str, db: DbDep, auth: ManageStaff) -> dict:
    user = await _staff_or_404(db, user_id)
    events = [e async for e in db.audit_logs.find({"$or": [{"actor.id": user["_id"]}, {"target.type": "user", "target.id": user["_id"]}]})
              .sort("created_at", -1).limit(50)]
    names = await _names(db, {(user.get("invitation") or {}).get("invited_by")} | {(e.get("actor") or {}).get("id") for e in events})
    activity = [{"id": str(e["_id"]), "action": e["action"], "module": e.get("module") or audit.module_of(e["action"]),
                 "outcome": audit.outcome_of(e), "actor": names.get((e.get("actor") or {}).get("id")) or (e.get("actor") or {}).get("name"),
                 "by_this_user": (e.get("actor") or {}).get("id") == user["_id"], "created_at": accounts.iso(e["created_at"])} for e in events]
    user_perms = await resolve_permissions(db, user["role"])
    return {"user": {**staff_view(user, names), "permissions": _permissions(user_perms), "is_self": user["_id"] == auth.user["_id"]},
            "activity": activity}


# ---------------------------------------------------------------- invite

@router.post("", status_code=201)
async def invite_staff(body: StaffCreateIn, request: Request, db: DbDep, settings: SettingsDep, auth: ManageStaff) -> dict:
    await ratelimit.enforce(db, "staff-invite", str(auth.user["_id"]), limit=30, window_seconds=3600)
    if await db.users.find_one({"email": body.email}, {"_id": 1}):
        raise ApiError(409, "email_taken", "An account with this email address already exists.")
    role_perms = await resolve_permissions(db, body.role)
    if not role_perms <= auth.permissions:
        await _deny(db, request, auth, None, "staff.invited", 403, "escalation", "You cannot grant permissions you do not have.")
    if body.role == Role.SUPER_ADMIN:
        # P7: a new super administrator needs a second super administrator's approval before the account exists.
        req = await _request_privileged(db, request, auth, "invite", reason=None,
                                        invite={"email": body.email, "full_name": body.full_name, "phone": body.phone,
                                                "department": body.department})
        return JSONResponse(status_code=202, content={"approval_required": True, "request": await _privileged_view(db, req)})
    user = await _create_invited(db, request, settings, auth.user, body.model_dump(), role_perms)
    return {"user": staff_view(user, {auth.user["_id"]: auth.user["full_name"]})}


async def _create_invited(db: AsyncDatabase, request: Request, settings, inviter: dict[str, Any], body: dict[str, Any],
                          role_perms: frozenset[Permission], **meta: Any) -> dict[str, Any]:
    now = datetime.now(UTC)
    user = {
        "email": body["email"],
        # Unusable random password, never shown or sent: the invitee chooses their own when accepting.
        "password_hash": hash_password(secrets.token_urlsafe(32)),
        "full_name": body["full_name"],
        "phone": body.get("phone"),
        "department": body.get("department"),
        "role": body["role"],
        "status": "invited",
        "email_verified": False,
        "email_verified_at": None,
        "organization_id": None,
        "last_login_at": None,
        "password_changed_at": None,
        "created_by": inviter["_id"],
        "invitation": {"status": "pending", "invited_by": inviter["_id"], "invited_at": now,
                       "expires_at": now + timedelta(hours=settings.staff_invite_hours), "sent_count": 1, "last_sent_at": now,
                       "accepted_at": None, "revoked_at": None, "revoked_by": None},
        "created_at": now,
        "updated_at": now,
    }
    user["_id"] = (await db.users.insert_one(user)).inserted_id
    try:
        await audit.record(db, "staff.invited", request=request, actor=inviter, target_type="user", target_id=user["_id"],
                           after={"role": body["role"], "department": body.get("department"), "permissions": _permissions(role_perms)}, **meta)
    except audit.AuditWriteError:
        await db.users.delete_one({"_id": user["_id"], "status": "invited"})
        raise
    await accounts.send_staff_invitation(db, settings, user)
    return user


@router.post("/{user_id}/invitation/resend")
async def resend_invitation(user_id: str, request: Request, db: DbDep, settings: SettingsDep, auth: ManageStaff) -> dict:
    user = await _staff_or_404(db, user_id)
    if user["status"] != "invited" or not user.get("invitation") or user["invitation"]["status"] == "accepted":
        raise ApiError(409, "no_open_invitation", "This person has already accepted their invitation.")
    if not await resolve_permissions(db, user["role"]) <= auth.permissions:
        await _deny(db, request, auth, user, "staff.invitation_resent", 403, "forbidden", "You cannot manage this account.")
    await ratelimit.enforce(db, "staff-invite-resend", str(user["_id"]), limit=5, window_seconds=3600)
    now = datetime.now(UTC)
    inv = user["invitation"]
    new_inv = {**inv, "status": "pending", "expires_at": now + timedelta(hours=settings.staff_invite_hours),
               "sent_count": inv.get("sent_count", 1) + 1, "last_sent_at": now, "revoked_at": None, "revoked_by": None}
    updated = await _apply(db, request, auth, user, {"invitation": new_inv}, "staff.invitation_resent",
                           before={"invitation": invitation_status(user, now)}, after={"invitation": "pending"})
    await accounts.send_staff_invitation(db, settings, updated)  # a new link; the previous one stops working
    return {"user": staff_view(updated)}


@router.post("/{user_id}/invitation/revoke")
async def revoke_invitation(user_id: str, body: InvitationRevokeIn, request: Request, db: DbDep, auth: ManageStaff) -> dict:
    user = await _staff_or_404(db, user_id)
    if user["status"] != "invited" or not user.get("invitation") or user["invitation"]["status"] != "pending":
        raise ApiError(409, "no_open_invitation", "There is no open invitation to revoke.")
    if not await resolve_permissions(db, user["role"]) <= auth.permissions:
        await _deny(db, request, auth, user, "staff.invitation_revoked", 403, "forbidden", "You cannot manage this account.")
    now = datetime.now(UTC)
    new_inv = {**user["invitation"], "status": "revoked", "revoked_at": now, "revoked_by": auth.user["_id"]}
    updated = await _apply(db, request, auth, user, {"invitation": new_inv}, "staff.invitation_revoked",
                           before={"invitation": invitation_status(user, now)}, after={"invitation": "revoked"}, reason=body.reason)
    await db.auth_tokens.delete_many({"user_id": user["_id"], "purpose": TokenPurpose.STAFF_INVITE.value, "used_at": None})
    return {"user": staff_view(updated)}


# ---------------------------------------------------------------- profile, role, status

@router.patch("/{user_id}")
async def update_staff(user_id: str, body: StaffUpdateIn, request: Request, db: DbDep, auth: ManageStaff) -> dict:
    user = await _staff_or_404(db, user_id)
    given = body.model_fields_set
    changes = {k: getattr(body, k) for k in DETAIL_FIELDS
               if k in given and not (k == "full_name" and getattr(body, k) is None) and getattr(body, k) != user.get(k)}
    if changes:
        if user["_id"] != auth.user["_id"] and not await resolve_permissions(db, user["role"]) <= auth.permissions:
            await _deny(db, request, auth, user, "staff.updated", 403, "forbidden", "You cannot manage this account.")
        user = await _apply(db, request, auth, user, changes, "staff.updated",
                            before={k: user.get(k) for k in changes}, after=changes)
    if body.role is not None and body.role != user["role"]:
        try:
            user = await _change_role(db, request, auth, user, body.role, None)
        except ElevationRequested as pending:
            return JSONResponse(status_code=202, content={"approval_required": True, "request": await _privileged_view(db, pending.req),
                                                          "user": staff_view(user)})
    if body.status is not None and body.status != user["status"]:
        user = await _change_status(db, request, auth, user, body.status, None)
    return {"user": staff_view(user)}


@router.post("/{user_id}/role")
async def change_role(user_id: str, body: StaffRoleIn, request: Request, db: DbDep, auth: ManageStaff) -> dict:
    target = await _staff_or_404(db, user_id)
    try:
        user = await _change_role(db, request, auth, target, body.role, body.reason)
    except ElevationRequested as pending:
        return JSONResponse(status_code=202, content={"approval_required": True, "request": await _privileged_view(db, pending.req),
                                                      "user": staff_view(target)})
    return {"user": staff_view(user)}


@router.post("/{user_id}/status")
async def change_status(user_id: str, body: StaffStatusIn, request: Request, db: DbDep, auth: ManageStaff) -> dict:
    user = await _change_status(db, request, auth, await _staff_or_404(db, user_id), body.status, body.reason)
    return {"user": staff_view(user)}


@router.post("/{user_id}/mfa/reset")
async def reset_staff_mfa(user_id: str, body: NoteIn, request: Request, db: DbDep, auth: ManageStaff) -> dict:
    """For a staff member who lost their phone and recovery codes. They set it up again at their next sign-in."""
    user = await _staff_or_404(db, user_id)
    if user["_id"] == auth.user["_id"]:
        raise ApiError(409, "self_change", "Another super administrator has to reset your two-step sign-in.")
    await mfa.disable(db, user["_id"])
    await sessions.revoke_all(db, [user["_id"]])
    await audit.record(db, "staff.mfa_reset", request=request, actor=auth.user, target_type="user", target_id=user["_id"], reason=body.note)
    return {"user": staff_view(await db.users.find_one({"_id": user["_id"]}))}
