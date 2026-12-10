"""P7: payment-schedule amendments. A reason and the buyer's agreement are required, another finance user approves
(never the requester), only an approved amendment changes the order (stored with its audit event), and every earlier
schedule is kept."""

from bson import Decimal128, ObjectId
import pytest

from app import audit, audited

from .test_orders import approve_all, create_order, flow  # noqa: F401  (fixture)
from .test_portal import approved_buyer, catalogue  # noqa: F401  (fixture)
from .test_rfqs import setup, staff  # noqa: F401  (fixture)

FIFTY = {"policy": "custom", "basis": "percent", "advance_percent": 50}


@pytest.fixture
def amend(flow, browser, h):  # noqa: F811
    s = flow
    s["finance2"] = staff(browser, h, "finance_admin")
    s["oid"] = create_order(s)["id"]
    return s


def _ask(s, who="finance", plan=None, **over):
    body = {"plan": plan or FIFTY, "reason": "Buyer asked for a 50/50 split for this first order.",
            "buyer_agreement": "Email from the buyer, 3 Dec 2026", **over}
    return s[who].post(f"/api/admin/orders/{s['oid']}/schedule-amendments", json=body)


def _order(h, s):
    return h.find_one("orders", {"_id": ObjectId(s["oid"])})


def test_amendment_needs_a_second_finance_user_and_keeps_every_revision(amend, h):
    s = amend
    before = _order(h, s)["payment_schedule"]
    assert before["advance_percent"] == 70
    r = _ask(s)
    assert r.status_code == 201, r.text
    a = r.json()["amendment"]
    assert a["status"] == "requested" and a["proposed"]["advance_percent"] == 50
    # Nothing changed on the order yet; a second request is refused while one is open.
    assert _order(h, s)["payment_schedule"]["advance_percent"] == 70
    assert _ask(s, "finance2").json()["error"]["code"] == "amendment_pending"
    # The requester cannot approve it (audited refusal).
    r = s["finance"].post(f"/api/admin/schedule-amendments/{a['id']}/decision", json={"decision": "approve", "note": "Self approval."})
    assert r.status_code == 403 and r.json()["error"]["code"] == "four_eyes"
    assert h.count("audit_logs", {"action": "order.payment_schedule_amendment_refused", "outcome": "denied"}) == 1
    r = s["finance2"].post(f"/api/admin/schedule-amendments/{a['id']}/decision", json={"decision": "approve", "note": "Agreed by the director."})
    assert r.status_code == 200, r.text
    assert r.json()["amendment"]["status"] == "approved"
    o = _order(h, s)
    sched = o["payment_schedule"]
    assert sched["advance_percent"] == 50 and sched["source"] == "amendment" and sched["advance_amount"] == Decimal128("186.73")
    assert sched["advance_amount"].to_decimal() + sched["balance_amount"].to_decimal() == o["total"].to_decimal()
    assert o["payment_terms"] == sched["terms"]
    assert len(o["payment_schedule_history"]) == 1 and o["payment_schedule_history"][0]["advance_percent"] == 70
    assert "pending_audit" not in o
    event = h.find_one("audit_logs", {"action": "order.payment_schedule_amended", "target.id": o["_id"]})
    assert event and event["metadata"]["buyer_agreement"].startswith("Email") and event["actor"]["id"] != event["metadata"]["requested_by"]
    assert h.count("audit_logs", {"action": "order.payment_schedule_amendment_approved"}) == 1
    # The buyer is told.
    assert h.count("notifications", {"organization_id": o["organization_id"], "kind": "order.payment_schedule_amended"}) == 1
    # A second amendment back to 70/30 keeps both earlier schedules.
    a2 = _ask(s, "finance2", plan={"policy": "standard_70_30"}, reason="Buyer reverted to the standard terms.").json()["amendment"]
    assert s["finance"].post(f"/api/admin/schedule-amendments/{a2['id']}/decision", json={"decision": "approve", "note": "Fine."}).status_code == 200
    o = _order(h, s)
    assert o["payment_schedule"]["advance_percent"] == 70 and [x["advance_percent"] for x in o["payment_schedule_history"]] == [70, 50]
    listed = s["finance"].get(f"/api/admin/orders/{s['oid']}/schedule-amendments").json()
    assert [x["status"] for x in listed["items"]] == ["approved", "approved"] and len(listed["revisions"]) == 2


def test_reject_cancel_and_validation(amend, h):
    s = amend
    assert _ask(s, reason="short").status_code == 422
    assert _ask(s, buyer_agreement="").status_code == 422
    same = _ask(s, plan={"policy": "standard_70_30"})
    assert same.status_code == 422
    too_much = _ask(s, plan={"policy": "custom", "basis": "fixed", "advance_amount": "999999.00"})
    assert too_much.status_code == 422
    a = _ask(s).json()["amendment"]
    r = s["finance2"].post(f"/api/admin/schedule-amendments/{a['id']}/decision", json={"decision": "reject", "note": "No agreement on file."})
    assert r.status_code == 200 and r.json()["amendment"]["status"] == "rejected"
    assert _order(h, s)["payment_schedule"]["advance_percent"] == 70 and not _order(h, s).get("payment_schedule_history")
    a = _ask(s).json()["amendment"]
    assert s["finance2"].post(f"/api/admin/schedule-amendments/{a['id']}/cancel", json={"reason": "Not mine to cancel."}).status_code == 409
    r = s["finance"].post(f"/api/admin/schedule-amendments/{a['id']}/cancel", json={"reason": "Buyer changed their mind."})
    assert r.status_code == 200 and r.json()["amendment"]["status"] == "cancelled"
    assert s["finance2"].post(f"/api/admin/schedule-amendments/{a['id']}/decision", json={"decision": "approve", "note": "Too late."}).status_code == 409
    assert h.count("audit_logs", {"action": {"$in": ["order.payment_schedule_amendment_requested", "order.payment_schedule_amendment_rejected",
                                                     "order.payment_schedule_amendment_cancelled"]}}) == 4


def test_not_after_dispatch_not_for_legacy_orders_and_stale_requests_fail(amend, h):
    s = amend
    a = _ask(s).json()["amendment"]
    # The schedule changed under the request (simulated): approval fails and nothing changes.
    h.update("orders", {"_id": ObjectId(s["oid"])}, {"$set": {"payment_schedule.set_at": h.find_one("orders", {"_id": ObjectId(s["oid"])})["created_at"].replace(year=2020)}})
    r = s["finance2"].post(f"/api/admin/schedule-amendments/{a['id']}/decision", json={"decision": "approve", "note": "Approving now."})
    assert r.status_code == 409 and r.json()["error"]["code"] == "amendment_stale"
    assert h.find_one("schedule_amendments", {"_id": ObjectId(a["id"])})["status"] == "failed"
    assert _order(h, s)["payment_schedule"]["advance_percent"] == 70
    # Dispatched or closed orders cannot be amended.
    h.update("orders", {"_id": ObjectId(s["oid"])}, {"$set": {"status": "shipped"}})
    assert _ask(s).json()["error"]["code"] == "not_amendable"
    # A legacy order without a structured schedule keeps the legacy rule.
    h.update("orders", {"_id": ObjectId(s["oid"])}, {"$set": {"status": "approved", "payment_schedule": None}})
    assert _ask(s).json()["error"]["code"] == "legacy_order"


def test_permissions(amend, h):
    s = amend
    for who in ("sales", "comp", "inv", "ops"):
        assert _ask(s, who).status_code == 403
    assert s["sales"].get(f"/api/admin/orders/{s['oid']}/schedule-amendments").json()["can_request"] is False


def test_audit_failure_leaves_the_order_unchanged(amend, h, monkeypatch):
    s = amend
    if h.run(audited.supports_transactions, h.db):
        pytest.skip("marker rollback: standalone MongoDB only (a transaction aborts as a whole)")
    a = _ask(s).json()["amendment"]

    async def fail(*_a, **_k):
        raise audit.AuditWriteError()

    monkeypatch.setattr(audited, "_insert_audit", fail)
    r = s["finance2"].post(f"/api/admin/schedule-amendments/{a['id']}/decision", json={"decision": "approve", "note": "Approving now."})
    assert r.status_code == 503
    monkeypatch.undo()
    o = _order(h, s)
    assert o["payment_schedule"]["advance_percent"] == 70 and not o.get("payment_schedule_history") and "pending_audit" not in o
    # The request is open again and can be approved once the audit log works.
    assert h.find_one("schedule_amendments", {"_id": ObjectId(a["id"])})["status"] == "requested"
    r = s["finance2"].post(f"/api/admin/schedule-amendments/{a['id']}/decision", json={"decision": "approve", "note": "Approving now."})
    assert r.status_code == 200, r.text
    assert _order(h, s)["payment_schedule"]["advance_percent"] == 50
