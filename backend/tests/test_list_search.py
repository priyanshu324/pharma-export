"""P7: sorting and date ranges on the buyers, RFQs, quotations and orders lists (the Batch 2 payment and shipment rules),
and CSV exports of RFQs and quotations that apply the same search."""

import csv
import io
from datetime import UTC, date, datetime, timedelta

from bson import ObjectId

from .test_orders import create_order, flow  # noqa: F401  (fixture)
from .test_portal import approved_buyer, catalogue  # noqa: F401  (fixture)
from .test_rfqs import setup, staff  # noqa: F401  (fixture)


def _day(offset: int) -> str:
    return (date.today() + timedelta(days=offset)).isoformat()


def _rows(r) -> list[dict]:
    assert r.status_code == 200, r.text
    return list(csv.DictReader(io.StringIO(r.text.lstrip("﻿"))))


def test_order_list_sorting_date_range_and_export(flow, h):
    s = flow
    o = create_order(s)
    sales = s["sales"]
    assert [x["reference"] for x in sales.get("/api/admin/orders", params={"from": _day(0), "to": _day(0)}).json()["items"]] == [o["reference"]]
    assert sales.get("/api/admin/orders", params={"from": _day(1)}).json()["items"] == []
    # Backdate the order (isolated test database) and search by creation and by last update.
    h.update("orders", {"_id": ObjectId(o["id"])}, {"$set": {"created_at": datetime.now(UTC) - timedelta(days=40)}})
    assert sales.get("/api/admin/orders", params={"date_field": "created", "from": _day(-1)}).json()["items"] == []
    assert len(sales.get("/api/admin/orders", params={"date_field": "updated", "from": _day(-1)}).json()["items"]) == 1
    assert sales.get("/api/admin/orders", params={"sort": "oldest"}).status_code == 200
    assert sales.get("/api/admin/orders", params={"sort": "total; drop"}).status_code == 422
    assert sales.get("/api/admin/orders", params={"from": _day(0), "to": _day(-1)}).status_code == 422
    out = _rows(sales.get("/api/admin/exports/orders", params={"date_field": "created", "from": _day(-41), "to": _day(-39)}))
    assert [r["reference"] for r in out] == [o["reference"]]
    event = h.find_one("audit_logs", {"action": "order.exported"})
    assert event["metadata"]["filters"]["date_field"] == "created" and event["metadata"]["filters"]["from"] == _day(-41)


def test_buyer_list_sorting_and_date_range(browser, h):
    _, a = approved_buyer(browser, h, "zeta@buyer.example.com")
    _, b = approved_buyer(browser, h, "alpha@buyer.example.com")
    h.update("organizations", {"_id": a}, {"$set": {"legal_name": "Zeta Pharma", "verification.submitted_at": datetime.now(UTC) - timedelta(days=10)}})
    h.update("organizations", {"_id": b}, {"$set": {"legal_name": "Alpha Pharma"}})
    comp = staff(browser, h, "compliance_admin")
    names = [x["legal_name"] for x in comp.get("/api/admin/buyers", params={"sort": "name"}).json()["items"]]
    assert names.index("Alpha Pharma") < names.index("Zeta Pharma")
    recent = [x["legal_name"] for x in comp.get("/api/admin/buyers", params={"from": _day(-2)}).json()["items"]]
    assert "Alpha Pharma" in recent and "Zeta Pharma" not in recent
    out = _rows(comp.get("/api/admin/exports/buyers", params={"from": _day(-11), "to": _day(-9)}))
    assert [r["company"] for r in out] == ["Zeta Pharma"]


def test_rfq_and_quotation_lists_and_exports(flow, h):
    s = flow
    sales = s["sales"]
    rfqs = sales.get("/api/admin/rfqs", params={"from": _day(0), "sort": "oldest"}).json()["items"]
    assert len(rfqs) == 1
    assert sales.get("/api/admin/rfqs", params={"to": _day(-1)}).json()["items"] == []
    out = _rows(sales.get("/api/admin/exports/rfqs", params={"from": _day(0)}))
    assert [r["reference"] for r in out] == [rfqs[0]["reference"]] and out[0]["quotation"]
    quotes = sales.get("/api/admin/quotations", params={"date_field": "created", "from": _day(0), "sort": "valid_until"}).json()["items"]
    assert len(quotes) == 1
    out = _rows(sales.get("/api/admin/exports/quotations", params={"date_field": "created", "from": _day(0)}))
    assert [r["reference"] for r in out] == [quotes[0]["reference"]] and out[0]["total"]
    assert h.count("audit_logs", {"action": {"$in": ["rfq.exported", "quotation.exported"]}, "module": "commercial"}) == 2
    assert sales.get("/api/admin/exports/quotations", params={"from": _day(1), "to": _day(0)}).status_code == 422
    assert s["finance"].get("/api/admin/exports/rfqs").status_code == 403
