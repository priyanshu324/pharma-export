"""Payment management: the payment detail (history, audit, the order's payment schedule) and voiding a payment that
is still awaiting verification. Financially final payments (verified, rejected, voided) never change; nothing is deleted."""

from datetime import UTC, date, datetime
from decimal import Decimal

from bson import ObjectId

from app import money
from app.orders import build_payment_schedule, payment_position

from .test_orders import create_order, flow, pay, payment_body  # noqa: F401  (fixture)
from .test_portal import approved_buyer, catalogue  # noqa: F401  (fixture)
from .test_rfqs import setup  # noqa: F401  (fixture)

REASON = "Duplicate of the earlier transfer report; entered twice."


def _order(s):
    return create_order(s)["id"]


def _buyer_payment(s, oid, amount="100.00", ref="TT-2026-001"):
    r = pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body(amount=amount, transaction_reference=ref))
    assert r.status_code == 201, r.text
    return r.json()["payment"]


def test_payment_detail_shows_order_buyer_history_and_audit(flow, h):
    s = flow
    oid = _order(s)
    p = _buyer_payment(s, oid)
    d = s["finance"].get(f"/api/admin/payments/{p['id']}").json()["payment"]
    assert d["reference"] == p["reference"] and d["amount"] == "100.00" and d["currency"] == "USD"
    assert d["order"]["id"] == oid and d["order"]["reference"].startswith("SO-") and d["order"]["total"] == "373.46"
    assert d["buyer"] and d["method"] == "bank_transfer" and d["transaction_reference"] == "TT-2026-001"
    assert d["status"] == "pending_verification" and d["source"] == "buyer" and d["documents"][0]["document_type"] == "payment_advice"
    assert [x["status"] for x in d["history"]] == ["pending_verification"] and d["history"][0]["at"]
    assert d["order_payments"]["pending"] == "100.00" and d["order_payments"]["verified"] == "0.00"
    # P5-A: the order carries the accepted 70/30 schedule; the pending 100.00 would count towards the advance once verified.
    assert d["schedule_position"] == {"basis": "if_verified", "advance_portion": "100.00", "balance_portion": "0.00"}
    assert d["order_payments"]["schedule"]["policy"] == "standard_70_30" and d["order_payments"]["schedule"]["advance_amount"] == "261.42"
    assert d["can_verify"] is True and d["can_void"] is True and d["void_blocked"] is None
    assert "audit" not in d  # finance cannot read the audit log
    boss = s["boss"].get(f"/api/admin/payments/{p['id']}").json()["payment"]
    assert [a["action"] for a in boss["audit"]] == ["payment.recorded"]
    # Read-only roles see the record but no actions; roles without payments:view get nothing.
    ops = s["ops"].get(f"/api/admin/payments/{p['id']}").json()["payment"]
    assert ops["can_void"] is False and ops["can_verify"] is False and ops["void_blocked"] is None
    assert s["inv"].get(f"/api/admin/payments/{p['id']}").status_code == 403
    assert s["comp"].get(f"/api/admin/payments/{p['id']}").status_code == 403


def test_voiding_a_pending_payment_keeps_the_record_and_audits_it(flow, h):
    s = flow
    oid = _order(s)
    p = _buyer_payment(s, oid, amount="373.46")
    url = f"/api/admin/payments/{p['id']}/void"
    # A reason is mandatory; roles without payments:void are refused before anything changes.
    assert s["finance"].post(url, json={}).status_code == 422
    assert s["finance"].post(url, json={"reason": "short"}).status_code == 422
    for role in ("sales", "ops", "inv", "comp"):
        assert s[role].post(url, json={"reason": REASON}).status_code == 403, role
    assert h.find_one("payments", {"_id": ObjectId(p["id"])})["status"] == "pending_verification"

    r = s["finance"].post(url, json={"reason": REASON})
    assert r.status_code == 200, r.text
    v = r.json()["payment"]
    assert v["status"] == "cancelled" and v["void_reason"] == REASON and v["voided_by"] == "Test finance_admin" and v["voided_at"]
    assert v["can_void"] is False and v["can_verify"] is False
    assert [x["status"] for x in v["history"]] == ["pending_verification", "cancelled"] and v["history"][1]["note"] == REASON
    # The record is kept as it was: amount, references, documents; only the status, void details and history change.
    stored = h.find_one("payments", {"_id": ObjectId(p["id"])})
    assert money.from_bson(stored["amount"]) == Decimal("373.46") and stored["transaction_reference"] == "TT-2026-001"
    assert stored["void"]["reason"] == REASON and stored["verification"] is None and len(v["documents"]) == 1
    event = h.find_one("audit_logs", {"action": "payment.voided"})
    assert event["reason"] == REASON and event["before"] == {"status": "pending_verification"} and event["after"] == {"status": "cancelled"}
    assert event["target"] == {"type": "payment", "id": stored["_id"]} and event["metadata"]["amount"] == "373.46"
    # A voided payment no longer counts as reported: the buyer can report the real payment again.
    order = s["finance"].get(f"/api/admin/orders/{oid}").json()["order"]
    assert order["payments"]["pending"] == "0.00" and order["payments"]["unreported"] == "373.46"
    assert any(n["kind"] == "payment.voided" for n in s["buyer"].get("/api/portal/notifications").json()["items"])
    assert s["buyer"].get("/api/portal/payments").json()["items"][0]["status"] == "cancelled"
    _buyer_payment(s, oid, amount="373.46", ref="TT-2026-002")


def test_final_payments_cannot_be_voided_and_nothing_is_deleted(flow, h):
    s = flow
    oid = _order(s)
    today = date.today().isoformat()
    verified = _buyer_payment(s, oid, amount="100.00")
    assert s["finance"].post(f"/api/admin/payments/{verified['id']}/verify", json={"bank_reference": "STMT-9", "received_on": today}).status_code == 200
    rejected = _buyer_payment(s, oid, amount="50.00", ref="TT-2")
    assert s["finance"].post(f"/api/admin/payments/{rejected['id']}/reject", json={"reason": "No matching credit on the statement."}).status_code == 200
    voided = _buyer_payment(s, oid, amount="20.00", ref="TT-3")
    assert s["finance"].post(f"/api/admin/payments/{voided['id']}/void", json={"reason": REASON}).status_code == 200
    for p in (verified, rejected, voided):
        before = h.find_one("payments", {"_id": ObjectId(p["id"])})
        r = s["boss"].post(f"/api/admin/payments/{p['id']}/void", json={"reason": REASON})
        assert r.status_code == 409 and r.json()["error"]["code"] == "invalid_transition", p["reference"]
        assert h.find_one("payments", {"_id": ObjectId(p["id"])}) == before  # untouched
        assert s["boss"].get(f"/api/admin/payments/{p['id']}").json()["payment"]["can_void"] is False
    # A voided payment cannot be verified afterwards either.
    assert s["finance"].post(f"/api/admin/payments/{voided['id']}/verify", json={"bank_reference": "STMT-X", "received_on": today}).status_code == 409
    # There is no way to delete a payment.
    assert s["boss"].delete(f"/api/admin/payments/{verified['id']}").status_code == 405
    assert h.count("payments", {}) == 3 and h.count("audit_logs", {"action": "payment.voided"}) == 1


def test_whoever_recorded_a_payment_cannot_void_it(flow, h):
    s = flow
    oid = _order(s)
    p = pay(s["finance"], f"/api/admin/orders/{oid}/payments", payment_body(amount="10.00", method="cheque"), files=[]).json()["payment"]
    d = s["finance"].get(f"/api/admin/payments/{p['id']}").json()["payment"]
    assert d["can_void"] is False and "another person" in d["void_blocked"]
    res = s["finance"].post(f"/api/admin/payments/{p['id']}/void", json={"reason": REASON})
    assert res.status_code == 403 and res.json()["error"]["code"] == "four_eyes"
    assert s["boss"].post(f"/api/admin/payments/{p['id']}/void", json={"reason": REASON}).status_code == 200


def test_a_payment_verified_meanwhile_is_not_voided(flow, h):
    s = flow
    oid = _order(s)
    p = _buyer_payment(s, oid)
    pid = ObjectId(p["id"])
    # Someone verified it after this person opened the page: the status match refuses the void.
    h.run(h.db.payments.update_one, {"_id": pid}, {"$set": {"status": "verified", "verification": {
        "by": h.find_one("users", {"role": "super_admin"})["_id"], "at": datetime.now(UTC), "bank_reference": "STMT-1",
        "received_on": datetime.now(UTC)}}})
    r = s["finance"].post(f"/api/admin/payments/{p['id']}/void", json={"reason": REASON})
    assert r.status_code == 409 and h.find_one("payments", {"_id": pid})["status"] == "verified"


def test_payment_position_against_the_70_30_schedule(flow, h):
    s = flow
    oid = _order(s)
    o = h.find_one("orders", {"_id": ObjectId(oid)})
    sched = build_payment_schedule(money.from_bson(o["total"]), "USD", "standard_70_30", now=datetime.now(UTC), set_by=None, source="test")
    h.run(h.db.orders.update_one, {"_id": o["_id"]}, {"$set": {"payment_schedule": sched, "prepayment_required": sched["advance_amount"]}})
    first = _buyer_payment(s, oid, amount="200.00", ref="TT-A")
    second = _buyer_payment(s, oid, amount="100.00", ref="TT-B")
    pos = s["finance"].get(f"/api/admin/payments/{second['id']}").json()["payment"]["schedule_position"]
    assert pos == {"basis": "if_verified", "advance_portion": "100.00", "balance_portion": "0.00"}  # nothing verified yet
    today = date.today().isoformat()
    s["finance"].post(f"/api/admin/payments/{first['id']}/verify", json={"bank_reference": "S1", "received_on": today})
    s["finance"].post(f"/api/admin/payments/{second['id']}/verify", json={"bank_reference": "S2", "received_on": today})
    a = s["finance"].get(f"/api/admin/payments/{first['id']}").json()["payment"]
    b = s["finance"].get(f"/api/admin/payments/{second['id']}").json()["payment"]
    # Advance 261.42: the first 200.00 pays advance; the second pays the last 61.42 of the advance and 38.58 of the balance.
    assert a["schedule_position"] == {"basis": "verified", "advance_portion": "200.00", "balance_portion": "0.00"}
    assert b["schedule_position"] == {"basis": "verified", "advance_portion": "61.42", "balance_portion": "38.58"}
    assert b["order_payments"]["schedule"]["advance_met"] is True and b["order_payments"]["schedule"]["balance_outstanding"] == "73.46"


def test_payment_position_ignores_rejected_and_voided_payments():
    order = {"currency": "USD", "total": money.to_bson(Decimal("100.00")),
             "payment_schedule": build_payment_schedule(Decimal("100.00"), "USD", "standard_70_30", now=datetime.now(UTC), set_by=None, source="t")}
    p = {"_id": ObjectId(), "amount": money.to_bson(Decimal("50")), "status": "cancelled", "created_at": datetime.now(UTC)}
    assert payment_position(order, [p], p)["basis"] == "not_counted"
    assert payment_position({**order, "payment_schedule": None}, [p], p) is None


def test_void_reason_reaches_the_buyer_in_notification_and_email(flow, h):
    """L1 regression: the void reason is shared with the buyer (the void form warns staff about this). It is sent word
    for word in the in-app notification and the email, and returned with the buyer's payment record."""
    s = flow
    oid = _order(s)
    p = _buyer_payment(s, oid)
    assert s["finance"].post(f"/api/admin/payments/{p['id']}/void", json={"reason": REASON}).status_code == 200
    note = next(n for n in s["buyer"].get("/api/portal/notifications").json()["items"] if n["kind"] == "payment.voided")
    assert p["reference"] in note["title"] and REASON in note["body"] and note["level"] == "warning"
    org_id = h.find_one("payments", {"_id": ObjectId(p["id"])})["organization_id"]
    buyer_email = h.find_one("users", {"organization_id": org_id, "status": "active"})["email"]
    email = h.last_email(buyer_email)
    assert email["subject"].startswith(f"Payment {p['reference']} was voided") and REASON in email["text"]
    mine = next(x for x in s["buyer"].get("/api/portal/payments").json()["items"] if x["id"] == p["id"])
    assert mine["status"] == "cancelled" and mine["void_reason"] == REASON
    # Staff-only details (who voided it) stay internal.
    assert "voided_by" not in mine
