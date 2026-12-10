"""Quotation withdrawal: staff with quotations:withdraw can withdraw a sent quotation the buyer has not answered, with
a reason. Revisions, the published copy and history are kept; accepted quotations and orders are never affected."""

from datetime import UTC, datetime, time, timedelta

from bson import ObjectId

from app.quotations import is_past_validity

from .test_orders import create_order, flow  # noqa: F401  (fixture)
from .test_portal import approved_buyer, catalogue  # noqa: F401  (fixture)
from .test_rfqs import sent_quotation, setup, staff  # noqa: F401  (fixture)

REASON = "Supplier price increase; the offer no longer reflects our cost."


def _withdraw(b, q, reason=REASON, version=None):
    return b.post(f"/api/admin/quotations/{q['id']}/withdraw", json={"version": version or q["version"], "reason": reason})


def test_sales_withdraws_a_sent_quotation_and_everything_is_kept(setup, h, browser):
    s = setup
    rfq, q = sent_quotation(s, h)
    before = h.find_one("quotations", {"_id": ObjectId(q["id"])})
    assert "withdraw" in q["allowed_actions"] or "withdraw" in s["sales"].get(f"/api/admin/quotations/{q['id']}").json()["quotation"]["allowed_actions"]
    # Validation and concurrency come first: a reason is required, and the version must be the one the person saw.
    assert _withdraw(s["sales"], q, reason="too short").status_code == 422
    assert s["sales"].post(f"/api/admin/quotations/{q['id']}/withdraw", json={"reason": REASON}).status_code == 422
    stale = _withdraw(s["sales"], q, version=q["version"] + 5)
    assert stale.status_code == 409 and h.find_one("quotations", {"_id": before["_id"]})["status"] == "sent"

    r = _withdraw(s["sales"], q)
    assert r.status_code == 200, r.text
    w = r.json()["quotation"]
    assert w["status"] == "withdrawn" and w["withdrawal"]["reason"] == REASON and w["withdrawal"]["by"] == "Test sales_admin"
    assert w["withdrawal"]["revision"] == before["revision"] and w["allowed_actions"] == []
    after = h.find_one("quotations", {"_id": before["_id"]})
    # Revisions, the published copy, the working copy and earlier history are untouched; one history entry is added.
    assert after["published"] == before["published"] and after["content"] == before["content"] and after["revision"] == before["revision"]
    assert after["history"][:-1] == before["history"] and after["history"][-1]["status"] == "withdrawn"
    assert after["history"][-1]["note"] == REASON and after["version"] == before["version"] + 1
    assert h.find_one("rfqs", {"_id": before["rfq_id"]})["outcome"] == "withdrawn"
    event = h.find_one("audit_logs", {"action": "quotation.withdrawn"})
    assert event["reason"] == REASON and event["before"] == {"status": "sent"} and event["after"] == {"status": "withdrawn"}
    assert event["actor"]["id"] == after["withdrawal"]["by"] and event["metadata"]["revision"] == before["revision"]
    # The buyer is told, sees it as withdrawn (without the internal reason) and can no longer accept it.
    notes = s["buyer"].get("/api/portal/notifications").json()["items"]
    assert notes[0]["kind"] == "quotation.withdrawn"
    mine = s["buyer"].get(f"/api/portal/quotations/{q['id']}").json()["quotation"]
    assert mine["status"] == "withdrawn" and mine["withdrawn_at"] and mine["allowed_actions"] == [] and REASON not in str(mine)
    accept = s["buyer"].post(f"/api/portal/quotations/{q['id']}/accept", json={"accept_terms": True, "revision": 1, "purchase_order_reference": "PO-1"})
    assert accept.status_code == 409 and accept.json()["error"]["code"] == "quotation_withdrawn"
    # Final: no second withdrawal, no revision, no messages.
    assert _withdraw(s["sales"], w).status_code == 409
    assert s["sales"].post(f"/api/admin/quotations/{q['id']}/revise", json={"version": w["version"]}).status_code == 409
    assert s["sales"].post(f"/api/admin/quotations/{q['id']}/messages", json={"message": "Are you still interested?"}).status_code == 409


def test_withdrawal_needs_the_permission(setup, h, browser):
    s = setup
    _, q = sent_quotation(s, h)
    assert "withdraw" not in s["finance"].get(f"/api/admin/quotations/{q['id']}").json()["quotation"]["allowed_actions"]
    for role in ("finance_admin", "inventory_admin", "compliance_admin", "operations_admin"):
        assert _withdraw(staff(browser, h, role), q).status_code == 403, role
    assert _withdraw(s["buyer"], q).status_code == 403
    assert h.find_one("quotations", {"_id": ObjectId(q["id"])})["status"] == "sent"
    assert _withdraw(staff(browser, h, "super_admin"), q).status_code == 200


def test_a_quotation_in_negotiation_can_be_withdrawn(setup, h):
    s = setup
    _, q = sent_quotation(s, h)
    assert s["buyer"].post(f"/api/portal/quotations/{q['id']}/negotiate", json={"message": "Could you improve the unit price?"}).status_code == 200
    q = s["sales"].get(f"/api/admin/quotations/{q['id']}").json()["quotation"]
    assert q["status"] == "negotiation"
    r = _withdraw(s["sales"], q)
    assert r.status_code == 200 and h.find_one("audit_logs", {"action": "quotation.withdrawn"})["before"] == {"status": "negotiation"}


def test_drafts_and_revisions_in_progress_cannot_be_withdrawn(setup, h):
    s = setup
    _, q = sent_quotation(s, h)
    q = s["sales"].post(f"/api/admin/quotations/{q['id']}/revise", json={"version": q["version"]}).json()["quotation"]
    assert q["status"] == "draft" and "withdraw" not in q["allowed_actions"]
    r = _withdraw(s["sales"], q)
    assert r.status_code == 409 and r.json()["error"]["code"] == "invalid_transition"


def test_accepted_quotations_and_their_orders_are_never_affected(flow, h):
    s = flow
    order = create_order(s)
    q = s["sales"].get(f"/api/admin/quotations/{s['q']['id']}").json()["quotation"]
    assert q["status"] == "accepted" and "withdraw" not in q["allowed_actions"]
    r = _withdraw(s["sales"], q)
    assert r.status_code == 409 and r.json()["error"]["code"] == "invalid_transition"
    # Even if a quotation an order came from were back in an open state, the order check refuses the withdrawal.
    h.run(h.db.quotations.update_one, {"_id": ObjectId(q["id"])}, {"$set": {"status": "sent"}})
    r = _withdraw(s["sales"], h.find_one("quotations", {"_id": ObjectId(q["id"])}) | {"id": q["id"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "order_exists"
    stored = h.find_one("orders", {"_id": ObjectId(order["id"])})
    assert stored["status"] == "pending_sales_review" and h.count("audit_logs", {"action": "quotation.withdrawn"}) == 0


# ---------------------------------------------------------------- L2: validity is checked before withdrawing


def _valid_until(h, q, when):
    h.update("quotations", {"_id": ObjectId(q["id"])}, {"$set": {"valid_until": when}})


def test_a_quotation_past_its_validity_is_expired_not_withdrawn(setup, h):
    """A sent quotation whose last valid day has passed (but that no read has marked expired yet) is recorded as expired,
    with the normal expiry audit and notices. Nothing is withdrawn and the staff member gets 409 quotation_expired."""
    s = setup
    rfq, q = sent_quotation(s, h)
    yesterday = datetime.now(UTC).date() - timedelta(days=1)
    _valid_until(h, q, datetime.combine(yesterday, time(23, 59, 59, 999000), UTC))
    before = h.find_one("quotations", {"_id": ObjectId(q["id"])})
    assert before["status"] == "sent"

    r = _withdraw(s["sales"], q)
    assert r.status_code == 409 and r.json()["error"]["code"] == "quotation_expired", r.text
    after = h.find_one("quotations", {"_id": before["_id"]})
    assert after["status"] == "expired" and after.get("withdrawal") is None and after["version"] == before["version"] + 1
    assert after["history"][:-1] == before["history"] and after["history"][-1]["status"] == "expired"
    assert after["history"][-1]["note"] == "Validity period ended." and after["history"][-1]["actor_id"] is None
    assert h.find_one("rfqs", {"_id": before["rfq_id"]})["outcome"] == "expired"
    assert h.count("audit_logs", {"action": "quotation.expired", "target.id": before["_id"]}) == 1
    assert h.count("audit_logs", {"action": "quotation.withdrawn"}) == 0
    assert s["buyer"].get("/api/portal/notifications").json()["items"][0]["kind"] == "quotation.expired"
    # Final either way: the buyer cannot accept it and it cannot be withdrawn afterwards.
    accept = s["buyer"].post(f"/api/portal/quotations/{q['id']}/accept", json={"accept_terms": True, "revision": 1, "purchase_order_reference": "PO-1"})
    assert accept.status_code == 409
    again = _withdraw(s["sales"], q, version=after["version"])
    assert again.status_code == 409 and again.json()["error"]["code"] == "invalid_transition"
    assert h.count("audit_logs", {"action": "quotation.expired", "target.id": before["_id"]}) == 1


def test_a_quotation_on_its_last_valid_day_can_be_withdrawn(setup, h):
    """Boundary: a quotation is valid up to the end of its last valid day (UTC), so it can still be withdrawn that day."""
    s = setup
    _, q = sent_quotation(s, h)
    today = datetime.now(UTC).date()
    _valid_until(h, q, datetime.combine(today, time(23, 59, 59, 999000), UTC))
    r = _withdraw(s["sales"], q)
    assert r.status_code == 200, r.text
    assert r.json()["quotation"]["status"] == "withdrawn"
    assert h.count("audit_logs", {"action": "quotation.expired"}) == 0


def test_a_quotation_whose_validity_ended_a_moment_ago_is_expired(setup, h):
    """Boundary: one second past the validity end is enough for expiry."""
    s = setup
    _, q = sent_quotation(s, h)
    _valid_until(h, q, datetime.now(UTC) - timedelta(seconds=1))
    r = _withdraw(s["sales"], q)
    assert r.status_code == 409 and r.json()["error"]["code"] == "quotation_expired"
    assert h.find_one("quotations", {"_id": ObjectId(q["id"])})["status"] == "expired"


def test_validity_boundary_is_inclusive():
    """The exact boundary, shared with expire_due: still valid at valid_until, past validity one millisecond later."""
    end = datetime(2026, 12, 7, 23, 59, 59, 999000, tzinfo=UTC)
    assert is_past_validity({"valid_until": end}, now=end) is False
    assert is_past_validity({"valid_until": end}, now=end - timedelta(hours=12)) is False
    assert is_past_validity({"valid_until": end}, now=end + timedelta(milliseconds=1)) is True
    assert is_past_validity({"valid_until": None}, now=end) is False
