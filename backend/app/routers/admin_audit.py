"""Staff: the audit log (read-only).

Requires `audit:view` (compliance administrators and super administrators). There are deliberately no
endpoints that create, edit or delete audit records: they are written only by `app.audit.record` as a
side effect of the actions they describe. Exports are themselves audited and rate limited.
"""

import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any

from bson import ObjectId
from fastapi import APIRouter, Depends, Query, Request, Response
from pymongo.asynchronous.database import AsyncDatabase

from .. import accounts, audit, ratelimit
from ..deps import Auth, DbDep, csrf_protect, require_permission
from ..domain import AUDIT_OUTCOMES
from ..errors import ApiError
from ..exports import csv_response
from ..security.rbac import Permission, Role

router = APIRouter(
    prefix="/api/admin/audit-logs",
    tags=["admin-audit"],
    dependencies=[Depends(csrf_protect), Depends(require_permission(Permission.ADMIN_ACCESS, Permission.AUDIT_VIEW))],
)
ViewAudit = Annotated[Auth, Depends(require_permission(Permission.AUDIT_VIEW))]

# P8: the system check (app/monitoring.py) for the people who receive its alerts. Read-only.
system_router = APIRouter(
    prefix="/api/admin/system",
    tags=["admin-audit"],
    dependencies=[Depends(csrf_protect), Depends(require_permission(Permission.ADMIN_ACCESS, Permission.AUDIT_VIEW))],
)


@system_router.get("/status")
async def system_status(request: Request, db: DbDep) -> dict:
    from .. import monitoring

    return await monitoring.snapshot(db, request.app.state.settings)

EXPORT_LIMIT = 5000
_FAILURE_ACTION = re.compile(r"(_failed|\.failed|\.rejected_spam)$")
# Collections whose records carry a human reference (RFQ-2026-00001, SO-..., ENQ-...), searchable from the log.
REFERENCED = {"rfq": "rfqs", "quotation": "quotations", "order": "orders", "payment": "payments", "shipment": "shipments",
              "enquiry": "enquiries"}
LABELS: dict[str, tuple[str, str]] = {
    "user": ("users", "full_name"), "organization": ("organizations", "legal_name"), "product": ("products", "name"),
    "manufacturer": ("manufacturers", "name"), "batch": ("batches", "batch_number"), "warehouse": ("warehouses", "name"),
    "document": ("controlled_documents", "title"), **{k: (v, "reference") for k, v in REFERENCED.items()},
}


class Filters:
    def __init__(
        self,
        date_from: Annotated[date | None, Query(alias="from")] = None,
        date_to: Annotated[date | None, Query(alias="to")] = None,
        actor: Annotated[str | None, Query(pattern=r"^[0-9a-f]{24}$")] = None,
        role: Annotated[str | None, Query(max_length=40, pattern=r"^[a-z_]+$")] = None,
        module: Annotated[str | None, Query(max_length=40, pattern=r"^[a-z_]+$")] = None,
        action: Annotated[str | None, Query(max_length=80, pattern=r"^[a-z_.]+$")] = None,
        outcome: Annotated[str | None, Query(max_length=20)] = None,
        q: Annotated[str | None, Query(max_length=100)] = None,
        target_type: Annotated[str | None, Query(max_length=40, pattern=r"^[a-z_]+$")] = None,
        target_id: Annotated[str | None, Query(pattern=r"^[0-9a-f]{24}$")] = None,
    ) -> None:
        if role and role not in {r.value for r in Role}:
            raise ApiError(422, "validation_error", "Unknown role.")
        if module and module not in audit.MODULES and module != "other":
            raise ApiError(422, "validation_error", "Unknown module.")
        if outcome and outcome not in AUDIT_OUTCOMES:
            raise ApiError(422, "validation_error", "Unknown outcome.")
        if date_from and date_to and date_to < date_from:
            raise ApiError(422, "validation_error", "The end date is before the start date.", fields={"to": "Choose a later date."})
        self.date_from, self.date_to, self.actor, self.role, self.module = date_from, date_to, actor, role, module
        self.action, self.outcome, self.q, self.target_type, self.target_id = action, outcome, q, target_type, target_id

    def summary(self) -> dict[str, Any]:
        return {k: str(v) for k, v in vars(self).items() if v}

    async def query(self, db: AsyncDatabase) -> dict[str, Any]:
        parts: list[dict[str, Any]] = []
        if self.date_from or self.date_to:
            span: dict[str, Any] = {}
            if self.date_from:
                span["$gte"] = datetime.combine(self.date_from, time.min, UTC)
            if self.date_to:
                span["$lt"] = datetime.combine(self.date_to + timedelta(days=1), time.min, UTC)  # the end date is inclusive
            parts.append({"created_at": span})
        if self.actor:
            parts.append({"actor.id": ObjectId(self.actor)})
        if self.role:
            parts.append({"actor.role": self.role})
        if self.module:
            # By action prefix, so records written before modules were stored are found too.
            prefixes = audit.MODULES.get(self.module)
            if prefixes:
                parts.append({"action": {"$regex": f"^({'|'.join(map(re.escape, prefixes))})\\."}})
            else:
                known = [p for ps in audit.MODULES.values() for p in ps]
                parts.append({"action": {"$not": re.compile(f"^({'|'.join(map(re.escape, known))})\\.")}})
        if self.action:
            exact = "." in self.action and not self.action.endswith(".")
            parts.append({"action": self.action} if exact else {"action": {"$regex": f"^{re.escape(self.action.rstrip('.'))}\\."}})
        if self.outcome == "denied":
            parts.append({"outcome": "denied"})
        elif self.outcome == "failure":
            parts.append({"$or": [{"outcome": "failure"}, {"outcome": {"$exists": False}, "action": {"$regex": _FAILURE_ACTION.pattern}}]})
        elif self.outcome == "success":
            parts.append({"$or": [{"outcome": "success"}, {"outcome": {"$exists": False}, "action": {"$not": _FAILURE_ACTION}}]})
        if self.target_type:
            parts.append({"target.type": self.target_type})
        if self.target_id:
            parts.append({"target.id": ObjectId(self.target_id)})
        if self.q and self.q.strip():
            parts.append(await _reference_query(db, self.q.strip()))
        return {"$and": parts} if parts else {}


async def _reference_query(db: AsyncDatabase, text: str) -> dict[str, Any]:
    """Event id, record id, request id, email or a business reference such as SO-2026-00001 or ENQ-2026-00004."""
    if re.fullmatch(r"[0-9a-f]{24}", text):
        oid = ObjectId(text)
        return {"$or": [{"_id": oid}, {"target.id": oid}, {"actor.id": oid}]}
    options: list[dict[str, Any]] = [{"request_id": text}, {"metadata.reference": {"$regex": f"^{re.escape(text)}$", "$options": "i"}}]
    exact = {"$regex": f"^{re.escape(text)}$", "$options": "i"}
    for kind, collection in REFERENCED.items():
        ids = [d["_id"] async for d in db[collection].find({"reference": exact}, {"_id": 1}).limit(5)]
        if ids:
            options.append({"target.type": kind, "target.id": {"$in": ids}})
    if "@" in text:
        users = [u["_id"] async for u in db.users.find({"email": text.lower()}, {"_id": 1}).limit(1)]
        if users:
            options += [{"actor.id": users[0]}, {"target.type": "user", "target.id": users[0]}]
    return {"$or": options}


async def _names(db: AsyncDatabase, ids: set[Any]) -> dict[ObjectId, str]:
    ids = {i for i in ids if i is not None}
    return {u["_id"]: u["full_name"] async for u in db.users.find({"_id": {"$in": list(ids)}}, {"full_name": 1})} if ids else {}


def _row(r: dict[str, Any], names: dict[ObjectId, str]) -> dict[str, Any]:
    actor = r.get("actor") or None
    target = r.get("target") or None
    return {
        "id": str(r["_id"]),
        "created_at": accounts.iso(r["created_at"]),
        "action": r["action"],
        "module": r.get("module") or audit.module_of(r["action"]),
        "outcome": audit.outcome_of(r),
        "actor": {"id": str(actor["id"]) if actor.get("id") else None, "name": names.get(actor.get("id")) or actor.get("name"),
                  "role": actor.get("role")} if actor else None,
        "target": {"type": target["type"], "id": str(target["id"]) if target.get("id") else None} if target else None,
        "ip": r.get("ip"),
        "request_id": r.get("request_id"),
    }


@router.get("")
async def list_audit_events(
    db: DbDep, _: ViewAudit, filters: Annotated[Filters, Depends()],
    order: Annotated[str, Query(pattern=r"^(asc|desc)$")] = "desc",
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict:
    query = await filters.query(db)
    total = await db.audit_logs.count_documents(query)
    rows = [r async for r in db.audit_logs.find(query).sort([("created_at", 1 if order == "asc" else -1), ("_id", 1 if order == "asc" else -1)])
            .skip((page - 1) * page_size).limit(page_size)]
    names = await _names(db, {(r.get("actor") or {}).get("id") for r in rows})
    # Before/after, metadata and reason stay in list items, as the list endpoint has always returned them.
    items = [{**_row(r, names), "reason": r.get("reason"),
              "metadata": audit.jsonable(audit.redact(r.get("metadata") or {})),
              "before": audit.jsonable(audit.redact(r.get("before"))) if r.get("before") is not None else None,
              "after": audit.jsonable(audit.redact(r.get("after"))) if r.get("after") is not None else None} for r in rows]
    return {"items": items, "total": total, "page": page, "page_size": page_size,
            "modules": sorted(audit.MODULES) + ["other"], "outcomes": list(AUDIT_OUTCOMES)}


@router.get("/export")
async def export_audit_events(request: Request, db: DbDep, auth: ViewAudit, filters: Annotated[Filters, Depends()]) -> Response:
    """CSV of up to 5,000 matching events (newest first). The export itself is recorded in the audit log."""
    await ratelimit.enforce(db, "audit-export", str(auth.user["_id"]), limit=10, window_seconds=3600)
    query = await filters.query(db)
    rows = [r async for r in db.audit_logs.find(query).sort("created_at", -1).limit(EXPORT_LIMIT)]
    names = await _names(db, {(r.get("actor") or {}).get("id") for r in rows})
    header = ["event_id", "timestamp_utc", "actor", "actor_role", "action", "module", "outcome", "target_type", "target_id",
              "ip", "request_id", "reason"]
    lines = []
    for r in rows:
        v = _row(r, names)
        lines.append([v["id"], v["created_at"], (v["actor"] or {}).get("name"), (v["actor"] or {}).get("role"), v["action"], v["module"],
                      v["outcome"], (v["target"] or {}).get("type"), (v["target"] or {}).get("id"), v["ip"], v["request_id"], r.get("reason")])
    await audit.record(db, "audit.exported", request=request, actor=auth.user, rows=len(rows), filters=filters.summary())
    return csv_response("audit-log", header, lines)


@router.get("/{event_id}")
async def get_audit_event(event_id: str, db: DbDep, _: ViewAudit) -> dict:
    r = await db.audit_logs.find_one({"_id": ObjectId(event_id)}) if ObjectId.is_valid(event_id) else None
    if r is None:
        raise ApiError(404, "not_found", "Audit event not found.")
    names = await _names(db, {(r.get("actor") or {}).get("id")})
    target = r.get("target") or {}
    label = None
    if target.get("type") in LABELS and target.get("id"):
        collection, field = LABELS[target["type"]]
        found = await db[collection].find_one({"_id": target["id"]}, {field: 1})
        label = found.get(field) if found else None
    related = []
    if r.get("request_id"):
        related = [{"id": str(x["_id"]), "action": x["action"], "created_at": accounts.iso(x["created_at"])}
                   async for x in db.audit_logs.find({"request_id": r["request_id"], "_id": {"$ne": r["_id"]}}).sort("created_at", 1).limit(20)]
    return {"event": {
        **_row(r, names),
        "target_label": label,
        "user_agent": r.get("user_agent"),
        "metadata": audit.jsonable(audit.redact(r.get("metadata") or {})),
        "before": audit.jsonable(audit.redact(r.get("before"))) if r.get("before") is not None else None,
        "after": audit.jsonable(audit.redact(r.get("after"))) if r.get("after") is not None else None,
        "reason": r.get("reason"),
        "related": related,
    }}
