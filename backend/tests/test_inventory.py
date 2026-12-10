"""Inventory: receiving, quality release, transfers, adjustments, reservations, concurrency, FEFO, ledger
integrity, alerts, catalogue administration, the admin dashboard and role permissions."""

import asyncio
from datetime import UTC, date, datetime, timedelta

import pytest
from bson import ObjectId

from app import inventory

from .conftest import PDF
from .test_portal import catalogue  # noqa: F401  (fixture)
from .test_rfqs import staff


def day(offset: int) -> str:
    return (date.today() + timedelta(days=offset)).isoformat()


def make_warehouse(inv, code="KTM-1"):
    w = inv.post("/api/admin/warehouses", json={"code": code, "name": "Test warehouse", "country": "Nepal"}).json()["warehouse"]
    loc = {}
    for c, t in (("A-01", "ambient"), ("A-02", "ambient"), ("Q-01", "quarantine")):
        r = inv.post(f"/api/admin/warehouses/{w['id']}/locations", json={"code": c, "type": t})
        assert r.status_code == 201, r.text
        loc[c] = r.json()["location"]["id"]
    return w, loc


def receive(inv, product_id, number, location, *, qty=100, expires_in=400, unit="cartons", **extra):
    r = inv.post("/api/admin/batches", json={"product_id": str(product_id), "batch_number": number, "manufacturing_date": day(-30),
                                             "expiry_date": day(expires_in), "unit": unit, "quantity": qty, "location_id": location, **extra})
    assert r.status_code == 201, r.text
    return r.json()["batch"]


def release(comp, batch_id):
    assert comp.post(f"/api/admin/batches/{batch_id}/quality", json={"quality_status": "approved", "note": "CoA reviewed."}).status_code == 200
    r = comp.post(f"/api/admin/batches/{batch_id}/release", json={"status": "released", "note": "Released for sale."})
    assert r.status_code == 200, r.text
    return r.json()["batch"]


@pytest.fixture
def inv_setup(browser, h, catalogue):  # noqa: F811
    inv = staff(browser, h, "inventory_admin")
    comp = staff(browser, h, "compliance_admin")
    _, loc = make_warehouse(inv)
    return {"inv": inv, "comp": comp, "loc": loc, "c": catalogue}


def test_receiving_creates_a_quarantined_batch_with_a_ledger_entry(inv_setup, h):
    inv, comp, loc, c = inv_setup["inv"], inv_setup["comp"], inv_setup["loc"], inv_setup["c"]
    b = receive(inv, c["p_both"], "LOT-100", loc["Q-01"], qty=120)
    assert (b["status"], b["quality_status"], b["on_hand"], b["available"], b["received_quantity"]) == ("quarantine", "pending", 120, 120, 120)
    assert [m["type"] for m in b["movements"]] == ["receipt"] and b["movements"][0]["balance_after"] == {"on_hand": 120, "reserved": 0, "available": 120}
    assert b["movements"][0]["actor"] == "Test inventory_admin" and b["discrepancies"] == []
    # Same number for the same product: receive into the existing batch instead.
    assert inv.post("/api/admin/batches", json={"product_id": str(c["p_both"]), "batch_number": "lot-100", "manufacturing_date": day(-30),
                                                "expiry_date": day(400), "unit": "cartons", "quantity": 1, "location_id": loc["A-01"]}).status_code == 409
    # Quarantined stock cannot be reserved, and inventory staff cannot release it.
    assert inv.post(f"/api/admin/batches/{b['id']}/reservations", json={"location_id": loc["A-01"], "quantity": 1, "reference": "Hold"}).status_code == 409
    assert inv.post(f"/api/admin/batches/{b['id']}/release", json={"status": "released", "note": "trying"}).status_code == 403
    assert comp.post(f"/api/admin/batches/{b['id']}/release", json={"status": "released", "note": "too early"}).json()["error"]["code"] == "quality_pending"
    released = release(comp, b["id"])
    assert released["status"] == "released" and [e["action"] for e in released["events"]][:2] == ["batch.released", "batch.quality_approved"]
    alerts = inv.get("/api/admin/inventory/alerts").json()
    # Released stock still sitting in a quarantine location is flagged so it gets moved.
    assert [x["batch_number"] for x in alerts["quarantined"]] == ["LOT-100"] and alerts["unreleased"] == []


def test_quality_rejection_blocks_the_batch(inv_setup):
    inv, comp, loc, c = inv_setup["inv"], inv_setup["comp"], inv_setup["loc"], inv_setup["c"]
    b = receive(inv, c["p_both"], "LOT-BAD", loc["Q-01"])
    r = comp.post(f"/api/admin/batches/{b['id']}/quality", json={"quality_status": "rejected", "note": "Assay out of specification."}).json()["batch"]
    assert (r["status"], r["quality_status"]) == ("blocked", "rejected")
    assert comp.post(f"/api/admin/batches/{b['id']}/release", json={"status": "released", "note": "please"}).status_code == 409
    assert comp.post(f"/api/admin/batches/{b['id']}/quality", json={"quality_status": "approved", "note": "changed mind"}).status_code == 409


def test_transfers_and_adjustments_are_ledgered_and_guarded(inv_setup):
    inv, comp, loc, c = inv_setup["inv"], inv_setup["comp"], inv_setup["loc"], inv_setup["c"]
    b = receive(inv, c["p_both"], "LOT-200", loc["Q-01"])
    release(comp, b["id"])
    t = inv.post(f"/api/admin/batches/{b['id']}/transfer", json={"from_location_id": loc["Q-01"], "to_location_id": loc["A-01"], "quantity": 70}).json()["batch"]
    assert {s["location"]: s["on_hand"] for s in t["stock"]} == {"KTM-1 / Q-01": 30, "KTM-1 / A-01": 70} and t["on_hand"] == 100
    assert inv.post(f"/api/admin/batches/{b['id']}/transfer", json={"from_location_id": loc["Q-01"], "to_location_id": loc["A-01"], "quantity": 31}).status_code == 409
    # Adjustments need a reason and a note, and never touch reserved stock.
    assert inv.post(f"/api/admin/batches/{b['id']}/adjust", json={"location_id": loc["A-01"], "delta": -5, "reason": "damaged"}).status_code == 422
    a = inv.post(f"/api/admin/batches/{b['id']}/adjust", json={"location_id": loc["A-01"], "delta": -5, "reason": "damaged", "note": "Crushed carton."}).json()["batch"]
    assert (a["on_hand"], a["available"]) == (95, 95)
    inv.post(f"/api/admin/batches/{b['id']}/reservations", json={"location_id": loc["A-01"], "quantity": 60, "reference": "Tender hold"})
    r = inv.post(f"/api/admin/batches/{b['id']}/adjust", json={"location_id": loc["A-01"], "delta": -10, "reason": "count_correction", "note": "Cycle count."})
    assert r.status_code == 409  # only 5 unreserved in A-01
    assert comp.post(f"/api/admin/batches/{b['id']}/adjust", json={"location_id": loc["A-01"], "delta": 1, "reason": "other", "note": "Not allowed."}).status_code == 403
    final = inv.get(f"/api/admin/batches/{b['id']}").json()["batch"]
    assert [m["type"] for m in reversed(final["movements"])] == ["receipt", "transfer", "adjustment", "reservation"]
    assert [m["seq"] for m in reversed(final["movements"])] == [1, 2, 3, 4] and final["discrepancies"] == []
    ledger = inv.get("/api/admin/stock-movements?type=adjustment").json()["items"]
    assert ledger[0]["reason"] == "damaged" and ledger[0]["delta_on_hand"] == -5


def test_manual_reservations_reserve_and_release(inv_setup):
    inv, comp, loc, c = inv_setup["inv"], inv_setup["comp"], inv_setup["loc"], inv_setup["c"]
    b = receive(inv, c["p_both"], "LOT-300", loc["A-01"])
    release(comp, b["id"])
    r = inv.post(f"/api/admin/batches/{b['id']}/reservations", json={"location_id": loc["A-01"], "quantity": 40, "reference": "Tender T-9"}).json()["batch"]
    assert (r["on_hand"], r["reserved"], r["available"]) == (100, 40, 60) and r["reservations"][0]["reference"] == "Tender T-9"
    assert inv.post(f"/api/admin/batches/{b['id']}/reservations", json={"location_id": loc["A-01"], "quantity": 61, "reference": "Too much"}).status_code == 409
    after = inv.post(f"/api/admin/reservations/{r['reservations'][0]['id']}/release").json()["batch"]
    assert (after["reserved"], after["available"]) == (0, 100) and after["movements"][0]["type"] == "reservation_release"
    assert inv.post(f"/api/admin/reservations/{r['reservations'][0]['id']}/release").status_code == 409  # exactly once


def test_concurrent_reservations_never_oversell(inv_setup, h):
    inv, comp, loc, c = inv_setup["inv"], inv_setup["comp"], inv_setup["loc"], inv_setup["c"]
    b = receive(inv, c["p_both"], "LOT-400", loc["A-01"])
    release(comp, b["id"])

    async def race():
        async def one(i):
            try:
                await inventory.reserve(h.db, ObjectId(b["id"]), ObjectId(loc["A-01"]), 15, purpose="manual", actor=None, reference=f"R{i}")
                return True
            except Exception:
                return False
        return await asyncio.gather(*(one(i) for i in range(12)))

    results = h.run(race)
    assert results.count(True) == 6  # 6 x 15 = 90 of 100; every further request found too little available
    final = h.find_one("batches", {"_id": ObjectId(b["id"])})
    assert (final["reserved"], final["quantity_available"], final["ledger_seq"]) == (90, 10, 7)
    assert h.count("stock_reservations", {"batch_id": ObjectId(b["id"]), "status": "active"}) == 6
    assert h.run(inventory.discrepancies, h.db, [ObjectId(b["id"])]) == []


def test_fefo_allocates_the_earliest_expiry_first(inv_setup, h):
    inv, comp, loc, c = inv_setup["inv"], inv_setup["comp"], inv_setup["loc"], inv_setup["c"]
    late = receive(inv, c["p_both"], "LOT-LATE", loc["A-01"], qty=50, expires_in=600)
    early = receive(inv, c["p_both"], "LOT-EARLY", loc["A-02"], qty=30, expires_in=200)
    kenya = receive(inv, c["p_both"], "LOT-KE", loc["A-01"], qty=500, expires_in=100, country_restrictions=["Kenya"])
    packs = receive(inv, c["p_both"], "LOT-PACKS", loc["A-01"], qty=500, expires_in=90, unit="packs")
    for b in (late, early, kenya, packs):
        release(comp, b["id"])
    plan, short = h.run(inventory.fefo_plan, h.db, product_id=c["p_both"], unit="cartons", quantity=60, market="Nepal")
    assert [(p["batch_number"], p["quantity"]) for p in plan] == [("LOT-EARLY", 30), ("LOT-LATE", 30)] and short == 0
    plan, short = h.run(inventory.fefo_plan, h.db, product_id=c["p_both"], unit="cartons", quantity=100, market="Nepal")
    assert short == 20  # Kenya-only and other-unit stock are never offered


def test_ledger_discrepancies_are_detected(inv_setup, h):
    inv, comp, loc, c = inv_setup["inv"], inv_setup["comp"], inv_setup["loc"], inv_setup["c"]
    b = receive(inv, c["p_both"], "LOT-500", loc["A-01"])
    # Simulate a crash between the stock update and the ledger insert, and a stray reservation count.
    h.update("batches", {"_id": ObjectId(b["id"])}, {"$inc": {"ledger_seq": 1}})
    found = inv.get("/api/admin/inventory/alerts").json()["discrepancies"]
    assert found[0]["batch_number"] == "LOT-500" and "recorded in the ledger" in found[0]["problems"][0]


def test_inventory_alerts(inv_setup, h):
    inv, comp, loc, c = inv_setup["inv"], inv_setup["comp"], inv_setup["loc"], inv_setup["c"]
    soon = receive(inv, c["p_both"], "LOT-SOON", loc["A-01"], qty=10, expires_in=60)
    release(comp, soon["id"])
    receive(inv, c["p_nepal"], "LOT-QUAR", loc["Q-01"], qty=10)
    h.update("products", {"_id": c["p_both"]}, {"$set": {"reorder_level": 500}})
    expired = receive(inv, c["p_kenya"], "LOT-OLD", loc["A-01"], qty=5, expires_in=30)
    h.update("batches", {"_id": ObjectId(expired["id"])}, {"$set": {"expiry_date": datetime.now(UTC) - timedelta(days=1)}})
    a = inv.get("/api/admin/inventory/alerts").json()
    assert [x["batch_number"] for x in a["near_expiry"]] == ["LOT-SOON"]
    assert [x["batch_number"] for x in a["expired"]] == ["LOT-OLD"]
    assert {x["batch_number"] for x in a["unreleased"]} == {"LOT-QUAR", "LOT-OLD"}
    low = next(x for x in a["low_stock"] if x["product_id"] == str(c["p_both"]))
    assert low["reorder_level"] == 500 and low["available"] < 500


def test_inventory_permissions(browser, h, inv_setup):
    loc, c = inv_setup["loc"], inv_setup["c"]
    sales, finance = staff(browser, h, "sales_admin"), staff(browser, h, "finance_admin")
    body = {"product_id": str(c["p_both"]), "batch_number": "LOT-X", "manufacturing_date": day(-30), "expiry_date": day(400),
            "unit": "cartons", "quantity": 5, "location_id": loc["A-01"]}
    assert sales.post("/api/admin/batches", json=body).status_code == 403
    assert finance.get("/api/admin/batches").status_code == 403
    assert finance.get("/api/admin/inventory/alerts").status_code == 403
    assert sales.post("/api/admin/warehouses", json={"code": "X-1", "name": "Nope", "country": "Nepal"}).status_code == 403
    buyer_browser = browser()
    assert buyer_browser.get("/api/admin/batches").status_code == 401


# ---------------------------------------------------------------- catalogue administration


def product_body(c, **over):
    body = {"slug": "zinc-tablets-20-mg", "name": "Zinc Tablets", "generic_name": "Zinc sulfate", "strength": "20 mg", "dosage_form": "Tablet",
            "therapeutic_category": "Gastrointestinal", "category": "general", "description": "Dispersible zinc tablets for testing.",
            "packaging": "Blister of 10", "storage": "Below 30C", "documentation": ["coa"], "manufacturer_id": str(c["mfr_open"]),
            "eligible_countries": ["Nepal"], "reorder_level": 100}
    body.update(over)
    return body


def test_products_use_managed_vocabularies_and_can_be_archived(inv_setup, h):
    inv, c = inv_setup["inv"], inv_setup["c"]
    assert inv.post("/api/admin/products", json=product_body(c, dosage_form="Lozenge")).json()["error"]["fields"]["dosage_form"]
    terms = inv.post("/api/admin/catalogue-terms", json={"kind": "dosage_form", "value": "Lozenge"}).json()["items"]
    assert any(t["value"] == "Lozenge" for t in terms)
    p = inv.post("/api/admin/products", json=product_body(c, dosage_form="Lozenge")).json()["product"]
    assert p["dosage_form"] == "Lozenge" and p["manufacturer"]["name"] == "Open Labs"
    assert inv.post("/api/admin/products", json=product_body(c)).status_code == 409  # slug taken
    edited = inv.put(f"/api/admin/products/{p['id']}", json=product_body(c, dosage_form="Lozenge", strength="25 mg")).json()["product"]
    assert edited["strength"] == "25 mg"
    up = inv.post(f"/api/admin/products/{p['id']}/documents", data={"document_types": ["coa"]},
                  files=[("documents", ("coa.pdf", PDF, "application/pdf"))]).json()["product"]
    assert up["documents"][0]["document_type"] == "coa"
    assert inv.post(f"/api/admin/products/{p['id']}/archive", json={}).status_code == 422  # archiving needs a reason
    why = {"reason": "Discontinued by the manufacturer."}
    assert inv.post(f"/api/admin/products/{p['id']}/archive", json=why).json()["product"]["status"] == "archived"
    assert inv.post(f"/api/admin/products/{p['id']}/archive", json=why).status_code == 409  # already archived
    assert inv.put(f"/api/admin/products/{p['id']}", json=product_body(c, dosage_form="Lozenge")).status_code == 409
    assert inv.post(f"/api/admin/products/{p['id']}/restore", json=why).json()["product"]["status"] == "inactive"
    actions = [a["action"] for a in h.run(lambda: h.db.audit_logs.find({"target.type": "product"}).sort([("created_at", 1), ("_id", 1)]).to_list())]
    assert actions == ["product.created", "product.updated", "product.document_uploaded", "product.archived", "product.restored"]


def test_manufacturer_profiles_verification_and_supply_history(inv_setup, h):
    inv, comp, loc, c = inv_setup["inv"], inv_setup["comp"], inv_setup["loc"], inv_setup["c"]
    body = {"name": "Example Pharma", "country": "India", "contact": {"name": "QA desk", "email": "QA@Example.com"},
            "permissions": [{"type": "manufacturing_licence", "number": "ML-123", "valid_until": day(300)}]}
    # Inventory keeps the manufacturer directory; only compliance can verify a manufacturer.
    m = inv.post("/api/admin/manufacturers", json=body).json()["manufacturer"]
    assert m["verification"]["status"] == "unverified" and m["contact"]["email"] == "qa@example.com"
    assert m["can_manage"] is True and m["can_verify"] is False
    assert inv.post(f"/api/admin/manufacturers/{m['id']}/verification", json={"status": "verified", "note": "Licence checked."}).status_code == 403
    r = comp.post(f"/api/admin/manufacturers/{m['id']}/verification", json={"status": "verified", "note": "Licence checked."})
    assert r.json()["error"]["code"] == "evidence_required"
    comp.post(f"/api/admin/manufacturers/{m['id']}/documents", data={"document_types": ["manufacturing_licence"]},
              files=[("documents", ("licence.pdf", PDF, "application/pdf"))])
    v = comp.post(f"/api/admin/manufacturers/{m['id']}/verification", json={"status": "verified", "note": "Licence checked."}).json()["manufacturer"]
    assert v["verification"]["status"] == "verified"
    receive(inv, c["p_both"], "LOT-MFR", loc["Q-01"], qty=10, manufacturer_id=m["id"])
    profile = inv.get(f"/api/admin/manufacturers/{m['id']}").json()["manufacturer"]
    assert [x["batch_number"] for x in profile["supply_history"]] == ["LOT-MFR"] and profile["can_verify"] is False


def test_admin_dashboard_figures_follow_the_role(browser, h, inv_setup):
    inv, comp, loc, c = inv_setup["inv"], inv_setup["comp"], inv_setup["loc"], inv_setup["c"]
    b = receive(inv, c["p_both"], "LOT-DASH", loc["A-01"], qty=40, expires_in=100)
    release(comp, b["id"])
    d = inv.get("/api/admin/dashboard").json()
    assert d["inventory"]["available_by_unit"]["cartons"] == 40 + 100 + 100 + 100 + 100  # plus the legacy fixture batches
    assert d["inventory"]["alerts"]["near_expiry"] == 1 and "finance" not in d and "buyers" not in d
    finance = staff(browser, h, "finance_admin").get("/api/admin/dashboard").json()
    assert set(finance) >= {"finance", "orders", "shipments", "sales"} and "inventory" not in finance
    assert finance["finance"]["outstanding"] == {} and finance["finance"]["payments_to_verify"] == 0
    assert "buyers" in comp.get("/api/admin/dashboard").json()
