"""Private buyer portal: access control, catalogue filtering, batch visibility, privacy and the dashboard."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from bson import Decimal128, ObjectId

from .conftest import register, registered_buyer

INTERNAL_MARKERS = ["internal_", "purchase_cost", "supplier", "agreement", "allocation", "SECRET-COST", "SECRET-AGREEMENT"]


def _day(offset: int) -> datetime:
    now = datetime.now(UTC)
    return datetime(now.year, now.month, now.day, tzinfo=UTC) + timedelta(days=offset)


@pytest.fixture
def catalogue(h):
    """Small catalogue covering every visibility rule. Returns ids by name."""
    now = datetime.now(UTC)
    ids = {k: ObjectId() for k in [
        "mfr_open", "mfr_hidden", "p_both", "p_nepal", "p_kenya", "p_inactive",
        "b_ok", "b_expired", "b_quarantine", "b_depleted", "b_kenya_only", "b_nepal", "b_kenya",
    ]}
    db = h.db
    h.run(db.manufacturers.insert_many, [
        {"_id": ids["mfr_open"], "name": "Open Labs", "country": "India", "disclosure": "buyers", "is_demo": True,
         "internal_agreement_ref": "SECRET-AGREEMENT-1", "created_at": now, "updated_at": now},
        {"_id": ids["mfr_hidden"], "name": "Quiet Pharma", "country": "India", "disclosure": "on_request", "is_demo": True,
         "internal_agreement_ref": "SECRET-AGREEMENT-2", "created_at": now, "updated_at": now},
    ])

    def product(key, name, strength, form, therapeutic, category, mfr, countries, status="active"):
        return {"_id": ids[key], "slug": key.replace("_", "-"), "name": name, "generic_name": f"{name} generic",
                "strength": strength, "dosage_form": form, "therapeutic_category": therapeutic, "category": category,
                "description": "A demonstration product description.", "packaging": "Blister of 10", "storage": "Below 30C",
                "documentation": ["coa", "gmp"], "manufacturer_id": ids[mfr], "eligible_countries": countries,
                "status": status, "is_demo": True, "internal_reference_cost": {"amount": 9.99, "note": "SECRET-COST"},
                "internal_notes": "SECRET-COST notes", "created_at": now, "updated_at": now}

    h.run(db.products.insert_many, [
        product("p_both", "Alphacillin", "500 mg", "Capsule", "Anti-infectives", "general", "mfr_open", ["Nepal", "Kenya"]),
        product("p_nepal", "Betamol", "250 mg", "Tablet", "Analgesics & antipyretics", "general", "mfr_hidden", ["Nepal"]),
        product("p_kenya", "Cardiozol", "5 mg", "Tablet", "Cardiovascular", "specialized", "mfr_open", ["Kenya"]),
        product("p_inactive", "Deltacain", "1 g", "Injection", "Anti-infectives", "specialized", "mfr_open", ["Nepal", "Kenya"], "inactive"),
    ])

    def batch(key, product_key, number, *, status="released", qty=100, expiry=400, restrict=None):
        return {"_id": ids[key], "product_id": ids[product_key], "batch_number": number,
                "manufacturing_date": _day(-900 if expiry < 0 else -100), "expiry_date": _day(expiry),
                "quantity_available": qty, "unit": "cartons", "storage_conditions": "Below 30C", "packaging": "Blister of 10",
                "status": status, "country_restrictions": restrict or [],
                "documents": [{"type": "coa", "availability": "available"}], "is_demo": True,
                "internal_purchase_cost": {"amount": 1.23, "note": "SECRET-COST"},
                "internal_supplier_agreement_ref": "SECRET-AGREEMENT-3", "created_at": now, "updated_at": now}

    h.run(db.batches.insert_many, [
        batch("b_ok", "p_both", "AB-001"),
        batch("b_expired", "p_both", "AB-002", expiry=-5),
        batch("b_quarantine", "p_both", "AB-003", status="quarantine"),
        batch("b_depleted", "p_both", "AB-004", qty=0),
        batch("b_kenya_only", "p_both", "AB-005", restrict=["Kenya"]),
        batch("b_nepal", "p_nepal", "BM-001"),
        batch("b_kenya", "p_kenya", "CZ-001"),
    ])
    h.run(db.batch_allocations.insert_one, {"batch_id": ids["b_ok"], "organization_id": ObjectId(), "quantity": 40,
                                            "status": "reserved", "created_at": now})
    return ids


def approved_buyer(browser, h, email, country="Nepal"):
    b = browser()
    overrides = {"company.country": country}
    if country == "Other":
        overrides["company.country_other"] = "Uganda"
    assert register(b, email, **overrides).status_code == 202
    b.post("/api/auth/verify-email", json={"token": h.token_from_email(email)})
    org_id = h.find_one("users", {"email": email})["organization_id"]
    h.update("organizations", {"_id": org_id},
             {"$set": {"verification.status": "approved", "verification.decided_at": datetime.now(UTC)}})
    assert b.login(email).status_code == 200
    return b, org_id


def _assert_no_internal(payload):
    text = json.dumps(payload)
    for marker in INTERNAL_MARKERS:
        assert marker not in text, f"leaked {marker!r}"


# ---------------------------------------------------------------- access control

PORTAL_PATHS = ["/api/portal/dashboard", "/api/portal/products", "/api/portal/catalogue/facets", "/api/portal/notifications"]


@pytest.mark.parametrize("path", PORTAL_PATHS)
def test_public_visitor_gets_401(browser, h, path):
    assert browser().get(path).status_code == 401


def test_detail_routes_need_sign_in(browser, h, catalogue):
    b = browser()
    assert b.get(f"/api/portal/products/{catalogue['p_both']}").status_code == 401
    assert b.get(f"/api/portal/batches/{catalogue['b_ok']}").status_code == 401


@pytest.mark.parametrize("status", ["pending", "info_requested", "rejected", "suspended"])
def test_unapproved_buyers_are_refused(browser, h, catalogue, status):
    b = browser()
    org = registered_buyer(b, h, f"{status}@example.com")
    h.update("organizations", {"_id": ObjectId(org)}, {"$set": {"verification.status": status}})
    for path in [*PORTAL_PATHS, f"/api/portal/products/{catalogue['p_both']}", f"/api/portal/batches/{catalogue['b_ok']}"]:
        r = b.get(path)
        assert r.status_code == 403 and r.json()["error"]["code"] == "buyer_not_approved", path


def test_registered_buyer_role_has_portal_access(browser, h, catalogue):
    b, _ = approved_buyer(browser, h, "member@example.com")
    h.update("users", {"email": "member@example.com"}, {"$set": {"role": "buyer"}})
    assert b.get("/api/portal/products").status_code == 200
    assert b.get("/api/portal/dashboard").status_code == 200


@pytest.mark.parametrize(("role", "catalogue_code", "dashboard_code"), [
    ("finance_admin", 403, 403), ("compliance_admin", 403, 403), ("sales_admin", 200, 403), ("inventory_admin", 200, 403),
])
def test_staff_access(browser, h, catalogue, role, catalogue_code, dashboard_code):
    s = browser()
    s.login(h.create_staff(role))
    assert s.get("/api/portal/products").status_code == catalogue_code
    r = s.get("/api/portal/dashboard")
    assert r.status_code == dashboard_code
    if catalogue_code == 200:
        assert r.json()["error"]["code"] == "buyer_only"


# ---------------------------------------------------------------- catalogue listing and filters


def test_listing_hides_inactive_products_and_paginates(browser, h, catalogue):
    b, _ = approved_buyer(browser, h, "list@example.com")
    data = b.get("/api/portal/products").json()
    assert [p["name"] for p in data["items"]] == ["Alphacillin", "Betamol", "Cardiozol"]
    assert data["total"] == 3 and data["your_market"] == "Nepal"
    page2 = b.get("/api/portal/products?page_size=2&page=2").json()
    assert [p["name"] for p in page2["items"]] == ["Cardiozol"] and page2["pages"] == 2
    assert b.get("/api/portal/products?page=9").json()["items"] == []
    _assert_no_internal(data)


@pytest.mark.parametrize(("query", "expected"), [
    ("q=alpha", ["Alphacillin"]),
    ("q=GENERIC", ["Alphacillin", "Betamol", "Cardiozol"]),
    ("q=.*", []),
    ("category=specialized", ["Cardiozol"]),
    ("therapeutic_category=Cardiovascular", ["Cardiozol"]),
    ("dosage_form=Tablet", ["Betamol", "Cardiozol"]),
    ("strength=500 mg", ["Alphacillin"]),
    ("country=Kenya", ["Alphacillin", "Cardiozol"]),
    ("country=Nepal&dosage_form=Tablet", ["Betamol"]),
    ("available=true", ["Alphacillin", "Betamol"]),
])
def test_filters(browser, h, catalogue, query, expected):
    b, _ = approved_buyer(browser, h, "filter@example.com")
    r = b.get(f"/api/portal/products?{query}")
    assert r.status_code == 200
    assert [p["name"] for p in r.json()["items"]] == expected


def test_unknown_managed_vocabulary_values_find_nothing(browser, h, catalogue):
    # Dosage forms and therapeutic categories are a managed list (catalogue_terms), so an unknown value is not an error.
    b, _ = approved_buyer(browser, h, "terms@example.com")
    assert b.get("/api/portal/products?dosage_form=Syrup").json()["total"] == 0
    assert b.get("/api/portal/products?dosage_form=" + "x" * 81).status_code == 422


@pytest.mark.parametrize("query", ["country=Mars", "category=all", "page_size=1000", "page=0", "q=" + "x" * 81])
def test_invalid_filters_are_rejected_with_a_structured_error(browser, h, catalogue, query):
    b, _ = approved_buyer(browser, h, "invalid@example.com")
    r = b.get(f"/api/portal/products?{query}")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error" and r.json()["error"]["fields"]


def test_manufacturer_names_follow_disclosure(browser, h, catalogue):
    b, _ = approved_buyer(browser, h, "mfr@example.com")
    items = {p["name"]: p for p in b.get("/api/portal/products").json()["items"]}
    assert items["Alphacillin"]["manufacturer"]["name"] == "Open Labs"
    assert items["Betamol"]["manufacturer"] is None  # disclosed on request only
    facets = b.get("/api/portal/catalogue/facets").json()
    assert [m["name"] for m in facets["manufacturers"]] == ["Open Labs"]
    hidden = b.get(f"/api/portal/products?manufacturer={catalogue['mfr_hidden']}").json()
    assert hidden["total"] == 0 and hidden["items"] == []
    shown = b.get(f"/api/portal/products?manufacturer={catalogue['mfr_open']}").json()
    assert [p["name"] for p in shown["items"]] == ["Alphacillin", "Cardiozol"]
    assert b.get("/api/portal/products?manufacturer=not-an-id").json()["total"] == 0

    sales = browser()
    sales.login(h.create_staff("sales_admin"))
    staff_items = {p["name"]: p for p in sales.get("/api/portal/products").json()["items"]}
    assert staff_items["Betamol"]["manufacturer"]["name"] == "Quiet Pharma"


def test_facets_list_only_values_in_use(browser, h, catalogue):
    b, _ = approved_buyer(browser, h, "facets@example.com")
    f = b.get("/api/portal/catalogue/facets").json()
    assert f["dosage_forms"] == ["Tablet", "Capsule"]  # the inactive injection is not offered
    assert f["strengths"] == ["5 mg", "250 mg", "500 mg"]
    assert f["countries"] == ["Nepal", "Kenya"] and f["your_market"] == "Nepal"


# ---------------------------------------------------------------- product and batch visibility


def test_product_detail_shows_only_sellable_batches_for_the_buyers_market(browser, h, catalogue):
    nepal, _ = approved_buyer(browser, h, "np@example.com", "Nepal")
    kenya, _ = approved_buyer(browser, h, "ke@example.com", "Kenya")

    np_product = nepal.get(f"/api/portal/products/{catalogue['p_both']}").json()["product"]
    assert np_product["batch_access"] == "granted"
    assert [b["batch_number"] for b in np_product["batches"]] == ["AB-001"]  # no expired/quarantine/depleted/Kenya-only
    assert np_product["batches"][0]["quantity_available"] == 100
    _assert_no_internal(np_product)

    ke_product = kenya.get(f"/api/portal/products/{catalogue['p_both']}").json()["product"]
    assert sorted(b["batch_number"] for b in ke_product["batches"]) == ["AB-001", "AB-005"]


def test_ineligible_market_sees_product_but_no_batches(browser, h, catalogue):
    nepal, _ = approved_buyer(browser, h, "np2@example.com", "Nepal")
    product = nepal.get(f"/api/portal/products/{catalogue['p_kenya']}").json()["product"]
    assert product["batch_access"] == "not_eligible" and product["batches"] == []
    assert product["eligible_for_you"] is False and product["batches_available"] is False
    assert nepal.get(f"/api/portal/batches/{catalogue['b_kenya']}").status_code == 404


def test_other_country_buyers_see_no_batches(browser, h, catalogue):
    other, _ = approved_buyer(browser, h, "ug@example.com", "Other")
    product = other.get(f"/api/portal/products/{catalogue['p_both']}").json()["product"]
    assert product["batches"] == [] and product["batch_access"] == "not_eligible"
    assert other.get(f"/api/portal/batches/{catalogue['b_ok']}").status_code == 404


def test_batch_detail_is_authorized_and_free_of_internal_data(browser, h, catalogue):
    nepal, _ = approved_buyer(browser, h, "batch@example.com", "Nepal")
    r = nepal.get(f"/api/portal/batches/{catalogue['b_ok']}")
    assert r.status_code == 200
    batch = r.json()["batch"]
    assert batch["batch_number"] == "AB-001" and batch["quantity_available"] == 100
    assert batch["product"]["name"] == "Alphacillin" and batch["shelf_life_remaining_days"] == 400
    assert set(batch) == {
        "id", "batch_number", "manufacturing_date", "expiry_date", "quantity_available", "unit", "shelf_life_remaining_days",
        "storage_conditions", "packaging", "documents", "is_demo", "product", "checked_at",
    }
    _assert_no_internal(r.json())


@pytest.mark.parametrize("key", ["b_expired", "b_quarantine", "b_depleted", "b_kenya_only"])
def test_unsellable_batches_are_not_found(browser, h, catalogue, key):
    nepal, _ = approved_buyer(browser, h, f"{key.replace('_', '-')}@example.com", "Nepal")
    r = nepal.get(f"/api/portal/batches/{catalogue[key]}")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"


def test_unknown_ids_are_not_found(browser, h, catalogue):
    b, _ = approved_buyer(browser, h, "ids@example.com")
    for path in ["/api/portal/products/xyz", f"/api/portal/products/{ObjectId()}", f"/api/portal/products/{catalogue['p_inactive']}",
                 "/api/portal/batches/xyz", f"/api/portal/batches/{ObjectId()}"]:
        assert b.get(path).status_code == 404, path


def test_portal_responses_are_not_cached(browser, h, catalogue):
    b, _ = approved_buyer(browser, h, "cache@example.com")
    assert b.get("/api/portal/products").headers["cache-control"] == "no-store"


# ---------------------------------------------------------------- dashboard and notifications


def test_dashboard_reads_only_the_buyers_own_records(browser, h, catalogue):
    b, org = approved_buyer(browser, h, "dash@example.com", "Nepal")
    other = ObjectId()
    now = datetime.now(UTC)

    def add(collection, owner, reference, status, **extra):
        h.run(h.db[collection].insert_one, {"organization_id": owner, "reference": reference, "status": status,
                                            "created_at": now, "updated_at": now, **extra})

    item = {"product_id": catalogue["p_both"], "product": {"name": "Alphacillin", "generic_name": "Alphacillin generic",
            "strength": "500 mg", "dosage_form": "Capsule"}, "quantity": 10, "unit": "cartons", "packaging": "Blister of 10"}
    user = h.find_one("users", {"email": "dash@example.com"})["_id"]

    def rfq(owner, reference, status, **extra):
        add("rfqs", owner, reference, status, created_by=user, destination_country="Nepal", delivery_location="Kathmandu",
            items=[item], item_count=1, messages=[], internal_notes=[], history=[], **extra)
        return h.find_one("rfqs", {"reference": reference})["_id"]

    def quotation(owner, reference, status, rfq_id, *, published):
        content = {"lines": [{**item, "unit_price": None, "line_total": None}], "charges": [], "subtotal": Decimal128("0.00"),
                   "charges_total": Decimal128("0.00"), "total": Decimal128("0.00"), "validity_days": 30, "terms": ""}
        buyer = {"legal_name": "Dash", "country": "Nepal", "address": "Kathmandu", "registration_number": "REG-1"}
        add("quotations", owner, reference, status, rfq_id=rfq_id, revision=1, version=1, currency="USD", content=content,
            buyer=buyer, messages=[], history=[], prepared_by=user, valid_until=_day(10) if published else None,
            published={"revision": 1, "content": content, "buyer": buyer, "sent_at": now, "valid_until": _day(10)} if published else None)

    quotation(org, "QT-1", "sent", rfq(org, "RFQ-1", "submitted", submitted_at=now), published=True)
    quotation(org, "QT-0", "draft", rfq(org, "RFQ-2", "closed"), published=False)  # never shown to the buyer
    quotation(other, "QT-9", "sent", rfq(other, "RFQ-9", "submitted"), published=True)
    def order(reference, status):
        line = {**item, "unit_price": Decimal128("1.00"), "line_total": Decimal128("10.00"), "allocations": []}
        buyer = {"legal_name": "Dash", "country": "Nepal", "address": "Kathmandu", "registration_number": "REG-1"}
        add("orders", org, reference, status, quotation_id=ObjectId(), rfq_id=ObjectId(), currency="USD", buyer=buyer, lines=[line],
            charges=[], subtotal=Decimal128("10.00"), charges_total=Decimal128("0.00"), total=Decimal128("10.00"),
            destination_country="Nepal", approvals={}, history=[], created_by=user, version=1)
        return h.find_one("orders", {"reference": reference})["_id"]

    so1 = order("SO-1", "in_fulfilment")
    order("SO-2", "delivered")
    add("shipments", org, "SH-1", "in_transit", order_id=so1, destination={"country": "Nepal"}, lines=[], events=[], created_by=user,
        version=1, last_event={"description": "Departed origin port", "location": "Mundra", "at": now}, eta=_day(12))

    d = b.get("/api/portal/dashboard").json()
    assert [r["reference"] for r in d["pending_rfqs"]] == ["RFQ-1"]
    assert [q["reference"] for q in d["recent_quotations"]] == ["QT-1"]
    assert [o["reference"] for o in d["active_orders"]] == ["SO-1"]
    assert d["shipment_updates"][0]["last_event"]["location"] == "Mundra"
    assert d["counts"] == {"pending_rfqs": 1, "open_quotations": 1, "active_orders": 1, "shipments_in_progress": 1,
                           "unread_notifications": 0, "eligible_products": 2, "products_with_batches": 2}
    assert d["organization"]["market"] == "Nepal"
    assert "RFQ-9" not in json.dumps(d) and "QT-9" not in json.dumps(d) and "QT-0" not in json.dumps(d)


def test_empty_dashboard_has_zero_counts(browser, h):
    b, _ = approved_buyer(browser, h, "empty@example.com")
    d = b.get("/api/portal/dashboard").json()
    assert all(v == 0 for v in d["counts"].values())
    assert d["pending_rfqs"] == d["recent_quotations"] == d["active_orders"] == d["shipment_updates"] == []


def test_verification_decisions_create_notifications(browser, h, catalogue):
    buyer = browser()
    org = registered_buyer(buyer, h, "notify@example.com")
    c = browser()
    c.login(h.create_staff("compliance_admin"))
    c.post(f"/api/admin/buyers/{org}/decision", json={"action": "request_info", "note": "Please add the import licence."})
    c.post(f"/api/admin/buyers/{org}/decision", json={"action": "approve"})

    data = buyer.get("/api/portal/notifications").json()
    assert data["unread"] == 2 and [n["kind"] for n in data["items"]] == ["buyer.approved", "buyer.info_requested"]
    first = data["items"][0]["id"]
    assert buyer.post(f"/api/portal/notifications/{first}/read").json()["notification"]["read"] is True
    assert buyer.get("/api/portal/notifications?unread_only=true").json()["total"] == 1
    assert buyer.post("/api/portal/notifications/read-all").json()["updated"] == 1
    assert buyer.get("/api/portal/dashboard").json()["counts"]["unread_notifications"] == 0

    stranger, _ = approved_buyer(browser, h, "stranger@example.com")
    assert stranger.post(f"/api/portal/notifications/{first}/read").status_code == 404  # not theirs


# ---------------------------------------------------------------- data integrity


def test_batch_validator_rejects_expiry_before_manufacture(h, catalogue):
    from pymongo.errors import WriteError

    doc = h.find_one("batches", {"_id": catalogue["b_ok"]})
    doc.pop("_id")
    doc.update(batch_number="BAD-001", manufacturing_date=_day(10), expiry_date=_day(5))
    with pytest.raises(WriteError):
        h.run(h.db.batches.insert_one, doc)


def test_demo_seed_is_idempotent_and_blocked_in_production(h):
    from app.demo_seed import seed_demo_catalogue

    first = h.run(seed_demo_catalogue, h.db, environment="test")
    second = h.run(seed_demo_catalogue, h.db, environment="test")
    assert first == second and h.count("products", {"is_demo": True}) == first["products"] == 12
    with pytest.raises(RuntimeError):
        h.run(seed_demo_catalogue, h.db, environment="production")
