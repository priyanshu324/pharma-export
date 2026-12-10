"""Sales orders, the five-step approval, allocation, payments with manual reconciliation, shipments,
buyer views, permissions and audit history."""

import io
import json
from datetime import UTC, date, datetime, timedelta

import pytest

from app import inventory

from .conftest import PDF
from .test_inventory import make_warehouse, receive, release
from .test_portal import approved_buyer, catalogue  # noqa: F401  (fixture)
from .test_rfqs import sent_quotation, setup, staff  # noqa: F401  (fixture)


def payment_body(amount="373.46", **over):
    body = {"amount": amount, "payment_date": date.today().isoformat(), "method": "bank_transfer", "transaction_reference": "TT-2026-001"}
    body.update(over)
    return body


def pay(b, path, body, files=None):
    files = files if files is not None else [("advice.pdf", PDF, "payment_advice")]
    return b.post(path, data={"payload": json.dumps(body), "document_types": [t for *_, t in files]},
                  files=[("documents", (n, io.BytesIO(d), "application/pdf")) for n, d, _ in files] or None)


@pytest.fixture
def flow(setup, browser, h):  # noqa: F811
    """An accepted quotation (10 cartons of p_both, total 373.46 USD) with released, ledger-managed stock."""
    s = dict(setup)
    s.update(inv=staff(browser, h, "inventory_admin"), comp=staff(browser, h, "compliance_admin"), boss=staff(browser, h, "super_admin"),
             ops=staff(browser, h, "operations_admin"))
    _, loc = make_warehouse(s["inv"])
    s["loc"] = loc
    release(s["comp"], receive(s["inv"], s["c"]["p_both"], "LOT-LATE", loc["A-01"], qty=50, expires_in=600)["id"])
    release(s["comp"], receive(s["inv"], s["c"]["p_both"], "LOT-EARLY", loc["A-02"], qty=6, expires_in=200)["id"])
    _, q = sent_quotation(s, h)
    assert s["buyer"].post(f"/api/portal/quotations/{q['id']}/accept", json={"accept_terms": True, "revision": 1,
                                                                             "purchase_order_reference": "PO-77"}).status_code == 200
    s["q"] = q
    # P5-C: dispatch needs a Compliance-approved minimum shelf-life rule for the destination (test value, not a real one).
    s["comp2"] = staff(browser, h, "compliance_admin")
    shelf_life_rule(s, "Nepal", 90)
    return s


def shelf_life_rule(s, market, days, *, scope="market", **extra):
    """Propose a shelf-life rule as one compliance user and approve it as another (four eyes). Returns the rule."""
    body = {"market": market, "scope": scope, "min_remaining_days": days, "basis": "Test rule: importer requirement on file.",
            "effective_from": (date.today() - timedelta(days=1)).isoformat(), **extra}
    r = s["comp"].post("/api/admin/compliance/shelf-life-rules", json=body)
    assert r.status_code == 201, r.text
    rule = r.json()["rule"]
    r = s["comp2"].post(f"/api/admin/compliance/shelf-life-rules/{rule['id']}/decision",
                        json={"version": rule["version"], "decision": "approve", "note": "Checked against the requirement."})
    assert r.status_code == 200, r.text
    return r.json()["rule"]


def create_order(s):
    r = s["sales"].post("/api/admin/orders", json={"quotation_id": s["q"]["id"]})
    assert r.status_code == 201, r.text
    return r.json()["order"]


def approve_all(s, o, *, prepayment=None):
    """Give all five approvals. Orders made from a quotation after P5 carry the accepted payment schedule (the default
    70/30 here), so finance approves without a figure; pass ``prepayment`` only for an order without a schedule."""
    oid = o["id"]
    assert s["sales"].post(f"/api/admin/orders/{oid}/review/sales", json={"decision": "approve"}).status_code == 200
    assert s["comp"].post(f"/api/admin/orders/{oid}/review/compliance", json={"decision": "approve"}).status_code == 200
    r = s["inv"].post(f"/api/admin/orders/{oid}/allocate", json={})
    assert r.status_code == 200, r.text
    review = {"decision": "approve"} if prepayment is None else {"decision": "approve", "prepayment_required": prepayment}
    r = s["finance"].post(f"/api/admin/orders/{oid}/review/finance", json=review)
    assert r.status_code == 200, r.text
    r = s["boss"].post(f"/api/admin/orders/{oid}/review/final", json={"decision": "approve"})
    assert r.status_code == 200, r.text
    return r.json()["order"]


def batch(h, number):
    return h.find_one("batches", {"batch_number": number})


def test_order_is_created_from_an_accepted_quotation_only(flow, h):
    o = create_order(flow)
    assert o["reference"].startswith("SO-") and o["status"] == "pending_sales_review"
    assert o["total"] == "373.46" and o["buyer_po_reference"] == "PO-77" and o["incoterm"] == "CIP"
    assert o["lines"][0]["unit_price"] == "12.3456" and o["lines"][0]["allocations"] == []
    assert flow["sales"].post("/api/admin/orders", json={"quotation_id": flow["q"]["id"]}).json()["error"]["code"] == "order_exists"
    assert flow["finance"].post("/api/admin/orders", json={"quotation_id": flow["q"]["id"]}).status_code == 403
    assert flow["buyer"].get("/api/portal/notifications").json()["items"][0]["kind"] == "order.created"
    assert flow["buyer"].get("/api/admin/orders").status_code == 403


def test_five_step_approval_with_segregation_of_duties(flow, h):
    s = flow
    oid = create_order(s)["id"]
    # Steps happen in order, each by its own role.
    assert s["comp"].post(f"/api/admin/orders/{oid}/review/compliance", json={"decision": "approve"}).json()["error"]["code"] == "invalid_transition"
    assert s["finance"].post(f"/api/admin/orders/{oid}/review/sales", json={"decision": "approve"}).status_code == 403
    s["sales"].post(f"/api/admin/orders/{oid}/review/sales", json={"decision": "approve", "note": "Matches the quotation."})
    # The super admin holds every permission but may not give two steps of one order.
    assert s["boss"].post(f"/api/admin/orders/{oid}/review/compliance", json={"decision": "approve"}).status_code == 200
    assert s["inv"].post(f"/api/admin/orders/{oid}/review/inventory", json={"decision": "approve"}).json()["error"]["code"] == "allocation_required"
    plan = s["inv"].get(f"/api/admin/orders/{oid}/allocation-plan").json()["lines"][0]
    assert [(a["batch_number"], a["quantity"]) for a in plan["allocations"]] == [("LOT-EARLY", 6), ("LOT-LATE", 4)]  # FEFO
    o = s["inv"].post(f"/api/admin/orders/{oid}/allocate", json={}).json()["order"]
    assert [(a["batch_number"], a["quantity"]) for a in o["lines"][0]["allocations"]] == [("LOT-EARLY", 6), ("LOT-LATE", 4)]
    assert (batch(h, "LOT-EARLY")["reserved"], batch(h, "LOT-LATE")["reserved"]) == (6, 4)
    # P5-A: the order carries the accepted 70/30 schedule, so finance cannot set zero or any other figure.
    for other in ("0", "999999", "373.46"):
        r = s["finance"].post(f"/api/admin/orders/{oid}/review/finance", json={"decision": "approve", "prepayment_required": other})
        assert r.status_code == 422 and "261.42" in r.json()["error"]["message"], other
    assert s["finance"].post(f"/api/admin/orders/{oid}/review/finance", json={"decision": "approve"}).status_code == 200
    r = s["boss"].post(f"/api/admin/orders/{oid}/review/final", json={"decision": "approve"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "segregation_of_duties"


def test_final_approval_needs_someone_new(flow, h, browser):
    s = flow
    oid = s["boss"].post("/api/admin/orders", json={"quotation_id": s["q"]["id"]}).json()["order"]["id"]  # super admin creates it
    s["sales"].post(f"/api/admin/orders/{oid}/review/sales", json={"decision": "approve"})
    s["comp"].post(f"/api/admin/orders/{oid}/review/compliance", json={"decision": "approve"})
    s["inv"].post(f"/api/admin/orders/{oid}/allocate", json={})
    assert s["finance"].post(f"/api/admin/orders/{oid}/review/finance", json={"decision": "approve"}).status_code == 200
    r = s["boss"].post(f"/api/admin/orders/{oid}/review/final", json={"decision": "approve"})
    assert r.status_code == 403 and "created the order" in r.json()["error"]["message"]
    other = staff(browser, h, "super_admin")
    assert other.post(f"/api/admin/orders/{oid}/review/final", json={"decision": "approve"}).json()["order"]["status"] == "approved"


def test_full_fulfilment_flow(flow, h, browser):
    s = flow
    o = create_order(s)
    oid = o["id"]
    # No shipment before every approval.
    assert s["ops"].post(f"/api/admin/orders/{oid}/shipments", json={}).json()["error"]["code"] == "not_approved"
    o = approve_all(s, o)
    # P5-A: the accepted 70/30 schedule fixes the verified advance needed before dispatch.
    assert o["status"] == "approved" and o["payments"]["prepayment_required"] == "261.42" and o["payments"]["prepayment_met"] is False
    assert {k for k, v in o["approvals"].items() if v} == {"sales", "compliance", "inventory", "finance", "final"}
    assert s["buyer"].get("/api/portal/notifications").json()["items"][0]["kind"] == "order.approved"

    sh = s["ops"].post(f"/api/admin/orders/{oid}/shipments", json={"shipping_method": "air", "carrier": "Example Air Cargo"}).json()["shipment"]
    assert sh["status"] == "pending" and [ln["batch_number"] for ln in sh["lines"]] == ["LOT-EARLY", "LOT-LATE"]
    assert s["ops"].post(f"/api/admin/orders/{oid}/shipments", json={}).status_code == 409  # already in fulfilment
    # Shipments belong to Operations: Inventory Admin allocates stock but cannot see or run shipments.
    assert s["inv"].post(f"/api/admin/orders/{oid}/shipments", json={}).status_code == 403
    assert s["inv"].post(f"/api/admin/shipments/{sh['id']}/status", json={"status": "preparing"}).status_code == 403
    assert s["inv"].get(f"/api/admin/shipments/{sh['id']}").status_code == 403
    assert s["inv"].get("/api/admin/shipments").status_code == 403
    assert s["sales"].post(f"/api/admin/shipments/{sh['id']}/status", json={"status": "preparing"}).status_code == 403
    sid = sh["id"]
    assert s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "dispatched"}).status_code == 409  # skips steps
    s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "preparing"})
    assert s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "ready_for_dispatch"}).json()["error"]["code"] == "not_ready"
    up = s["ops"].post(f"/api/admin/shipments/{sid}/documents", data={"document_types": ["commercial_invoice", "packing_list"]},
                       files=[("documents", ("invoice.pdf", PDF, "application/pdf")), ("documents", ("packing.pdf", PDF, "application/pdf"))])
    assert up.status_code == 201 and up.json()["shipment"]["missing_documents"] == []
    s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "ready_for_dispatch"})
    assert s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "dispatched"}).json()["error"]["code"] == "payment_required"

    # The buyer reports the payment; it does not count until finance verifies it against the bank.
    assert pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body(amount="400.00")).status_code == 422
    assert pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body(), files=[]).status_code == 422  # proof required
    p = pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body()).json()["payment"]
    assert p["status"] == "pending_verification" and p["documents"][0]["document_type"] == "payment_advice"
    assert s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "dispatched"}).json()["error"]["code"] == "payment_required"
    today = date.today().isoformat()
    assert s["sales"].post(f"/api/admin/payments/{p['id']}/verify", json={"bank_reference": "STMT-1", "received_on": today}).status_code == 403
    v = s["finance"].post(f"/api/admin/payments/{p['id']}/verify", json={"bank_reference": "STMT-1", "received_on": today}).json()["payment"]
    assert v["status"] == "verified" and v["verification"]["bank_reference"] == "STMT-1"
    assert s["finance"].post(f"/api/admin/payments/{p['id']}/verify", json={"bank_reference": "X2", "received_on": today}).status_code == 409

    assert s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "dispatched"}).json()["error"]["code"] == "not_ready"  # tracking
    sh = s["ops"].get(f"/api/admin/shipments/{sid}").json()["shipment"]
    s["ops"].patch(f"/api/admin/shipments/{sid}", json={"version": sh["version"], "tracking_reference": "AWB 123-4567",
                                                        "eta": (date.today() + timedelta(days=5)).isoformat()})
    d = s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "dispatched", "location": "Origin airport"}).json()["shipment"]
    assert d["status"] == "dispatched" and d["dispatch_date"] == datetime.now(UTC).date().isoformat()  # the server records UTC dates
    early, late = batch(h, "LOT-EARLY"), batch(h, "LOT-LATE")
    assert (early["on_hand"], early["reserved"], early["dispatched"]) == (0, 0, 6) and (late["on_hand"], late["reserved"]) == (46, 0)
    assert h.count("stock_movements", {"type": "dispatch"}) == 2
    assert s["ops"].patch(f"/api/admin/shipments/{sid}", json={"version": d["version"], "carrier": "Other"}).status_code == 409

    assert s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "delayed"}).status_code == 422  # reason required
    s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "delayed", "note": "Customs inspection at destination."})
    s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "in_transit"})
    s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "delivered", "location": "Kathmandu"})
    final = s["sales"].get(f"/api/admin/orders/{oid}").json()["order"]
    assert final["status"] == "delivered" and final["payments"]["status"] == "paid"

    # Buyer views: progress and documents, but no staff identities or internal identifiers.
    mine = s["buyer"].get(f"/api/portal/orders/{oid}").json()["order"]
    text = json.dumps(mine)
    for leaked in ["reservation_id", "location_id", "batch_id", "Test sales_admin", "Test finance_admin", '"version"', "STMT-1"]:
        assert leaked not in text, leaked
    # The buyer's own batch allocations are shown; costs, supplier agreements and other buyers' holds never are.
    for marker in ["internal_", "purchase_cost", "SECRET-COST", "SECRET-AGREEMENT", "agreement"]:
        assert marker not in text, marker
    first = mine["lines"][0]["allocations"][0]
    assert (first["batch_number"], first["quantity"]) == ("LOT-EARLY", 6) and set(first) == {"batch_number", "expiry_date", "quantity"}
    ship = s["buyer"].get(f"/api/portal/shipments/{sid}").json()["shipment"]
    assert ship["status"] == "delivered" and [e["status"] for e in ship["events"]][:2] == ["delivered", "in_transit"]
    doc = ship["documents"][0]["id"]
    assert s["buyer"].get(f"/api/portal/shipments/{sid}/documents/{doc}").content == PDF
    assert s["buyer"].get("/api/portal/payments").json()["items"][0]["status"] == "verified"
    assert s["buyer"].get("/api/portal/dashboard").json()["counts"]["active_orders"] == 0

    # Another company sees none of it.
    other, _ = approved_buyer(browser, h, "other.co@example.com", "Nepal")
    assert other.get(f"/api/portal/orders/{oid}").status_code == 404
    assert other.get(f"/api/portal/shipments/{sid}").status_code == 404
    assert other.get(f"/api/portal/shipments/{sid}/documents/{doc}").status_code == 404

    # Audit history covers every step, and the ledger reconciles.
    audit = s["boss"].get(f"/api/admin/orders/{oid}").json()["order"]["audit"]
    assert [a["action"] for a in reversed(audit)] == [
        "order.created", "order.sales_approved", "order.compliance_approved", "order.inventory_confirmed", "order.finance_approved",
        "order.final_approved", "order.in_fulfilment", "order.shipped", "order.delivered"]
    assert h.run(inventory.discrepancies, h.db) == []


def test_rejection_releases_reserved_stock(flow, h):
    s = flow
    oid = create_order(s)["id"]
    s["sales"].post(f"/api/admin/orders/{oid}/review/sales", json={"decision": "approve"})
    s["comp"].post(f"/api/admin/orders/{oid}/review/compliance", json={"decision": "approve"})
    s["inv"].post(f"/api/admin/orders/{oid}/allocate", json={})
    assert batch(h, "LOT-LATE")["reserved"] == 4
    assert s["finance"].post(f"/api/admin/orders/{oid}/review/finance", json={"decision": "reject"}).status_code == 422  # reason
    r = s["finance"].post(f"/api/admin/orders/{oid}/review/finance", json={"decision": "reject", "note": "Credit limit exceeded for this buyer."})
    assert r.json()["order"]["status"] == "rejected"
    assert (batch(h, "LOT-EARLY")["reserved"], batch(h, "LOT-LATE")["reserved"]) == (0, 0)
    assert h.count("stock_movements", {"type": "reservation_release"}) == 2
    assert s["buyer"].get("/api/portal/notifications").json()["items"][0]["kind"] == "order.rejected"
    assert s["sales"].post(f"/api/admin/orders/{oid}/cancel", json={"reason": "Too late to cancel now."}).status_code == 409


def test_allocation_shortfall_reserves_nothing_and_manual_allocation_needs_a_reason(flow, h):
    s = flow
    oid = create_order(s)["id"]
    s["sales"].post(f"/api/admin/orders/{oid}/review/sales", json={"decision": "approve"})
    s["comp"].post(f"/api/admin/orders/{oid}/review/compliance", json={"decision": "approve"})
    h.update("batches", {"batch_number": "LOT-LATE"}, {"$set": {"status": "blocked"}})
    r = s["inv"].post(f"/api/admin/orders/{oid}/allocate", json={})
    assert r.json()["error"]["code"] == "insufficient_stock" and "4 cartons short" in r.json()["error"]["message"]
    assert h.count("stock_reservations") == 0
    h.update("batches", {"batch_number": "LOT-LATE"}, {"$set": {"status": "released"}})
    late = str(batch(h, "LOT-LATE")["_id"])
    manual = [{"line_index": 0, "batch_id": late, "location_id": s["loc"]["A-01"], "quantity": 10}]
    assert s["inv"].post(f"/api/admin/orders/{oid}/allocate", json={"allocations": manual}).json()["error"]["fields"]["note"]
    assert s["inv"].post(f"/api/admin/orders/{oid}/allocate", json={"allocations": [{**manual[0], "quantity": 9}], "note": "Longer shelf life."}).status_code == 422
    ok = s["inv"].post(f"/api/admin/orders/{oid}/allocate", json={"allocations": manual, "note": "Buyer asked for the longest shelf life."})
    assert ok.json()["order"]["lines"][0]["allocations"][0]["batch_number"] == "LOT-LATE"
    assert batch(h, "LOT-LATE")["reserved"] == 10 and batch(h, "LOT-EARLY")["reserved"] == 0


def test_payment_recording_rules(flow, h):
    s = flow
    oid = approve_all(s, create_order(s))["id"]
    # Staff-recorded payments need a second person to verify them.
    p = pay(s["finance"], f"/api/admin/orders/{oid}/payments", payment_body(amount="100.00", method="letter_of_credit"), files=[]).json()["payment"]
    r = s["finance"].post(f"/api/admin/payments/{p['id']}/verify", json={"bank_reference": "LC-9", "received_on": date.today().isoformat()})
    assert r.json()["error"]["code"] == "four_eyes"
    assert s["boss"].post(f"/api/admin/payments/{p['id']}/reject", json={"reason": "short"}).status_code == 422
    rej = s["boss"].post(f"/api/admin/payments/{p['id']}/reject", json={"reason": "No matching credit on the statement."}).json()["payment"]
    assert rej["status"] == "rejected"
    summary = s["sales"].get(f"/api/admin/orders/{oid}").json()["order"]["payments"]
    assert (summary["verified"], summary["pending"], summary["outstanding"], summary["status"]) == ("0.00", "0.00", "373.46", "unpaid")
    assert pay(s["buyer"], f"/api/portal/orders/{oid}/payments", {**payment_body(), "amount": 373.46}).status_code == 422  # float
    future = (date.today() + timedelta(days=2)).isoformat()
    assert pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body(payment_date=future)).status_code == 422
    assert s["inv"].get("/api/admin/payments").status_code == 403
    queue = s["finance"].get("/api/admin/payments?status=rejected").json()
    assert queue["total"] == 1 and queue["items"][0]["buyer"] == "Himalayan Health Imports Pvt. Ltd."
    # A registered buyer (not the administrator) cannot report payments.
    h.update("users", {"email": "rfq.buyer@example.com"}, {"$set": {"role": "buyer"}})
    assert pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body()).status_code == 403


def test_cancelling_a_shipment_returns_the_order_to_approved(flow, h):
    s = flow
    o = approve_all(s, create_order(s))
    sh = s["ops"].post(f"/api/admin/orders/{o['id']}/shipments", json={}).json()["shipment"]
    assert s["ops"].post(f"/api/admin/shipments/{sh['id']}/status", json={"status": "cancelled"}).status_code == 422  # reason
    s["ops"].post(f"/api/admin/shipments/{sh['id']}/status", json={"status": "cancelled", "note": "Carrier withdrew the booking."})
    assert s["sales"].get(f"/api/admin/orders/{o['id']}").json()["order"]["status"] == "approved"
    assert batch(h, "LOT-LATE")["reserved"] == 4  # the stock stays reserved for the order
    assert s["buyer"].get("/api/portal/shipments").json()["total"] == 0
    cancelled = s["sales"].post(f"/api/admin/orders/{o['id']}/cancel", json={"reason": "Buyer withdrew the tender."}).json()["order"]
    assert cancelled["status"] == "cancelled" and batch(h, "LOT-LATE")["reserved"] == 0
