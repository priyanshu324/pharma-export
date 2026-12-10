"""Operational monitoring (P8; docs/MONITORING.md).

* Worker heartbeat: every maintenance run records when it started and whether it finished, in `heartbeats`.
* `snapshot()` checks the things that need a person: a stale or failing worker, follow-ups that failed or are long
  overdue, changes still waiting for their audit record (`pending_audit` markers), payment and dispatch intents left
  behind by a stopped process, the malware scanner, and the database topology.
* `alert_if_needed()` (run by maintenance after its own recovery) logs every problem at CRITICAL as one line starting
  with `ALERT` (for log-based alerting) and sends an in-app notice to everyone with audit:view, at most once per
  problem set per ALERT_REPEAT_HOURS.
* The health endpoints in app/main.py expose liveness, readiness and worker freshness for uptime monitors.

It only reads business data. Its only writes are the heartbeat and the alert-dedup record in `heartbeats`.
"""

from __future__ import annotations

import hashlib
import logging
import socket
from datetime import UTC, datetime, timedelta
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

from .config import Settings
from .db import AUDITED_COLLECTIONS

log = logging.getLogger("app.monitoring")
WORKER = "maintenance"
ALERT_REPEAT_HOURS = 6
FOLLOW_UP_OVERDUE = timedelta(hours=1)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


async def beat(db: AsyncDatabase, *, started: datetime, ok: bool, detail: str) -> None:
    now = datetime.now(UTC)
    update: dict[str, Any] = {"last_started_at": started, "last_finished_at": now, "last_ok": ok, "detail": detail[:500],
                              "host": socket.gethostname()[:100]}
    if ok:
        update["last_ok_at"] = now
    await db.heartbeats.update_one({"_id": WORKER}, {"$set": update, "$setOnInsert": {"created_at": now}}, upsert=True)


async def snapshot(db: AsyncDatabase, settings: Settings) -> dict[str, Any]:
    now = datetime.now(UTC)
    problems: list[str] = []
    checks: dict[str, Any] = {}

    hello = await db.client.admin.command("hello")
    replica = bool(hello.get("setName") or hello.get("msg") == "isdbgrid")
    checks["database"] = {"ok": True, "topology": "replica set" if replica else "standalone"}
    if settings.environment == "production" and not replica:
        problems.append("database is a standalone server (production needs a replica set)")

    hb = await db.heartbeats.find_one({"_id": WORKER}) or {}
    last_ok = _aware(hb.get("last_ok_at"))
    age = (now - last_ok).total_seconds() / 60 if last_ok else None
    stale = age is None or age > settings.worker_stale_minutes
    checks["worker"] = {"last_ok_at": last_ok.isoformat() if last_ok else None, "minutes_since_ok": round(age) if age is not None else None,
                        "last_run_ok": hb.get("last_ok"), "stale": stale}
    if stale:
        problems.append("maintenance worker has not completed a run in "
                        + (f"{round(age)} minutes" if age is not None else "any recorded run"))
    elif hb.get("last_ok") is False:
        problems.append(f"the last maintenance run failed: {hb.get('detail', '')[:200]}")

    failed = await db.follow_ups.count_documents({"status": "failed"})
    overdue = await db.follow_ups.count_documents({"status": "pending", "next_attempt_at": {"$lt": now - FOLLOW_UP_OVERDUE}})
    stuck = await db.follow_ups.count_documents({"status": "running", "lease_until": {"$lt": now - timedelta(minutes=15)}})
    checks["follow_ups"] = {"failed": failed, "overdue": overdue, "stuck": stuck}
    if failed:
        problems.append(f"{failed} follow-up(s) failed after all retries (fix the cause, then `python -m app.cli recover-audits --retry-failed`)")
    if overdue or stuck:
        problems.append(f"{overdue + stuck} follow-up(s) overdue or stuck for more than an hour")

    pending = {c: n for c in AUDITED_COLLECTIONS if (n := await db[c].count_documents({"pending_audit": {"$exists": True}}))}
    checks["pending_audits"] = pending
    if pending:
        problems.append(f"{sum(pending.values())} change(s) still waiting for their audit record ({', '.join(sorted(pending))}); "
                        "run `python -m app.cli recover-audits`")

    payment_intents = await db.payment_locks.count_documents({"intent": {"$type": "object"}, "expires_at": {"$lt": now}})
    dispatch_intents = await db.shipments.count_documents({"dispatch_intent": {"$exists": True},
                                                          "dispatch_intent.lease_until": {"$lt": now - timedelta(minutes=5)}})
    checks["intents"] = {"payments": payment_intents, "dispatches": dispatch_intents}
    if payment_intents or dispatch_intents:
        problems.append(f"incomplete intents left by a stopped process: {payment_intents} payment(s), {dispatch_intents} dispatch(es)")

    if settings.malware_scan == "clamav":
        from . import malware

        up = await malware.ping(settings)
        checks["malware_scanner"] = {"ok": up}
        if not up:
            problems.append("malware scanner (clamd) is not answering: uploads are being refused")

    return {"status": "ok" if not problems else "attention", "checked_at": now.isoformat(), "problems": problems, "checks": checks}


async def alert_if_needed(db: AsyncDatabase, settings: Settings, snap: dict[str, Any]) -> bool:
    """Log and notify when there are problems; repeat the notice only when the set changes or after ALERT_REPEAT_HOURS."""
    if not snap["problems"]:
        await db.heartbeats.update_one({"_id": "alerts"}, {"$set": {"fingerprint": None, "cleared_at": datetime.now(UTC)}}, upsert=True)
        return False
    for problem in snap["problems"]:
        log.critical("ALERT %s", problem)
    fingerprint = hashlib.sha256("\n".join(snap["problems"]).encode()).hexdigest()
    now = datetime.now(UTC)
    last = await db.heartbeats.find_one({"_id": "alerts"}) or {}
    sent_at = _aware(last.get("sent_at"))
    if last.get("fingerprint") == fingerprint and sent_at and now - sent_at < timedelta(hours=ALERT_REPEAT_HOURS):
        return False
    from .rfqs import notify_staff, staff_with  # local import: avoids an import cycle through the routers
    from .security.rbac import Permission

    await notify_staff(db, await staff_with(db, Permission.AUDIT_VIEW), kind="system.alert", level="action",
                       title=f"System check: {len(snap['problems'])} problem(s) need attention",
                       body="; ".join(snap["problems"])[:1000], link="/admin/system")
    await db.heartbeats.update_one({"_id": "alerts"}, {"$set": {"fingerprint": fingerprint, "sent_at": now}}, upsert=True)
    return True
