"""P6: L4 audit atomicity extended to quotation approval (and send), buyer acceptance and rejection, order creation and
cancellation, refund requests, buyer verification decisions, eligibility decisions, document decisions and stock
adjustments. Each change is never stored without its audit event, and nothing is announced before both are stored.

Failures are injected at the audit insert (both topologies: the transaction path on a replica set) and at the rollback
(the marker path: standalone MongoDB only, skipped with transactions, as in tests/test_audit_atomicity.py)."""

from datetime import date

import pytest
from bson import ObjectId

from app import audit, audited, inventory

from .conftest import registered_buyer
from .test_audit_atomicity import (_doc, _events, _fail_audit, _leave_marker, _outbound, _pending_payment, _stock, _without_marker, standalone_only)  # noqa: F401  (fixture)
from .test_compliance import cs, decide, upload  # noqa: F401  (fixture)
from .test_orders import flow  # noqa: F401  (fixture)
from .test_portal import approved_buyer, catalogue  # noqa: F401  (fixture)
from .test_rfqs import approved_rfq, priced, sent_quotation, setup  # noqa: F401  (fixture)

TODAY = date.today().isoformat()


def _status(doc):
    return doc["status"]


# ---------------------------------------------------------------- actions on the order flow (fixture `flow`)


def _quote_approve(s, h, browser):
    rfq = approved_rfq(s, h)
    q = s["sales"].post(f"/api/admin/rfqs/{rfq['id']}/quotation").json()["quotation"]
    q = s["sales"].put(f"/api/admin/quotations/{q['id']}", json=priced(q)).json()["quotation"]
    q = s["sales"].post(f"/api/admin/quotations/{q['id']}/submit", json={"version": q["version"]}).json()["quotation"]
    return "quotations", q["id"], "quotation.approved", _status, "sent", lambda: s["finance"].post(
        f"/api/admin/quotations/{q['id']}/approve", json={"note": "Margin checked."})


def _quote_accept(s, h, browser):
    _, q = sent_quotation(s, h)
    return "quotations", q["id"], "quotation.accepted", _status, "accepted", lambda: s["buyer"].post(
        f"/api/portal/quotations/{q['id']}/accept", json={"accept_terms": True, "revision": 1, "purchase_order_reference": "PO-ATOM"})


def _quote_reject(s, h, browser):
    _, q = sent_quotation(s, h)
    return "quotations", q["id"], "quotation.rejected", _status, "rejected", lambda: s["buyer"].post(
        f"/api/portal/quotations/{q['id']}/reject", json={"revision": 1, "reason": "We found a closer supplier for this tender."})


def _order_cancel(s, h, browser):
    oid = s["sales"].post("/api/admin/orders", json={"quotation_id": s["q"]["id"]}).json()["order"]["id"]
    return "orders", oid, "order.cancelled", _status, "cancelled", lambda: s["boss"].post(
        f"/api/admin/orders/{oid}/cancel", json={"reason": "The buyer withdrew the order."})


def _refund_request(s, h, browser):
    pid = _pending_payment(s)
    assert s["finance"].post(f"/api/admin/payments/{pid}/verify", json={"bank_reference": "STMT-P6", "received_on": TODAY}).status_code == 200
    return "payments", pid, "payment.refund_requested", _status, "verified", lambda: s["finance"].post(
        f"/api/admin/payments/{pid}/refunds", json={"amount": "40.00", "reason": "Overpaid; agreed return to the buyer."})


# ---------------------------------------------------------------- compliance actions (fixture `cs`)


def _buyer_approve(s, h, browser):
    org = registered_buyer(browser(), h, "atomicity.buyer@example.com", login=False)
    return "organizations", org, "buyer.approved", lambda d: d["verification"]["status"], "approved", lambda: s["comp"].post(
        f"/api/admin/buyers/{org}/decision", json={"action": "approve"})


def _eligibility(s, h, browser):
    p_both = s["c"]["p_both"]
    h.grant_eligibility([p_both])
    rec = h.find_one("product_eligibility", {"product_id": p_both, "country_code": "NP"})

    def perform():
        current = s["comp"].get(f"/api/admin/compliance/eligibility/{rec['_id']}").json()["record"]
        return decide(s["comp"], current, "restricted", note="Import permit needed per consignment.")
    return "product_eligibility", str(rec["_id"]), "eligibility.restricted", _status, "restricted", perform


def _document(s, h, browser):
    doc = upload(s["comp"], "product", s["c"]["p_both"], "gmp").json()["document"]
    return "controlled_documents", doc["id"], "document.verified", lambda d: d["verification"]["status"], "verified", lambda: s["boss"].post(
        f"/api/admin/documents/{doc['id']}/verify", json={"decision": "verified", "note": "Matches the register."})


FLOW = {"quote_approve": _quote_approve, "quote_accept": _quote_accept, "quote_reject": _quote_reject, "order_cancel": _order_cancel,
        "refund_request": _refund_request}
COMPLIANCE = {"buyer_approve": _buyer_approve, "eligibility": _eligibility, "document": _document}
CASES = [("flow", n) for n in FLOW] + [("cs", n) for n in COMPLIANCE]


@pytest.fixture
def env(request, browser, h):
    which, name = request.param
    s = request.getfixturevalue(which)
    return (FLOW if which == "flow" else COMPLIANCE)[name](s, h, browser)


@pytest.mark.parametrize("env", CASES, indirect=True, ids=[n for _, n in CASES])
def test_audit_failure_leaves_the_record_unchanged_and_announces_nothing(env, h, monkeypatch):
    collection, rid, action, state, expected, perform = env
    before, outbound, stock, tasks = _doc(h, collection, rid), _outbound(h), _stock(h), h.count("follow_ups")
    _fail_audit(monkeypatch, action)
    r = perform()
    assert r.status_code == 503 and r.json()["error"]["code"] == "audit_unavailable", r.text
    assert _doc(h, collection, rid) == before
    assert _events(h, action, rid) == 0 and _outbound(h) == outbound
    assert h.count("follow_ups") == tasks and _stock(h) == stock
    monkeypatch.undo()
    r = perform()
    assert r.status_code in (200, 201), r.text
    after = _doc(h, collection, rid)
    assert state(after) == expected and "pending_audit" not in after and _events(h, action, rid) == 1


@pytest.mark.parametrize("env", CASES, indirect=True, ids=[n for _, n in CASES])
def test_a_stuck_change_is_recovered_once_without_touching_business_fields(env, h, monkeypatch, standalone_only):
    collection, rid, action, state, expected, perform = env
    _leave_marker(monkeypatch, perform, action)
    stuck = _doc(h, collection, rid)
    assert state(stuck) == expected and stuck["pending_audit"]["action"] == action and _events(h, action, rid) == 0
    assert h.run(audited.recover_all, h.db) == {"recovered": 1, "invalid": 0, "failed": 0}
    assert h.run(audited.recover_all, h.db) == {"recovered": 0, "invalid": 0, "failed": 0}
    assert _doc(h, collection, rid) == _without_marker(stuck) and _events(h, action, rid) == 1


def test_quotation_approval_sends_with_both_events_and_quotes_the_rfq(flow, h):
    s = flow
    collection, qid, *_rest, perform = _quote_approve(s, h, None)
    assert perform().status_code == 200
    q = _doc(h, "quotations", qid)
    approved = h.find_one("audit_logs", {"action": "quotation.approved", "target.id": ObjectId(qid)})
    sent = h.find_one("audit_logs", {"action": "quotation.sent", "target.id": ObjectId(qid)})
    assert approved and sent and approved["metadata"]["sent_event"] == str(sent["_id"])
    assert h.find_one("rfqs", {"_id": q["rfq_id"]})["status"] == "quoted"


# ---------------------------------------------------------------- order creation (a new record)


def test_order_creation_with_a_failing_audit_creates_nothing(flow, h, monkeypatch):
    s = flow
    orders_before, outbound, tasks = h.count("orders"), _outbound(h), h.count("follow_ups")
    _fail_audit(monkeypatch, "order.created")
    r = s["sales"].post("/api/admin/orders", json={"quotation_id": s["q"]["id"]})
    assert r.status_code == 503 and r.json()["error"]["code"] == "audit_unavailable", r.text
    assert h.count("orders") == orders_before and _outbound(h) == outbound and h.count("follow_ups") == tasks
    assert h.count("audit_logs", {"action": "order.created"}) == 0
    monkeypatch.undo()
    r = s["sales"].post("/api/admin/orders", json={"quotation_id": s["q"]["id"]})
    assert r.status_code == 201, r.text
    oid = r.json()["order"]["id"]
    assert "pending_audit" not in _doc(h, "orders", oid) and _events(h, "order.created", oid) == 1
    assert h.count("follow_ups", {"source.id": ObjectId(oid), "status": "done"}) >= 1  # notices ran after the change was stored
    # A second order for the same quotation is still refused (unique per quotation).
    assert s["sales"].post("/api/admin/orders", json={"quotation_id": s["q"]["id"]}).status_code == 409


def test_order_creation_whose_follow_ups_could_not_be_stored_is_completed_by_recovery(flow, h, monkeypatch, standalone_only):
    from pymongo.errors import PyMongoError

    s = flow

    async def broken(*_a, **_k):
        raise PyMongoError("follow-up store down")
    monkeypatch.setattr(audited, "_store_followups", broken)
    r = s["sales"].post("/api/admin/orders", json={"quotation_id": s["q"]["id"]})
    assert r.status_code == 201, r.text  # the order and its audit event are stored: the creation succeeded
    monkeypatch.undo()
    oid = r.json()["order"]["id"]
    stuck = _doc(h, "orders", oid)
    assert stuck["pending_audit"]["action"] == "order.created" and _events(h, "order.created", oid) == 1
    assert h.run(audited.recover_all, h.db) == {"recovered": 1, "invalid": 0, "failed": 0}
    assert "pending_audit" not in _doc(h, "orders", oid) and _events(h, "order.created", oid) == 1
    assert h.count("follow_ups", {"source.id": ObjectId(oid)}) >= 1


# ---------------------------------------------------------------- stock adjustments


def _adjustable(s, h):
    """A released batch with 100 in a sellable location, and that location's id."""
    b = h.find_one("batches", {"on_hand": {"$gte": 50}, "stock.0": {"$exists": True}})
    return b, b["stock"][0]["location_id"]


def _adjust(s, bid, loc, delta=3):
    return s["inv"].post(f"/api/admin/batches/{bid}/adjust", json={"location_id": str(loc), "delta": delta, "reason": "damaged",
                                                                   "note": "Crushed carton found at the count."})


def test_an_adjustment_its_ledger_entry_and_its_audit_event_are_one(flow, h):
    s = flow
    b, loc = _adjustable(s, h)
    r = _adjust(s, b["_id"], loc)
    assert r.status_code == 200, r.text
    after = h.find_one("batches", {"_id": b["_id"]})
    assert after["on_hand"] == b["on_hand"] + 3 and "pending_audit" not in after
    entry = h.find_one("stock_movements", {"batch_id": b["_id"], "seq": after["ledger_seq"]})
    event = h.find_one("audit_logs", {"_id": entry["audit_id"]})
    assert entry["type"] == "adjustment" and entry["delta_on_hand"] == 3 and entry["balance_after"]["on_hand"] == after["on_hand"]
    assert event["action"] == "stock.adjusted" and event["target"]["id"] == b["_id"]
    assert h.run(inventory.discrepancies, h.db, [b["_id"]]) == []


def test_an_adjustment_with_a_failing_audit_changes_nothing(flow, h, monkeypatch):
    s = flow
    b, loc = _adjustable(s, h)
    movements = h.count("stock_movements")
    _fail_audit(monkeypatch, "stock.adjusted")
    r = _adjust(s, b["_id"], loc)
    assert r.status_code == 503 and r.json()["error"]["code"] == "audit_unavailable", r.text
    after = h.find_one("batches", {"_id": b["_id"]})
    assert after == b and h.count("stock_movements") == movements and h.count("audit_logs", {"action": "stock.adjusted"}) == 0


def test_a_stuck_adjustment_is_completed_once_by_recovery(flow, h, monkeypatch, standalone_only):
    s = flow
    b, loc = _adjustable(s, h)

    class Crash(Exception):
        pass

    async def crash(*_a, **_k):
        raise Crash()
    monkeypatch.setattr(audited, "_insert_audit", crash)  # the process "dies" right after the batch change
    with pytest.raises(Crash):
        h.run(inventory.adjust, h.db, b["_id"], loc, 4, reason="count_correction", note="Crash test.", actor=None,
              event=audit.build_event("stock.adjusted", target_type="batch", target_id=b["_id"], delta=4))
    monkeypatch.undo()
    stuck = h.find_one("batches", {"_id": b["_id"]})
    assert stuck["on_hand"] == b["on_hand"] + 4 and stuck["pending_audit"]["action"] == "stock.adjusted"
    assert h.count("stock_movements", {"batch_id": b["_id"], "seq": stuck["ledger_seq"]}) == 0
    # A new adjustment first completes the stuck one, then applies.
    assert h.run(audited.recover_all, h.db)["recovered"] >= 1
    assert h.run(audited.recover_all, h.db) == {"recovered": 0, "invalid": 0, "failed": 0}
    done = h.find_one("batches", {"_id": b["_id"]})
    assert "pending_audit" not in done and done["on_hand"] == stuck["on_hand"]
    entry = h.find_one("stock_movements", {"batch_id": b["_id"], "seq": stuck["ledger_seq"]})
    assert entry and entry["audit_id"] == stuck["pending_audit"]["id"] and h.count("audit_logs", {"_id": entry["audit_id"]}) == 1


def test_a_marker_that_is_not_an_adjustment_is_refused(flow, h, standalone_only):
    s = flow
    b, _ = _adjustable(s, h)
    h.update("batches", {"_id": b["_id"]}, {"$set": {"pending_audit": {"id": ObjectId(), "action": "stock.received", "at": b["updated_at"],
                                                                      "event": {"action": "stock.received"}, "movement": {}}}})
    assert h.run(inventory.recover_adjustments, h.db) == {"recovered": 0, "invalid": 1, "failed": 0}
    assert "pending_audit" in h.find_one("batches", {"_id": b["_id"]})  # kept for a person, with an alert
    h.update("batches", {"_id": b["_id"]}, {"$unset": {"pending_audit": ""}})

