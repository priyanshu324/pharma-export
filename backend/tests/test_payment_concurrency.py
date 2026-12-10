"""P2: order-level payment concurrency protection (app/payment_locks.py). Payments sent at the same moment never take an
order's reported total (pending + verified) beyond its total; repeated submissions are idempotent; an expired or crashed
lock holder can neither block the order nor write through, release or modify a newer holder's lock. The same protocol
runs on standalone MongoDB and on a replica set (no transactions are needed), so every test here runs on both."""

import asyncio
import io
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from bson import ObjectId

from app import audit, audited, money, payment_locks
from app.errors import ApiError
from app.models import PaymentIn
from app.orders import build_payment_schedule
from app.routers import admin_orders

from .test_orders import PDF, create_order, flow, pay, payment_body  # noqa: F401  (fixture)
from .test_portal import approved_buyer, catalogue  # noqa: F401  (fixture)
from .test_rfqs import setup  # noqa: F401  (fixture)

TOTAL = Decimal("373.46")  # the flow fixture's order total
TODAY = date.today().isoformat()


class Crash(Exception):
    """A process dying at a chosen point (raised instead of returning; nothing after it runs)."""


def _actor(h, role):
    return h.find_one("users", {"role": role})


def _settings(h):
    return h.client.app.state.settings


async def _submit(h, oid, actor, amount, *, ref, token=None):
    """One payment recorded by staff through the code the API routes use. ('created' | 'duplicate', payment id) or
    (error code, None)."""
    order = await h.db.orders.find_one({"_id": ObjectId(oid)})
    body = PaymentIn(amount=amount, payment_date=date.today(), method="bank_transfer", transaction_reference=ref, client_token=token)
    try:
        p, created = await admin_orders.record_payment(h.db, _settings(h), None, order, body, [], [], actor, source="staff")
    except ApiError as exc:
        return exc.code, None
    return ("created" if created else "duplicate"), p["_id"]


def _race(h, *calls):
    async def go():
        return await asyncio.gather(*(c() for c in calls))
    return h.run(go)


def _payments(h, oid):
    async def rows():
        return await h.db.payments.find({"order_id": ObjectId(oid)}).to_list()
    return h.run(rows)


def _reported(h, oid):
    return h.run(payment_locks.counted_totals, h.db, ObjectId(oid))


def _lock(h, oid):
    return h.find_one("payment_locks", {"_id": ObjectId(oid)})


def _expire(h, oid):
    h.update("payment_locks", {"_id": ObjectId(oid)}, {"$set": {"expires_at": datetime.now(UTC) - timedelta(seconds=1)}})


def _recorded_events(h, oid):
    return h.count("audit_logs", {"action": "payment.recorded", "target.id": {"$in": [p["_id"] for p in _payments(h, oid)]}})


def _settled(h, oid):
    """The lock is free and has no outstanding intent."""
    lock = _lock(h, oid)
    assert lock["owner"] is None and lock["intent"] is None, lock


# ---------------------------------------------------------------- competing submissions


def test_two_simultaneous_full_amount_submissions_record_one_payment(flow, h):
    oid = create_order(flow)["id"]
    fin = _actor(h, "finance_admin")
    results = _race(h, *(lambda i=i: _submit(h, oid, fin, "373.46", ref=f"TT-FULL-{i}") for i in range(2)))
    assert sorted(code for code, _ in results) == ["created", "validation_error"], results
    assert _reported(h, oid) == (Decimal(0), TOTAL)
    assert len(_payments(h, oid)) == 1 and _recorded_events(h, oid) == 1
    _settled(h, oid)
    assert _lock(h, oid)["fence"] == 2  # each submission held the lock in turn


def test_many_simultaneous_smaller_submissions_never_exceed_the_total(flow, h):
    oid = create_order(flow)["id"]
    fin, boss = _actor(h, "finance_admin"), _actor(h, "super_admin")
    results = _race(h, *(lambda i=i: _submit(h, oid, fin if i % 2 else boss, "100.00", ref=f"TT-PART-{i}") for i in range(8)))
    assert [code for code, _ in results].count("created") == 3, results  # 3 x 100.00 fit in 373.46; a fourth would not
    assert all(code == "validation_error" for code, _ in results if code != "created")
    assert _reported(h, oid) == (Decimal(0), Decimal("300.00"))
    # The remainder still fits exactly; one cent more does not.
    assert h.run(_submit, h, oid, fin, "73.47", ref="TT-OVER")[0] == "validation_error"
    assert h.run(_submit, h, oid, fin, "73.46", ref="TT-REST")[0] == "created"
    assert h.run(_submit, h, oid, fin, "0.01", ref="TT-CENT")[0] == "validation_error"
    assert _reported(h, oid) == (Decimal(0), TOTAL)
    assert len(_payments(h, oid)) == 4 and _recorded_events(h, oid) == 4
    _settled(h, oid)


def test_different_keys_competing_for_the_same_outstanding_amount(flow, h):
    oid = create_order(flow)["id"]
    fin = _actor(h, "finance_admin")
    tokens = [f"p2-compete-key-{i:04d}" for i in range(4)]
    results = _race(h, *(lambda t=t: _submit(h, oid, fin, "373.46", ref="TT-KEYS", token=t) for t in tokens))
    assert sorted(code for code, _ in results) == ["created", "validation_error", "validation_error", "validation_error"], results
    winner = next(t for t, (code, _) in zip(tokens, results, strict=True) if code == "created")
    assert [p["client_token"] for p in _payments(h, oid)] == [winner]
    # A losing key was never stored: resending it is refused on capacity again, not treated as a repeat.
    loser = next(t for t in tokens if t != winner)
    assert h.run(_submit, h, oid, fin, "373.46", ref="TT-KEYS", token=loser)[0] == "validation_error"
    # The winning key returns the stored payment.
    assert h.run(_submit, h, oid, fin, "373.46", ref="TT-KEYS", token=winner)[0] == "duplicate"
    assert _reported(h, oid) == (Decimal(0), TOTAL) and len(_payments(h, oid)) == 1


# ---------------------------------------------------------------- idempotency


def test_the_same_idempotency_key_submitted_repeatedly_records_one_payment(flow, h):
    s = flow
    oid = create_order(s)["id"]
    url = f"/api/portal/orders/{oid}/payments"
    body = payment_body(amount="120.00", transaction_reference="TT-IDEM-1", client_token="buyer-form-0001-abcd")
    first = pay(s["buyer"], url, body)
    assert first.status_code == 201, first.text
    assert first.json()["duplicate"] is False
    pid = first.json()["payment"]["id"]
    notices = h.count("notifications", {"kind": "payment.recorded"})
    assert notices >= 1  # finance users heard of it
    for _ in range(3):  # double clicks and retries after a lost response
        again = pay(s["buyer"], url, body)
        assert again.status_code == 200, again.text
        assert again.json()["duplicate"] is True and again.json()["payment"]["id"] == pid
    assert len(_payments(h, oid)) == 1
    assert _recorded_events(h, oid) == 1  # audited once
    assert h.count("notifications", {"kind": "payment.recorded"}) == notices  # announced once
    assert h.count("follow_ups", {"source.id": ObjectId(pid)}) == 1
    assert h.count("payment_documents.files", {"metadata.payment_id": ObjectId(pid)}) == 1
    assert h.count("payment_documents.files", {}) == 1  # the repeats stored no documents
    # The same key with different details is refused, and nothing is stored.
    changed = pay(s["buyer"], url, {**body, "amount": "121.00"})
    assert changed.status_code == 409 and changed.json()["error"]["code"] == "idempotency_conflict"
    assert len(_payments(h, oid)) == 1 and h.count("payment_documents.files", {}) == 1
    # Without a key every submission is a new payment (the lock still caps the total).
    assert pay(s["buyer"], url, payment_body(amount="10.00", transaction_reference="TT-NOKEY")).status_code == 201
    assert pay(s["buyer"], url, payment_body(amount="10.00", transaction_reference="TT-NOKEY")).status_code == 201
    assert len(_payments(h, oid)) == 3
    # A malformed key is refused before anything happens.
    assert pay(s["buyer"], url, {**body, "client_token": "short"}).status_code == 422
    assert len(_payments(h, oid)) == 3


def test_the_same_idempotency_key_sent_simultaneously_records_one_payment(flow, h):
    oid = create_order(flow)["id"]
    fin = _actor(h, "finance_admin")
    results = _race(h, *(lambda: _submit(h, oid, fin, "50.00", ref="TT-SAME", token="same-key-at-once-0001") for _ in range(5)))
    assert sorted(code for code, _ in results) == ["created", "duplicate", "duplicate", "duplicate", "duplicate"], results
    assert len({pid for _, pid in results}) == 1
    assert len(_payments(h, oid)) == 1 and _recorded_events(h, oid) == 1
    assert _reported(h, oid) == (Decimal(0), Decimal("50.00"))
    # Keys belong to their recorder: another person's identical key is a payment of their own.
    boss = _actor(h, "super_admin")
    assert h.run(_submit, h, oid, boss, "50.00", ref="TT-SAME", token="same-key-at-once-0001")[0] == "created"
    assert len(_payments(h, oid)) == 2


# ---------------------------------------------------------------- the lock itself


def test_an_expired_lock_is_taken_over_and_the_old_owner_cannot_release_or_write_through_it(flow, h):
    oid = ObjectId(create_order(flow)["id"])
    a, _ = h.run(payment_locks.acquire, h.db, oid)
    assert a.fence == 1
    assert h.run(payment_locks.try_acquire, h.db, oid) is None  # held, lease not expired
    _expire(h, oid)
    assert h.run(payment_locks.holds, h.db, a) is False  # an expired lease no longer holds the lock
    b, doc = h.run(payment_locks.try_acquire, h.db, oid)
    assert b.fence == 2 and b.token != a.token and doc["previous"]["owner"] == a.token and doc["previous"]["fence"] == 1
    # The old owner can neither release the new owner's lock nor write an intent through it.
    assert h.run(payment_locks.release, h.db, a) is False
    assert h.run(payment_locks.write_intent, h.db, a, {"payment": {}, "event": {}, "fence": a.fence}) is False
    lock = h.find_one("payment_locks", {"_id": oid})
    assert lock["owner"] == b.token and lock["fence"] == 2 and lock["intent"] is None
    assert h.run(payment_locks.holds, h.db, b) is True
    # The new owner releases it; the document stays, so the next fence is higher still.
    assert h.run(payment_locks.release, h.db, b) is True
    assert h.run(payment_locks.release, h.db, b) is False  # releasing twice changes nothing
    c, _ = h.run(payment_locks.acquire, h.db, oid)
    assert c.fence == 3
    assert h.count("payment_locks", {}) == 1  # one lock document per order, ever


def test_one_lock_per_order_even_when_first_used_at_the_same_moment(flow, h):
    oid = ObjectId(create_order(flow)["id"])

    async def grab():
        return await payment_locks.try_acquire(h.db, oid)
    held = [r for r in _race(h, *(grab for _ in range(6))) if r is not None]
    assert len(held) == 1 and held[0][0].fence == 1
    assert h.count("payment_locks", {"_id": oid}) == 1


def test_a_process_that_crashed_holding_the_lock_blocks_the_order_only_until_its_lease_expires(flow, h, monkeypatch):
    monkeypatch.setattr(payment_locks, "WAIT", 0.3)
    oid = create_order(flow)["id"]
    fin = _actor(h, "finance_admin")
    h.run(payment_locks.acquire, h.db, ObjectId(oid))  # the holder dies here: never released
    assert h.run(_submit, h, oid, fin, "100.00", ref="TT-BLOCKED")[0] == "payment_in_progress"
    assert len(_payments(h, oid)) == 0
    _expire(h, oid)
    assert h.run(_submit, h, oid, fin, "100.00", ref="TT-AFTER")[0] == "created"
    assert _lock(h, oid)["fence"] == 2
    _settled(h, oid)


@pytest.mark.parametrize("completed_by", ["next_submission", "recovery"])
def test_a_crash_after_the_intent_is_completed_once_and_always_counted(flow, h, monkeypatch, completed_by):
    monkeypatch.setattr(payment_locks, "WAIT", 0.3)
    oid = create_order(flow)["id"]
    fin, boss = _actor(h, "finance_admin"), _actor(h, "super_admin")
    real_complete, real_release = payment_locks.complete_intent, payment_locks.release

    async def die(*_a, **_k):
        raise Crash()

    monkeypatch.setattr(payment_locks, "complete_intent", die)  # dies right after its fenced intent write...
    monkeypatch.setattr(payment_locks, "release", die)  # ...without releasing the lock
    with pytest.raises(Crash):
        h.run(_submit, h, oid, fin, "373.46", ref="TT-CRASH")
    monkeypatch.setattr(payment_locks, "complete_intent", real_complete)
    monkeypatch.setattr(payment_locks, "release", real_release)
    lock = _lock(h, oid)
    assert lock["owner"] is not None and lock["intent"]["payment"]["transaction_reference"] == "TT-CRASH"
    assert len(_payments(h, oid)) == 0  # the payment exists only as the intent
    # While the dead holder's lease runs the order waits, and recovery leaves a live lease alone.
    assert h.run(_submit, h, oid, boss, "0.01", ref="TT-WAIT")[0] == "payment_in_progress"
    assert h.run(audited.recover_all, h.db)["recovered"] == 0
    _expire(h, oid)
    if completed_by == "recovery":
        assert h.run(audited.recover_all, h.db) == {"recovered": 1, "invalid": 0, "failed": 0}
    # The next submission (after recovery, or completing the intent itself first) counts it: nothing is left to report.
    assert h.run(_submit, h, oid, boss, "0.01", ref="TT-NEXT")[0] == "validation_error"
    [stored] = _payments(h, oid)
    assert stored["transaction_reference"] == "TT-CRASH" and stored["recorded_by"] == fin["_id"] and stored["status"] == "pending_verification"
    assert _recorded_events(h, oid) == 1 and h.count("follow_ups", {"source.id": stored["_id"]}) == 1
    assert _reported(h, oid) == (Decimal(0), TOTAL)
    _settled(h, oid)
    # Repeated recovery finds nothing more to do and adds nothing.
    for _ in range(2):
        assert h.run(audited.recover_all, h.db) == {"recovered": 0, "invalid": 0, "failed": 0}
    assert len(_payments(h, oid)) == 1 and _recorded_events(h, oid) == 1


def test_a_stale_owner_cannot_write_after_its_lease_expired(flow, h, monkeypatch):
    """Owner A checks capacity, then pauses past its lease (a long GC pause, a stalled VM). Owner B takes the lock over
    and records the full amount. When A resumes, its fenced intent write matches nothing: A writes nothing and is told
    so, and the order is never over-reported."""
    oid = create_order(flow)["id"]
    fin, boss = _actor(h, "finance_admin"), _actor(h, "super_admin")
    real_record = payment_locks.record
    seen = {}

    async def pause_past_the_lease():
        _expire_async = h.db.payment_locks.update_one(
            {"_id": ObjectId(oid)}, {"$set": {"expires_at": datetime.now(UTC) - timedelta(seconds=1)}})
        await _expire_async
        seen["b"] = await _submit(h, oid, boss, "373.46", ref="TT-B")  # B: takes over (fence 2), records, releases

    async def a_pauses(*args, **kwargs):
        monkeypatch.setattr(payment_locks, "record", real_record)  # only A pauses
        return await real_record(*args, after_check=pause_past_the_lease, **kwargs)

    monkeypatch.setattr(payment_locks, "record", a_pauses)
    a = h.run(_submit, h, oid, fin, "373.46", ref="TT-A")
    assert seen["b"][0] == "created"
    assert a == ("payment_conflict", None)
    assert [p["transaction_reference"] for p in _payments(h, oid)] == ["TT-B"]
    assert _reported(h, oid) == (Decimal(0), TOTAL) and _recorded_events(h, oid) == 1
    lock = _lock(h, oid)
    assert lock["fence"] == 2 and lock["owner"] is None and lock["intent"] is None  # A's release after resuming changed nothing


def test_an_audit_failure_after_the_intent_keeps_the_payment_counted_and_recovery_audits_it_once(flow, h, monkeypatch):
    s = flow
    oid = create_order(s)["id"]
    real = audit.insert_event

    async def failing(db, doc):
        if doc["action"] == "payment.recorded":
            raise audit.AuditWriteError()
        return await real(db, doc)

    monkeypatch.setattr(audit, "insert_event", failing)
    r = pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body(amount="373.46", client_token="audit-fail-key-0001"))
    assert r.status_code == 503 and r.json()["error"]["code"] == "audit_pending"
    [stored] = _payments(h, oid)
    assert _recorded_events(h, oid) == 0
    assert _lock(h, oid)["intent"]["payment"]["_id"] == stored["_id"]  # kept until its audit record is written
    assert h.count("payment_documents.files", {"metadata.payment_id": stored["_id"]}) == 1  # its documents were kept
    assert h.count("notifications", {"kind": "audit.pending"}) >= 1  # audit viewers were alerted
    # Still counted, and the order waits for the audit record: nothing more is recorded meanwhile.
    blocked = pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body(amount="0.01", transaction_reference="TT-X"))
    assert blocked.status_code == 503 and len(_payments(h, oid)) == 1
    monkeypatch.setattr(audit, "insert_event", real)
    assert h.run(audited.recover_all, h.db)["recovered"] == 1
    assert _recorded_events(h, oid) == 1
    _settled(h, oid)
    # The buyer's retry with the same key returns the stored payment.
    again = pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body(amount="373.46", client_token="audit-fail-key-0001"))
    assert again.status_code == 200 and again.json()["payment"]["id"] == str(stored["_id"])
    assert len(_payments(h, oid)) == 1 and _recorded_events(h, oid) == 1


def test_a_refused_submission_leaves_no_documents_behind(flow, h):
    s = flow
    oid = create_order(s)["id"]
    url = f"/api/portal/orders/{oid}/payments"
    assert pay(s["buyer"], url, payment_body(amount="373.46")).status_code == 201
    r = pay(s["buyer"], url, payment_body(amount="1.00", transaction_reference="TT-OVER"))
    assert r.status_code == 422 and r.json()["error"]["fields"]["amount"]
    assert h.count("payment_documents.files", {}) == 1  # the refused upload was removed


# ---------------------------------------------------------------- the existing payment rules


def _verify(s, pid, who="boss"):
    r = s[who].post(f"/api/admin/payments/{pid}/verify", json={"bank_reference": f"STMT-{pid[-6:]}", "received_on": TODAY})
    assert r.status_code == 200, r.text


def test_rejected_and_voided_payments_free_capacity_and_verified_ones_keep_counting(flow, h):
    s = flow
    oid = create_order(s)["id"]
    url = f"/api/portal/orders/{oid}/payments"

    def report(amount, ref):
        return pay(s["buyer"], url, payment_body(amount=amount, transaction_reference=ref))

    first = report("373.46", "TT-1").json()["payment"]
    assert report("0.01", "TT-OVER").status_code == 422  # pending counts as reported
    assert s["finance"].post(f"/api/admin/payments/{first['id']}/reject", json={"reason": "No matching credit on the statement."}).status_code == 200
    second = report("373.46", "TT-2")  # a rejected payment counts towards nothing
    assert second.status_code == 201, second.text
    void = s["finance"].post(f"/api/admin/payments/{second.json()['payment']['id']}/void", json={"reason": "Reported twice by mistake; withdrawn."})
    assert void.status_code == 200
    third = report("100.00", "TT-3").json()["payment"]  # neither does a voided one
    _verify(s, third["id"], who="finance")
    assert report("273.47", "TT-OVER2").status_code == 422  # the verified 100.00 keeps counting
    assert report("273.46", "TT-4").status_code == 201
    summary = s["finance"].get(f"/api/admin/orders/{oid}").json()["order"]["payments"]
    assert (summary["verified"], summary["pending"], summary["unreported"], summary["outstanding"]) == ("100.00", "273.46", "0.00", "273.46")
    assert _reported(h, oid) == (Decimal("100.00"), Decimal("273.46"))
    assert sorted(p["status"] for p in _payments(h, oid)) == ["cancelled", "pending_verification", "rejected", "verified"]


def _scheduled_order(s, h):
    """An approved order with the standard 70/30 schedule (advance 261.42 before dispatch, balance 112.04 after
    delivery) and a shipment ready for dispatch."""
    oid = create_order(s)["id"]
    assert s["sales"].post(f"/api/admin/orders/{oid}/review/sales", json={"decision": "approve"}).status_code == 200
    assert s["comp"].post(f"/api/admin/orders/{oid}/review/compliance", json={"decision": "approve"}).status_code == 200
    assert s["inv"].post(f"/api/admin/orders/{oid}/allocate", json={}).status_code == 200
    schedule = build_payment_schedule(TOTAL, "USD", "standard_70_30", now=datetime.now(UTC), set_by=None, source="test")
    h.update("orders", {"_id": ObjectId(oid)}, {"$set": {"payment_schedule": schedule}})
    assert s["finance"].post(f"/api/admin/orders/{oid}/review/finance", json={"decision": "approve"}).status_code == 200
    assert s["boss"].post(f"/api/admin/orders/{oid}/review/final", json={"decision": "approve"}).status_code == 200
    sid = s["ops"].post(f"/api/admin/orders/{oid}/shipments", json={"shipping_method": "air", "carrier": "Example Air Cargo"}).json()["shipment"]["id"]
    s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "preparing"})
    s["ops"].post(f"/api/admin/shipments/{sid}/documents", data={"document_types": ["commercial_invoice", "packing_list"]},
                  files=[("documents", ("invoice.pdf", io.BytesIO(PDF), "application/pdf")),
                         ("documents", ("packing.pdf", io.BytesIO(PDF), "application/pdf"))])
    s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "ready_for_dispatch"})
    sh = s["ops"].get(f"/api/admin/shipments/{sid}").json()["shipment"]
    s["ops"].patch(f"/api/admin/shipments/{sid}", json={"version": sh["version"], "tracking_reference": "AWB 123-4567",
                                                        "eta": (date.today() + timedelta(days=5)).isoformat()})
    return oid, sid, schedule


def test_dispatch_stays_blocked_until_the_verified_advance_and_the_70_30_schedule_is_unchanged(flow, h):
    s = flow
    oid, sid, schedule = _scheduled_order(s, h)
    fin = _actor(h, "finance_admin")

    def dispatch():
        return s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "dispatched"})

    assert dispatch().json()["error"]["code"] == "payment_required"
    # Three reports of the advance at the same moment: one is recorded.
    results = _race(h, *(lambda i=i: _submit(h, oid, fin, "261.42", ref=f"TT-ADV-{i}") for i in range(3)))
    assert sorted(code for code, _ in results) == ["created", "validation_error", "validation_error"], results
    advance_id = str(next(pid for code, pid in results if code == "created"))
    assert dispatch().json()["error"]["code"] == "payment_required"  # pending never counts towards dispatch
    sched = s["finance"].get(f"/api/admin/orders/{oid}").json()["order"]["payments"]["schedule"]
    assert (sched["advance_amount"], sched["advance_outstanding"], sched["balance_amount"], sched["balance_outstanding"]) == \
        ("261.42", "261.42", "112.04", "112.04")
    _verify(s, advance_id)  # verified by someone other than its recorder
    d = dispatch()
    assert d.status_code == 200 and d.json()["shipment"]["status"] == "dispatched", d.text
    sched = s["finance"].get(f"/api/admin/orders/{oid}").json()["order"]["payments"]["schedule"]
    assert (sched["advance_met"], sched["balance_outstanding"], sched["balance_status"]) == (True, "112.04", "not_yet_due")
    # Only the 30% balance is left to report, and two simultaneous reports of it record one.
    results = _race(h, *(lambda i=i: _submit(h, oid, fin, "112.04", ref=f"TT-BAL-{i}") for i in range(2)))
    assert sorted(code for code, _ in results) == ["created", "validation_error"], results
    assert _reported(h, oid) == (Decimal("261.42"), Decimal("112.04"))
    # The schedule itself was never touched by any of this.
    stored = h.find_one("orders", {"_id": ObjectId(oid)})["payment_schedule"]
    assert {k: v for k, v in stored.items() if k != "set_at"} == {k: v for k, v in schedule.items() if k != "set_at"}
    assert (money.from_bson(stored["advance_amount"]), money.from_bson(stored["balance_amount"]), stored["advance_percent"],
            stored["balance_percent"]) == (Decimal("261.42"), Decimal("112.04"), 70, 30)


def test_payments_for_an_order_cancelled_meanwhile_are_refused_under_the_lock(flow, h):
    oid = create_order(flow)["id"]
    fin = _actor(h, "finance_admin")
    order = h.find_one("orders", {"_id": ObjectId(oid)})  # read while still open
    body = PaymentIn(amount="10.00", payment_date=date.today(), method="bank_transfer", transaction_reference="TT-LATE")
    h.update("orders", {"_id": ObjectId(oid)}, {"$set": {"status": "cancelled"}})  # cancelled before the lock is taken
    with pytest.raises(ApiError) as exc:
        h.run(admin_orders.record_payment, h.db, _settings(h), None, order, body, [], [], fin, source="staff")
    assert exc.value.code == "invalid_state"
    assert len(_payments(h, oid)) == 0
    _settled(h, oid)


def test_a_submission_without_a_key_works_as_before(flow, h):
    """Clients that send no key keep working exactly as before."""
    s = flow
    oid = create_order(s)["id"]
    r = s["finance"].post(f"/api/admin/orders/{oid}/payments", data={"payload": json.dumps(payment_body(amount="10.00"))})
    assert r.status_code == 201 and r.json()["duplicate"] is False
    assert _payments(h, oid)[0]["client_token"] is None
