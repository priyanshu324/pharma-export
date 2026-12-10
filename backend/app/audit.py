"""Append-only audit trail. There is no API to edit or delete audit records.

Each entry names the actor (id, role and name at the time), the action, its business module, the outcome
(success, failure or denied), the related record, the request id (the X-Request-ID of the request that
caused it), the client IP and user agent, and a UTC timestamp. Changes carry the record's state before and
after where relevant, and the reason given.

Sensitive values never enter the trail: values under keys that look like passwords, tokens, secrets,
cookies, one-time codes or hashes are replaced with "[redacted]" before the record is written.

Integrity: the collection is append-only through the application (no update or delete code paths), but it
is an ordinary MongoDB collection, not a cryptographically tamper-proof log; database administrators can
still change it. If an audit record cannot be written, `record` raises `AuditWriteError` (HTTP 503) instead
of letting the request report success; operations that must not happen unaudited (staff accounts) undo
their change when that happens.
"""

import logging
import re
from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from fastapi import Request
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError, PyMongoError

from .errors import ApiError
from .net import client_ip

log = logging.getLogger("app.audit")

REDACTED = "[redacted]"
_SENSITIVE_KEY = re.compile(
    r"pass(word|phrase|wd)?|secret|token|cookie|authorization|csrf|otp|totp|recovery|api[_-]?key|credential|hash|private[_-]?key",
    re.IGNORECASE,
)

# Action prefix -> business module (used to file and filter events, including older records without a module).
MODULES: dict[str, tuple[str, ...]] = {
    "authentication": ("auth", "access"),
    "staff": ("staff",),
    "buyers": ("buyer",),
    "enquiries": ("enquiry",),
    "products_inventory": ("product", "catalogue_term", "manufacturer", "batch", "stock", "warehouse", "location"),
    "commercial": ("rfq", "quotation", "order", "payment", "shipment", "refund"),
    "compliance": ("country_profile", "eligibility", "shelf_life"),
    "documents": ("document", "export_document"),
    "audit": ("audit",),
}
_PREFIX_MODULE = {prefix: module for module, prefixes in MODULES.items() for prefix in prefixes}
_FAILURE_SUFFIXES = ("_failed", ".failed", ".rejected_spam")


class AuditWriteError(ApiError):
    def __init__(self) -> None:
        super().__init__(503, "audit_unavailable",
                         "This action could not be recorded in the audit trail, so it was not completed. Please try again shortly.")


def module_of(action: str) -> str:
    return _PREFIX_MODULE.get(action.split(".", 1)[0], "other")


def outcome_of(record_: dict[str, Any]) -> str:
    """Stored outcome, or the outcome implied by the action name for records written before outcomes existed."""
    if record_.get("outcome"):
        return record_["outcome"]
    return "failure" if record_["action"].endswith(_FAILURE_SUFFIXES) else "success"


def redact(value: Any, key: str | None = None) -> Any:
    """Copy of `value` with sensitive strings replaced. Numbers and booleans under such keys (counts, flags) stay."""
    if key is not None and _SENSITIVE_KEY.search(key) and isinstance(value, (str, bytes, dict, list, tuple)):
        return REDACTED
    if isinstance(value, dict):
        return {k: redact(v, str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    if isinstance(value, bytes):
        return REDACTED
    return value


def build_event(
    action: str,
    *,
    request: Request | None = None,
    actor: dict[str, Any] | None = None,
    target_type: str | None = None,
    target_id: ObjectId | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    reason: str | None = None,
    outcome: str | None = None,
    **metadata: Any,
) -> dict[str, Any]:
    """The audit event for an action, with its `_id` assigned now. Covered business actions (app/audited.py) build
    the event before their change, so the id is stable: it is kept with the change and reused by any recovery."""
    return {
        "_id": ObjectId(),
        "action": action,
        "module": module_of(action),
        "outcome": outcome or ("failure" if action.endswith(_FAILURE_SUFFIXES) else "success"),
        "actor": {"id": actor["_id"], "role": actor["role"], "name": actor.get("full_name")} if actor else None,
        "target": {"type": target_type, "id": target_id} if target_type else None,
        "request_id": getattr(request.state, "request_id", None) if request else None,
        "ip": client_ip(request) if request else None,
        "user_agent": (request.headers.get("user-agent") or "")[:300] if request else None,
        "metadata": redact(metadata),
        "before": redact(before) if before is not None else None,
        "after": redact(after) if after is not None else None,
        "reason": reason[:2000] if reason else None,
        "created_at": datetime.now(UTC),
    }


async def insert_event(db: AsyncDatabase, doc: dict[str, Any]) -> ObjectId:
    """Store a built event. Idempotent: the `_id` is fixed, so a repeated insert (a retry, or a recovery after a lost
    acknowledgement) never creates a second record."""
    for attempt in (1, 2):
        try:
            await db.audit_logs.insert_one(doc)
            return doc["_id"]
        except DuplicateKeyError:
            return doc["_id"]  # already stored (an earlier attempt or a recovery wrote it)
        except PyMongoError:
            log.critical("audit write failed (attempt %s) action=%s request_id=%s", attempt, doc["action"], doc["request_id"], exc_info=True)
    raise AuditWriteError()


async def record(
    db: AsyncDatabase,
    action: str,
    *,
    request: Request | None = None,
    actor: dict[str, Any] | None = None,
    target_type: str | None = None,
    target_id: ObjectId | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    reason: str | None = None,
    outcome: str | None = None,
    **metadata: Any,
) -> ObjectId:
    return await insert_event(db, build_event(action, request=request, actor=actor, target_type=target_type, target_id=target_id,
                                              before=before, after=after, reason=reason, outcome=outcome, **metadata))


def jsonable(value: Any) -> Any:
    """Audit snapshots as JSON: ids and dates become strings."""
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat() if value.tzinfo else value.replace(tzinfo=UTC).isoformat()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)
