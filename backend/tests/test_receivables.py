"""P7: receivables after delivery. Statuses outstanding, partial, paid and overdue from verified payments only; overdue
only when a due period is configured (none is by default: a business decision); report, CSV and audited reminders."""

from datetime import UTC, date, datetime, timedelta

import pytest
from bson import ObjectId

from .test_orders import approve_all, create_order, flow, pay, payment_body  # noqa: F401  (fixture)
from .test_portal import approved_buyer, catalogue  # noqa: F401  (fixture)
from .test_rfqs import setup, staff  # noqa: F401  (fixture)


def _verify(s, oid, amount, ref):
    r = pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body(amount=amount, transaction_reference=ref))
    assert r.status_code == 201, r.text
    pid = r.json()["payment"]["id"]
    r = s["finance"].post(f"/api/admin/payments/{pid}/verify", json={"bank_reference": f"STMT-{ref}", "received_on": date.today().isoformat()})
    assert r.status_code == 200, r.text


@pytest.fixture
def delivered(flow, h):  # noqa: F811
    """An approved order (total 373.46, 70/30) with its advance verified, marked delivered ten days ago. Delivery itself is
    covered by the shipment tests; here only the receivable after it matters."""
    s = flow
    oid = approve_all(s, create_order(s))["id"]
    _verify(s, oid, "261.42", "ADV")
    at = datetime.now(UTC) - timedelta(days=10)
    h.update("orders", {"_id": ObjectId(oid)}, {"$set": {"status": "delivered"},
                                                 "$push": {"history": {"status": "delivered", "note": "Delivered.", "actor_id": None, "at": at}}})
    s["oid"] = oid
    return s


def _row(s, who="finance", **params):
    r = s[who].get("/api/admin/receivables", params=params)
    assert r.status_code == 200, r.text
    data = r.json()
    return data, next((x for x in data["items"] if x["order_id"] == s["oid"]), None)


def test_balance_statuses_follow_verified_payments(delivered, h):
    s = delivered
    data, row = _row(s)
    assert data["due_period_configured"] is False and data["due_days"] is None
    assert row["status"] == "outstanding" and row["outstanding"] == "112.04" and row["balance"] == "112.04" and row["due_at"] is None
    # A pending payment does not count.
    r = pay(s["buyer"], f"/api/portal/orders/{s['oid']}/payments", payment_body(amount="50.00", transaction_reference="PEND"))
    assert r.status_code == 201
    assert _row(s)[1]["status"] == "outstanding"
    assert s["finance"].post(f"/api/admin/payments/{r.json()['payment']['id']}/void", json={"reason": "Reported twice by the buyer."}).status_code == 200
    _verify(s, s["oid"], "40.00", "PART")
    data, row = _row(s)
    assert row["status"] == "partial" and row["outstanding"] == "72.04" and row["paid_towards_balance"] == "40.00"
    assert data["totals"][row["currency"]]["outstanding"] == "72.04"
    _verify(s, s["oid"], "72.04", "REST")
    assert _row(s)[1]["status"] == "paid"
    assert _row(s, status="paid")[1] is not None and _row(s, status="outstanding")[1] is None


def test_overdue_only_with_a_configured_due_period(delivered, h, settings, monkeypatch):
    s = delivered
    assert _row(s)[1]["status"] == "outstanding"
    monkeypatch.setattr(settings, "receivable_due_days", 30)
    row = _row(s)[1]
    assert row["status"] == "outstanding" and row["due_at"] is not None
    monkeypatch.setattr(settings, "receivable_due_days", 7)
    data, row = _row(s)
    assert row["status"] == "overdue" and row["days_overdue"] >= 2 and data["counts"]["overdue"] >= 1


def test_csv_and_permissions(delivered, h):
    s = delivered
    r = s["finance"].get("/api/admin/receivables", params={"format": "csv"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv") and r.text.startswith("Order,Buyer")
    # Roles that see payments (finance, sales, operations) see receivables; compliance and inventory do not.
    assert s["sales"].get("/api/admin/receivables").status_code == 200
    assert s["comp"].get("/api/admin/receivables").status_code == 403
    assert s["inv"].get("/api/admin/receivables").status_code == 403


def test_reminder_is_audited_notified_and_not_repeated_within_a_day(delivered, h):
    s = delivered
    assert s["sales"].post(f"/api/admin/orders/{s['oid']}/balance-reminder", json={}).status_code == 403
    r = s["finance"].post(f"/api/admin/orders/{s['oid']}/balance-reminder", json={"note": "Please settle this week."})
    assert r.status_code == 200, r.text
    o = h.find_one("orders", {"_id": ObjectId(s["oid"])})
    assert len(o["balance_reminders"]) == 1
    assert h.count("audit_logs", {"action": "order.balance_reminder_sent", "target.id": o["_id"]}) == 1
    assert h.count("notifications", {"organization_id": o["organization_id"], "kind": "order.balance_reminder"}) == 1
    again = s["finance"].post(f"/api/admin/orders/{s['oid']}/balance-reminder", json={})
    assert again.status_code == 429 and again.json()["error"]["code"] == "reminder_recent"
    assert _row(s)[1]["reminders"] == 1
    # Not for an order paid in full, nor one not delivered.
    _verify(s, s["oid"], "112.04", "REST")
    h.update("orders", {"_id": o["_id"]}, {"$set": {"balance_reminders": []}})
    assert s["finance"].post(f"/api/admin/orders/{s['oid']}/balance-reminder", json={}).json()["error"]["code"] == "nothing_owed"
    h.update("orders", {"_id": o["_id"]}, {"$set": {"status": "shipped"}})
    assert s["finance"].post(f"/api/admin/orders/{s['oid']}/balance-reminder", json={}).json()["error"]["code"] == "not_delivered"
