"""RFQs and quotations: creation, validation, review, pricing, approval, buyer response, expiry and authorization."""

import io
import json
from datetime import UTC, datetime, timedelta

import pytest
from bson import Decimal128, ObjectId

from .conftest import PDF, PNG, register
from .test_portal import _assert_no_internal, approved_buyer, catalogue  # noqa: F401  (fixture)

YEAR = datetime.now(UTC).year
COST_MARKERS = ["purchase_cost", "reference_cost", "SECRET-COST", "SECRET-AGREEMENT", "agreement", "allocation"]


def _assert_no_costs(payload):
    """Staff views may hold internal notes, but never purchase costs, supplier agreements or other buyers' allocations."""
    text = json.dumps(payload)
    for marker in COST_MARKERS:
        assert marker not in text, f"leaked {marker!r}"


def rfq_payload(c, **overrides):
    payload = {
        "items": [{"product_id": str(c["p_both"]), "quantity": 10, "unit": "cartons", "packaging": "Blister of 10"}],
        "destination_country": "Nepal",
        "delivery_location": "Kathmandu, Tribhuvan International Airport",
        "preferred_incoterm": "CIP",
        "delivery_requirements": "Temperature log required for the whole route.",
        "buyer_reference": "TENDER-77",
    }
    payload.update(overrides)
    return payload


def submit(b, payload, files=None):
    files = files or []
    return b.post(
        "/api/portal/rfqs",
        data={"payload": json.dumps(payload), "document_types": [t for *_, t in files]},
        files=[("documents", (n, io.BytesIO(d), "application/octet-stream")) for n, d, _ in files] or None,
    )


def staff(browser, h, role):
    s = browser()
    assert s.login(h.create_staff(role)).status_code == 200
    return s


@pytest.fixture
def setup(browser, h, catalogue):  # noqa: F811
    buyer, org = approved_buyer(browser, h, "rfq.buyer@example.com", "Nepal")
    h.grant_eligibility(list(catalogue.values()))  # compliance itself is covered in test_compliance.py
    return {"buyer": buyer, "org": org, "c": catalogue, "sales": staff(browser, h, "sales_admin"),
            "finance": staff(browser, h, "finance_admin")}


def sales_id(h):
    return str(h.find_one("users", {"role": "sales_admin"})["_id"])


def approved_rfq(s, h):
    r = submit(s["buyer"], rfq_payload(s["c"]))
    assert r.status_code == 201, r.text
    rfq = r.json()["rfq"]
    assert s["sales"].post(f"/api/admin/rfqs/{rfq['id']}/decision", json={"action": "approve"}).status_code == 200
    return rfq


def priced(q, price="12.3456", charges=None, **overrides):
    body = {
        "version": q["version"], "currency": "USD",
        "lines": [{"product_id": line["product_id"], "quantity": line["quantity"], "unit": line["unit"], "packaging": line["packaging"],
                   "unit_price": price} for line in q["content"]["lines"]],
        "charges": charges if charges is not None else [{"label": "Freight and insurance", "amount": "250.00"}],
        "incoterm": "CIP", "incoterm_place": "Kathmandu",
        "delivery_estimate": "4 to 6 weeks after order confirmation", "validity_days": 30, "terms": q["content"]["terms"],
    }
    body.update(overrides)
    return body


def sent_quotation(s, h):
    """RFQ approved, quotation drafted and priced by sales, approved and sent by finance."""
    rfq = approved_rfq(s, h)
    q = s["sales"].post(f"/api/admin/rfqs/{rfq['id']}/quotation").json()["quotation"]
    q = s["sales"].put(f"/api/admin/quotations/{q['id']}", json=priced(q)).json()["quotation"]
    q = s["sales"].post(f"/api/admin/quotations/{q['id']}/submit", json={"version": q["version"]}).json()["quotation"]
    r = s["finance"].post(f"/api/admin/quotations/{q['id']}/approve", json={"note": "Margin checked."})
    assert r.status_code == 200, r.text
    return rfq, r.json()["quotation"]


# ---------------------------------------------------------------- RFQ creation


def test_rfq_form_offers_only_products_eligible_for_the_destination(setup):
    b, c = setup["buyer"], setup["c"]
    nepal = b.get("/api/portal/rfq-form").json()
    assert nepal["destination"] == "Nepal" and nepal["your_market"] == "Nepal"
    assert {p["id"] for p in nepal["products"]} == {str(c["p_both"]), str(c["p_nepal"])}
    both = next(p for p in nepal["products"] if p["id"] == str(c["p_both"]))
    assert both["packaging_options"] == ["Blister of 10"] and both["default_unit"] == "cartons" and both["batches_available"]
    kenya = b.get("/api/portal/rfq-form?destination=Kenya").json()
    assert {p["id"] for p in kenya["products"]} == {str(c["p_both"]), str(c["p_kenya"])}
    _assert_no_internal(nepal)
    assert b.get("/api/portal/rfq-form?destination=Mars").status_code == 422


def test_buyer_submits_an_rfq_with_documents(setup, h):
    b, c = setup["buyer"], setup["c"]
    r = submit(b, rfq_payload(c), files=[("tender.pdf", PDF, "tender_document"), ("permit.png", PNG, "import_permit")])
    assert r.status_code == 201, r.text
    rfq = r.json()["rfq"]
    assert rfq["reference"] == f"RFQ-{YEAR}-00001"
    assert rfq["status"] == "submitted" and rfq["response_status"] == "awaiting_review"
    assert rfq["items"][0]["product"]["name"] == "Alphacillin" and rfq["items"][0]["quantity"] == 10
    assert [d["document_type"] for d in rfq["documents"]] == ["tender_document", "import_permit"]
    assert rfq["allowed_actions"] == ["cancel"]
    # Documents download for the owner only.
    doc = rfq["documents"][0]["id"]
    assert b.get(f"/api/portal/rfqs/{rfq['id']}/documents/{doc}").content == PDF
    # Sales is notified in-app; the buyer gets a confirmation email; the action is audited.
    sales_notes = setup["sales"].get("/api/admin/notifications").json()
    assert sales_notes["items"][0]["kind"] == "rfq.submitted" and sales_notes["items"][0]["link"] == f"/admin/rfqs/{rfq['id']}"
    assert "RFQ-" in h.last_email("rfq.buyer@example.com")["subject"]
    assert h.count("audit_logs", {"action": "rfq.submitted"}) == 1
    # References are sequential.
    assert submit(b, rfq_payload(c)).json()["rfq"]["reference"] == f"RFQ-{YEAR}-00002"
    listed = b.get("/api/portal/rfqs").json()
    assert listed["total"] == 2 and listed["items"][0]["items"][0] == {"name": "Alphacillin", "strength": "500 mg", "quantity": 10, "unit": "cartons"}


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"items": []}, "items"),
        ({"items": [{"product_id": "x", "quantity": 1, "unit": "cartons", "packaging": "Box"}]}, "items.0.product_id"),
        ({"items": [{"product_id": "P_BOTH", "quantity": 0, "unit": "cartons", "packaging": "Blister of 10"}]}, "items.0.quantity"),
        ({"items": [{"product_id": "P_BOTH", "quantity": 1.5, "unit": "cartons", "packaging": "Blister of 10"}]}, "items.0.quantity"),
        ({"items": [{"product_id": "P_BOTH", "quantity": 5, "unit": "pallets", "packaging": "Blister of 10"}]}, "items.0.unit"),
        ({"destination_country": "Mars"}, "destination_country"),
        ({"delivery_location": ""}, "delivery_location"),
        ({"required_by": (datetime.now(UTC) + timedelta(days=2)).date().isoformat()}, "required_by"),
        ({"preferred_incoterm": "XYZ"}, "preferred_incoterm"),
        ({"unexpected": True}, "unexpected"),
    ],
)
def test_rfq_input_is_validated(setup, overrides, field):
    c = setup["c"]
    for item in overrides.get("items", []):
        if item["product_id"] == "P_BOTH":
            item["product_id"] = str(c["p_both"])
    r = submit(setup["buyer"], rfq_payload(c, **overrides))
    assert r.status_code == 422, r.text
    assert any(k.startswith(field) for k in r.json()["error"]["fields"]), r.json()


def test_rfq_products_must_be_active_unique_and_eligible(setup):
    b, c = setup["buyer"], setup["c"]
    line = {"quantity": 5, "unit": "cartons", "packaging": "Blister of 10"}
    dup = submit(b, rfq_payload(c, items=[{"product_id": str(c["p_both"]), **line}, {"product_id": str(c["p_both"]), **line}]))
    assert dup.status_code == 422
    kenya_only = submit(b, rfq_payload(c, items=[{"product_id": str(c["p_kenya"]), **line}]))
    assert kenya_only.status_code == 422 and "not offered for Nepal" in kenya_only.json()["error"]["fields"]["items.0.product_id"]
    inactive = submit(b, rfq_payload(c, items=[{"product_id": str(c["p_inactive"]), **line}]))
    assert inactive.json()["error"]["fields"]["items.0.product_id"] == "This product is not available."
    unknown = submit(b, rfq_payload(c, items=[{"product_id": str(ObjectId()), **line}]))
    assert unknown.status_code == 422


def test_rfq_documents_are_validated_before_anything_is_saved(setup, h):
    b, c = setup["buyer"], setup["c"]
    assert submit(b, rfq_payload(c), files=[("notes.txt", b"plain text", "other")]).status_code == 415
    assert submit(b, rfq_payload(c), files=[("tender.pdf", PDF, "passport")]).status_code == 422
    assert h.count("rfqs") == 0 and h.count("rfq_documents.files") == 0


# ---------------------------------------------------------------- authorization


def test_only_approved_buyers_reach_rfqs_and_never_another_company(browser, h, setup):
    b, c = setup["buyer"], setup["c"]
    rfq = submit(b, rfq_payload(c), files=[("tender.pdf", PDF, "tender_document")]).json()["rfq"]
    doc = rfq["documents"][0]["id"]

    assert browser().get("/api/portal/rfqs").status_code == 401
    pending = browser()
    register(pending, "pending@example.com")
    pending.post("/api/auth/verify-email", json={"token": h.token_from_email("pending@example.com")})
    pending.login("pending@example.com")
    r = submit(pending, rfq_payload(c))
    assert r.status_code == 403 and r.json()["error"]["code"] == "buyer_not_approved"

    other, _ = approved_buyer(browser, h, "other.buyer@example.com", "Nepal")
    assert other.get(f"/api/portal/rfqs/{rfq['id']}").status_code == 404
    assert other.get(f"/api/portal/rfqs/{rfq['id']}/documents/{doc}").status_code == 404
    assert other.post(f"/api/portal/rfqs/{rfq['id']}/cancel", json={}).status_code == 404
    assert other.get("/api/portal/rfqs").json()["total"] == 0

    # Staff use the admin area, not the buyer endpoints; buyers never reach the admin area.
    assert setup["sales"].get("/api/portal/rfqs").json()["error"]["code"] == "buyer_only"
    for path in ["/api/admin/rfqs", f"/api/admin/rfqs/{rfq['id']}", "/api/admin/quotations", "/api/admin/notifications"]:
        assert b.get(path).status_code == 403, path


def test_staff_permissions_for_rfqs(browser, h, setup):
    rfq = submit(setup["buyer"], rfq_payload(setup["c"])).json()["rfq"]
    rid = rfq["id"]
    compliance = staff(browser, h, "compliance_admin")
    assert compliance.get("/api/admin/rfqs").status_code == 403  # verification only

    inventory = staff(browser, h, "inventory_admin")
    detail = inventory.get(f"/api/admin/rfqs/{rid}").json()["rfq"]
    assert detail["allowed_actions"] == ["note"] and detail["assignable_staff"] == []
    assert "registration_number" not in detail["buyer"]  # inventory does not need the buyer's file
    assert inventory.post(f"/api/admin/rfqs/{rid}/notes", json={"body": "Stock confirmed with the warehouse."}).status_code == 201
    assert inventory.post(f"/api/admin/rfqs/{rid}/decision", json={"action": "approve"}).status_code == 403
    assert inventory.post(f"/api/admin/rfqs/{rid}/assign", json={"user_id": sales_id(h)}).status_code == 403

    finance = setup["finance"]
    assert finance.get(f"/api/admin/rfqs/{rid}").status_code == 200
    assert finance.post(f"/api/admin/rfqs/{rid}/quotation").status_code == 403

    # Only sales staff can be assigned.
    compliance_id = str(h.find_one("users", {"role": "compliance_admin"})["_id"])
    r = setup["sales"].post(f"/api/admin/rfqs/{rid}/assign", json={"user_id": compliance_id})
    assert r.status_code == 422


# ---------------------------------------------------------------- admin review


def test_admin_reviews_assigns_requests_information_and_approves(browser, h, setup):
    b, sales, c = setup["buyer"], setup["sales"], setup["c"]
    rid = submit(b, rfq_payload(c)).json()["rfq"]["id"]

    listing = sales.get("/api/admin/rfqs?status=submitted").json()
    assert listing["total"] == 1 and listing["unassigned_open"] == 1
    assert listing["items"][0]["buyer"]["legal_name"] == "Himalayan Health Imports Pvt. Ltd."

    detail = sales.get(f"/api/admin/rfqs/{rid}").json()["rfq"]
    checks = detail["checks"]
    assert checks["country"] == {"destination": "Nepal", "buyer_country": "Nepal", "destination_is_export_market": True,
                                 "matches_buyer_country": True}
    assert checks["buyer"]["approved"] and checks["all_products_eligible"] and checks["all_in_stock"]
    inv = checks["items"][0]["inventory"]
    # Only sellable batches for Nepal: AB-001 (100). Expired, quarantined, empty and Kenya-only batches are excluded.
    assert inv["available_same_unit"] == 100 and [x["batch_number"] for x in inv["batches"]] == ["AB-001"]
    assert detail["buyer"]["registration_number"] == "REG-12345" and detail["buyer"]["requested_by"]["email"] == "rfq.buyer@example.com"
    assert {"assign", "start_review", "approve", "request_info", "reject"} <= set(detail["allowed_actions"])
    _assert_no_costs(detail)

    r = sales.post(f"/api/admin/rfqs/{rid}/assign", json={"user_id": sales_id(h)})
    assert r.json()["rfq"]["status"] == "under_review" and r.json()["rfq"]["assigned_to"]["full_name"] == "Test sales_admin"
    sales.post(f"/api/admin/rfqs/{rid}/notes", json={"body": "Check the cold-chain requirement with logistics."})
    assert sales.post(f"/api/admin/rfqs/{rid}/decision", json={"action": "request_info"}).status_code == 422  # message required
    r = sales.post(f"/api/admin/rfqs/{rid}/decision",
                   json={"action": "request_info", "note": "Please upload the import permit for this tender."})
    assert r.json()["rfq"]["status"] == "info_requested"

    mine = b.get(f"/api/portal/rfqs/{rid}").json()["rfq"]
    assert mine["response_status"] == "information_requested" and "respond" in mine["allowed_actions"]
    assert mine["messages"] == [{"side": "staff", "body": "Please upload the import permit for this tender.", "at": mine["messages"][0]["at"]}]
    assert "cold-chain" not in json.dumps(mine) and "internal_notes" not in mine and "assigned_to" not in mine
    assert b.get("/api/portal/notifications").json()["items"][0]["kind"] == "rfq.info_requested"

    r = b.post(f"/api/portal/rfqs/{rid}/respond", data={"message": "The import permit is attached.", "document_types": ["import_permit"]},
               files=[("documents", ("permit.pdf", io.BytesIO(PDF), "application/pdf"))])
    assert r.status_code == 200, r.text
    assert r.json()["rfq"]["status"] == "under_review" and len(r.json()["rfq"]["documents"]) == 1
    assert b.post(f"/api/portal/rfqs/{rid}/respond", data={"message": "Sending this twice."}).status_code == 409
    assert sales.get("/api/admin/notifications").json()["items"][0]["kind"] == "rfq.buyer_responded"

    r = sales.post(f"/api/admin/rfqs/{rid}/decision", json={"action": "approve"})
    assert r.json()["rfq"]["status"] == "approved" and "create_quotation" in r.json()["rfq"]["allowed_actions"]
    assert b.get(f"/api/portal/rfqs/{rid}").json()["rfq"]["response_status"] == "preparing_quotation"
    actions = [a["action"] for a in h.run(lambda: h.db.audit_logs.find({"target.type": "rfq"}).sort("created_at", 1).to_list())]
    assert actions == ["rfq.submitted", "rfq.assigned", "rfq.note_added", "rfq.info_requested", "rfq.buyer_responded", "rfq.approved"]


def test_approval_rechecks_eligibility_and_rejection_needs_a_reason(setup, h):
    b, sales, c = setup["buyer"], setup["sales"], setup["c"]
    rid = submit(b, rfq_payload(c)).json()["rfq"]["id"]
    h.update("products", {"_id": c["p_both"]}, {"$set": {"eligible_countries": ["Kenya"]}})  # changed after submission
    detail = sales.get(f"/api/admin/rfqs/{rid}").json()["rfq"]
    assert detail["checks"]["items"][0]["eligible_for_destination"] is False
    r = sales.post(f"/api/admin/rfqs/{rid}/decision", json={"action": "approve"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_eligible"
    r = sales.post(f"/api/admin/rfqs/{rid}/decision", json={"action": "reject", "note": "This product is no longer offered for Nepal."})
    assert r.json()["rfq"]["status"] == "rejected"
    assert b.get(f"/api/portal/rfqs/{rid}").json()["rfq"]["response_status"] == "rejected"
    assert b.post(f"/api/portal/rfqs/{rid}/cancel", json={}).status_code == 409


def test_buyer_cancels_an_open_rfq(setup):
    b = setup["buyer"]
    rid = submit(b, rfq_payload(setup["c"])).json()["rfq"]["id"]
    r = b.post(f"/api/portal/rfqs/{rid}/cancel", json={"note": "Tender withdrawn."})
    assert r.json()["rfq"]["status"] == "cancelled" and r.json()["rfq"]["allowed_actions"] == []
    assert setup["sales"].post(f"/api/admin/rfqs/{rid}/decision", json={"action": "approve"}).status_code == 409


# ---------------------------------------------------------------- quotations


def test_full_quotation_lifecycle_with_pricing_approval_and_acceptance(setup, h):
    b, sales, finance = setup["buyer"], setup["sales"], setup["finance"]
    rfq = approved_rfq(setup, h)
    q = sales.post(f"/api/admin/rfqs/{rfq['id']}/quotation").json()["quotation"]
    assert q["reference"] == f"QT-{YEAR}-00001" and q["status"] == "draft" and q["revision"] == 1
    assert q["content"]["lines"][0]["unit_price"] is None and q["content"]["incoterm"] == "CIP"
    assert q["problems"]["lines.0.unit_price"] and q["buyer"]["legal_name"] == "Himalayan Health Imports Pvt. Ltd."
    assert [o["batch_number"] for o in q["batch_options"][str(setup["c"]["p_both"])]] == ["AB-001"]
    assert sales.post(f"/api/admin/rfqs/{rfq['id']}/quotation").status_code == 409  # one quotation per RFQ

    # Drafts are invisible to the buyer.
    assert b.get("/api/portal/quotations").json()["total"] == 0
    assert b.get(f"/api/portal/quotations/{q['id']}").status_code == 404
    assert b.get("/api/portal/dashboard").json()["recent_quotations"] == []

    # Incomplete drafts cannot be submitted.
    r = sales.post(f"/api/admin/quotations/{q['id']}/submit", json={"version": q["version"]})
    assert r.status_code == 422 and "lines.0.unit_price" in r.json()["error"]["fields"]

    body = priced(q, price="12.3456", charges=[{"label": "Freight and insurance", "amount": "250.00"},
                                                {"label": "Documentation", "amount": "0.10"}])
    body["lines"][0]["batch_id"] = str(setup["c"]["b_ok"])
    q = sales.put(f"/api/admin/quotations/{q['id']}", json=body).json()["quotation"]
    content = q["content"]
    assert content["lines"][0]["unit_price"] == "12.3456" and content["lines"][0]["line_total"] == "123.46"
    assert content["lines"][0]["batch_number"] == "AB-001"
    assert (content["subtotal"], content["charges_total"], content["total"]) == ("123.46", "250.10", "373.56")
    assert q["problems"] == {}
    stored = h.find_one("quotations", {"_id": ObjectId(q["id"])})
    assert isinstance(stored["content"]["total"], Decimal128) and str(stored["content"]["total"]) == "373.56"
    # Someone else's stale copy cannot overwrite it.
    assert sales.put(f"/api/admin/quotations/{q['id']}", json={**body, "version": 1}).json()["error"]["code"] == "stale_version"

    q = sales.post(f"/api/admin/quotations/{q['id']}/submit", json={"version": q["version"]}).json()["quotation"]
    assert q["status"] == "pending_approval"
    assert sales.post(f"/api/admin/quotations/{q['id']}/approve", json={}).status_code == 403  # sales cannot approve
    assert sales.put(f"/api/admin/quotations/{q['id']}", json={**body, "version": q["version"]}).status_code == 409
    assert finance.get("/api/admin/notifications").json()["items"][0]["kind"] == "quotation.submitted"

    q = finance.post(f"/api/admin/quotations/{q['id']}/approve", json={"note": "Margin checked."}).json()["quotation"]
    assert q["status"] == "sent" and q["approved_by"] == "Test finance_admin" and q["published"]["revision"] == 1
    expected_valid = (datetime.now(UTC) + timedelta(days=30)).date().isoformat()
    assert q["valid_until"].startswith(expected_valid)
    assert b.get(f"/api/portal/rfqs/{rfq['id']}").json()["rfq"]["response_status"] == "quotation_sent"
    note = b.get("/api/portal/notifications").json()["items"][0]
    assert note["kind"] == "quotation.sent" and note["link"] == f"/portal/quotations/{q['id']}"
    assert "is ready" in h.last_email("rfq.buyer@example.com")["subject"]

    # The buyer opens it: viewed. Their copy has no internal fields.
    mine = b.get(f"/api/portal/quotations/{q['id']}").json()["quotation"]
    assert mine["status"] == "viewed" and mine["allowed_actions"] == ["accept", "reject", "negotiate"]
    assert mine["content"]["total"] == "373.56" and mine["content"]["lines"][0]["batch_number"] == "AB-001"
    text = json.dumps(mine)
    for leaked in ["Margin checked", "approval_note", "prepared_by", "approved_by", "batch_id", "version", "finance_admin", "sales_admin"]:
        assert leaked not in text, leaked
    _assert_no_internal(mine)
    assert b.get("/api/portal/quotations").json()["items"][0]["total"] == "373.56"
    assert b.get("/api/portal/dashboard").json()["counts"]["open_quotations"] == 1

    # Acceptance needs the explicit confirmation and the reviewed revision.
    assert b.post(f"/api/portal/quotations/{q['id']}/accept", json={"revision": 1}).status_code == 422
    r = b.post(f"/api/portal/quotations/{q['id']}/accept", json={"accept_terms": True, "revision": 1, "purchase_order_reference": "PO-5521"})
    assert r.status_code == 200, r.text
    assert r.json()["quotation"]["status"] == "accepted" and r.json()["quotation"]["allowed_actions"] == []
    assert r.json()["quotation"]["buyer_response"]["purchase_order_reference"] == "PO-5521"
    assert b.post(f"/api/portal/quotations/{q['id']}/accept", json={"accept_terms": True, "revision": 1}).status_code == 409
    closed = h.find_one("rfqs", {"_id": ObjectId(rfq["id"])})
    assert closed["status"] == "closed" and closed["outcome"] == "accepted"
    assert sales.get("/api/admin/notifications").json()["items"][0]["kind"] == "quotation.accepted"
    assert finance.get("/api/admin/notifications").json()["items"][0]["kind"] == "quotation.accepted"

    staff_copy = sales.get(f"/api/admin/quotations/{q['id']}").json()["quotation"]
    assert [x["status"] for x in staff_copy["history"]] == ["accepted", "viewed", "sent", "pending_approval", "draft"]
    actions = {a["action"] for a in h.run(lambda: h.db.audit_logs.find({"target.type": "quotation"}).to_list())}
    assert actions == {"quotation.created", "quotation.updated", "quotation.submitted", "quotation.approved", "quotation.sent",
                       "quotation.viewed", "quotation.accepted"}


def test_quotation_pricing_input_is_validated(setup, h):
    sales, c = setup["sales"], setup["c"]
    rfq = approved_rfq(setup, h)
    q = sales.post(f"/api/admin/rfqs/{rfq['id']}/quotation").json()["quotation"]
    qid = q["id"]

    def put(**changes):
        body = priced(q)
        line = changes.pop("line", None)
        if line:
            body["lines"][0].update(line)
        body.update(changes)
        return sales.put(f"/api/admin/quotations/{qid}", json=body)

    assert put(line={"unit_price": 1.5}).status_code == 422  # JSON float
    assert put(line={"unit_price": "1.23456"}).status_code == 422  # more than 4 decimal places
    assert put(line={"unit_price": "-2"}).status_code == 422
    assert put(charges=[{"label": "Freight", "amount": "10.005"}]).status_code == 422
    assert put(currency="EUR").status_code == 422  # only USD is enabled
    assert put(validity_days=3).status_code == 422
    assert put(incoterm="XYZ").status_code == 422
    r = put(line={"product_id": str(c["p_nepal"])})
    assert r.status_code == 422 and r.json()["error"]["fields"]["lines.0.product_id"] == "This product is not in the RFQ."
    r = put(line={"batch_id": str(c["b_quarantine"])})
    assert r.status_code == 422 and "lines.0.batch_id" in r.json()["error"]["fields"]
    r = put(line={"batch_id": str(c["b_kenya_only"])})  # restricted to another market
    assert r.status_code == 422
    assert put(line={"unit_price": "0.0450", "quantity": 1000}).json()["quotation"]["content"]["subtotal"] == "45.00"


def test_four_eyes_approval(browser, h, setup):
    rfq = approved_rfq(setup, h)
    boss = staff(browser, h, "super_admin")
    q = boss.post(f"/api/admin/rfqs/{rfq['id']}/quotation").json()["quotation"]
    q = boss.put(f"/api/admin/quotations/{q['id']}", json=priced(q)).json()["quotation"]
    q = boss.post(f"/api/admin/quotations/{q['id']}/submit", json={"version": q["version"]}).json()["quotation"]
    assert q["allowed_actions"] == [] and "another approver" in q["approval_blocked_reason"]
    r = boss.post(f"/api/admin/quotations/{q['id']}/approve", json={})
    assert r.status_code == 403 and r.json()["error"]["code"] == "four_eyes"
    assert setup["finance"].post(f"/api/admin/quotations/{q['id']}/approve", json={}).json()["quotation"]["status"] == "sent"


def test_approver_returns_a_quotation_for_changes(setup, h):
    sales, finance, b = setup["sales"], setup["finance"], setup["buyer"]
    rfq = approved_rfq(setup, h)
    q = sales.post(f"/api/admin/rfqs/{rfq['id']}/quotation").json()["quotation"]
    q = sales.put(f"/api/admin/quotations/{q['id']}", json=priced(q)).json()["quotation"]
    q = sales.post(f"/api/admin/quotations/{q['id']}/submit", json={"version": q["version"]}).json()["quotation"]
    assert finance.post(f"/api/admin/quotations/{q['id']}/return", json={"note": "short"}).status_code == 422
    q = finance.post(f"/api/admin/quotations/{q['id']}/return", json={"note": "Freight looks too low; recheck it."}).json()["quotation"]
    assert q["status"] == "draft" and q["approval_note"] == "Freight looks too low; recheck it."
    assert sales.get("/api/admin/notifications").json()["items"][0]["kind"] == "quotation.returned"
    assert b.get(f"/api/portal/quotations/{q['id']}").status_code == 404  # still never sent


def test_negotiation_revision_and_acceptance_of_the_new_revision(setup, h):
    b, sales, finance = setup["buyer"], setup["sales"], setup["finance"]
    _, q = sent_quotation(setup, h)
    qid = q["id"]
    assert b.post(f"/api/portal/quotations/{qid}/negotiate", json={"message": "short"}).status_code == 422
    r = b.post(f"/api/portal/quotations/{qid}/negotiate", json={"message": "Can you offer a better unit price for 10 cartons?"})
    assert r.json()["quotation"]["status"] == "negotiation"
    assert sales.get("/api/admin/notifications").json()["items"][0]["kind"] == "quotation.negotiation"

    staff_q = sales.get(f"/api/admin/quotations/{qid}").json()["quotation"]
    assert staff_q["messages"][0]["side"] == "buyer" and staff_q["messages"][0]["author"] == "Asha Shrestha"
    sales.post(f"/api/admin/quotations/{qid}/messages", json={"message": "We are reviewing the price and will send a revision."})
    q = sales.post(f"/api/admin/quotations/{qid}/revise", json={"version": staff_q["version"] + 1}).json()["quotation"]
    assert q["status"] == "draft" and q["revision"] == 2

    # While revision 2 is prepared the buyer still sees revision 1, without actions.
    mine = b.get(f"/api/portal/quotations/{qid}").json()["quotation"]
    assert mine["revision"] == 1 and mine["status"] == "negotiation" and mine["revision_in_progress"] is True
    assert mine["allowed_actions"] == [] and mine["content"]["total"] == "373.46"
    assert [m["side"] for m in mine["messages"]] == ["buyer", "staff"]
    r = b.post(f"/api/portal/quotations/{qid}/accept", json={"accept_terms": True, "revision": 1})
    assert r.json()["error"]["code"] == "revision_in_progress"

    q = sales.put(f"/api/admin/quotations/{qid}", json=priced(q, price="11.00")).json()["quotation"]
    assert q["content"]["total"] == "360.00" and q["published"]["content"]["total"] == "373.46"
    q = sales.post(f"/api/admin/quotations/{qid}/submit", json={"version": q["version"]}).json()["quotation"]
    q = finance.post(f"/api/admin/quotations/{qid}/approve", json={}).json()["quotation"]
    assert q["status"] == "sent" and q["published"]["revision"] == 2
    assert b.get("/api/portal/notifications").json()["items"][0]["kind"] == "quotation.updated"

    r = b.post(f"/api/portal/quotations/{qid}/accept", json={"accept_terms": True, "revision": 1})
    assert r.json()["error"]["code"] == "stale_revision"
    mine = b.get(f"/api/portal/quotations/{qid}").json()["quotation"]
    assert mine["revision"] == 2 and mine["content"]["total"] == "360.00" and mine["status"] == "viewed"
    assert b.post(f"/api/portal/quotations/{qid}/accept", json={"accept_terms": True, "revision": 2}).json()["quotation"]["status"] == "accepted"


def test_buyer_rejects_a_quotation(setup, h):
    b = setup["buyer"]
    rfq, q = sent_quotation(setup, h)
    assert b.post(f"/api/portal/quotations/{q['id']}/reject", json={"revision": 1, "reason": "too short"[:5]}).status_code == 422
    r = b.post(f"/api/portal/quotations/{q['id']}/reject", json={"revision": 1, "reason": "We found a closer supplier for this tender."})
    assert r.json()["quotation"]["status"] == "rejected"
    assert h.find_one("rfqs", {"_id": ObjectId(rfq["id"])})["outcome"] == "rejected"
    assert b.get(f"/api/portal/rfqs/{rfq['id']}").json()["rfq"]["response_status"] == "quotation_rejected"
    assert setup["sales"].post(f"/api/admin/quotations/{q['id']}/revise", json={"version": 99}).status_code == 409


def test_quotations_expire_after_their_validity(setup, h):
    b = setup["buyer"]
    rfq, q = sent_quotation(setup, h)
    past = datetime.now(UTC) - timedelta(minutes=1)
    h.update("quotations", {"_id": ObjectId(q["id"])}, {"$set": {"valid_until": past, "published.valid_until": past}})
    r = b.post(f"/api/portal/quotations/{q['id']}/accept", json={"accept_terms": True, "revision": 1})
    assert r.status_code == 409 and r.json()["error"]["code"] == "quotation_expired"
    assert b.get(f"/api/portal/quotations/{q['id']}").json()["quotation"]["status"] == "expired"
    assert h.find_one("rfqs", {"_id": ObjectId(rfq["id"])})["outcome"] == "expired"
    assert b.get("/api/portal/notifications").json()["items"][0]["kind"] == "quotation.expired"
    assert h.count("audit_logs", {"action": "quotation.expired"}) == 1


def test_a_registered_buyer_can_read_but_not_commit_the_company(setup, h):
    b = setup["buyer"]
    _, q = sent_quotation(setup, h)
    h.update("users", {"email": "rfq.buyer@example.com"}, {"$set": {"role": "buyer"}})
    mine = b.get(f"/api/portal/quotations/{q['id']}").json()["quotation"]
    assert mine["allowed_actions"] == []
    r = b.post(f"/api/portal/quotations/{q['id']}/accept", json={"accept_terms": True, "revision": 1})
    assert r.status_code == 403
    assert b.post(f"/api/portal/quotations/{q['id']}/negotiate", json={"message": "Can we discuss the price?"}).status_code == 403


def test_other_buyers_cannot_see_or_answer_a_quotation(browser, h, setup):
    _, q = sent_quotation(setup, h)
    other, _ = approved_buyer(browser, h, "rival@example.com", "Nepal")
    assert other.get(f"/api/portal/quotations/{q['id']}").status_code == 404
    assert other.post(f"/api/portal/quotations/{q['id']}/accept", json={"accept_terms": True, "revision": 1}).status_code == 404
    assert other.get("/api/portal/quotations").json()["total"] == 0


def test_invalid_quotation_transitions(setup, h):
    sales, finance = setup["sales"], setup["finance"]
    rfq = submit(setup["buyer"], rfq_payload(setup["c"])).json()["rfq"]
    assert sales.post(f"/api/admin/rfqs/{rfq['id']}/quotation").json()["error"]["code"] == "invalid_transition"  # not approved
    sales.post(f"/api/admin/rfqs/{rfq['id']}/decision", json={"action": "approve"})
    q = sales.post(f"/api/admin/rfqs/{rfq['id']}/quotation").json()["quotation"]
    assert finance.post(f"/api/admin/quotations/{q['id']}/approve", json={}).status_code == 409  # still a draft
    assert sales.post(f"/api/admin/quotations/{q['id']}/revise", json={"version": q["version"]}).status_code == 409
    assert sales.post(f"/api/admin/quotations/{q['id']}/messages", json={"message": "Nothing has been sent yet."}).status_code == 409
    # A cancelled RFQ freezes its quotation.
    setup["buyer"].post(f"/api/portal/rfqs/{rfq['id']}/cancel", json={})
    assert sales.put(f"/api/admin/quotations/{q['id']}", json=priced(q)).json()["error"]["code"] == "rfq_closed"


def test_quotation_documents_must_store_decimals(h):
    with pytest.raises(Exception, match="validation"):
        h.run(h.db.quotations.insert_one, {"organization_id": ObjectId(), "rfq_id": ObjectId(), "reference": "QT-X-1", "status": "draft",
                                           "revision": 1, "version": 1, "currency": "USD", "buyer": {}, "messages": [], "history": [],
                                           "prepared_by": ObjectId(), "created_at": datetime.now(UTC), "updated_at": datetime.now(UTC),
                                           "content": {"lines": [], "charges": [], "subtotal": 1.5, "charges_total": 0.0,
                                                       "total": 1.5, "validity_days": 30, "terms": ""}})
