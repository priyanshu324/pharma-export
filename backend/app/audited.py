"""Business status changes that are never left without their audit event.

Covered actions: payment void, verification and rejection; quotation withdrawal; order step approval (sales,
inventory confirmation, compliance, finance, final) and rejection. A change may carry follow-ups (dependent actions such
as releasing stock or notifying the buyer, app/followups.py); they are stored together with the audit event and run
only once both are stored.
Each action builds its audit event first (`audit.build_event`), so the event has a stable, unique `_id` before anything
is written. Then:

* **Deployments with transactions** (replica set or sharded cluster, such as MongoDB Atlas): the conditional status
  change, the audit insert and the follow-ups run in one transaction. If the audit insert fails, nothing is saved (`503`).

* **Standalone MongoDB** (local development and tests): no transactions. The conditional status change and a
  `pending_audit` marker (the full audit event, the follow-ups, and what the change looked like) are saved in one
  single-document write, which MongoDB applies atomically. Then the audit event and the follow-ups are inserted and the
  marker is cleared.
  - Audit insert fails: the change is rolled back, but only if the record is still exactly as this change left it
    (same marker, same `updated_at`, same `version`). The response is `503 audit_unavailable`; nothing happened.
  - Rollback is impossible (the record changed meanwhile) or fails: the marker stays, an alert is logged and sent to
    audit viewers, and the response is `503 audit_pending`. Recovery later inserts the event with its fixed `_id`.
  - Follow-up insert or marker clear fails after the event was stored: the action succeeded; recovery stores the
    follow-ups (fixed ids) and clears the marker later.

Recovery (`recover_all`: at startup, `python -m app.cli recover-audits`, and inline before a covered action on a
record that still carries a marker) only ever inserts the audit event with the marker's id and the marker's follow-ups
(idempotent: a duplicate insert is a no-op) and removes that one marker. It never writes business fields, so it cannot overwrite a newer
business decision. Before anything it checks that the marker is well formed, the action is a covered one for that
collection, the event targets this record, the record's version is at least the version the change produced, and the
record's history contains the change's own entry (same status, same timestamp). Anything else keeps the marker and
raises an alert for a person to look at.

Follow-ups are run (`followups.run_due`) by the callers only after `apply` returns, that is, after the change and its
audit event are both stored, and again at startup, by maintenance and by the recovery command for any still due.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from bson import Decimal128
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError, PyMongoError

from . import audit, followups
from .errors import ApiError

log = logging.getLogger("app.audited")

# The actions each collection may carry in a marker. Recovery refuses anything else.
COVERED: dict[str, re.Pattern[str]] = {
    "payments": re.compile(r"^payment\.(voided|verified|rejected|refund_requested|refund_approved|refund_rejected|refund_cancelled|refund_paid)$"),
    "quotations": re.compile(r"^quotation\.(withdrawn|approved|accepted|rejected)$"),
    "orders": re.compile(r"^order\.(created|[a-z]+_approved|inventory_confirmed|rejected|in_fulfilment|cancelled|payment_schedule_amended)$"),
    # P6
    "organizations": re.compile(r"^buyer\.(approved|rejected|info_requested|suspended|reinstated|details_corrected)$"),
    "product_eligibility": re.compile(r"^eligibility\.(approved|restricted|rejected|information_required|under_review)$"),
    "controlled_documents": re.compile(r"^document\.(verified|rejected)$"),
    "shipments": re.compile(r"^shipment\.(preparing|ready_for_dispatch|dispatched|in_transit|delayed|delivered|cancelled)$"),
}
COVERED["shelf_life_rules"] = re.compile(r"^shelf_life\.(approved|rejected|retired)$")
# Where each collection keeps its status history (the change's own entry is looked up there by recovery).
HISTORY_FIELD = {"shipments": "events", "organizations": "verification.history"}
# Where a record keeps its status when not in `status`.
STATUS_FIELD = {"organizations": "verification.status"}
# Records without a status history: recovery checks that this field still carries the change's timestamp instead.
STAMP_FIELD = {"product_eligibility": "decided_at", "controlled_documents": "verification.at"}
NO_MARKER = {"pending_audit": {"$exists": False}}
_MISSING = object()


class AuditPendingError(ApiError):
    def __init__(self) -> None:
        super().__init__(503, "audit_pending",
                         "This change was saved, but its audit record could not be written yet. It is kept for automatic "
                         "recovery and administrators have been alerted. Do not repeat the action.")


class RecoveryBlockedError(ApiError):
    def __init__(self) -> None:
        super().__init__(503, "audit_recovery_pending",
                         "An earlier change to this record is still waiting for its audit record, so no further change can be "
                         "made yet. Administrators have been alerted; try again later.")


# ---------------------------------------------------------------- deployment capability

_transactions: dict[int, bool] = {}


async def supports_transactions(db: AsyncDatabase) -> bool:
    """True on a replica set or a sharded cluster (MongoDB Atlas); False on a standalone server. Cached per client."""
    key = id(db.client)
    if key not in _transactions:
        try:
            hello = await db.client.admin.command("hello")
        except PyMongoError:
            return False  # not cached: decide again on the next call
        _transactions[key] = bool(hello.get("setName") or hello.get("msg") == "isdbgrid")
    return _transactions[key]


class TopologyError(RuntimeError):
    """Production is connected to a standalone MongoDB server (P8: transactions are required in production)."""


async def ensure_production_topology(db: AsyncDatabase, environment: str) -> None:
    """Refuse to run in production without transactions (P8, M5). On standalone MongoDB every covered change still has
    its audit event (the pending_audit marker and recovery), but dispatch, stock and payment changes are then not atomic:
    a crash leaves work for recovery instead of rolling back. Development and tests keep both paths."""
    if environment != "production":
        return
    try:
        hello = await db.client.admin.command("hello")
    except PyMongoError as exc:
        raise TopologyError(f"Cannot read the MongoDB topology: {exc}") from exc
    if not (hello.get("setName") or hello.get("msg") == "isdbgrid"):
        raise TopologyError("Production needs a MongoDB replica set or sharded cluster (MongoDB Atlas): this server is "
                            "standalone, so multi-document transactions are unavailable. Refusing to start.")


# ---------------------------------------------------------------- the covered write


async def apply(db: AsyncDatabase, collection: str, *, query: dict[str, Any], update: dict[str, Any],
                event: dict[str, Any], follow_ups: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """Apply `update` to the one document matching `query`, together with its audit `event` and its `follow_ups`
    (specs from `followups.spec`, stored with fixed ids; the caller runs them once this returns).

    `query` must include `_id` and the state the action expects (status, and `version` where the record has one);
    `update` must set `updated_at` and may `$inc` the version and `$push` one history entry. Returns the updated
    document, or None when the record is no longer in the expected state (the caller answers 409)."""
    _check(collection, query, update, event)
    tasks = followups.build(event, collection, update["$set"]["updated_at"], follow_ups or [])
    for attempt in (1, 2):
        if await supports_transactions(db):
            doc = await _apply_in_transaction(db, collection, query, update, event, tasks)
        else:
            doc = await _apply_with_marker(db, collection, query, update, event, tasks)
        if doc is not None or attempt == 2:
            return doc
        # No match: if an earlier change on this record still waits for its audit event, recover it, then retry once.
        stuck = await db[collection].find_one({"_id": query["_id"], "pending_audit": {"$exists": True}})
        if stuck is None:
            return None
        if await recover_one(db, collection, stuck) != "recovered":
            raise RecoveryBlockedError()
    return None


def _check(collection: str, query: dict[str, Any], update: dict[str, Any], event: dict[str, Any]) -> None:
    if not COVERED[collection].match(event["action"]):
        raise ValueError(f"{event['action']} is not a covered action for {collection}")
    if "_id" not in query or "updated_at" not in update.get("$set", {}):
        raise ValueError("a covered change needs the record id and sets updated_at")
    if (event.get("target") or {}).get("id") != query["_id"]:
        raise ValueError("the audit event must target the changed record")
    if any(isinstance(v, dict) and "$each" in v for v in update.get("$push", {}).values()):
        raise ValueError("a covered change pushes single history entries")


async def _insert_audit(db: AsyncDatabase, event: dict[str, Any], session: Any = None) -> None:
    """The audit insert of a covered change (a separate function so tests can make it fail)."""
    if session is not None:
        await db.audit_logs.insert_one(event, session=session)
    else:
        await audit.insert_event(db, event)


async def _apply_in_transaction(db: AsyncDatabase, collection: str, query: dict[str, Any], update: dict[str, Any],
                                event: dict[str, Any], tasks: list[dict[str, Any]]) -> dict[str, Any] | None:
    async def body(session: Any) -> dict[str, Any] | None:
        doc = await db[collection].find_one_and_update({**query, **NO_MARKER}, update, session=session,
                                                       return_document=ReturnDocument.AFTER)
        if doc is not None:
            await _insert_audit(db, event, session)
            await _store_followups(db, tasks, session)
        return doc

    try:
        async with db.client.start_session() as session:
            return await session.with_transaction(body)
    except ApiError:
        log.critical("audited change aborted in transaction action=%s target=%s", event["action"], event["target"]["id"])
        raise
    except DuplicateKeyError:  # the change itself broke a unique rule (nothing was stored); the caller decides what it means
        raise
    except PyMongoError:
        log.critical("audited change aborted: audit write failed in transaction action=%s target=%s",
                     event["action"], event["target"]["id"], exc_info=True)
        raise audit.AuditWriteError() from None


async def _apply_with_marker(db: AsyncDatabase, collection: str, query: dict[str, Any], update: dict[str, Any],
                             event: dict[str, Any], tasks: list[dict[str, Any]]) -> dict[str, Any] | None:
    now = update["$set"]["updated_at"]
    version_inc = update.get("$inc", {}).get("version", 0)
    marker: dict[str, Any] = {
        "id": event["_id"], "action": event["action"], "at": now, "status": update["$set"].get(STATUS_FIELD.get(collection, "status")),
        "version": (query["version"] + version_inc) if "version" in query else None, "event": event,
    }
    if tasks:
        marker["follow_ups"] = tasks
    coll = db[collection]
    before = await coll.find_one_and_update({**query, **NO_MARKER}, {**update, "$set": {**update["$set"], "pending_audit": marker}},
                                            return_document=ReturnDocument.BEFORE)
    if before is None:
        return None
    try:
        await _insert_audit(db, event)
    except audit.AuditWriteError:
        if await _rollback(db, collection, before, update, marker):
            raise
        await alert(db, collection, before["_id"], marker, "rollback was not possible after the audit write failed")
        raise AuditPendingError() from None
    # The change and its audit event are stored: the action succeeded. The follow-ups stay in the marker until they are
    # stored too; if that fails, the marker stays and recovery stores them (same ids) later.
    try:
        await _store_followups(db, tasks)
    except PyMongoError:
        log.error("follow-ups not stored yet; kept in the marker for recovery collection=%s id=%s", collection, before["_id"],
                  exc_info=True)
        await alert(db, collection, before["_id"], marker,
                    "the change and its audit record are stored, but its follow-ups are not yet (kept in the marker for recovery)")
        return await coll.find_one({"_id": before["_id"]})
    await _clear_marker(db, collection, before["_id"], marker["id"])
    return await coll.find_one({"_id": before["_id"]})


async def _store_followups(db: AsyncDatabase, tasks: list[dict[str, Any]], session: Any = None) -> None:
    """Store a change's follow-ups (a separate function so tests can make it fail)."""
    await followups.store(db, tasks, session)


async def _rollback(db: AsyncDatabase, collection: str, before: dict[str, Any], update: dict[str, Any], marker: dict[str, Any]) -> bool:
    """Undo this change, only if the record is exactly as this change left it. Returns False if it was not undone."""
    guard: dict[str, Any] = {"_id": before["_id"], "pending_audit.id": marker["id"], "updated_at": marker["at"]}
    if marker["version"] is not None:
        guard["version"] = marker["version"]
    restore: dict[str, Any] = {}
    unset: dict[str, str] = {"pending_audit": ""}
    for path in update["$set"]:
        value = _get(before, path)
        if value is _MISSING:
            unset[path] = ""
        else:
            restore[path] = value
    undo: dict[str, Any] = {"$unset": unset}
    if restore:
        undo["$set"] = restore
    if update.get("$inc"):
        # A counter this change created (absent before) is removed again, so the record is exactly as it was.
        incs = {k: v for k, v in update["$inc"].items() if _get(before, k) is not _MISSING}
        unset.update({k: "" for k in update["$inc"] if k not in incs})
        if incs:
            undo["$inc"] = {k: Decimal128(-v.to_decimal()) if isinstance(v, Decimal128) else -v for k, v in incs.items()}
    if update.get("$push"):
        undo["$pop"] = {k: 1 for k in update["$push"]}  # the entry this change appended is the last one
    try:
        result = await db[collection].update_one(guard, undo)
    except PyMongoError:
        log.critical("rollback failed collection=%s id=%s audit_id=%s", collection, before["_id"], marker["id"], exc_info=True)
        return False
    return result.modified_count == 1


async def _clear_marker(db: AsyncDatabase, collection: str, doc_id: Any, marker_id: Any) -> bool:
    try:
        result = await db[collection].update_one({"_id": doc_id, "pending_audit.id": marker_id}, {"$unset": {"pending_audit": ""}})
    except PyMongoError:
        log.error("audit stored but its pending marker was not cleared; recovery will clear it collection=%s id=%s audit_id=%s",
                  collection, doc_id, marker_id, exc_info=True)
        return False
    return result.modified_count == 1


def _get(doc: dict[str, Any], path: str) -> Any:
    node: Any = doc
    for key in path.split("."):
        if isinstance(node, list) and key.isdigit() and int(key) < len(node):
            node = node[int(key)]  # an array element, as in `lines.0.allocations`
        elif isinstance(node, dict) and key in node:
            node = node[key]
        else:
            return _MISSING
    return node


# ---------------------------------------------------------------- alerts


async def alert(db: AsyncDatabase, collection: str, doc_id: Any, marker: dict[str, Any] | None, problem: str) -> None:
    """Actionable alert: a critical log line and an in-app notice to everyone who can read the audit log. Best effort:
    the alert itself must never make things worse."""
    action = (marker or {}).get("action")
    audit_id = (marker or {}).get("id")
    log.critical("AUDIT PENDING: %s. collection=%s id=%s action=%s audit_id=%s. The pending_audit marker is kept. "
                 "Run `python -m app.cli recover-audits`; if it reports the record as invalid, compare the marker with the "
                 "record's history before clearing anything.", problem, collection, doc_id, action, audit_id)
    try:
        from .rfqs import notify_staff, staff_with  # local import: avoids an import cycle through the routers
        from .security.rbac import Permission

        await notify_staff(db, await staff_with(db, Permission.AUDIT_VIEW), kind="audit.pending", level="action",
                           title=f"Audit record pending for {action or 'a change'}",
                           body=f"{problem}. Record {collection}/{doc_id}, audit id {audit_id}. Run `python -m app.cli recover-audits`.",
                           link="/admin/audit-logs")
    except Exception:  # noqa: BLE001
        log.exception("could not send the audit-pending notice")


# ---------------------------------------------------------------- recovery


def _marker_problem(collection: str, doc: dict[str, Any]) -> str | None:
    m = doc.get("pending_audit")
    if not isinstance(m, dict) or not isinstance(m.get("event"), dict):
        return "the marker is malformed"
    event = m["event"]
    if not COVERED[collection].match(str(m.get("action"))) or event.get("action") != m.get("action"):
        return "the marker's action is not a covered action for this record"
    if event.get("_id") != m.get("id"):
        return "the marker's audit id does not match its event"
    if (event.get("target") or {}).get("id") != doc["_id"]:
        return "the marker's event targets another record"
    tasks = m.get("follow_ups", [])
    if not isinstance(tasks, list) or any(not isinstance(t, dict) or t.get("kind") not in followups.KINDS
                                          or (t.get("source") or {}).get("id") != doc["_id"]
                                          or (t.get("source") or {}).get("audit_id") != m.get("id") for t in tasks):
        return "the marker's follow-ups do not belong to this change"
    if m.get("version") is not None and (not isinstance(doc.get("version"), int) or doc["version"] < m["version"]):
        return "the record's version is older than the version the change produced"
    at = m.get("at")
    if collection in STAMP_FIELD:
        if _get(doc, STAMP_FIELD[collection]) != at:
            return "the record no longer carries this change's timestamp"
        return None
    history = _get(doc, HISTORY_FIELD.get(collection, "history"))
    if not any(h.get("status") == m.get("status") and h.get("at") == at for h in (history if isinstance(history, list) else [])):
        return "the record's history has no entry for this change"
    return None


async def create(db: AsyncDatabase, collection: str, document: dict[str, Any], *, event: dict[str, Any],
                 follow_ups: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Insert a new record together with its audit event and follow-ups (P6: order creation).

    The document needs a fixed `_id`, `status`, `updated_at`, `version` and a first history entry at `updated_at`. On a
    replica set the insert, the audit event and the follow-ups are one transaction. On standalone MongoDB the document is
    inserted carrying a `pending_audit` marker (one atomic write); then the event and follow-ups are stored and the marker
    removed. If the audit insert fails, the just-created record is removed again (only while it is exactly as inserted,
    nothing else has seen a successful answer) and the answer is 503: the creation did not happen."""
    if not COVERED[collection].match(event["action"]) or (event.get("target") or {}).get("id") != document.get("_id"):
        raise ValueError("a covered creation needs a covered action targeting the new record")
    now = document["updated_at"]
    tasks = followups.build(event, collection, now, follow_ups or [])
    if await supports_transactions(db):
        async def body(session: Any) -> None:
            await db[collection].insert_one(document, session=session)
            await _insert_audit(db, event, session)
            await _store_followups(db, tasks, session)
        try:
            async with db.client.start_session() as session:
                await session.with_transaction(body)
        except (ApiError, DuplicateKeyError):
            raise
        except PyMongoError:
            log.critical("audited creation aborted in transaction action=%s target=%s", event["action"], document["_id"], exc_info=True)
            raise audit.AuditWriteError() from None
        return document
    marker: dict[str, Any] = {"id": event["_id"], "action": event["action"], "at": now, "status": document.get("status"),
                              "version": document.get("version"), "event": event}
    if tasks:
        marker["follow_ups"] = tasks
    await db[collection].insert_one({**document, "pending_audit": marker})
    try:
        await _insert_audit(db, event)
    except audit.AuditWriteError:
        try:
            gone = await db[collection].delete_one({"_id": document["_id"], "pending_audit.id": marker["id"], "updated_at": now,
                                                    "version": document.get("version")})
        except PyMongoError:
            gone = None
        if gone is not None and gone.deleted_count == 1:
            raise
        await alert(db, collection, document["_id"], marker, "the new record could not be removed after the audit write failed")
        raise AuditPendingError() from None
    try:
        await _store_followups(db, tasks)
    except PyMongoError:
        await alert(db, collection, document["_id"], marker,
                    "the record and its audit record are stored, but its follow-ups are not yet (kept in the marker for recovery)")
        return document
    await _clear_marker(db, collection, document["_id"], marker["id"])
    return document


async def recover_one(db: AsyncDatabase, collection: str, doc: dict[str, Any]) -> str:
    """Finish one interrupted change: insert its audit event (idempotent) and clear its marker. Returns "recovered",
    "invalid" (checks failed; marker kept) or "failed" (the database refused; marker kept). Never touches business fields."""
    problem = _marker_problem(collection, doc)
    marker = doc.get("pending_audit") if isinstance(doc.get("pending_audit"), dict) else None
    if problem:
        await alert(db, collection, doc["_id"], marker, f"recovery refused: {problem}")
        return "invalid"
    assert marker is not None
    try:
        await _recovery_insert(db, marker["event"])
        stored = await db.audit_logs.find_one({"_id": marker["id"]}, {"action": 1, "target": 1})
    except (audit.AuditWriteError, PyMongoError):
        await alert(db, collection, doc["_id"], marker, "recovery could not write the audit record")
        return "failed"
    if not stored or stored.get("action") != marker["action"] or (stored.get("target") or {}).get("id") != doc["_id"]:
        await alert(db, collection, doc["_id"], marker, "an audit record with this id exists but describes another action")
        return "invalid"
    try:
        await _store_followups(db, marker.get("follow_ups") or [])
    except PyMongoError:
        await alert(db, collection, doc["_id"], marker, "recovery stored the audit record but could not store the follow-ups")
        return "failed"
    if not await _clear_marker(db, collection, doc["_id"], marker["id"]):
        # Cleared by a concurrent recovery (fine), or the database refused (the event is stored; clearing is retried later).
        still = await db[collection].find_one({"_id": doc["_id"], "pending_audit.id": marker["id"]}, {"_id": 1})
        if still:
            await alert(db, collection, doc["_id"], marker, "the audit record is stored but the marker could not be cleared")
            return "failed"
    log.warning("audit recovered collection=%s id=%s action=%s audit_id=%s", collection, doc["_id"], marker["action"], marker["id"])
    return "recovered"


async def _recovery_insert(db: AsyncDatabase, event: dict[str, Any]) -> None:
    """Recovery's audit insert (a separate function so tests can make it fail)."""
    await audit.insert_event(db, event)


async def recover_all(db: AsyncDatabase, *, limit: int = 500) -> dict[str, int]:
    counts = {"recovered": 0, "invalid": 0, "failed": 0}
    for collection in COVERED:
        async for doc in db[collection].find({"pending_audit": {"$exists": True}}).limit(limit):
            counts[await recover_one(db, collection, doc)] += 1
    # Payments whose recorder stopped after writing the order's payment-lock intent (app/payment_locks.py).
    from . import payment_locks  # local import: payment_locks imports this module lazily too

    intents = await payment_locks.recover(db, limit=limit)
    counts["recovered"] += intents["recovered"]
    counts["failed"] += intents["failed"]
    # Dispatches whose owner stopped with an expired intent (app/dispatch.py): completed, undone or reversed.
    from . import dispatch

    settled = await dispatch.recover_all(db, limit=limit)
    # Stock adjustments whose writer stopped after the batch change (app/inventory.py, P6).
    from . import inventory

    adjusted = await inventory.recover_adjustments(db, limit=limit)
    for k in counts:
        counts[k] += adjusted[k]
    counts["recovered"] += settled["completed"] + settled["undone"] + settled["reversed"] + settled["orphans"]
    counts["failed"] += settled["failed"]
    return counts
