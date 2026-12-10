"""P6: refunds of verified payments (four eyes, never above what the payment still holds, the payment never changed),
cancellation of orders with payments, and no verification of payments on a cancelled order."""

import asyncio
from datetime import date

import pytest
from bson import Decimal128, ObjectId

from app import audit, audited, refunds
from app.deps import Auth
from app.errors import ApiError
from app.security.rbac import permissions_for

from .test_orders import approve_all, create_order, flow, pay, payment_body  # noqa: F401  (fixture)
from .test_portal import approved_buyer, catalogue  # noqa: F401  (fixture)
from .test_rfqs import setup, staff  # noqa: F401  (fixture)


@pytest.fixture
def money_flow(flow, browser, h):  # noqa: F811
    """An approved order with a verified payment of 261.42 and a second finance user."""
    s = flow
    s["finance2"] = staff(browser, h, "finance_admin")
    oid = approve_all(s, create_order(s))["id"]
    r = pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body(amount="261.42", transaction_reference="TT-REF"))
    pid = r.json()["payment"]["id"]
    assert s["finance"].post(f"/api/admin/payments/{pid}/verify", json={"bank_reference": "STMT-1", "received_on": date.today().isoformat()}).status_code == 200
    s["oid"], s["pid"] = oid, pid
    return s


def _request(s, who, amount, reason="Buyer overpaid; agreed return."):
    return s[who].post(f"/api/admin/payments/{s['pid']}/refunds", json={"amount": amount, "reason": reason})


def _payment(h, s):
    return h.find_one("payments", {"_id": ObjectId(s["pid"])})


def test_refund_needs_two_people_and_never_changes_the_payment(money_flow, h):
    s = money_flow
    before = _payment(h, s)
    r = _request(s, "finance", "100.00")
    assert r.status_code == 201, r.text
    rf = r.json()["refund"]
    assert rf["status"] == "requested" and rf["amount"] == "100.00" and rf["payment_reference"] == before["reference"]
    # The requester cannot approve or pay it out.
    own = s["finance"].post(f"/api/admin/refunds/{rf['id']}/decision", json={"decision": "approve", "note": "Looks fine."})
    assert own.status_code == 403 and own.json()["error"]["code"] == "four_eyes"
    assert h.count("audit_logs", {"action": "refund.decision_refused", "target.id": ObjectId(rf["id"])}) == 1
    assert s["finance2"].post(f"/api/admin/refunds/{rf['id']}/paid", json={"bank_reference": "OUT-1", "paid_on": date.today().isoformat()}
                              ).json()["error"]["code"] == "invalid_transition"  # not approved yet
    ok = s["finance2"].post(f"/api/admin/refunds/{rf['id']}/decision", json={"decision": "approve", "note": "Checked the overpayment."})
    assert ok.status_code == 200 and ok.json()["refund"]["status"] == "approved", ok.text
    own_pay = s["finance"].post(f"/api/admin/refunds/{rf['id']}/paid", json={"bank_reference": "OUT-1", "paid_on": date.today().isoformat()})
    assert own_pay.status_code == 403
    paid = s["finance2"].post(f"/api/admin/refunds/{rf['id']}/paid", json={"bank_reference": "OUT-1", "paid_on": date.today().isoformat()})
    assert paid.status_code == 200 and paid.json()["refund"]["status"] == "paid", paid.text
    after = _payment(h, s)
    # The original payment keeps its status, amount and verification; its history gained entries, nothing was removed.
    assert after["status"] == "verified" and after["amount"] == before["amount"] and after["verification"] == before["verification"]
    assert after["history"][: len(before["history"])] == before["history"]
    assert after["refunded"] == Decimal128("100.00") and after["refund_committed"] == Decimal128("100.00")
    # Verified totals are net of refunds paid out.
    summary = s["finance"].get(f"/api/admin/orders/{s['oid']}").json()["order"]
    assert "161.42" in str(summary)
    for action in ("payment.refund_requested", "payment.refund_approved", "payment.refund_paid"):
        assert h.count("audit_logs", {"action": action, "target.id": ObjectId(s["pid"])}) == 1
    for action in ("refund.requested", "refund.approved", "refund.paid"):
        assert h.count("audit_logs", {"action": action, "target.id": ObjectId(rf["id"])}) == 1
    # A second payout is impossible.
    again = s["finance2"].post(f"/api/admin/refunds/{rf['id']}/paid", json={"bank_reference": "OUT-2", "paid_on": date.today().isoformat()})
    assert again.status_code == 409 and _payment(h, s)["refunded"] == Decimal128("100.00")


def test_refunds_never_exceed_what_the_payment_holds(money_flow, h):
    s = money_flow
    r = _request(s, "finance", "261.43")
    assert r.status_code == 409 and r.json()["error"]["code"] == "refund_exceeds_eligible"
    assert h.count("audit_logs", {"action": "payment.refund_refused", "target.id": ObjectId(s["pid"])}) == 1
    assert _request(s, "finance", "200.00").status_code == 201
    assert _request(s, "finance2", "61.43").json()["error"]["code"] == "refund_exceeds_eligible"
    assert _request(s, "finance2", "61.42").status_code == 201
    assert _payment(h, s)["refund_committed"] == Decimal128("261.42")
    assert h.count("refunds", {"payment_id": ObjectId(s["pid"])}) == 2


def test_racing_requests_cannot_overcommit(money_flow, h):
    s = money_flow
    user = h.find_one("users", {"role": "finance_admin"})

    async def attempt():
        p = await h.db.payments.find_one({"_id": ObjectId(s["pid"])})
        o = await h.db.orders.find_one({"_id": p["order_id"]})
        try:
            from decimal import Decimal
            await refunds.request(h.db, p, o, amount=Decimal("200.00"), reason="Concurrent request test.", actor=user, req=None)
            return "ok"
        except ApiError as exc:
            return exc.code

    async def race():
        return await asyncio.gather(*(attempt() for _ in range(4)))

    outcomes = h.run(race)
    assert outcomes.count("ok") == 1, outcomes
    assert _payment(h, s)["refund_committed"] == Decimal128("200.00")


def test_rejected_and_cancelled_refunds_release_the_amount(money_flow, h):
    s = money_flow
    a = _request(s, "finance", "200.00").json()["refund"]
    r = s["finance2"].post(f"/api/admin/refunds/{a['id']}/decision", json={"decision": "reject", "note": "No overpayment found."})
    assert r.json()["refund"]["status"] == "rejected"
    assert _payment(h, s)["refund_committed"] == Decimal128("0.00")
    b = _request(s, "finance", "261.42").json()["refund"]
    c = s["finance"].post(f"/api/admin/refunds/{b['id']}/cancel", json={"reason": "Entered against the wrong payment."})
    assert c.json()["refund"]["status"] == "cancelled"
    assert _payment(h, s)["refund_committed"] == Decimal128("0.00")
    assert h.count("refunds", {}) == 2  # nothing deleted


def test_a_pending_payment_is_voided_not_refunded(money_flow, h):
    s = money_flow
    r = pay(s["buyer"], f"/api/portal/orders/{s['oid']}/payments", payment_body(amount="10.00", transaction_reference="TT-PEND"))
    pid = r.json()["payment"]["id"]
    res = s["finance"].post(f"/api/admin/payments/{pid}/refunds", json={"amount": "5.00", "reason": "Trying to refund a pending one."})
    assert res.status_code == 409 and res.json()["error"]["code"] == "not_refundable"
    assert s["sales"].post(f"/api/admin/payments/{s['pid']}/refunds", json={"amount": "5.00", "reason": "Not finance."}).status_code == 403


def test_audit_failure_rolls_the_request_back(money_flow, h, monkeypatch):
    s = money_flow
    if h.run(audited.supports_transactions, h.db):
        pytest.skip("marker rollback: standalone MongoDB only (a transaction aborts as a whole)")

    async def fail(*_a, **_k):
        raise audit.AuditWriteError()
    monkeypatch.setattr(audited, "_insert_audit", fail)
    r = _request(s, "finance", "50.00")
    assert r.status_code == 503
    monkeypatch.undo()
    p = _payment(h, s)
    assert p.get("refund_committed") in (None, Decimal128("0.00"), Decimal128("0")) and "pending_audit" not in p
    assert not any(e.get("refund_id") for e in p["history"])
    assert h.count("refunds", {}) == 0


def test_cancelling_an_order_with_payments(money_flow, h):
    s = money_flow
    # A payment awaiting verification must be settled first.
    r = pay(s["buyer"], f"/api/portal/orders/{s['oid']}/payments", payment_body(amount="10.00", transaction_reference="TT-PEND"))
    pending = r.json()["payment"]["id"]
    refused = s["boss"].post(f"/api/admin/orders/{s['oid']}/cancel", json={"reason": "Buyer withdrew the order."})
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "payments_pending"
    assert h.count("audit_logs", {"action": "order.cancel_refused", "target.id": ObjectId(s["oid"])}) == 1
    assert s["finance"].post(f"/api/admin/payments/{pending}/void", json={"reason": "Buyer withdrew the order."}).status_code == 200
    ok = s["boss"].post(f"/api/admin/orders/{s['oid']}/cancel", json={"reason": "Buyer withdrew the order."})
    assert ok.status_code == 200, ok.text
    assert ok.json()["refund_due"] == "261.42" and ok.json()["order"]["status"] == "cancelled"
    assert h.count("stock_reservations", {"order_id": ObjectId(s["oid"]), "status": "active"}) == 0
    assert h.count("audit_logs", {"action": "order.cancelled", "target.id": ObjectId(s["oid"])}) == 1
    assert _payment(h, s)["status"] == "verified"  # the verified payment is untouched; it is refunded through the workflow
    assert _request(s, "finance", "261.42").status_code == 201


def test_payments_on_a_cancelled_order_cannot_be_verified(money_flow, h):
    s = money_flow
    r = pay(s["buyer"], f"/api/portal/orders/{s['oid']}/payments", payment_body(amount="10.00", transaction_reference="TT-LATE"))
    late = r.json()["payment"]["id"]
    # The order is cancelled while that payment still waits (the race the cancel check cannot exclude).
    h.update("orders", {"_id": ObjectId(s["oid"])}, {"$set": {"status": "cancelled"}})
    v = s["finance2"].post(f"/api/admin/payments/{late}/verify", json={"bank_reference": "STMT-9", "received_on": date.today().isoformat()})
    assert v.status_code == 409 and v.json()["error"]["code"] == "order_closed"
    assert h.find_one("payments", {"_id": ObjectId(late)})["status"] == "pending_verification"
    ev = h.find_one("audit_logs", {"action": "payment.verify_refused", "target.id": ObjectId(late)})
    assert ev and ev.get("reason") == "order_closed"
    assert s["finance2"].post(f"/api/admin/payments/{late}/void", json={"reason": "Order cancelled before verification."}).status_code == 200


def test_finance_holds_the_refund_permission_only(h):
    assert "payments:refund" in {p.value for p in permissions_for("finance_admin")}
    for role in ("sales_admin", "compliance_admin", "inventory_admin", "operations_admin"):
        assert "payments:refund" not in {p.value for p in permissions_for(role)}
    assert Auth  # imported for symmetry with other suites


def test_refused_privileged_actions_are_audited_and_throttled(money_flow, h):
    """P6: a state-changing request refused by RBAC is recorded (outcome "denied"); a user who keeps trying is slowed
    down (429), which also bounds the denial events one account can write. Refused reads are not recorded."""
    from app.deps import DENIAL_LIMIT

    s = money_flow
    sales = h.find_one("users", {"role": "sales_admin"})
    assert s["sales"].get("/api/admin/refunds").status_code in (200, 403)
    reads = h.count("audit_logs", {"action": "access.denied"})
    r = s["sales"].post(f"/api/admin/payments/{s['pid']}/refunds", json={"amount": "5.00", "reason": "Not a finance user."})
    assert r.status_code == 403
    ev = h.find_one("audit_logs", {"action": "access.denied", "actor.id": sales["_id"]})
    assert ev and ev["outcome"] == "denied" and ev["metadata"]["missing_permissions"] == ["payments:refund"]
    assert ev["metadata"]["path"].endswith("/refunds") and h.count("audit_logs", {"action": "access.denied"}) == reads + 1
    codes = [s["sales"].post(f"/api/admin/payments/{s['pid']}/refunds", json={"amount": "5.00", "reason": "Not a finance user."}).status_code
             for _ in range(DENIAL_LIMIT)]
    assert codes[: DENIAL_LIMIT - 1] == [403] * (DENIAL_LIMIT - 1) and codes[-1] == 429
    assert h.count("audit_logs", {"action": "access.denied", "actor.id": sales["_id"]}) == DENIAL_LIMIT
    assert h.count("refunds", {}) == 0
