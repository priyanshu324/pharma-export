"""P4: four-eyes payment review. The person who recorded a payment can neither verify it nor mark it as not received
(reject), whatever their role: another finance user, or a super administrator who did not record it, reviews it. The rule
is enforced by the API (a route check plus the atomic update condition), refused attempts are audited with outcome
`denied`, and voiding, P2 locking and idempotency are unchanged."""

import asyncio
from datetime import UTC, date, datetime

import pytest
from bson import ObjectId

from app import audit
from app.errors import ApiError
from app.routers import admin_orders

from .test_orders import create_order, flow, pay, payment_body  # noqa: F401  (fixture)
from .test_portal import approved_buyer, catalogue  # noqa: F401  (fixture)
from .test_rfqs import setup, staff  # noqa: F401  (fixture)

VERIFY = {"bank_reference": "STMT-P4-001", "received_on": date.today().isoformat()}
REJECT = {"reason": "No matching credit on the bank statement."}
RECORDER_MESSAGE = "You recorded this payment"


@pytest.fixture
def four(flow, browser, h):  # noqa: F811
    """The order flow plus a second finance administrator (`finance2`)."""
    s = dict(flow)
    s["finance2"] = staff(browser, h, "finance_admin")
    return s


def _record(b, oid, amount="100.00", ref="TT-P4-1", **extra):
    r = pay(b, f"/api/admin/orders/{oid}/payments", payment_body(amount=amount, transaction_reference=ref, **extra))
    assert r.status_code == 201, r.text
    return r.json()["payment"]["id"]


def _verify(b, pid):
    return b.post(f"/api/admin/payments/{pid}/verify", json=VERIFY)


def _reject(b, pid):
    return b.post(f"/api/admin/payments/{pid}/reject", json=REJECT)


def _doc(h, pid):
    return h.find_one("payments", {"_id": ObjectId(pid)})


def _events(h, pid, action, **extra):
    return h.count("audit_logs", {"action": action, "target.id": ObjectId(pid), **extra})


def _unchanged_pending(h, pid, before):
    after = _doc(h, pid)
    assert after == before, "a refused review must not change the payment"
    assert after["status"] == "pending_verification" and after["verification"] is None and after["rejection"] is None
    assert _events(h, pid, "payment.verified") == 0 and _events(h, pid, "payment.rejected") == 0
    assert h.count("follow_ups", {"source.id": ObjectId(pid), "source.action": {"$in": ["payment.verified", "payment.rejected"]}}) == 0


# ---------------------------------------------------------------- the recorder is refused


@pytest.mark.parametrize("action", ["verify", "reject"])
def test_the_recorder_cannot_review_their_own_payment_and_the_attempt_is_audited(four, h, action):
    s = four
    call = _verify if action == "verify" else _reject
    oid = create_order(s)["id"]
    pid = _record(s["finance"], oid)
    before = _doc(h, pid)
    r = call(s["finance"], pid)
    assert r.status_code == 403, r.text
    err = r.json()["error"]
    assert err["code"] == "four_eyes" and RECORDER_MESSAGE in err["message"] and "super administrator" in err["message"]
    _unchanged_pending(h, pid, before)
    refused = h.find_one("audit_logs", {"action": f"payment.{action}_refused", "target.id": ObjectId(pid)})
    assert refused["outcome"] == "denied" and refused["module"] == "commercial" and refused["target"]["type"] == "payment"
    assert refused["actor"]["id"] == before["recorded_by"] and refused["actor"]["role"] == "finance_admin"
    assert refused["metadata"]["refused"] == "four_eyes" and refused["metadata"]["reference"] == before["reference"]
    assert refused["request_id"]  # correlated with the refused request
    # A retry is refused too, and recorded again; the payment still does not change.
    assert call(s["finance"], pid).status_code == 403
    assert _events(h, pid, f"payment.{action}_refused", outcome="denied") == 2
    _unchanged_pending(h, pid, before)


def test_a_different_finance_user_verifies_the_payment(four, h):
    s = four
    oid = create_order(s)["id"]
    pid = _record(s["finance"], oid)
    assert _verify(s["finance"], pid).status_code == 403
    r = _verify(s["finance2"], pid)
    assert r.status_code == 200, r.text
    stored = _doc(h, pid)
    reviewer = h.find_one("users", {"_id": stored["verification"]["by"]})
    assert stored["status"] == "verified" and reviewer["_id"] != stored["recorded_by"] and reviewer["role"] == "finance_admin"
    event = h.find_one("audit_logs", {"action": "payment.verified", "target.id": ObjectId(pid)})
    assert event["actor"]["id"] == reviewer["_id"] and event["outcome"] == "success"
    trail = h.run(lambda: h.db.audit_logs.find({"target.id": ObjectId(pid)}).sort("created_at", 1).to_list())
    assert [a["action"] for a in trail] == ["payment.recorded", "payment.verify_refused", "payment.verified"]


def test_a_different_finance_user_rejects_the_payment(four, h):
    s = four
    oid = create_order(s)["id"]
    pid = _record(s["finance"], oid)
    assert _reject(s["finance"], pid).status_code == 403
    r = _reject(s["finance2"], pid)
    assert r.status_code == 200, r.text
    stored = _doc(h, pid)
    assert stored["status"] == "rejected" and stored["rejection"]["by"] != stored["recorded_by"]
    assert stored["rejection"]["reason"] == REJECT["reason"]
    assert _events(h, pid, "payment.rejected", outcome="success") == 1 and _events(h, pid, "payment.reject_refused") == 1
    # Final: it cannot be decided again.
    assert _verify(s["finance2"], pid).json()["error"]["code"] == "invalid_transition"


def test_buyer_reported_payments_are_reviewed_by_finance_as_before(four, h):
    s = four
    oid = create_order(s)["id"]
    r = pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body(amount="50.00"))
    assert r.status_code == 201, r.text
    pid = r.json()["payment"]["id"]
    assert _verify(s["finance"], pid).status_code == 200  # the buyer reported it, not this finance user
    assert _events(h, pid, "payment.verify_refused") == 0


# ---------------------------------------------------------------- roles and super administrators


def test_roles_without_payments_verify_remain_denied(four, h):
    s = four
    oid = create_order(s)["id"]
    pid = _record(s["finance"], oid)
    before = _doc(h, pid)
    for role in ("sales", "ops", "inv", "comp", "buyer"):
        for call in (_verify, _reject):
            r = call(s[role], pid)
            assert r.status_code == 403 and r.json()["error"]["code"] != "four_eyes", (role, r.text)
    _unchanged_pending(h, pid, before)
    assert h.count("audit_logs", {"target.id": ObjectId(pid), "metadata.refused": "four_eyes"}) == 0
    # A view-only role sees no review actions and no four-eyes message (it is not about them).
    view = s["ops"].get(f"/api/admin/payments/{pid}").json()["payment"]
    assert (view["can_verify"], view["can_reject"], view["review_blocked"]) == (False, False, None)


def test_super_admin_follows_segregation_of_duties_without_a_bypass(four, h):
    """RBAC.md: super administrators hold every staff permission but are still subject to segregation of duties."""
    s = four
    oid = create_order(s)["id"]
    own = _record(s["boss"], oid, ref="TT-BOSS")  # recorded by the super administrator
    for call in (_verify, _reject):
        r = call(s["boss"], own)
        assert r.status_code == 403 and r.json()["error"]["code"] == "four_eyes", r.text
    assert _events(h, own, "payment.verify_refused", outcome="denied") == 1
    assert _events(h, own, "payment.reject_refused", outcome="denied") == 1
    view = s["boss"].get(f"/api/admin/payments/{own}").json()["payment"]
    assert (view["can_verify"], view["can_reject"]) == (False, False) and view["review_blocked"].startswith(RECORDER_MESSAGE)
    assert _verify(s["finance"], own).status_code == 200  # a finance user reviews it
    other = _record(s["finance"], oid, ref="TT-FIN")
    assert _reject(s["boss"], other).status_code == 200  # and the super administrator reviews payments others recorded


# ---------------------------------------------------------------- the UI flags and messages


def test_detail_and_list_explain_why_the_recorder_cannot_review(four, h):
    s = four
    oid = create_order(s)["id"]
    pid = _record(s["finance"], oid)
    mine = s["finance"].get(f"/api/admin/payments/{pid}").json()["payment"]
    assert (mine["can_verify"], mine["can_reject"]) == (False, False) and mine["review_blocked"].startswith(RECORDER_MESSAGE)
    other = s["finance2"].get(f"/api/admin/payments/{pid}").json()["payment"]
    assert (other["can_verify"], other["can_reject"], other["review_blocked"]) == (True, True, None)
    listed = {p["id"]: p for p in s["finance"].get("/api/admin/payments").json()["items"]}[pid]
    assert (listed["can_verify"], listed["can_reject"]) == (False, False) and listed["review_blocked"].startswith(RECORDER_MESSAGE)
    listed = {p["id"]: p for p in s["finance2"].get("/api/admin/payments").json()["items"]}[pid]
    assert (listed["can_verify"], listed["can_reject"], listed["review_blocked"]) == (True, True, None)
    # Once decided, nobody is offered a review and no four-eyes message is shown.
    assert _verify(s["finance2"], pid).status_code == 200
    done = s["finance"].get(f"/api/admin/payments/{pid}").json()["payment"]
    assert (done["can_verify"], done["can_reject"], done["review_blocked"]) == (False, False, None)


# ---------------------------------------------------------------- bypass attempts


def test_direct_api_bypass_attempts_fail(four, h, monkeypatch):
    s = four
    oid = create_order(s)["id"]
    pid = _record(s["finance"], oid)
    before = _doc(h, pid)
    # Extra fields cannot name another reviewer or recorder (the bodies are strict).
    r = s["finance"].post(f"/api/admin/payments/{pid}/verify", json={**VERIFY, "by": str(ObjectId()), "recorded_by": str(ObjectId())})
    assert r.status_code in (403, 422), r.text
    r = s["finance"].post(f"/api/admin/payments/{pid}/reject", json={**REJECT, "actor_id": str(ObjectId())})
    assert r.status_code in (403, 422), r.text
    _unchanged_pending(h, pid, before)
    # Even if the route's check were skipped, the update itself only matches a different recorder.
    monkeypatch.setattr(admin_orders, "_refuse_own_review", lambda *a, **k: asyncio.sleep(0))
    for call in (_verify, _reject):
        r = call(s["finance"], pid)
        assert r.status_code == 403 and r.json()["error"]["code"] == "four_eyes", r.text
    _unchanged_pending(h, pid, before)


def test_the_atomic_update_refuses_the_recorder_at_the_service_level(four, h):
    s = four
    oid = create_order(s)["id"]
    pid = _record(s["finance"], oid)
    p = _doc(h, pid)
    recorder = h.find_one("users", {"_id": p["recorded_by"]})
    event = audit.build_event("payment.verified", actor=recorder, target_type="payment", target_id=p["_id"])
    now = datetime.now(UTC)
    with pytest.raises(ApiError) as exc:
        h.run(admin_orders._payment_transition, h.db, p, admin_orders.PS.VERIFIED, recorder,
              {"verification": {"by": recorder["_id"], "at": now, "bank_reference": "X1", "received_on": now, "note": None}},
              None, now=now, event=event, follow_ups=[])
    assert exc.value.code == "four_eyes"
    assert _doc(h, pid) == p and h.count("audit_logs", {"_id": event["_id"]}) == 0


def test_repeated_recorder_attempts_never_block_the_reviewer(four, h):
    s = four
    oid = create_order(s)["id"]
    pid = _record(s["finance"], oid)
    codes = [call(s["finance"], pid).status_code for _ in range(2) for call in (_verify, _reject)]
    assert codes == [403, 403, 403, 403]
    assert _verify(s["finance2"], pid).status_code == 200
    assert _reject(s["finance2"], pid).status_code == 409  # already decided
    assert _doc(h, pid)["status"] == "verified"


def test_a_refusal_stands_when_its_audit_record_cannot_be_written(four, h, monkeypatch):
    s = four
    oid = create_order(s)["id"]
    pid = _record(s["finance"], oid)
    before = _doc(h, pid)
    real = audit.insert_event

    async def failing(db, doc):
        if doc["action"].endswith("_refused"):
            raise audit.AuditWriteError()
        return await real(db, doc)

    monkeypatch.setattr(audit, "insert_event", failing)
    for call in (_verify, _reject):
        r = call(s["finance"], pid)
        assert r.status_code == 403 and r.json()["error"]["code"] == "four_eyes"  # still refused, never a 503
    _unchanged_pending(h, pid, before)


# ---------------------------------------------------------------- unchanged: void, P2


def test_void_rules_are_unchanged(four, h):
    s = four
    oid = create_order(s)["id"]
    pid = _record(s["finance"], oid)
    reason = {"reason": "Recorded twice by mistake; withdrawn."}
    r = s["finance"].post(f"/api/admin/payments/{pid}/void", json=reason)
    assert r.status_code == 403
    assert (r.json()["error"]["code"], r.json()["error"]["message"]) == ("four_eyes", "You recorded this payment, so another person has to void it.")
    assert h.count("audit_logs", {"target.id": ObjectId(pid), "outcome": "denied"}) == 0  # void refusals are not audited, as before
    view = s["finance"].get(f"/api/admin/payments/{pid}").json()["payment"]
    assert view["can_void"] is False and view["void_blocked"] == "You recorded this payment, so another person has to void it."
    assert s["finance2"].post(f"/api/admin/payments/{pid}/void", json=reason).status_code == 200
    assert _doc(h, pid)["status"] == "cancelled" and _events(h, pid, "payment.voided") == 1
    # A verified payment cannot be voided, by anyone.
    pid2 = _record(s["finance"], oid, ref="TT-P4-2")
    assert _verify(s["finance2"], pid2).status_code == 200
    assert s["boss"].post(f"/api/admin/payments/{pid2}/void", json=reason).json()["error"]["code"] == "invalid_transition"


def test_p2_idempotency_and_capacity_still_hold_with_four_eyes(four, h):
    s = four
    oid = create_order(s)["id"]
    body = payment_body(amount="373.46", transaction_reference="TT-P4-IDEM", client_token="p4-idempotent-key-0001")
    first = pay(s["finance"], f"/api/admin/orders/{oid}/payments", body)
    again = pay(s["finance"], f"/api/admin/orders/{oid}/payments", body)
    assert (first.status_code, again.status_code) == (201, 200) and again.json()["duplicate"] is True
    pid = first.json()["payment"]["id"]
    assert h.count("payments", {"order_id": ObjectId(oid)}) == 1
    # The full amount stays reported until a different person rejects the payment.
    over = pay(s["finance2"], f"/api/admin/orders/{oid}/payments", payment_body(amount="0.01", transaction_reference="TT-X"))
    assert over.status_code == 422, over.text
    assert _reject(s["finance"], pid).status_code == 403
    assert pay(s["finance2"], f"/api/admin/orders/{oid}/payments", payment_body(amount="0.01", transaction_reference="TT-X2")).status_code == 422
    assert _reject(s["finance2"], pid).status_code == 200
    again = pay(s["finance2"], f"/api/admin/orders/{oid}/payments", payment_body(amount="373.46", transaction_reference="TT-Y"))
    assert again.status_code == 201, again.text
    lock = h.find_one("payment_locks", {"_id": ObjectId(oid)})
    assert lock["owner"] is None and lock["intent"] is None and lock["fence"] >= 3
