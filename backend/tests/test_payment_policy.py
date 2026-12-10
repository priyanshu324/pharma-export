"""P5-A: structured payment policy. Quotations carry structured payment terms (default 70/30), the order made from the
accepted quotation keeps its own copy, finance reviews against it, and dispatch needs the verified advance. Orders and
quotations from before P5 keep the documented legacy policy and are never rewritten."""

import io
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from bson import ObjectId

from app import money, payment_terms
from app.config import Settings
from app.orders import build_payment_schedule

from .conftest import PDF
from .test_orders import approve_all, create_order, flow, pay, payment_body  # noqa: F401  (fixture)
from .test_portal import approved_buyer, catalogue  # noqa: F401  (fixture)
from .test_rfqs import approved_rfq, priced, setup  # noqa: F401  (fixture)

STANDARD_TERMS = "70% advance payment before dispatch; 30% balance payment after successful delivery."
TOTAL = Decimal("373.46")  # 10 cartons x 12.3456 + 250.00 freight (the flow fixture's quotation)


def _find(h, collection, query):
    async def fetch():
        return await h.db[collection].find(query).sort("_id", 1).to_list(None)

    return h.run(fetch)


def _draft(s, h):
    rfq = approved_rfq(s, h)
    r = s["sales"].post(f"/api/admin/rfqs/{rfq['id']}/quotation")
    assert r.status_code == 201, r.text
    return r.json()["quotation"]


def _accepted(s, h, plan=None):
    """A quotation priced like the flow fixture's, with the given structured plan, approved, sent and accepted."""
    q = _draft(s, h)
    body = priced(q) if plan is None else priced(q, payment_plan=plan)
    r = s["sales"].put(f"/api/admin/quotations/{q['id']}", json=body)
    assert r.status_code == 200, r.text
    q = r.json()["quotation"]
    q = s["sales"].post(f"/api/admin/quotations/{q['id']}/submit", json={"version": q["version"]}).json()["quotation"]
    r = s["finance"].post(f"/api/admin/quotations/{q['id']}/approve", json={"note": "Terms checked."})
    assert r.status_code == 200, r.text
    q = r.json()["quotation"]
    r = s["buyer"].post(f"/api/portal/quotations/{q['id']}/accept", json={"accept_terms": True, "revision": 1, "purchase_order_reference": "PO-88"})
    assert r.status_code == 200, r.text
    return q


def _order_for(s, quotation_id):
    r = s["sales"].post("/api/admin/orders", json={"quotation_id": quotation_id})
    assert r.status_code == 201, r.text
    return r.json()["order"]


def _ready_shipment(s, oid):
    sid = s["ops"].post(f"/api/admin/orders/{oid}/shipments", json={"shipping_method": "air", "carrier": "Example Air Cargo"}).json()["shipment"]["id"]
    s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "preparing"})
    up = s["ops"].post(f"/api/admin/shipments/{sid}/documents", data={"document_types": ["commercial_invoice", "packing_list"]},
                       files=[("documents", ("invoice.pdf", io.BytesIO(PDF), "application/pdf")),
                              ("documents", ("packing.pdf", io.BytesIO(PDF), "application/pdf"))])
    assert up.status_code == 201, up.text
    assert s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "ready_for_dispatch"}).status_code == 200
    sh = s["ops"].get(f"/api/admin/shipments/{sid}").json()["shipment"]
    s["ops"].patch(f"/api/admin/shipments/{sid}", json={"version": sh["version"], "tracking_reference": "AWB 123-4567",
                                                        "eta": (date.today() + timedelta(days=5)).isoformat()})
    return sid


def _verified_payment(s, oid, amount, ref):
    p = pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body(amount=amount, transaction_reference=ref))
    assert p.status_code == 201, p.text
    pid = p.json()["payment"]["id"]
    r = s["finance"].post(f"/api/admin/payments/{pid}/verify", json={"bank_reference": f"STMT-{ref}", "received_on": date.today().isoformat()})
    assert r.status_code == 200, r.text
    return pid


# ---------------------------------------------------------------- quotation: structured terms, default 70/30


def test_a_new_quotation_gets_the_default_70_30_policy(flow, h):
    s = flow
    q = _draft(s, h)
    plan = q["content"]["payment_plan"]
    assert plan["policy"] == "standard_70_30" and plan["basis"] == "percent" and plan["currency"] == "USD"
    assert (plan["advance_percent"], plan["balance_percent"]) == (70, 30)
    assert (plan["advance_due"], plan["balance_due"]) == ("before_dispatch", "after_delivery")
    assert q["content"]["payment_terms"] == plan["terms"] == STANDARD_TERMS
    # Stored as structured data, not text: amounts follow the priced total and always add up to it.
    q = s["sales"].put(f"/api/admin/quotations/{q['id']}", json=priced(q)).json()["quotation"]
    plan = q["content"]["payment_plan"]
    assert (plan["advance_amount"], plan["balance_amount"]) == ("261.42", "112.04") and q["content"]["total"] == "373.46"
    stored = h.find_one("quotations", {"_id": ObjectId(q["id"])})["content"]["payment_plan"]
    assert money.from_bson(stored["advance_amount"]) + money.from_bson(stored["balance_amount"]) == money.from_bson(stored["basis_total"]) == TOTAL
    # The default is configuration, not free text: only a known policy key is accepted.
    assert Settings(secret_key="x" * 40, default_payment_policy="standard_70_30").default_payment_policy == "standard_70_30"
    with pytest.raises(ValueError, match="DEFAULT_PAYMENT_POLICY"):
        Settings(secret_key="x" * 40, default_payment_policy="pay_whenever")


def test_custom_terms_are_validated_and_kept_when_the_draft_is_saved_again(flow, h):
    s = flow
    q = _draft(s, h)
    url = f"/api/admin/quotations/{q['id']}"
    bad = [
        {"policy": "standard_70_30", "advance_percent": 50},                       # a named policy fixes the split
        {"policy": "custom", "basis": "percent"},                                   # percentage missing
        {"policy": "custom", "basis": "percent", "advance_percent": 101},           # out of range
        {"policy": "custom", "basis": "fixed"},                                     # amount missing
        {"policy": "custom", "basis": "fixed", "advance_amount": "-1.00"},           # negative
        {"policy": "custom", "basis": "fixed", "advance_amount": "10.001"},          # sub-cent
        {"policy": "custom", "basis": "fixed", "advance_amount": 100.5},             # float refused
        {"policy": "custom", "basis": "fixed", "advance_amount": "100.00", "advance_percent": 20},
        {"policy": "net_never"},
    ]
    for plan in bad:
        assert s["sales"].put(url, json=priced(q, payment_plan=plan)).status_code == 422, plan
    plan = {"policy": "custom", "basis": "percent", "advance_percent": 50, "advance_description": "by bank transfer",
            "balance_description": "on arrival of the goods"}
    q = s["sales"].put(url, json=priced(q, payment_plan=plan)).json()["quotation"]
    got = q["content"]["payment_plan"]
    assert (got["advance_amount"], got["balance_amount"]) == ("186.73", "186.73")
    assert q["content"]["payment_terms"] == ("50% advance payment before dispatch (by bank transfer); "
                                             "50% balance payment after successful delivery (on arrival of the goods).")
    # Saved again without a plan (another field edited), the draft keeps its custom terms, recalculated on the new total.
    q = s["sales"].put(url, json=priced(q, price="10.0000")).json()["quotation"]
    got = q["content"]["payment_plan"]
    assert got["policy"] == "custom" and got["advance_percent"] == 50 and q["content"]["total"] == "350.00"
    assert (got["advance_amount"], got["balance_amount"]) == ("175.00", "175.00")
    # Each change is audited with the resulting terms.
    events = _find(h, "audit_logs", {"action": "quotation.updated", "target.id": ObjectId(q["id"])})
    assert [e["metadata"]["payment_policy"] for e in events] == ["custom", "custom"]
    # The first save replaced the default 70/30 wording; the second kept the same custom wording.
    assert events[0]["metadata"]["payment_terms_changed"] is True and events[1]["metadata"]["payment_terms_changed"] is False


def test_a_fixed_advance_above_the_total_cannot_be_submitted(flow, h):
    s = flow
    q = _draft(s, h)
    q = s["sales"].put(f"/api/admin/quotations/{q['id']}",
                       json=priced(q, payment_plan={"policy": "custom", "basis": "fixed", "advance_amount": "400.00"})).json()["quotation"]
    assert q["problems"]["payment_plan.advance_amount"] == "The advance cannot be more than the quotation total."
    r = s["sales"].post(f"/api/admin/quotations/{q['id']}/submit", json={"version": q["version"]})
    assert r.status_code == 422 and "payment_plan.advance_amount" in r.json()["error"]["fields"]


def test_a_draft_from_before_p5_needs_structured_terms_before_it_can_be_approved(flow, h):
    s = flow
    q = _draft(s, h)
    q = s["sales"].put(f"/api/admin/quotations/{q['id']}", json=priced(q)).json()["quotation"]
    q = s["sales"].post(f"/api/admin/quotations/{q['id']}/submit", json={"version": q["version"]}).json()["quotation"]
    # Simulate a draft submitted before P5: free-text terms only.
    h.update("quotations", {"_id": ObjectId(q["id"])}, {"$unset": {"content.payment_plan": ""},
                                                        "$set": {"content.payment_terms": "100% advance by bank transfer"}})
    r = s["finance"].post(f"/api/admin/quotations/{q['id']}/approve", json={"note": "Checked."})
    assert r.status_code == 422 and r.json()["error"]["fields"]["payment_plan"] == "Choose the payment terms."
    assert h.find_one("quotations", {"_id": ObjectId(q["id"])})["status"] == "pending_approval"


# ---------------------------------------------------------------- order: inherits an immutable contractual schedule


def test_acceptance_transfers_the_exact_policy_to_the_order_schedule(flow, h):
    s = flow
    q = h.find_one("quotations", {"_id": ObjectId(s["q"]["id"])})
    plan = q["published"]["content"]["payment_plan"]
    o = create_order(s)
    doc = h.find_one("orders", {"_id": ObjectId(o["id"])})
    sched = doc["payment_schedule"]
    for field in ("policy", "basis", "currency", "advance_percent", "balance_percent", "advance_due", "balance_due", "terms"):
        assert sched[field] == plan[field], field
    for field in ("advance_amount", "balance_amount", "basis_total"):
        assert money.from_bson(sched[field]) == money.from_bson(plan[field]), field
    assert money.from_bson(sched["advance_amount"]) == Decimal("261.42") and money.from_bson(sched["balance_amount"]) == Decimal("112.04")
    assert money.from_bson(sched["advance_amount"]) + money.from_bson(sched["balance_amount"]) == money.from_bson(doc["total"]) == TOTAL
    assert sched["source"] == "quotation" and sched["quotation_revision"] == 1 and doc["payment_terms"] == STANDARD_TERMS
    summary = o["payments"]
    assert summary["prepayment_required"] == "261.42" and summary["schedule"]["terms"] == STANDARD_TERMS
    assert summary["schedule"]["basis"] == "percent" and summary["schedule"]["balance_status"] == "not_yet_due"
    event = h.find_one("audit_logs", {"action": "order.created", "target.id": doc["_id"]})
    assert event["metadata"]["payment_policy"] == "standard_70_30" and event["metadata"]["advance_amount"] == "261.42"
    assert event["metadata"]["balance_amount"] == "112.04" and event["metadata"]["quotation_revision"] == 1
    # The buyer sees the same structured schedule.
    portal = s["buyer"].get(f"/api/portal/orders/{o['id']}").json()["order"]
    assert portal["payments"]["schedule"]["advance_amount"] == "261.42" and portal["payments"]["schedule"]["terms"] == STANDARD_TERMS


def test_custom_percentage_and_fixed_advance_reach_the_order(flow, h):
    s = flow
    half = _order_for(s, _accepted(s, h, {"policy": "custom", "basis": "percent", "advance_percent": 50})["id"])
    sched = h.find_one("orders", {"_id": ObjectId(half["id"])})["payment_schedule"]
    assert (sched["advance_percent"], sched["balance_percent"]) == (50, 50)
    assert (money.from_bson(sched["advance_amount"]), money.from_bson(sched["balance_amount"])) == (Decimal("186.73"), Decimal("186.73"))
    fixed = _order_for(s, _accepted(s, h, {"policy": "custom", "basis": "fixed", "advance_amount": "100.00",
                                           "advance_description": "commercially agreed deposit"})["id"])
    doc = h.find_one("orders", {"_id": ObjectId(fixed["id"])})
    sched = doc["payment_schedule"]
    assert sched["basis"] == "fixed" and sched["advance_percent"] is None and sched["balance_percent"] is None
    assert (money.from_bson(sched["advance_amount"]), money.from_bson(sched["balance_amount"])) == (Decimal("100.00"), Decimal("273.46"))
    assert doc["payment_terms"] == ("Advance payment of USD 100.00 before dispatch (commercially agreed deposit); "
                                    "balance payment of USD 273.46 after successful delivery.")
    assert fixed["payments"]["prepayment_required"] == "100.00" and fixed["payments"]["schedule"]["advance_percent"] is None


def test_finance_cannot_approve_zero_or_any_other_advance_for_a_70_30_order(flow, h):
    s = flow
    o = create_order(s)
    oid = o["id"]
    assert s["sales"].post(f"/api/admin/orders/{oid}/review/sales", json={"decision": "approve"}).status_code == 200
    assert s["comp"].post(f"/api/admin/orders/{oid}/review/compliance", json={"decision": "approve"}).status_code == 200
    assert s["inv"].post(f"/api/admin/orders/{oid}/allocate", json={}).status_code == 200
    before = h.find_one("orders", {"_id": ObjectId(oid)})
    for figure in ("0", "0.00", "261.41", "261.43", "373.46"):
        r = s["finance"].post(f"/api/admin/orders/{oid}/review/finance", json={"decision": "approve", "prepayment_required": figure})
        assert r.status_code == 422 and "261.42" in r.json()["error"]["message"], figure
    after = h.find_one("orders", {"_id": ObjectId(oid)})
    assert after["status"] == before["status"] == "pending_finance_review" and after["payment_schedule"] == before["payment_schedule"]
    assert after.get("prepayment_required") is None and after["version"] == before["version"]
    # Approving the contract figure (or leaving it empty) is the only way through; the audit records the schedule.
    r = s["finance"].post(f"/api/admin/orders/{oid}/review/finance", json={"decision": "approve", "prepayment_required": "261.42"})
    assert r.status_code == 200, r.text
    assert r.json()["order"]["payments"]["prepayment_required"] == "261.42"
    event = h.find_one("audit_logs", {"action": "order.finance_approved", "target.id": ObjectId(oid)})
    assert event["metadata"]["payment_policy"] == "schedule" and event["metadata"]["prepayment_required"] == "261.42"
    assert h.find_one("orders", {"_id": ObjectId(oid)})["payment_schedule"] == before["payment_schedule"]


def test_dispatch_stays_blocked_until_the_advance_is_verified(flow, h):
    s = flow
    oid = approve_all(s, create_order(s))["id"]
    sid = _ready_shipment(s, oid)

    def dispatch():
        return s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "dispatched"})

    r = dispatch()
    assert r.status_code == 409 and r.json()["error"]["code"] == "payment_required" and "70% advance of 261.42" in r.json()["error"]["message"]
    # A pending payment for the full advance does not count.
    p = pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body(amount="261.42", transaction_reference="TT-P"))
    assert p.status_code == 201
    assert dispatch().json()["error"]["code"] == "payment_required"
    # Neither does a voided or rejected one.
    assert s["finance"].post(f"/api/admin/payments/{p.json()['payment']['id']}/reject", json={"reason": "Not on the bank statement."}).status_code == 200
    assert dispatch().json()["error"]["code"] == "payment_required"
    # Verified money one cent short of the advance is still not enough.
    _verified_payment(s, oid, "261.41", "TT-A")
    assert dispatch().json()["error"]["code"] == "payment_required"
    assert h.find_one("batches", {"batch_number": "LOT-EARLY"})["reserved"] == 6  # nothing moved
    _verified_payment(s, oid, "0.01", "TT-B")
    r = dispatch()
    assert r.status_code == 200 and r.json()["shipment"]["status"] == "dispatched", r.text
    summary = s["finance"].get(f"/api/admin/orders/{oid}").json()["order"]["payments"]
    assert summary["schedule"]["advance_met"] is True and summary["schedule"]["balance_outstanding"] == "112.04"


def test_a_tampered_plan_that_does_not_reconcile_creates_no_order(flow, h):
    s = flow
    qid = ObjectId(s["q"]["id"])
    h.update("quotations", {"_id": qid}, {"$set": {"published.content.payment_plan.advance_amount": money.to_bson(Decimal("1.00"))}})
    r = s["sales"].post("/api/admin/orders", json={"quotation_id": s["q"]["id"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "payment_terms_invalid"
    assert h.count("orders", {"quotation_id": qid}) == 0


@pytest.mark.parametrize("total", ["0.01", "0.03", "1.00", "33.33", "99.99", "373.46", "1000000.01", "9999999.99"])
@pytest.mark.parametrize("percent", [0, 1, 30, 33, 50, 67, 70, 99, 100])
def test_schedule_amounts_reconcile_exactly(total, percent):
    total = Decimal(total)
    plan = payment_terms.build({"policy": "custom", "basis": "percent", "advance_percent": percent}, total, "USD")
    advance, balance = money.from_bson(plan["advance_amount"]), money.from_bson(plan["balance_amount"])
    assert advance + balance == total and advance >= 0 and balance >= 0
    assert advance == money.round_money(total * percent / 100, "USD")
    assert payment_terms.problems(plan, total, "USD") == {}
    sched = payment_terms.order_schedule(plan, total, "USD", now=datetime.now(UTC), set_by=None, quotation_revision=1)
    assert money.from_bson(sched["advance_amount"]) + money.from_bson(sched["balance_amount"]) == total
    # Different total, currency or a tampered amount never reconciles.
    with pytest.raises(payment_terms.PlanMismatch):
        payment_terms.order_schedule(plan, total + Decimal("0.01"), "USD", now=datetime.now(UTC), set_by=None, quotation_revision=1)
    with pytest.raises(payment_terms.PlanMismatch):
        payment_terms.order_schedule(plan, total, "EUR", now=datetime.now(UTC), set_by=None, quotation_revision=1)
    with pytest.raises(payment_terms.PlanMismatch):
        payment_terms.order_schedule({**plan, "advance_amount": money.to_bson(advance + Decimal("0.01")),
                                      "balance_amount": money.to_bson(balance - Decimal("0.01"))},
                                     total, "USD", now=datetime.now(UTC), set_by=None, quotation_revision=1)
    # The standard policy matches the pre-P5 calculation used for SO-2026-00001.
    if percent == 70 and total > 0:
        std = payment_terms.build(payment_terms.default_inputs("standard_70_30"), total, "USD")
        old = build_payment_schedule(total, "USD", "standard_70_30", now=datetime.now(UTC), set_by=None, source="test")
        assert std["advance_amount"] == old["advance_amount"] and std["balance_amount"] == old["balance_amount"]


# ---------------------------------------------------------------- legacy: nothing is rewritten


def test_an_accepted_quotation_from_before_p5_is_not_rewritten_and_its_order_follows_the_legacy_policy(flow, h):
    s = flow
    qid = ObjectId(s["q"]["id"])
    # Shape of a quotation accepted before P5: free-text terms, no structured plan.
    h.update("quotations", {"_id": qid}, {"$unset": {"content.payment_plan": "", "published.content.payment_plan": ""},
                                          "$set": {"content.payment_terms": "100% advance by bank transfer",
                                                   "published.content.payment_terms": "100% advance by bank transfer"}})
    before = h.find_one("quotations", {"_id": qid})
    o = create_order(s)
    assert h.find_one("quotations", {"_id": qid}) == before  # the accepted quotation is untouched
    doc = h.find_one("orders", {"_id": ObjectId(o["id"])})
    assert doc["payment_schedule"] is None and doc["payment_terms"] == "100% advance by bank transfer"  # never interpreted
    assert o["payments"]["schedule"] is None and o["payments"]["prepayment_required"] is None
    event = h.find_one("audit_logs", {"action": "order.created", "target.id": doc["_id"]})
    assert event["metadata"]["payment_policy"] == "legacy" and event["metadata"]["payment_terms"] == "100% advance by bank transfer"
    # Legacy policy: finance sets the figure (0 to the total), as before P5, and the audit says so.
    oid = o["id"]
    s["sales"].post(f"/api/admin/orders/{oid}/review/sales", json={"decision": "approve"})
    s["comp"].post(f"/api/admin/orders/{oid}/review/compliance", json={"decision": "approve"})
    s["inv"].post(f"/api/admin/orders/{oid}/allocate", json={})
    assert s["finance"].post(f"/api/admin/orders/{oid}/review/finance", json={"decision": "approve"}).status_code == 422
    assert s["finance"].post(f"/api/admin/orders/{oid}/review/finance", json={"decision": "approve", "prepayment_required": "373.47"}).status_code == 422
    r = s["finance"].post(f"/api/admin/orders/{oid}/review/finance", json={"decision": "approve", "prepayment_required": "373.46"})
    assert r.status_code == 200 and r.json()["order"]["payments"]["prepayment_required"] == "373.46"
    assert h.find_one("orders", {"_id": doc["_id"]})["payment_schedule"] is None  # no schedule added retroactively
    event = h.find_one("audit_logs", {"action": "order.finance_approved", "target.id": doc["_id"]})
    assert event["metadata"]["payment_policy"] == "legacy"


def test_an_order_scheduled_before_p5_reads_the_same_and_is_not_changed(flow, h):
    """The shape SO-2026-00001 has after its approved migration: a standard_70_30 schedule without the P5 fields."""
    s = flow
    o = create_order(s)
    oid = ObjectId(o["id"])
    legacy = build_payment_schedule(TOTAL, "USD", "standard_70_30", now=datetime.now(UTC), set_by=None, source="legacy-order-format-2026-12")
    h.update("orders", {"_id": oid}, {"$set": {"payment_schedule": legacy, "payment_terms": STANDARD_TERMS}})
    before = h.find_one("orders", {"_id": oid})
    for role in ("sales", "finance", "boss", "ops"):
        view = s[role].get(f"/api/admin/orders/{o['id']}").json()["order"]["payments"]
        assert view["schedule"]["terms"] == STANDARD_TERMS and view["schedule"]["basis"] == "percent"
        assert view["schedule"]["advance_amount"] == "261.42" and view["prepayment_required"] == "261.42"
    assert s["buyer"].get(f"/api/portal/orders/{o['id']}").json()["order"]["payments"]["schedule"]["balance_amount"] == "112.04"
    assert h.find_one("orders", {"_id": oid}) == before  # reading never rewrites it
