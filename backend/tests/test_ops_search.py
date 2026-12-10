"""Payment and shipment search (Batch 2): server-side filters (free text, order, buyer, status, date range), whitelisted
sorts and pagination, all applied in the database. The CSV exports apply the same filters. Search never widens access."""

import csv
import io
from datetime import date, timedelta

from bson import ObjectId

from .test_orders import approve_all, create_order, flow, pay, payment_body  # noqa: F401  (fixture)
from .test_portal import approved_buyer, catalogue  # noqa: F401  (fixture)
from .test_rfqs import setup, staff  # noqa: F401  (fixture)

TODAY = date.today()


def _days_ago(n: int) -> str:
    return (TODAY - timedelta(days=n)).isoformat()


def _payments(s, oid):
    """Three buyer-reported payments on one order, paid on different days, with distinct transaction references."""
    made = []
    for amount, ref, paid in (("50.00", "SWIFT-ALPHA-1001", _days_ago(10)), ("60.00", "SWIFT-BRAVO-2002", _days_ago(3)), ("70.00", "NEFT-CHARLIE-3003", _days_ago(0))):
        r = pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body(amount=amount, transaction_reference=ref, payment_date=paid))
        assert r.status_code == 201, r.text
        made.append(r.json()["payment"])
    return made


def _ids(r):
    assert r.status_code == 200, r.text
    return [p["id"] for p in r.json()["items"]]


def test_payment_search_filters_in_the_database(flow, h):
    s = flow
    o = create_order(s)
    a, b, c = _payments(s, o["id"])
    fin = s["finance"]
    buyer_name = h.find_one("orders", {"_id": ObjectId(o["id"])})["buyer"]["legal_name"]

    # Free text: payment reference, transaction reference (any case, any part), order reference, buyer name.
    assert _ids(fin.get("/api/admin/payments", params={"q": a["reference"]})) == [a["id"]]
    assert _ids(fin.get("/api/admin/payments", params={"q": "bravo"})) == [b["id"]]
    assert set(_ids(fin.get("/api/admin/payments", params={"q": "swift"}))) == {a["id"], b["id"]}
    assert len(_ids(fin.get("/api/admin/payments", params={"q": o["reference"]}))) == 3
    assert len(_ids(fin.get("/api/admin/payments", params={"q": buyer_name[:6].lower()}))) == 3
    # The text is matched literally: regex syntax cannot widen the search.
    assert _ids(fin.get("/api/admin/payments", params={"q": ".*"})) == []
    assert _ids(fin.get("/api/admin/payments", params={"q": "no-such-payment"})) == []

    # Dedicated order and buyer filters.
    assert len(_ids(fin.get("/api/admin/payments", params={"order": o["reference"]}))) == 3
    assert _ids(fin.get("/api/admin/payments", params={"order": "SO-1999-99999"})) == []
    assert len(_ids(fin.get("/api/admin/payments", params={"buyer": buyer_name}))) == 3
    assert _ids(fin.get("/api/admin/payments", params={"buyer": "Nobody Imports"})) == []

    # Date range on the payment date (inclusive), or on the day it was recorded.
    assert set(_ids(fin.get("/api/admin/payments", params={"from": _days_ago(5)}))) == {b["id"], c["id"]}
    assert _ids(fin.get("/api/admin/payments", params={"from": _days_ago(10), "to": _days_ago(10)})) == [a["id"]]
    assert len(_ids(fin.get("/api/admin/payments", params={"date_field": "recorded", "from": TODAY.isoformat(), "to": TODAY.isoformat()}))) == 3
    r = fin.get("/api/admin/payments", params={"from": _days_ago(1), "to": _days_ago(5)})
    assert r.status_code == 422 and r.json()["error"]["fields"] == {"to": "Choose a later date."}

    # Whitelisted sorts only; pagination with the total of the whole search.
    assert _ids(fin.get("/api/admin/payments", params={"sort": "paid_asc"})) == [a["id"], b["id"], c["id"]]
    assert _ids(fin.get("/api/admin/payments", params={"sort": "paid_desc"})) == [c["id"], b["id"], a["id"]]
    assert fin.get("/api/admin/payments", params={"sort": "amount; drop"}).status_code == 422
    assert fin.get("/api/admin/payments", params={"date_field": "verification.at"}).status_code == 422
    first = fin.get("/api/admin/payments", params={"q": "swift", "sort": "paid_asc", "page_size": 1, "page": 1}).json()
    second = fin.get("/api/admin/payments", params={"q": "swift", "sort": "paid_asc", "page_size": 1, "page": 2}).json()
    assert first["total"] == second["total"] == 2 and [first["items"][0]["id"], second["items"][0]["id"]] == [a["id"], b["id"]]
    assert fin.get("/api/admin/payments", params={"page_size": 101}).status_code == 422
    assert fin.get("/api/admin/payments", params={"q": "x" * 101}).status_code == 422

    # Status combines with the search; the status chips count within the search.
    fin.post(f"/api/admin/payments/{a['id']}/verify", json={"bank_reference": "BANKCR-777", "received_on": _days_ago(9)})
    assert _ids(fin.get("/api/admin/payments", params={"q": "bankcr-777"})) == [a["id"]]  # the bank reference recorded at verification
    r = fin.get("/api/admin/payments", params={"q": "swift", "status": "pending_verification"}).json()
    assert [p["id"] for p in r["items"]] == [b["id"]] and r["status_counts"] == {"verified": 1, "pending_verification": 1}


def test_payment_search_does_not_widen_access(flow, h):
    s = flow
    o = create_order(s)
    _payments(s, o["id"])
    # Inventory and the buyer still cannot list payments, whatever they search for.
    assert s["inv"].get("/api/admin/payments", params={"q": "swift"}).status_code == 403
    assert s["buyer"].get("/api/admin/payments", params={"q": "swift"}).status_code == 403
    # Sales can view payments (read-only) and gets the same filtered result.
    assert len(_ids(s["sales"].get("/api/admin/payments", params={"q": "swift"}))) == 2


def test_payment_export_applies_the_same_search(flow, h):
    s = flow
    o = create_order(s)
    _payments(s, o["id"])
    r = s["finance"].get("/api/admin/exports/payments", params={"q": "swift", "sort": "paid_asc"})
    assert r.status_code == 200, r.text
    rows = list(csv.DictReader(io.StringIO(r.text.lstrip("﻿"))))
    assert [row["transaction_reference"] for row in rows] == ["SWIFT-ALPHA-1001", "SWIFT-BRAVO-2002"]
    event = h.find_one("audit_logs", {"action": "payment.exported"})
    assert event["metadata"]["rows"] == 2 and event["metadata"]["filters"]["q"] == "swift" and event["metadata"]["filters"]["sort"] == "paid_asc"
    assert s["finance"].get("/api/admin/exports/payments", params={"from": _days_ago(1), "to": _days_ago(2)}).status_code == 422


def test_shipment_search(flow, h):
    s = flow
    o = approve_all(s, create_order(s))
    sh = s["ops"].post(f"/api/admin/orders/{o['id']}/shipments", json={"shipping_method": "air", "carrier": "Example Air Cargo"}).json()["shipment"]
    r = s["ops"].patch(f"/api/admin/shipments/{sh['id']}", json={"version": sh["version"], "tracking_reference": "AWB-176-55501234",
                                                                  "eta": (TODAY + timedelta(days=7)).isoformat()})
    assert r.status_code == 200, r.text
    ops = s["ops"]
    buyer_name = h.find_one("orders", {"_id": ObjectId(o["id"])})["buyer"]["legal_name"]
    for term in (sh["reference"], "55501234", "example air", o["reference"], buyer_name[:6]):
        assert _ids(ops.get("/api/admin/shipments", params={"q": term})) == [sh["id"]], term
    assert _ids(ops.get("/api/admin/shipments", params={"q": "nothing-like-this"})) == []
    assert _ids(ops.get("/api/admin/shipments", params={"order": o["reference"], "buyer": buyer_name})) == [sh["id"]]
    assert _ids(ops.get("/api/admin/shipments", params={"buyer": "Nobody Imports"})) == []
    assert _ids(ops.get("/api/admin/shipments", params={"status": "pending", "from": TODAY.isoformat()})) == [sh["id"]]
    assert _ids(ops.get("/api/admin/shipments", params={"status": "delivered"})) == []
    # Date range on the ETA; created-date ranges that end before today exclude it.
    eta = (TODAY + timedelta(days=7)).isoformat()
    assert _ids(ops.get("/api/admin/shipments", params={"date_field": "eta", "from": eta, "to": eta})) == [sh["id"]]
    assert _ids(ops.get("/api/admin/shipments", params={"to": _days_ago(1)})) == []
    assert ops.get("/api/admin/shipments", params={"sort": "eta"}).status_code == 200
    assert ops.get("/api/admin/shipments", params={"sort": "carrier"}).status_code == 422
    assert ops.get("/api/admin/shipments", params={"from": _days_ago(0), "to": _days_ago(3)}).status_code == 422
    counts = ops.get("/api/admin/shipments", params={"q": "nothing-like-this"}).json()["status_counts"]
    assert counts == {}
    # Inventory still cannot see shipments; the export applies the same search.
    assert s["inv"].get("/api/admin/shipments", params={"q": sh["reference"]}).status_code == 403
    rows = list(csv.DictReader(io.StringIO(ops.get("/api/admin/exports/shipments", params={"q": "55501234"}).text.lstrip("﻿"))))
    assert [row["reference"] for row in rows] == [sh["reference"]]


def _export_quota_used(h) -> int:
    """Requests counted against the hourly admin-export limit so far (all staff, all windows)."""
    async def total():
        return sum([d["count"] async for d in h.db.rate_limits.find({"_id": {"$regex": "^admin-export:"}})])
    return h.run(total)


def test_invalid_export_requests_do_not_use_export_quota(flow, h):
    """L3 regression: every export validates its parameters before it is counted against the 30-per-hour export limit,
    so reversed or malformed dates and other invalid parameters never use up quota. Valid requests still count."""
    s = flow
    fin, boss = s["finance"], s["boss"]
    used = _export_quota_used(h)
    invalid = [
        (fin, f"/api/admin/exports/payments?from={_days_ago(0)}&to={_days_ago(5)}"),  # reversed range
        (fin, "/api/admin/exports/payments?from=2026-13-40"),  # malformed date
        (fin, "/api/admin/exports/payments?to=yesterday"),  # not a date
        (fin, "/api/admin/exports/payments?sort=evil"),  # unknown sort
        (fin, "/api/admin/exports/payments?date_field=updated"),  # unknown date field
        (fin, "/api/admin/exports/payments?status=settled"),  # unknown status
        (fin, f"/api/admin/exports/payments?q={'x' * 101}"),  # oversized term
        (boss, f"/api/admin/exports/shipments?from={_days_ago(0)}&to={_days_ago(1)}"),
        (boss, "/api/admin/exports/shipments?from=07-12-2026"),
        (boss, f"/api/admin/exports/enquiries?from={_days_ago(0)}&to={_days_ago(1)}"),
        (boss, "/api/admin/exports/enquiries?status=bogus"),
        (boss, "/api/admin/exports/enquiries?from=2026-02-30"),
    ]
    for browser_, url in invalid:
        r = browser_.get(url)
        assert r.status_code == 422, (url, r.status_code, r.text)
    assert _export_quota_used(h) == used, "an invalid export request used export quota"
    # Valid requests, including a one-day range (from == to), are served and counted.
    for browser_, url in [(fin, f"/api/admin/exports/payments?from={_days_ago(0)}&to={_days_ago(0)}"),
                          (boss, f"/api/admin/exports/shipments?from={_days_ago(3)}&to={_days_ago(0)}"),
                          (boss, f"/api/admin/exports/enquiries?from={_days_ago(3)}&to={_days_ago(0)}")]:
        r = browser_.get(url)
        assert r.status_code == 200, (url, r.text)
    assert _export_quota_used(h) == used + 3
