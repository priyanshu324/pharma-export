"""Durable follow-ups (dependent actions) of audited business changes (app/audited.py).

A covered change (payment verify, reject or void; quotation withdrawal; order approval, inventory confirmation and
rejection) is often followed by work that must happen exactly because the change happened: releasing an order's
reserved stock, closing the RFQ, in-app notices and emails. These are stored as `follow_ups` documents *with* the
change and its audit event (in the same transaction on a replica set; inside the `pending_audit` marker on standalone
MongoDB, written to the collection together with the audit event). Nothing runs before the change and its audit event
are both stored, and a stored follow-up is never lost:

* Each follow-up has a fixed `_id` (an idempotency key), so storing it twice is a no-op.
* Running one first claims it (a lease with a token); a second runner cannot claim it meanwhile.
* Each kind is idempotent: stock is released reservation by reservation, and a reservation can only be released once;
  notices carry a unique `key` per follow-up and recipient; emails record each delivered recipient and are not sent to
  them again.
* Follow-ups are independent: a failed email is retried on its own and never repeats a stock release or a notice.
* A failure is retried with backoff (`next_attempt_at`); after `MAX_ATTEMPTS` the follow-up is `failed`, kept, logged
  critically and announced to audit viewers. `python -m app.cli recover-audits --retry-failed` tries it again.
* Business follow-ups never overwrite a newer decision: stock is released only while the order is still rejected, an
  RFQ is closed only while it is still quoted, and a `guard` can skip a notice that no longer applies.

Follow-ups run right after the request that made the change, again at API startup, from `python -m app.cli maintenance`
and from `python -m app.cli recover-audits`.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import BulkWriteError, DuplicateKeyError, PyMongoError

from . import emailer
from .config import Settings
from .errors import ApiError

log = logging.getLogger("app.followups")

KINDS = ("order.release_stock", "rfq.close", "notify.organization", "notify.users", "email.organization", "record.transition",
         "record.insert", "audit.event", "rfq.quoted", "email.users")
# Collections the generic record follow-ups may write (P5/P6): nothing else, whatever a stored payload says.
RECORD_COLLECTIONS = {"orders", "shipments", "refunds", "schedule_amendments"}
MAX_ATTEMPTS = 6
LEASE = timedelta(minutes=5)


def spec(task_kind: str, /, *, guard: dict[str, Any] | None = None, **payload: Any) -> dict[str, Any]:
    """One follow-up of a change, before it is bound to the change (`build`). `guard` = {"collection", "id", "status":
    [allowed]}: the follow-up is skipped when that record no longer has one of these statuses. The payload may carry its
    own `kind` (a notice's kind): the follow-up's kind is positional only."""
    if task_kind not in KINDS:
        raise ValueError(f"unknown follow-up kind {task_kind}")
    return {"kind": task_kind, "payload": payload, "guard": guard}


def org_notice(organization_id: ObjectId, *, kind: str, level: str = "info", title: str, body: str, link: str | None,
               email: bool = True) -> list[dict[str, Any]]:
    """The buyer company's in-app notice and, if `email`, the email to its active users (what `_email_org` did)."""
    out = [spec("notify.organization", organization_id=organization_id, kind=kind, level=level, title=title, body=body, link=link)]
    if email:
        out.append(spec("email.organization", organization_id=organization_id, subject=title, body=body))
    return out


def staff_notice(user_ids: list[ObjectId | None], *, exclude: ObjectId | None = None, kind: str, level: str, title: str, body: str,
                 link: str, guard: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    recipients = list(dict.fromkeys(u for u in user_ids if u is not None and u != exclude))
    if not recipients:
        return []
    return [spec("notify.users", guard=guard, user_ids=recipients, organization_id=None, kind=kind, level=level, title=title,
                 body=body, link=link)]


def build(event: dict[str, Any], collection: str, at: datetime, specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Bind follow-up specs to a change: fixed ids, the source record and audit event, the actor and the change time."""
    return [
        {"_id": ObjectId(), "source": {"collection": collection, "id": event["target"]["id"], "action": event["action"],
                                       "audit_id": event["_id"]},
         "seq": i, "kind": s["kind"], "payload": s["payload"], "guard": s.get("guard"),
         "actor_id": (event.get("actor") or {}).get("id"), "at": at,
         "status": "pending", "attempts": 0, "next_attempt_at": at, "lease": None, "lease_until": None,
         "last_error": None, "delivered": [], "created_at": at, "done_at": None}
        for i, s in enumerate(specs)
    ]


async def store(db: AsyncDatabase, docs: list[dict[str, Any]], session: Any = None) -> None:
    """Insert follow-ups; any already stored (same `_id`) are left as they are. Raises PyMongoError on other failures."""
    if not docs:
        return
    if session is not None:
        await db.follow_ups.insert_many(docs, session=session)
        return
    try:
        await db.follow_ups.insert_many(docs, ordered=False)
    except BulkWriteError as exc:
        if any(e.get("code") != 11000 for e in exc.details.get("writeErrors", [])):
            raise


# ---------------------------------------------------------------- running


async def run_due(db: AsyncDatabase, settings: Settings, *, source_id: ObjectId | None = None, limit: int = 200) -> dict[str, int]:
    """Run follow-ups that are due (optionally only those of one record), oldest change first."""
    counts = {"done": 0, "skipped": 0, "retry": 0, "failed": 0}
    for _ in range(limit):
        task = await _claim(db, source_id)
        if task is None:
            break
        counts[await _run(db, settings, task)] += 1
    return counts


async def _claim(db: AsyncDatabase, source_id: ObjectId | None) -> dict[str, Any] | None:
    now = datetime.now(UTC)
    query: dict[str, Any] = {"$or": [{"status": "pending", "next_attempt_at": {"$lte": now}},
                                     {"status": "running", "lease_until": {"$lt": now}}]}  # a runner that died
    if source_id is not None:
        query["source.id"] = source_id
    return await db.follow_ups.find_one_and_update(
        query, {"$set": {"status": "running", "lease": ObjectId(), "lease_until": now + LEASE}, "$inc": {"attempts": 1}},
        sort=[("at", 1), ("seq", 1)], return_document=ReturnDocument.AFTER)


async def _finish(db: AsyncDatabase, task: dict[str, Any], fields: dict[str, Any]) -> None:
    await db.follow_ups.update_one({"_id": task["_id"], "lease": task["lease"]},
                                   {"$set": {"lease": None, "lease_until": None, **fields}})


async def _run(db: AsyncDatabase, settings: Settings, task: dict[str, Any]) -> str:
    try:
        if not await _guard_holds(db, task.get("guard")):
            await _finish(db, task, {"status": "skipped", "done_at": datetime.now(UTC), "last_error": "no longer applies"})
            return "skipped"
        outcome = await HANDLERS[task["kind"]](db, settings, task)
    except Exception as exc:  # noqa: BLE001  every failure is kept, retried and, in the end, alerted
        return await _failed(db, task, exc)
    await _finish(db, task, {"status": outcome, "done_at": datetime.now(UTC)})
    return outcome


async def _failed(db: AsyncDatabase, task: dict[str, Any], exc: Exception) -> str:
    error = f"{type(exc).__name__}: {exc}"[:500]
    final = task["attempts"] >= MAX_ATTEMPTS
    backoff = timedelta(minutes=min(2 ** task["attempts"], 60))
    try:
        await _finish(db, task, {"status": "failed" if final else "pending", "last_error": error,
                                 "next_attempt_at": datetime.now(UTC) + backoff})
    except PyMongoError:
        log.exception("could not record the follow-up failure; its lease expires and it is retried id=%s", task["_id"])
    if final:
        await alert(db, task, error)
        return "failed"
    log.error("follow-up failed, will retry kind=%s id=%s source=%s/%s attempt=%s: %s", task["kind"], task["_id"],
              task["source"]["collection"], task["source"]["id"], task["attempts"], error)
    return "retry"


async def alert(db: AsyncDatabase, task: dict[str, Any], error: str) -> None:
    """Actionable alert for a follow-up that keeps failing: a critical log line and a notice to audit viewers."""
    src = task["source"]
    log.critical("FOLLOW-UP FAILED: %s for %s/%s (%s) after %s attempts: %s. It is kept as failed. Fix the cause, then run "
                 "`python -m app.cli recover-audits --retry-failed`. follow_up_id=%s", task["kind"], src["collection"], src["id"],
                 src["action"], task["attempts"], error, task["_id"])
    try:
        from .rfqs import notify_staff, staff_with  # local import: avoids an import cycle through the routers
        from .security.rbac import Permission

        await notify_staff(db, await staff_with(db, Permission.AUDIT_VIEW), kind="followup.failed", level="action",
                           title=f"Follow-up failed: {task['kind']} after {src['action']}",
                           body=f"{error}. Record {src['collection']}/{src['id']}, follow-up {task['_id']}. Fix the cause, then run "
                                "`python -m app.cli recover-audits --retry-failed`.",
                           link="/admin/audit-logs")
    except Exception:  # noqa: BLE001
        log.exception("could not send the follow-up failure notice")


async def retry_failed(db: AsyncDatabase) -> int:
    """Make failed follow-ups due again (after the cause was fixed). Their attempt count starts over."""
    result = await db.follow_ups.update_many({"status": "failed"}, {"$set": {"status": "pending", "attempts": 0,
                                                                            "next_attempt_at": datetime.now(UTC)}})
    return result.modified_count


async def _guard_holds(db: AsyncDatabase, guard: dict[str, Any] | None) -> bool:
    if not guard:
        return True
    return await db[guard["collection"]].count_documents({"_id": guard["id"], "status": {"$in": guard["status"]}}, limit=1) == 1


# ---------------------------------------------------------------- handlers (each one idempotent)


async def _release_stock(db: AsyncDatabase, settings: Settings, task: dict[str, Any]) -> str:
    from . import inventory
    from .domain import OrderStatus

    p = task["payload"]
    order = await db.orders.find_one({"_id": p["order_id"]}, {"status": 1})
    if order is None or order["status"] not in (OrderStatus.REJECTED.value, OrderStatus.CANCELLED.value):
        return "skipped"  # never act against a newer decision
    actor = {"_id": task["actor_id"]} if task.get("actor_id") else None
    async for res in db.stock_reservations.find({"order_id": p["order_id"], "status": "active"}, {"_id": 1}):
        try:
            await inventory.release_reservation(db, res["_id"], actor=actor, note=p.get("note"))
        except ApiError as exc:
            if exc.code != "invalid_transition":  # released meanwhile by someone else: fine; anything else is a real problem
                raise
    return "done"


async def _close_rfq(db: AsyncDatabase, settings: Settings, task: dict[str, Any]) -> str:
    from .quotations import close_rfq

    p = task["payload"]
    await close_rfq(db, p["rfq_id"], p["outcome"], task.get("actor_id"), at=task["at"])  # only while the RFQ is still quoted
    return "done"


async def _notices(db: AsyncDatabase, task: dict[str, Any], user_ids: list[ObjectId], organization_id: ObjectId | None) -> None:
    p = task["payload"]
    for uid in user_ids:
        doc = {"user_id": uid, "organization_id": organization_id, "kind": p["kind"], "level": p["level"], "title": p["title"][:160],
               "body": p["body"][:2000], "link": p.get("link"), "read_at": None, "created_at": task["at"],
               "key": f"{task['_id']}:{uid}"}
        try:
            await db.notifications.update_one({"key": doc["key"]}, {"$setOnInsert": doc}, upsert=True)
        except DuplicateKeyError:
            pass  # a concurrent runner stored it


async def _notify_organization(db: AsyncDatabase, settings: Settings, task: dict[str, Any]) -> str:
    org_id = task["payload"]["organization_id"]
    users = [u["_id"] async for u in db.users.find({"organization_id": org_id, "status": "active"}, {"_id": 1})]
    await _notices(db, task, users, org_id)
    return "done"


async def _notify_users(db: AsyncDatabase, settings: Settings, task: dict[str, Any]) -> str:
    p = task["payload"]
    await _notices(db, task, p["user_ids"], p.get("organization_id"))
    return "done"


async def _email_organization(db: AsyncDatabase, settings: Settings, task: dict[str, Any]) -> str:
    p = task["payload"]
    delivered = set(task.get("delivered") or [])
    async for user in db.users.find({"organization_id": p["organization_id"], "status": "active"}, {"email": 1, "full_name": 1}):
        if user["_id"] in delivered:
            continue
        await emailer.send(db, settings, to=user["email"], subject=f"{p['subject']} — {settings.brand_name}",
                           text=f"Hello {user['full_name']},\n\n{p['body']}", raise_errors=True)
        await db.follow_ups.update_one({"_id": task["_id"], "lease": task["lease"]}, {"$addToSet": {"delivered": user["_id"]}})
    return "done"


async def _record_transition(db: AsyncDatabase, settings: Settings, task: dict[str, Any]) -> str:
    """A dependent status change of another record (an order following its shipment), with its own audit event.

    Applied once: the change matches the expected statuses and pushes a history entry carrying the event id; a repeat
    finds that entry and only makes sure the event is stored. A record that has moved on (another decision) is skipped."""
    from . import audit

    p = task["payload"]
    if p["collection"] not in RECORD_COLLECTIONS:
        raise ValueError(f"record.transition may not write {p['collection']}")
    coll, hist, event = db[p["collection"]], p["history_field"], p["event"]
    done = await coll.update_one({"_id": p["id"], "status": {"$in": p["expect"]}, f"{hist}.audit_id": {"$ne": event["_id"]}},
                                 {"$set": {"status": p["to"], "updated_at": p["entry"]["at"], **(p.get("set") or {})},
                                  "$inc": {"version": 1}, "$push": {hist: p["entry"]}})
    if not done.modified_count and not await coll.count_documents({"_id": p["id"], f"{hist}.audit_id": event["_id"]}, limit=1):
        return "skipped"  # the record moved on: never act against a newer decision
    await audit.insert_event(db, event)
    return "done"


async def _record_insert(db: AsyncDatabase, settings: Settings, task: dict[str, Any]) -> str:
    """A record created because of the change (a shipment for an order moved into fulfilment), with its audit event.
    The record has a fixed id, so a repeat never creates a second one."""
    from . import audit

    p = task["payload"]
    if p["collection"] not in RECORD_COLLECTIONS:
        raise ValueError(f"record.insert may not write {p['collection']}")
    try:
        await db[p["collection"]].insert_one(p["document"])
    except DuplicateKeyError as exc:
        if not await db[p["collection"]].count_documents({"_id": p["document"]["_id"]}, limit=1):
            raise ApiError(409, "duplicate_record", f"A conflicting record exists: {exc.details and exc.details.get('keyValue')}") from None
    await audit.insert_event(db, p["event"])
    return "done"


async def _audit_event(db: AsyncDatabase, settings: Settings, task: dict[str, Any]) -> str:
    """A second audit event of the same change (a quotation approved *and sent*), stored with its fixed id (idempotent)."""
    from . import audit

    await audit.insert_event(db, task["payload"]["event"])
    return "done"


async def _rfq_quoted(db: AsyncDatabase, settings: Settings, task: dict[str, Any]) -> str:
    """The RFQ of a quotation just sent moves from approved to quoted (only while it is still approved)."""
    p = task["payload"]
    await db.rfqs.update_one({"_id": p["rfq_id"], "status": "approved"},
                             {"$set": {"status": "quoted", "updated_at": task["at"]},
                              "$push": {"history": {"status": "quoted", "note": p["note"], "actor_id": task.get("actor_id"), "at": task["at"]}}})
    return "done"


async def _email_users(db: AsyncDatabase, settings: Settings, task: dict[str, Any]) -> str:
    """An email to named users (still active); each delivered recipient is recorded and never emailed again."""
    p = task["payload"]
    delivered = set(task.get("delivered") or [])
    async for user in db.users.find({"_id": {"$in": p["user_ids"]}, "status": "active"}, {"email": 1, "full_name": 1}):
        if user["_id"] in delivered:
            continue
        await emailer.send(db, settings, to=user["email"], subject=f"{p['subject']} — {settings.brand_name}",
                           text=f"Hello {user['full_name']},\n\n{p['body']}", raise_errors=True)
        await db.follow_ups.update_one({"_id": task["_id"], "lease": task["lease"]}, {"$addToSet": {"delivered": user["_id"]}})
    return "done"


def audit_event(event: dict[str, Any]) -> dict[str, Any]:
    return spec("audit.event", event=event)


def user_email(user_ids: list[ObjectId], *, subject: str, body: str) -> list[dict[str, Any]]:
    ids = list(dict.fromkeys(u for u in user_ids if u is not None))
    return [spec("email.users", user_ids=ids, subject=subject, body=body)] if ids else []


HANDLERS = {
    "audit.event": _audit_event,
    "rfq.quoted": _rfq_quoted,
    "email.users": _email_users,
    "order.release_stock": _release_stock,
    "rfq.close": _close_rfq,
    "notify.organization": _notify_organization,
    "notify.users": _notify_users,
    "email.organization": _email_organization,
    "record.transition": _record_transition,
    "record.insert": _record_insert,
}
