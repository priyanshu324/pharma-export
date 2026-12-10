"""L4: a covered business change (payment void, verification, rejection; quotation withdrawal; order step approval and
rejection) never stands without its audit event, and nothing is announced before both are stored (app/audited.py).

Failures are injected at the audit insert, the rollback, the marker clear and the recovery insert. On a deployment with
transactions the audit-failure tests run through the transaction path; the marker tests (rollback, recovery) apply to
standalone MongoDB only and are skipped there."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

import pytest
from bson import ObjectId

from pymongo.errors import PyMongoError

from app import audit, audited, emailer, followups, inventory, orders

from .test_orders import create_order, flow, pay, payment_body  # noqa: F401  (fixture)
from .test_portal import approved_buyer, catalogue  # noqa: F401  (fixture)
from .test_rfqs import sent_quotation, setup  # noqa: F401  (fixture)

REASON = "Duplicate of the earlier transfer report; entered twice."
YESTERDAY = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()


def _pending_payment(s):
    oid = create_order(s)["id"]
    r = pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body(amount="100.00", transaction_reference="TT-ATOM-1"))
    assert r.status_code == 201, r.text
    return r.json()["payment"]["id"]


# Each covered action: how to prepare it, the collection and status it produces, and the request that performs it.
def _void(s, h):
    pid = _pending_payment(s)
    return "payments", pid, "payment.voided", "cancelled", lambda: s["finance"].post(f"/api/admin/payments/{pid}/void", json={"reason": REASON})


def _verify(s, h):
    pid = _pending_payment(s)
    return "payments", pid, "payment.verified", "verified", lambda: s["finance"].post(
        f"/api/admin/payments/{pid}/verify", json={"bank_reference": "STMT-ATOM", "received_on": YESTERDAY})


def _reject(s, h):
    pid = _pending_payment(s)
    return "payments", pid, "payment.rejected", "rejected", lambda: s["finance"].post(
        f"/api/admin/payments/{pid}/reject", json={"reason": "No matching credit on the bank statement."})


def _withdraw(s, h):
    _, q = sent_quotation(s, h)
    return "quotations", q["id"], "quotation.withdrawn", "withdrawn", lambda: s["sales"].post(
        f"/api/admin/quotations/{q['id']}/withdraw",
        json={"version": h.find_one("quotations", {"_id": ObjectId(q["id"])})["version"], "reason": "Supplier price increase; offer withdrawn."})


def _approve(s, h):
    oid = create_order(s)["id"]
    return "orders", oid, "order.sales_approved", "pending_compliance_review", lambda: s["sales"].post(
        f"/api/admin/orders/{oid}/review/sales", json={"decision": "approve"})


def _order_reject(s, h):
    oid = create_order(s)["id"]
    return "orders", oid, "order.rejected", "rejected", lambda: s["sales"].post(
        f"/api/admin/orders/{oid}/review/sales", json={"decision": "reject", "note": "The buyer asked us to stop this order."})


def _reviewed(s):
    """An order through the sales and compliance reviews, waiting for its inventory confirmation."""
    oid = create_order(s)["id"]
    assert s["sales"].post(f"/api/admin/orders/{oid}/review/sales", json={"decision": "approve"}).status_code == 200
    assert s["comp"].post(f"/api/admin/orders/{oid}/review/compliance", json={"decision": "approve"}).status_code == 200
    return oid


def _allocate(s, h):
    oid = _reviewed(s)
    return "orders", oid, "order.inventory_confirmed", "pending_finance_review", lambda: s["inv"].post(f"/api/admin/orders/{oid}/allocate", json={})


ACTIONS = {"void": _void, "verify": _verify, "reject": _reject, "withdraw": _withdraw, "order_approve": _approve, "order_reject": _order_reject,
           "allocate": _allocate}


def _doc(h, collection, rid):
    return h.find_one(collection, {"_id": ObjectId(rid)})


def _events(h, action, rid):
    return h.count("audit_logs", {"action": action, "target.id": ObjectId(rid)})


def _outbound(h):
    """Everything that would tell someone about a change: notifications and emails."""
    return h.count("notifications"), h.count("email_outbox")


def _stock(h):
    """Every batch's stock figures and the number of active reservations: what a reservation or release changes."""
    async def figures():
        batches = {str(b["_id"]): (b.get("on_hand"), b.get("reserved"), b.get("quantity_available"),
                                   [(x["on_hand"], x["reserved"], x["available"]) for x in b.get("stock", [])])
                   async for b in h.db.batches.find({})}  # batches from before the ledger have no stock figures
        return {"batches": batches, "active": await h.db.stock_reservations.count_documents({"status": "active"})}

    return h.run(figures)


def _transactions(h) -> bool:
    return h.run(audited.supports_transactions, h.db)


def _fail_audit(monkeypatch, action, side_effect=None):
    real = audited._insert_audit

    async def flaky(db, event, session=None):
        if event["action"] == action:
            if side_effect:
                await side_effect(db, event)
            raise audit.AuditWriteError()
        return await real(db, event, session)

    monkeypatch.setattr(audited, "_insert_audit", flaky)


def _no_rollback(monkeypatch):
    async def cannot_roll_back(*args, **kwargs):
        return False

    monkeypatch.setattr(audited, "_rollback", cannot_roll_back)


def _leave_marker(monkeypatch, perform, action):
    """Perform the action with a failing audit write and an impossible rollback: the change stays with its marker."""
    _fail_audit(monkeypatch, action)
    _no_rollback(monkeypatch)
    r = perform()
    assert r.status_code == 503 and r.json()["error"]["code"] == "audit_pending", r.text
    monkeypatch.undo()


def _without_marker(doc):
    return {k: v for k, v in doc.items() if k != "pending_audit"}


@pytest.fixture
def standalone_only(h):
    if _transactions(h):
        pytest.skip("marker path: standalone MongoDB only (this deployment uses transactions)")


@pytest.mark.parametrize("name", list(ACTIONS))
def test_audit_failure_leaves_the_record_unchanged_and_announces_nothing(flow, h, monkeypatch, name):
    s = flow
    collection, rid, action, status, perform = ACTIONS[name](s, h)
    before, outbound, stock, tasks = _doc(h, collection, rid), _outbound(h), _stock(h), h.count("follow_ups")
    _fail_audit(monkeypatch, action)

    r = perform()
    assert r.status_code == 503 and r.json()["error"]["code"] == "audit_unavailable", r.text
    # Nothing happened: the record is exactly as before (status, version, history, updated_at), no marker, no event,
    # no notification, no email, no follow-up and no stock reserved or released (net).
    assert _doc(h, collection, rid) == before
    assert _events(h, action, rid) == 0 and _outbound(h) == outbound
    assert h.count("follow_ups") == tasks and _stock(h) == stock

    monkeypatch.undo()
    r = perform()
    assert r.status_code == 200, r.text
    after = _doc(h, collection, rid)
    assert after["status"] == status and "pending_audit" not in after and _events(h, action, rid) == 1


@pytest.mark.parametrize("name", list(ACTIONS))
def test_rollback_failure_keeps_the_marker_alerts_and_recovery_completes_once(flow, h, monkeypatch, caplog, standalone_only, name):
    s = flow
    collection, rid, action, status, perform = ACTIONS[name](s, h)
    outbound = _outbound(h)
    with caplog.at_level(logging.CRITICAL, logger="app.audited"):
        _leave_marker(monkeypatch, perform, action)
    assert any("AUDIT PENDING" in m for m in caplog.messages)
    stuck = _doc(h, collection, rid)
    marker = stuck["pending_audit"]
    assert stuck["status"] == status and marker["action"] == action and marker["event"]["_id"] == marker["id"]
    assert _events(h, action, rid) == 0
    # No buyer or staff announcement of the change; the only new notices are the audit-pending alerts to audit viewers.
    assert h.count("email_outbox") == outbound[1]
    assert h.count("notifications", {"kind": {"$ne": "audit.pending"}}) == outbound[0]
    assert h.count("notifications", {"kind": "audit.pending"}) >= 1

    assert h.run(audited.recover_all, h.db) == {"recovered": 1, "invalid": 0, "failed": 0}
    assert h.run(audited.recover_all, h.db) == {"recovered": 0, "invalid": 0, "failed": 0}  # nothing left: idempotent
    done = _doc(h, collection, rid)
    assert "pending_audit" not in done and done == _without_marker(stuck)  # recovery never touches business fields
    event = h.find_one("audit_logs", {"_id": marker["id"]})
    assert event["action"] == action and event["target"]["id"] == ObjectId(rid) and _events(h, action, rid) == 1


def test_a_failing_rollback_write_keeps_the_marker(flow, h, monkeypatch, standalone_only):
    """The rollback itself fails (database error): the marker stays and the response says the audit is pending."""
    s = flow
    collection, rid, action, _, perform = _void(s, h)
    _fail_audit(monkeypatch, action)
    real_update = type(h.db.payments).update_one

    async def failing_update(self, filter, update, *args, **kwargs):
        if "$pop" in update:  # only the rollback pops a history entry
            from pymongo.errors import PyMongoError
            raise PyMongoError("simulated rollback failure")
        return await real_update(self, filter, update, *args, **kwargs)

    monkeypatch.setattr(type(h.db.payments), "update_one", failing_update)
    r = perform()
    monkeypatch.undo()
    assert r.status_code == 503 and r.json()["error"]["code"] == "audit_pending"
    assert _doc(h, collection, rid)["pending_audit"]["action"] == action
    assert h.run(audited.recover_all, h.db)["recovered"] == 1 and _events(h, action, rid) == 1


def test_a_newer_decision_is_never_overwritten(flow, h, monkeypatch, standalone_only):
    """The record changes between the approval and its failed audit write (simulated). The rollback guard sees the newer
    change and does not undo anything; recovery writes the audit event without touching the newer decision."""
    s = flow
    collection, rid, action, _, perform = _approve(s, h)

    async def newer_change(db, event):
        await db.orders.update_one({"_id": ObjectId(rid)}, {"$set": {"updated_at": datetime.now(UTC) + timedelta(seconds=5)},
                                                           "$inc": {"version": 1},
                                                           "$push": {"history": {"status": "pending_compliance_review", "note": "newer",
                                                                                 "actor_id": None, "at": datetime.now(UTC)}}})

    _fail_audit(monkeypatch, action, side_effect=newer_change)
    r = perform()
    assert r.status_code == 503 and r.json()["error"]["code"] == "audit_pending"
    stuck = _doc(h, collection, rid)
    assert stuck["history"][-1]["note"] == "newer" and stuck["pending_audit"]["version"] == stuck["version"] - 1
    monkeypatch.undo()
    assert h.run(audited.recover_all, h.db)["recovered"] == 1
    assert _doc(h, collection, rid) == _without_marker(stuck) and _events(h, action, rid) == 1


def test_recovery_failure_keeps_the_marker_until_it_succeeds(flow, h, monkeypatch, standalone_only):
    s = flow
    collection, rid, action, _, perform = _void(s, h)
    _leave_marker(monkeypatch, perform, action)

    async def broken(db, event):
        raise audit.AuditWriteError()

    monkeypatch.setattr(audited, "_recovery_insert", broken)
    assert h.run(audited.recover_all, h.db) == {"recovered": 0, "invalid": 0, "failed": 1}
    assert "pending_audit" in _doc(h, collection, rid) and _events(h, action, rid) == 0
    monkeypatch.undo()
    assert h.run(audited.recover_all, h.db)["recovered"] == 1 and _events(h, action, rid) == 1


@pytest.mark.parametrize("tamper", ["version", "history", "action", "target"])
def test_recovery_refuses_a_marker_that_does_not_match_the_record(flow, h, monkeypatch, standalone_only, tamper):
    """Recovery checks the record version, the action and the record's own history entry before changing anything."""
    s = flow
    collection, rid, action, _, perform = _approve(s, h)
    _leave_marker(monkeypatch, perform, action)
    changes = {
        "version": {"$inc": {"pending_audit.version": 5}},
        "history": {"$set": {"pending_audit.at": datetime(2020, 1, 1, tzinfo=UTC)}},
        "action": {"$set": {"pending_audit.action": "order.deleted", "pending_audit.event.action": "order.deleted"}},
        "target": {"$set": {"pending_audit.event.target.id": ObjectId()}},
    }
    h.update(collection, {"_id": ObjectId(rid)}, changes[tamper])
    stuck = _doc(h, collection, rid)
    assert h.run(audited.recover_all, h.db) == {"recovered": 0, "invalid": 1, "failed": 0}
    assert _doc(h, collection, rid) == stuck and h.count("audit_logs", {"_id": stuck["pending_audit"]["id"]}) == 0


def test_concurrent_and_repeated_recovery_writes_one_event(flow, h, monkeypatch, standalone_only):
    s = flow
    collection, rid, action, _, perform = _reject(s, h)
    _leave_marker(monkeypatch, perform, action)
    stuck = _doc(h, collection, rid)

    async def twice():
        return await asyncio.gather(audited.recover_one(h.db, collection, stuck), audited.recover_one(h.db, collection, stuck))

    assert set(h.run(twice)) == {"recovered"}
    # A third attempt from the same stale copy finds the event already stored and the marker gone: still one event.
    assert h.run(audited.recover_one, h.db, collection, stuck) == "recovered"
    assert _events(h, action, rid) == 1 and "pending_audit" not in _doc(h, collection, rid)


def test_marker_clear_failure_still_succeeds_and_recovery_does_not_duplicate(flow, h, monkeypatch, standalone_only):
    """The audit event is stored but the marker could not be removed: the action succeeded; recovery later removes the
    marker and finds the event already there (same id), so no second event is written."""
    s = flow
    collection, rid, action, _, perform = _verify(s, h)

    async def cannot_clear(*args, **kwargs):
        return False

    monkeypatch.setattr(audited, "_clear_marker", cannot_clear)
    r = perform()
    monkeypatch.undo()
    assert r.status_code == 200 and _events(h, action, rid) == 1
    assert "pending_audit" in _doc(h, collection, rid)
    assert h.run(audited.recover_all, h.db)["recovered"] == 1
    assert _events(h, action, rid) == 1 and "pending_audit" not in _doc(h, collection, rid)


def test_next_covered_action_recovers_a_pending_marker_first(flow, h, monkeypatch, standalone_only):
    """A record that still waits for an audit event cannot take another covered change until that event is written:
    the next action recovers it inline, then proceeds. If recovery fails, the next action is refused and nothing changes."""
    s = flow
    collection, rid, action, _, perform = _approve(s, h)
    _leave_marker(monkeypatch, perform, action)

    async def broken(db, event):
        raise audit.AuditWriteError()

    monkeypatch.setattr(audited, "_recovery_insert", broken)
    stuck = _doc(h, collection, rid)
    blocked = s["comp"].post(f"/api/admin/orders/{rid}/review/compliance", json={"decision": "approve"})
    assert blocked.status_code == 503 and blocked.json()["error"]["code"] == "audit_recovery_pending"
    assert _doc(h, collection, rid) == stuck
    monkeypatch.undo()
    r = s["comp"].post(f"/api/admin/orders/{rid}/review/compliance", json={"decision": "approve"})
    assert r.status_code == 200, r.text
    assert _events(h, "order.sales_approved", rid) == 1 and _events(h, "order.compliance_approved", rid) == 1
    assert "pending_audit" not in _doc(h, collection, rid)


def test_order_rejection_releases_stock_only_after_it_is_recorded(flow, h, monkeypatch):
    """Rejecting an order at the finance review (after inventory allocated and reserved stock) releases the
    reservations only once the rejection and its audit event are stored."""
    s = flow
    rid = create_order(s)["id"]
    assert s["sales"].post(f"/api/admin/orders/{rid}/review/sales", json={"decision": "approve"}).status_code == 200
    assert s["comp"].post(f"/api/admin/orders/{rid}/review/compliance", json={"decision": "approve"}).status_code == 200
    assert s["inv"].post(f"/api/admin/orders/{rid}/allocate", json={}).status_code == 200
    collection, action = "orders", "order.rejected"

    def perform():
        return s["finance"].post(f"/api/admin/orders/{rid}/review/finance", json={"decision": "reject", "note": "Credit limit exceeded for this buyer."})

    reservations = h.count("stock_reservations", {"order_id": ObjectId(rid), "status": "active"})
    assert reservations > 0
    before = _doc(h, collection, rid)
    _fail_audit(monkeypatch, action)
    assert perform().status_code == 503
    assert h.count("stock_reservations", {"order_id": ObjectId(rid), "status": "active"}) == reservations
    assert _doc(h, collection, rid) == before and _events(h, action, rid) == 0
    monkeypatch.undo()
    r = perform()
    assert r.status_code == 200, r.text
    assert r.json()["order"]["status"] == "rejected" and _events(h, action, rid) == 1
    assert h.count("stock_reservations", {"order_id": ObjectId(rid), "status": "active"}) == 0


@pytest.fixture
def transactions_only(h):
    if not _transactions(h):
        pytest.skip("transaction path: needs a replica set or sharded cluster (set TEST_MONGODB_URI)")


def test_with_transactions_the_change_is_invisible_until_its_audit_event_commits(flow, h, monkeypatch, transactions_only):
    """On a replica set (MongoDB Atlas) the change and its audit event commit together: while the audit insert runs,
    other readers still see the old record, no marker is ever written, and a failed insert leaves no trace."""
    s = flow
    collection, rid, action, _, perform = _void(s, h)
    seen = {}

    async def look_from_outside(db, event):
        seen["doc"] = await db.payments.find_one({"_id": ObjectId(rid)})

    _fail_audit(monkeypatch, action, side_effect=look_from_outside)
    before = _doc(h, collection, rid)
    assert perform().json()["error"]["code"] == "audit_unavailable"
    assert seen["doc"] == before and "pending_audit" not in seen["doc"]
    assert _doc(h, collection, rid) == before and _events(h, action, rid) == 0


def test_with_transactions_a_failing_follow_up_store_aborts_the_whole_change(flow, h, monkeypatch, transactions_only):
    """The follow-ups commit with the change and its audit event: if they cannot be stored, nothing is stored."""
    s = flow
    rid = _at_finance_review(s)
    before, stock, outbound = _doc(h, "orders", rid), _stock(h), _outbound(h)

    async def broken(db, tasks, session=None):
        raise PyMongoError("simulated follow-up store failure")

    monkeypatch.setattr(audited, "_store_followups", broken)
    r = _finance_reject(s, rid)
    assert r.status_code == 503 and r.json()["error"]["code"] == "audit_unavailable"
    assert _doc(h, "orders", rid) == before and _events(h, "order.rejected", rid) == 0
    assert h.count("follow_ups", {"source.id": ObjectId(rid), "source.action": "order.rejected"}) == 0
    assert _stock(h) == stock and _outbound(h) == outbound


# ---------------------------------------------------------------- inventory confirmation (allocation)


def _event_of(h, action, rid):
    return h.find_one("audit_logs", {"action": action, "target.id": ObjectId(rid)})


def test_failed_inventory_confirmation_releases_its_reservations(flow, h, monkeypatch):
    """The audit write fails after the batches were reserved: every reservation is released again (with ledger entries),
    the stock figures are back where they were, the order is unchanged and unlocked, and no ledger discrepancy remains.
    The retry then reserves and records normally, with an audit event that counts the allocations."""
    s = flow
    collection, rid, action, status, perform = _allocate(s, h)
    before, stock = _doc(h, collection, rid), _stock(h)
    _fail_audit(monkeypatch, action)
    r = perform()
    assert r.status_code == 503 and r.json()["error"]["code"] == "audit_unavailable", r.text
    assert _stock(h) == stock and h.count("stock_reservations", {"order_id": ObjectId(rid), "status": "active"}) == 0
    released = h.count("stock_reservations", {"order_id": ObjectId(rid), "status": "released"})
    assert released > 0  # the reservations were made, then compensated
    after = _doc(h, collection, rid)
    assert after == before and after["allocation_lock"] is None and _events(h, action, rid) == 0
    assert h.run(inventory.discrepancies, h.db) == []

    monkeypatch.undo()
    r = perform()
    assert r.status_code == 200, r.text
    done = _doc(h, collection, rid)
    active = h.count("stock_reservations", {"order_id": ObjectId(rid), "status": "active"})
    allocations = sum(len(line["allocations"]) for line in done["lines"])
    assert done["status"] == status and done["allocation_lock"] is None and active == allocations > 0
    event = _event_of(h, action, rid)
    assert _events(h, action, rid) == 1 and event["metadata"]["allocations"] == allocations
    assert h.run(inventory.discrepancies, h.db) == []


def test_inventory_confirmation_with_a_pending_audit_keeps_its_reservations_until_recovered(flow, h, monkeypatch, standalone_only):
    """The confirmation is stored but neither its audit event nor a rollback could be written: the reservations belong to
    the stored confirmation (never released behind its back), the next reviewer is not told yet, and recovery writes the
    event once and then the notice."""
    s = flow
    collection, rid, action, status, perform = _allocate(s, h)
    _leave_marker(monkeypatch, perform, action)
    stuck = _doc(h, collection, rid)
    allocations = sum(len(line["allocations"]) for line in stuck["lines"])
    assert stuck["status"] == status and stuck["allocation_lock"] is None and allocations > 0
    assert h.count("stock_reservations", {"order_id": ObjectId(rid), "status": "active"}) == allocations
    assert stuck["pending_audit"]["event"]["metadata"]["allocations"] == allocations
    assert h.count("notifications", {"title": {"$regex": "needs the finance review"}}) == 0

    assert h.run(audited.recover_all, h.db) == {"recovered": 1, "invalid": 0, "failed": 0}
    assert h.run(followups.run_due, h.db, _settings(h))["done"] == 1
    assert _events(h, action, rid) == 1 and h.count("notifications", {"title": {"$regex": "needs the finance review"}}) >= 1
    assert h.count("stock_reservations", {"order_id": ObjectId(rid), "status": "active"}) == allocations
    assert h.run(inventory.discrepancies, h.db) == []


def test_concurrent_inventory_confirmations_reserve_and_record_once(flow, h):
    """Two inventory confirmations of the same order at the same moment: one wins, the other is refused before reserving
    anything; one audit event, and only the winner's reservations."""
    s = flow
    rid = _reviewed(s)
    order = _doc(h, "orders", rid)
    actor = h.find_one("users", {"role": "inventory_admin"})

    def make_event(n):
        return audit.build_event("order.inventory_confirmed", actor=actor, target_type="order", target_id=order["_id"], allocations=n,
                                 before={"status": order["status"]}, after={"status": orders.status_after("inventory")})

    async def race():
        async def one():
            try:
                await orders.allocate(h.db, order, None, None, actor, make_event=make_event)
                return "ok"
            except Exception as exc:  # noqa: BLE001
                return getattr(exc, "code", repr(exc))
        return await asyncio.gather(one(), one(), one())

    results = h.run(race)
    assert results.count("ok") == 1 and all(r == "invalid_transition" for r in results if r != "ok"), results
    done = _doc(h, "orders", rid)
    allocations = sum(len(line["allocations"]) for line in done["lines"])
    assert done["status"] == "pending_finance_review" and done["allocation_lock"] is None
    assert _events(h, "order.inventory_confirmed", rid) == 1
    assert h.count("stock_reservations", {"order_id": ObjectId(rid)}) == allocations  # nothing reserved by the losers
    assert h.count("stock_reservations", {"order_id": ObjectId(rid), "status": "active"}) == allocations
    assert h.run(inventory.discrepancies, h.db) == []


# ---------------------------------------------------------------- follow-ups of an order rejection


NOTE = "Credit limit exceeded for this buyer."


def _settings(h):
    return h.client.app.state.settings


def _at_finance_review(s):
    oid = _reviewed(s)
    assert s["inv"].post(f"/api/admin/orders/{oid}/allocate", json={}).status_code == 200
    return oid


def _finance_reject(s, rid):
    return s["finance"].post(f"/api/admin/orders/{rid}/review/finance", json={"decision": "reject", "note": NOTE})


def _rejection_effects(h, rid):
    """What a rejection's follow-ups do: released reservations, their ledger entries, notices and emails."""
    oid = ObjectId(rid)
    order = _doc(h, "orders", rid)

    return {
        "active": h.count("stock_reservations", {"order_id": oid, "status": "active"}),
        "released": h.count("stock_reservations", {"order_id": oid, "status": "released"}),
        "release_movements": h.count("stock_movements", {"type": "reservation_release"}),
        "buyer_notices": h.count("notifications", {"kind": "order.rejected", "organization_id": order["organization_id"]}),
        "staff_notices": h.count("notifications", {"kind": "order.rejected", "organization_id": None}),
        "emails": h.count("email_outbox", {"subject": {"$regex": f"{order['reference']} could not be confirmed"}}),
    }


def _due_now(h, query):
    h.run(h.db.follow_ups.update_many, query, {"$set": {"next_attempt_at": datetime.now(UTC) - timedelta(seconds=1)}})


def test_rejection_follow_ups_run_only_after_the_rejection_and_its_audit_are_stored(flow, h, monkeypatch, standalone_only):
    """A crash after the rejection was stored but before its audit event (rollback impossible): the stock stays reserved
    and nobody is told. Recovery stores the audit event and the follow-ups; they run exactly once, with the original actor,
    note and time; repeating recovery and the follow-ups (even forcing them to run again) changes nothing."""
    s = flow
    rid = _at_finance_review(s)
    reserved = h.count("stock_reservations", {"order_id": ObjectId(rid), "status": "active"})
    assert reserved > 0
    _leave_marker(monkeypatch, lambda: _finance_reject(s, rid), "order.rejected")
    stuck = _doc(h, "orders", rid)
    marker = stuck["pending_audit"]
    assert stuck["status"] == "rejected"
    assert sorted(t["kind"] for t in marker["follow_ups"]) == ["email.organization", "notify.organization", "notify.users", "order.release_stock"]
    assert h.count("follow_ups", {"source.id": ObjectId(rid), "source.action": "order.rejected"}) == 0
    effects = _rejection_effects(h, rid)
    assert (effects["active"], effects["released"], effects["buyer_notices"], effects["staff_notices"], effects["emails"]) == (reserved, 0, 0, 0, 0)

    assert h.run(audited.recover_all, h.db) == {"recovered": 1, "invalid": 0, "failed": 0}
    assert h.count("follow_ups", {"source.id": ObjectId(rid), "source.action": "order.rejected", "status": "pending"}) == 4
    assert h.run(followups.run_due, h.db, _settings(h)) == {"done": 4, "skipped": 0, "retry": 0, "failed": 0}
    first = _rejection_effects(h, rid)
    assert first["active"] == 0 and first["released"] == reserved and first["release_movements"] == reserved
    assert first["buyer_notices"] >= 1 and first["staff_notices"] == 1 and first["emails"] >= 1

    # Original actor, note and time: the audit event, the reservations' release and the notices all carry them.
    event = h.find_one("audit_logs", {"_id": marker["id"]})
    finance = event["actor"]["id"]
    assert stuck["history"][-1]["actor_id"] == finance and stuck["history"][-1]["note"] == NOTE
    for res in h.run(lambda: h.db.stock_reservations.find({"order_id": ObjectId(rid)}).to_list()):
        assert res["closed_by"] == finance and res["note"] == NOTE
    for n in h.run(lambda: h.db.notifications.find({"kind": "order.rejected"}).to_list()):
        assert n["created_at"] == stuck["updated_at"]
    assert all(t["actor_id"] == finance and t["at"] == stuck["updated_at"]
               for t in h.run(lambda: h.db.follow_ups.find({"source.id": ObjectId(rid), "source.action": "order.rejected"}).to_list()))

    # Repeated recovery and repeated runs, even after forcing every follow-up to run again: nothing new.
    assert h.run(audited.recover_all, h.db) == {"recovered": 0, "invalid": 0, "failed": 0}
    assert h.run(followups.run_due, h.db, _settings(h)) == {"done": 0, "skipped": 0, "retry": 0, "failed": 0}
    h.run(h.db.follow_ups.update_many, {"source.id": ObjectId(rid)}, {"$set": {"status": "pending", "next_attempt_at": datetime.now(UTC)}})
    h.run(followups.run_due, h.db, _settings(h))
    assert _rejection_effects(h, rid) == first and _events(h, "order.rejected", rid) == 1


def test_concurrent_follow_up_runners_do_each_follow_up_once(flow, h, monkeypatch):
    """Follow-ups that were stored with the rejection but not run yet (the request ended first): several runners at once
    release the stock once and send each notice and email once."""
    s = flow
    rid = _at_finance_review(s)
    reserved = h.count("stock_reservations", {"order_id": ObjectId(rid), "status": "active"})
    real_run = followups.run_due

    async def not_now(*args, **kwargs):
        return {"done": 0, "skipped": 0, "retry": 0, "failed": 0}

    monkeypatch.setattr(followups, "run_due", not_now)
    r = _finance_reject(s, rid)
    monkeypatch.undo()
    assert r.status_code == 200, r.text
    assert _events(h, "order.rejected", rid) == 1  # the rejection and its audit event are stored, the follow-ups wait
    assert h.count("follow_ups", {"source.id": ObjectId(rid), "source.action": "order.rejected", "status": "pending"}) == 4
    waiting = _rejection_effects(h, rid)
    assert (waiting["active"], waiting["buyer_notices"], waiting["emails"]) == (reserved, 0, 0)

    async def race():
        return await asyncio.gather(*(real_run(h.db, _settings(h)) for _ in range(4)))

    results = h.run(race)
    assert sum(c["done"] for c in results) == 4 and not any(c["retry"] or c["failed"] for c in results)
    once = _rejection_effects(h, rid)
    assert once["active"] == 0 and once["released"] == once["release_movements"] == reserved
    assert once["staff_notices"] == 1
    org_users = h.count("users", {"organization_id": _doc(h, "orders", rid)["organization_id"], "status": "active"})
    assert once["buyer_notices"] == org_users and once["emails"] == org_users


def test_a_failing_email_is_retried_alone_alerted_and_resumed_without_repeating_the_rejection(flow, h, monkeypatch, caplog):
    """The mail server refuses one recipient: the rejection, its audit event, the stock release and the in-app notices
    are done once; only that email is retried with backoff, then marked failed with an alert to audit viewers. After the
    fix, `retry_failed` sends it once; the recipient who already had it is not emailed again."""
    s = flow
    rid = _at_finance_review(s)
    org_id = _doc(h, "orders", rid)["organization_id"]
    first = h.find_one("users", {"organization_id": org_id})
    second = dict(first, _id=ObjectId(), email="second.buyer@example.com")
    h.run(h.db.users.insert_one, second)
    real_send = emailer.send

    async def refuses_second(db, settings, *, to, subject, text, raise_errors=False):
        if to == second["email"]:
            raise OSError("mailbox unavailable")
        return await real_send(db, settings, to=to, subject=subject, text=text, raise_errors=raise_errors)

    monkeypatch.setattr(emailer, "send", refuses_second)
    r = _finance_reject(s, rid)
    assert r.status_code == 200 and r.json()["order"]["status"] == "rejected", r.text
    tasks = {t["kind"]: t for t in h.run(lambda: h.db.follow_ups.find({"source.id": ObjectId(rid), "source.action": "order.rejected"}).to_list())}
    mail = tasks["email.organization"]
    assert all(t["status"] == "done" for k, t in tasks.items() if k != "email.organization")
    assert mail["status"] == "pending" and mail["attempts"] == 1 and "mailbox unavailable" in mail["last_error"]
    assert mail["next_attempt_at"] > datetime.now(UTC) and mail["delivered"] == [first["_id"]]
    after_reject = _rejection_effects(h, rid)
    history = len(_doc(h, "orders", rid)["history"])
    org_users = h.count("users", {"organization_id": org_id, "status": "active"})
    assert after_reject["active"] == 0 and after_reject["buyer_notices"] == org_users >= 2 and after_reject["emails"] == org_users - 1

    with caplog.at_level(logging.CRITICAL, logger="app.followups"):
        for attempt in range(2, followups.MAX_ATTEMPTS + 1):
            _due_now(h, {"_id": mail["_id"]})
            counts = h.run(followups.run_due, h.db, _settings(h))
            assert counts == {"done": 0, "skipped": 0, "retry": int(attempt < followups.MAX_ATTEMPTS),
                              "failed": int(attempt == followups.MAX_ATTEMPTS)}
    failed = h.find_one("follow_ups", {"_id": mail["_id"]})
    assert failed["status"] == "failed" and failed["attempts"] == followups.MAX_ATTEMPTS
    assert any("FOLLOW-UP FAILED" in m and "--retry-failed" in m for m in caplog.messages)
    assert h.count("notifications", {"kind": "followup.failed"}) >= 1  # audit viewers are told what to do
    # Nothing else was repeated: one rejection, one audit event, one release, one email to the first recipient.
    assert _rejection_effects(h, rid) == after_reject and len(_doc(h, "orders", rid)["history"]) == history
    assert _events(h, "order.rejected", rid) == 1
    _due_now(h, {"_id": mail["_id"]})
    assert h.run(followups.run_due, h.db, _settings(h))["done"] == 0  # failed stays failed until someone retries it

    monkeypatch.undo()  # the mail server works again
    assert h.run(followups.retry_failed, h.db) == 1
    assert h.run(followups.run_due, h.db, _settings(h)) == {"done": 1, "skipped": 0, "retry": 0, "failed": 0}
    rejection = {"$regex": f"{_doc(h, 'orders', rid)['reference']} could not be confirmed"}
    assert h.count("email_outbox", {"to": first["email"], "subject": rejection}) == 1
    assert h.count("email_outbox", {"to": second["email"], "subject": rejection}) == 1
    assert h.find_one("follow_ups", {"_id": mail["_id"]})["status"] == "done"
    assert h.run(followups.run_due, h.db, _settings(h))["done"] == 0


def test_follow_ups_not_stored_after_the_audit_stay_in_the_marker_and_recovery_runs_them_once(flow, h, monkeypatch, standalone_only):
    """The rejection and its audit event are stored, but storing the follow-ups fails: the action has succeeded, the
    marker keeps the follow-ups (with an alert), nothing is released or announced yet; recovery stores and runs them once."""
    s = flow
    rid = _at_finance_review(s)
    reserved = h.count("stock_reservations", {"order_id": ObjectId(rid), "status": "active"})
    real_store = audited._store_followups
    calls = []

    async def fails_once(db, tasks, session=None):
        calls.append(len(tasks))
        if len(calls) == 1:
            raise PyMongoError("simulated follow-up store failure")
        return await real_store(db, tasks, session)

    monkeypatch.setattr(audited, "_store_followups", fails_once)
    with _audit_pending_notices(h) as alerts:
        r = _finance_reject(s, rid)
    assert r.status_code == 200 and r.json()["order"]["status"] == "rejected", r.text
    stuck = _doc(h, "orders", rid)
    assert _events(h, "order.rejected", rid) == 1 and len(stuck["pending_audit"]["follow_ups"]) == 4
    assert h.count("follow_ups", {"source.id": ObjectId(rid), "source.action": "order.rejected"}) == 0
    assert alerts() >= 1
    waiting = _rejection_effects(h, rid)
    assert (waiting["active"], waiting["buyer_notices"], waiting["emails"]) == (reserved, 0, 0)

    assert h.run(audited.recover_all, h.db) == {"recovered": 1, "invalid": 0, "failed": 0}
    assert "pending_audit" not in _doc(h, "orders", rid) and _events(h, "order.rejected", rid) == 1
    assert h.run(followups.run_due, h.db, _settings(h))["done"] == 4
    once = _rejection_effects(h, rid)
    assert once["active"] == 0 and once["released"] == once["release_movements"] == reserved and once["buyer_notices"] >= 1
    assert h.run(audited.recover_all, h.db)["recovered"] == 0 and h.run(followups.run_due, h.db, _settings(h))["done"] == 0
    assert _rejection_effects(h, rid) == once


def _audit_pending_notices(h):
    """Counts the audit-pending notices sent while the block runs (the in-app half of an alert)."""
    import contextlib

    @contextlib.contextmanager
    def watch():
        before = h.count("notifications", {"kind": "audit.pending"})
        yield lambda: h.count("notifications", {"kind": "audit.pending"}) - before

    return watch()


def test_a_stale_review_notice_is_skipped_after_a_newer_decision(flow, h, monkeypatch, standalone_only):
    """The sales approval's audit event is recovered only when the compliance reviewer acts: by then the order has moved
    on, so the stored notice asking for the compliance review is skipped (its guard), not delivered late."""
    s = flow
    collection, rid, action, _, perform = _approve(s, h)
    _leave_marker(monkeypatch, perform, action)
    r = s["comp"].post(f"/api/admin/orders/{rid}/review/compliance", json={"decision": "approve"})
    assert r.status_code == 200, r.text
    sales = h.find_one("follow_ups", {"source.id": ObjectId(rid), "source.action": "order.sales_approved"})
    compliance = h.find_one("follow_ups", {"source.id": ObjectId(rid), "source.action": "order.compliance_approved"})
    assert sales["status"] == "skipped" and compliance["status"] == "done"
    assert h.count("notifications", {"title": {"$regex": "needs the compliance review"}}) == 0
    assert h.count("notifications", {"title": {"$regex": "needs the inventory review"}}) >= 1
