"""Phase 8: country profiles, the eligibility matrix, the compliance gate on quotations, orders and shipments,
controlled documents (permissions, versions, expiry, sharing) and audit history."""

import io
import json
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from bson import ObjectId

from .conftest import PDF
from .test_inventory import make_warehouse, receive, release
from .test_orders import create_order
from .test_portal import approved_buyer, catalogue  # noqa: F401  (fixture)
from .test_rfqs import approved_rfq, priced, staff

TODAY = date.today()


def pdf() -> bytes:
    return PDF + uuid.uuid4().hex.encode()  # a distinct, valid PDF each time


def upload(b, owner_type, owner_id, document_type, *, data=None, filename="doc.pdf", **fields):
    payload = {"owner_type": owner_type, "owner_id": str(owner_id), "document_type": document_type, "title": fields.pop("title", "Test document"),
               **{k: (v.isoformat() if isinstance(v, date) else v) for k, v in fields.items()}}
    return b.post("/api/admin/documents", data={"payload": json.dumps(payload)},
                  files={"document": (filename, io.BytesIO(data if data is not None else pdf()), "application/pdf")})


def profile(b, code):
    return b.get(f"/api/admin/compliance/countries/{code}").json()["profile"]


def verify_profile(b, code):
    p = profile(b, code)
    if not p["source_references"]:
        p = b.post(f"/api/admin/compliance/countries/{code}/sources",
                   json={"version": p["version"], "title": "Regulator guidance (test reference)", "reason": "Source for the test rules."}).json()["profile"]
    r = b.post(f"/api/admin/compliance/countries/{code}/review", json={"version": p["version"], "status": "verified", "note": "Checked against the source."})
    assert r.status_code == 200, r.text
    return r.json()["profile"]


def verify_manufacturer(h, product_id):
    product = h.find_one("products", {"_id": product_id})
    h.update("manufacturers", {"_id": product["manufacturer_id"]},
             {"$set": {"verification": {"status": "verified", "note": "Verified in the Phase 7 flow.", "at": datetime.now(UTC)}}})


def open_record(b, product_id, code="NP"):
    r = b.post("/api/admin/compliance/eligibility", json={"product_id": str(product_id), "country_code": code})
    assert r.status_code == 200, r.text
    return b.get(f"/api/admin/compliance/eligibility/{r.json()['record']['id']}").json()["record"]


def decide(b, rec, status="approved", **over):
    body = {"version": rec["version"], "status": status, "registration_status": "not_required", "note": "Reviewed against the verified documents."}
    body.update(over)
    return b.post(f"/api/admin/compliance/eligibility/{rec['id']}/decision", json=body)


@pytest.fixture
def cs(browser, h, catalogue):  # noqa: F811
    """A buyer in Nepal and staff for every role. Nothing is eligible yet."""
    buyer, org = approved_buyer(browser, h, "compliance.buyer@example.com", "Nepal")
    return {"buyer": buyer, "org": org, "c": catalogue, "sales": staff(browser, h, "sales_admin"), "finance": staff(browser, h, "finance_admin"),
            "comp": staff(browser, h, "compliance_admin"), "boss": staff(browser, h, "super_admin"), "inv": staff(browser, h, "inventory_admin"),
            "ops": staff(browser, h, "operations_admin")}


def pending_quotation(s, h):
    rfq = approved_rfq(s, h)
    q = s["sales"].post(f"/api/admin/rfqs/{rfq['id']}/quotation").json()["quotation"]
    q = s["sales"].put(f"/api/admin/quotations/{q['id']}", json=priced(q)).json()["quotation"]
    return s["sales"].post(f"/api/admin/quotations/{q['id']}/submit", json={"version": q["version"]}).json()["quotation"]


# ---------------------------------------------------------------- country profiles


def test_starter_profiles_are_unverified_and_name_only_the_regulator(cs):
    rows = {p["code"]: p for p in cs["comp"].get("/api/admin/compliance/countries").json()["items"]}
    assert set(rows) == {"IN", "NP", "KE"}
    assert rows["IN"]["roles"] == ["export_origin"] and rows["NP"]["roles"] == ["destination"]
    for p in rows.values():
        assert p["verification_status"] == "unverified" and p["required_documents"] == [] and p["source_references"] == []
        assert p["authority"]["website"] is None and p["product_registration_requirements"] is None
    assert cs["sales"].get("/api/admin/compliance/countries").status_code == 200  # read-only for sales
    assert cs["sales"].post("/api/admin/compliance/countries/NP/sources", json={"version": 1, "title": "X", "reason": "Trying it."}).status_code == 403
    assert cs["buyer"].get("/api/admin/compliance/countries").status_code == 403


def test_rules_are_configurable_versioned_and_audited(cs):
    comp = cs["comp"]
    p = profile(comp, "NP")
    r = comp.post("/api/admin/compliance/countries/NP/review", json={"version": p["version"], "status": "verified", "note": "Looks complete."})
    assert r.status_code == 409 and r.json()["error"]["code"] == "sources_required"
    p = verify_profile(comp, "NP")
    assert p["verification_status"] == "verified" and p["rules_version"] == 1

    # A stale version is refused; a rule change moves the rules version on and sends the profile back for review.
    stale = {"version": p["version"] - 1, "scope": "product", "document_type": "product_registration", "reason": "Registration needed."}
    assert comp.post("/api/admin/compliance/countries/NP/requirements", json=stale).status_code == 409
    wrong = {"version": p["version"], "scope": "buyer", "document_type": "gmp", "reason": "Wrong scope for this type."}
    assert comp.post("/api/admin/compliance/countries/NP/requirements", json=wrong).status_code == 422
    p = comp.post("/api/admin/compliance/countries/NP/requirements", json={**stale, "version": p["version"]}).json()["profile"]
    assert p["rules_version"] == 2 and p["verification_status"] == "needs_review"
    assert [(x["scope"], x["document_type"], x["mandatory"]) for x in p["required_documents"]] == [("product", "product_registration", True)]
    req_id = p["required_documents"][0]["id"]
    p = comp.post(f"/api/admin/compliance/countries/NP/requirements/{req_id}/remove",
                  json={"version": p["version"], "reason": "Entered by mistake."}).json()["profile"]
    assert p["required_documents"] == [] and p["rules_version"] == 3

    # Text edits are versioned but do not change the rules.
    body = {"version": p["version"], "name": "Nepal", "roles": ["destination"], "authority_name": p["authority"]["name"],
            "authority_website": "http://not-https.example", "importer_licence_requirements": "Recorded from the source.", "reason": "Notes."}
    assert comp.put("/api/admin/compliance/countries/NP", json=body).status_code == 422  # https only
    p = comp.put("/api/admin/compliance/countries/NP", json={**body, "authority_website": None}).json()["profile"]
    assert p["rules_version"] == 3 and p["importer_licence_requirements"] == "Recorded from the source."

    detail = comp.get("/api/admin/compliance/countries/NP").json()
    actions = [x["action"] for x in detail["history"]]
    assert actions[:4] == ["country_profile.updated", "country_profile.requirement_removed", "country_profile.requirement_added", "country_profile.reviewed"]
    added = detail["history"][2]
    assert added["reason"] == "Registration needed." and added["actor"] == "Test compliance_admin"
    assert "required_documents" in added["changed"] and added["before"]["verification_status"] == "verified"
    assert added["after"]["verification_status"] == "needs_review" and added["after"]["rules_version"] == 2

    # The general audit trail carries the same before/after/reason and can be filtered by record type.
    logs = comp.get("/api/admin/audit-logs", params={"target_type": "country_profile"}).json()["items"]
    assert logs and all(x["target"]["type"] == "country_profile" for x in logs) and any(x["reason"] == "Entered by mistake." for x in logs)


# ---------------------------------------------------------------- eligibility and the quotation gate


def test_quotation_approval_is_blocked_until_compliance_approves_with_verified_documents(cs, h):
    s, p_both = cs, cs["c"]["p_both"]
    q = pending_quotation(s, h)
    assert q["compliance_blocks"]
    r = s["finance"].post(f"/api/admin/quotations/{q['id']}/approve", json={"note": "Margin checked."})
    assert r.status_code == 409 and r.json()["error"]["code"] == "compliance_blocked"
    reasons = r.json()["error"]["reasons"]
    assert any("Nepal country profile is not yet verified" in x for x in reasons)
    assert any("India country profile is not yet verified" in x for x in reasons)
    assert any("Alphacillin 500 mg: eligibility for Nepal is not reviewed" in x for x in reasons)

    # Nepal requires a product registration certificate for every product.
    comp, boss = s["comp"], s["boss"]
    p = profile(comp, "NP")
    comp.post("/api/admin/compliance/countries/NP/requirements",
              json={"version": p["version"], "scope": "product", "document_type": "product_registration", "reason": "Required by the regulator."})
    rec = open_record(comp, p_both)
    assert rec["status"] == "not_reviewed" and rec["requirements"][0]["state"] == "missing"
    r = decide(comp, rec, registration_status="unknown")
    assert r.status_code == 409 and r.json()["error"]["code"] == "approval_blocked"
    reasons = r.json()["error"]["reasons"]
    assert any("profile is not yet verified" in x for x in reasons)
    assert any("manufacturer Open Labs is not verified" in x for x in reasons)
    assert any("product registration certificate required by the Nepal rules is not on file" in x for x in reasons)
    assert any("unknown, pending or missing registration cannot be approved" in x for x in reasons)

    verify_profile(comp, "NP")
    verify_profile(comp, "IN")
    verify_manufacturer(h, p_both)
    expiry = TODAY + timedelta(days=200)
    doc = upload(comp, "product", p_both, "product_registration", title="Nepal registration", reference_number="NP-REG-1",
                 expiry_date=expiry).json()["document"]
    rec = comp.get(f"/api/admin/compliance/eligibility/{rec['id']}").json()["record"]
    assert rec["approval_problems"] == ["Alphacillin 500 mg: the product registration certificate required by the Nepal rules has not been verified yet."]
    r = comp.post(f"/api/admin/documents/{doc['id']}/verify", json={"decision": "verified", "note": "Matches the register."})
    assert r.json()["error"]["code"] == "four_eyes"
    assert boss.post(f"/api/admin/documents/{doc['id']}/verify", json={"decision": "verified", "note": "Matches the register."}).status_code == 200

    # Registered products need the number and a future expiry.
    rec = comp.get(f"/api/admin/compliance/eligibility/{rec['id']}").json()["record"]
    assert rec["approval_problems"] == []
    assert decide(comp, rec, registration_status="registered").status_code == 422
    r = decide(comp, rec, registration_status="registered", registration_number="NP-REG-1", registration_expiry=(TODAY + timedelta(days=400)).isoformat())
    assert r.status_code == 200, r.text
    rec = r.json()["record"]
    assert rec["status"] == "approved" and rec["reviewer"] == "Test compliance_admin"
    assert rec["valid_until"] == (expiry + timedelta(days=1)).isoformat()  # the earliest of review date, registration and document expiry
    assert [e["id"] for e in rec["evidence"]] == [doc["id"]]
    assert rec["history"][0]["action"] == "eligibility.approved" and rec["history"][0]["before"]["status"] == "not_reviewed"
    assert rec["history"][0]["reason"] == "Reviewed against the verified documents."

    r = s["finance"].post(f"/api/admin/quotations/{q['id']}/approve", json={"note": "Margin checked."})
    assert r.status_code == 200, r.text
    assert r.json()["quotation"]["status"] == "sent"


def test_restricted_or_rejected_products_block_with_the_reviewers_note(cs, h):
    s, p_both = cs, cs["c"]["p_both"]
    h.grant_eligibility([p_both])
    q = pending_quotation(s, h)
    assert q["compliance_blocks"] == []
    matrix = s["comp"].get("/api/admin/compliance/eligibility", params={"country": "NP", "status": "approved"}).json()
    assert [row["product"]["id"] for row in matrix["items"]] == [str(p_both)]
    record_id = next(c["record_id"] for c in matrix["items"][0]["cells"] if c["country_code"] == "NP")
    rec = s["comp"].get(f"/api/admin/compliance/eligibility/{record_id}").json()["record"]
    assert decide(s["comp"], rec, "restricted", note="Import permit needed per consignment.").status_code == 200
    r = s["finance"].post(f"/api/admin/quotations/{q['id']}/approve", json={})
    assert r.status_code == 409
    assert r.json()["error"]["reasons"] == ["Alphacillin 500 mg: eligibility for Nepal is restricted. A compliance reviewer has to approve it first. "
                                            "Reviewer's note: Import permit needed per consignment."]
    assert s["sales"].post(f"/api/admin/compliance/eligibility/{record_id}/decision", json={}).status_code == 403  # sales cannot decide


def test_a_rule_change_after_approval_requires_a_new_review(cs, h):
    s, p_both = cs, cs["c"]["p_both"]
    h.grant_eligibility([p_both])
    q = pending_quotation(s, h)
    verify_profile(s["comp"], "NP")
    p = profile(s["comp"], "NP")
    s["comp"].post("/api/admin/compliance/countries/NP/restrictions",
                   json={"version": p["version"], "therapeutic_category": "Anti-infectives", "rule": "Antibiotics need an import recommendation.",
                         "reason": "New circular."})
    reasons = s["finance"].post(f"/api/admin/quotations/{q['id']}/approve", json={}).json()["error"]["reasons"]
    assert "The Nepal country profile is waiting for a review after a rule change. Compliance has to review and verify its rules first." in reasons
    assert "Alphacillin 500 mg: the Nepal rules changed after this product was approved, so it has to be reviewed again." in reasons
    matrix = s["comp"].get("/api/admin/compliance/eligibility").json()
    cell = next(c for row in matrix["items"] if row["product"]["id"] == str(p_both) for c in row["cells"] if c["country_code"] == "NP")
    assert cell["rules_changed"] is True

    # Re-review: the restriction must be acknowledged explicitly.
    verify_profile(s["comp"], "NP")
    rec = s["comp"].get(f"/api/admin/compliance/eligibility/{cell['record_id']}").json()["record"]
    assert rec["restrictions"] == [{"country": "Nepal", "rule": "Antibiotics need an import recommendation."}]
    assert decide(s["comp"], rec).json()["error"]["reasons"] == ["Confirm that you checked the country restrictions that apply to this product."]
    assert decide(s["comp"], rec, restrictions_acknowledged=True).status_code == 200
    assert s["finance"].post(f"/api/admin/quotations/{q['id']}/approve", json={}).status_code == 200


# ---------------------------------------------------------------- expiry


def test_expired_approvals_and_documents_block_and_are_recorded(cs, h):
    s, p_both = cs, cs["c"]["p_both"]
    h.grant_eligibility([p_both])
    q = pending_quotation(s, h)

    # A document already past its expiry cannot be verified.
    old = upload(s["comp"], "product", p_both, "gmp", expiry_date=TODAY - timedelta(days=1)).json()["document"]
    assert old["expired"] is True and old["state"] == "expired"
    r = s["boss"].post(f"/api/admin/documents/{old['id']}/verify", json={"decision": "verified", "note": "Looks fine."})
    assert r.status_code == 409 and r.json()["error"]["code"] == "document_expired"

    # A verified document that later expires blocks progression, naming the date.
    p = profile(s["comp"], "NP")
    s["comp"].post("/api/admin/compliance/countries/NP/requirements",
                   json={"version": p["version"], "scope": "manufacturer", "document_type": "gmp_certificate", "reason": "GMP evidence required."})
    verify_profile(s["comp"], "NP")
    mfr = h.find_one("products", {"_id": p_both})["manufacturer_id"]
    gmp = upload(s["comp"], "manufacturer", mfr, "gmp_certificate", expiry_date=TODAY + timedelta(days=30)).json()["document"]
    assert s["boss"].post(f"/api/admin/documents/{gmp['id']}/verify", json={"decision": "verified", "note": "Checked."}).status_code == 200
    record = h.find_one("product_eligibility", {"product_id": p_both, "country_code": "NP"})
    h.update("product_eligibility", {"_id": record["_id"]}, {"$set": {"rules_version": profile(s["comp"], "NP")["rules_version"]}})
    assert s["finance"].get(f"/api/admin/quotations/{q['id']}").json()["quotation"]["compliance_blocks"] == []
    yesterday = datetime.combine(TODAY - timedelta(days=1), datetime.min.time(), tzinfo=UTC)
    h.update("controlled_documents", {"_id": ObjectId(gmp["id"])}, {"$set": {"expiry_date": yesterday}})
    blocks = s["finance"].get(f"/api/admin/quotations/{q['id']}").json()["quotation"]["compliance_blocks"]
    assert blocks == [f"The manufacturer of Alphacillin 500 mg: the GMP certificate required by the Nepal rules expired on {yesterday.date().isoformat()}. "
                      "Upload the current one and have it verified."]

    # An approval past its review date expires (recorded as a system action) and blocks.
    h.update("product_eligibility", {"_id": record["_id"]}, {"$set": {"valid_until": datetime.now(UTC) - timedelta(minutes=1)}})
    rec = s["comp"].get(f"/api/admin/compliance/eligibility/{record['_id']}").json()["record"]
    assert rec["status"] == "expired"
    assert rec["history"][0]["action"] == "eligibility.expired" and rec["history"][0]["actor"] == "System"
    assert rec["history"][0]["before"]["status"] == "approved" and rec["history"][0]["after"]["status"] == "expired"
    reasons = s["finance"].post(f"/api/admin/quotations/{q['id']}/approve", json={}).json()["error"]["reasons"]
    assert "Alphacillin 500 mg: eligibility for Nepal is expired (due for review). A compliance reviewer has to approve it first." in reasons
    dash = s["comp"].get("/api/admin/dashboard").json()["compliance"]
    assert dash["documents_expired"] == 2 and dash["eligibility_by_status"]["expired"] == 1


# ---------------------------------------------------------------- controlled documents


def test_document_permissions_versions_sharing_and_access_log(cs, h, browser):
    s, org = cs, ObjectId(cs["org"])
    p_both = s["c"]["p_both"]

    # Only roles that manage a record may add documents to it; buyer files stay out of sales' reach.
    assert upload(s["sales"], "product", p_both, "gmp").status_code == 403
    assert upload(s["comp"], "product", p_both, "importer_licence").status_code == 422  # wrong type for a product
    assert upload(s["comp"], "product", p_both, "gmp", buyer_visible=True).status_code == 422  # product files are never shared
    assert upload(s["comp"], "product", p_both, "gmp", data=b"plain text pretending").status_code == 415
    assert upload(s["comp"], "product", ObjectId(), "gmp").status_code == 404
    licence = upload(s["comp"], "buyer", org, "importer_licence", title="Importer licence", buyer_visible=True,
                     expiry_date=TODAY + timedelta(days=20)).json()["document"]
    assert licence["state"] == "pending" and licence["version"] == 1 and licence["retention_until"] > TODAY.isoformat()
    assert s["sales"].get(f"/api/admin/documents/{licence['id']}").status_code == 404
    assert "buyer" not in s["sales"].get("/api/admin/documents").json()["owner_types"]
    assert s["sales"].get(f"/api/admin/documents/{licence['id']}/file").status_code == 404
    assert s["inv"].post(f"/api/admin/documents/{licence['id']}/verify", json={"decision": "verified", "note": "Fine."}).status_code == 404

    listing = s["comp"].get("/api/admin/documents", params={"state": "expiring"}).json()
    assert [d["id"] for d in listing["items"]] == [licence["id"]] and listing["counts"]["expiring"] == 1

    # New versions supersede; the same file twice is refused; history is kept.
    data = pdf()
    v2 = upload(s["comp"], "buyer", org, "importer_licence", data=data, title="Importer licence (renewed)", buyer_visible=True,
                supersedes=licence["id"], expiry_date=TODAY + timedelta(days=700)).json()["document"]
    assert v2["version"] == 2 and v2["lineage_id"] == licence["id"]
    assert upload(s["comp"], "buyer", org, "importer_licence", data=data).json()["error"]["code"] == "duplicate_document"
    assert upload(s["comp"], "buyer", org, "importer_licence", supersedes=licence["id"]).status_code == 409  # v1 is no longer current
    detail = s["comp"].get(f"/api/admin/documents/{v2['id']}").json()
    assert [v["version"] for v in detail["versions"]] == [2, 1] and detail["versions"][1]["status"] == "superseded"
    assert detail["can"]["verify"] is False and detail["verify_blocked_reason"]

    # The buyer sees only current documents shared with its own company, and each download is logged.
    shared = s["buyer"].get("/api/portal/documents").json()["items"]
    assert [d["id"] for d in shared] == [v2["id"]] and "verification" not in shared[0] and "sha256" not in shared[0]
    assert s["buyer"].get(f"/api/portal/documents/{licence['id']}/file").status_code == 404  # superseded
    got = s["buyer"].get(f"/api/portal/documents/{v2['id']}/file")
    assert got.status_code == 200 and got.headers["cache-control"] == "private, no-store" and got.headers["content-disposition"].startswith("attachment")
    other, _ = approved_buyer(browser, h, "other.compliance@example.com", "Kenya")
    assert other.get("/api/portal/documents").json()["items"] == []
    assert other.get(f"/api/portal/documents/{v2['id']}/file").status_code == 404
    assert s["comp"].get(f"/api/admin/documents/{v2['id']}/file").status_code == 200
    activity = s["comp"].get(f"/api/admin/documents/{v2['id']}").json()["activity"]
    assert [a["action"] for a in activity if a["version"] == 2][:3] == ["document.downloaded", "document.downloaded", "document.version_added"]

    # Withdrawing keeps the file on record but stops sharing it.
    assert s["sales"].post(f"/api/admin/documents/{v2['id']}/withdraw", json={"reason": "Licence suspended."}).status_code == 404
    assert s["comp"].post(f"/api/admin/documents/{v2['id']}/withdraw", json={"reason": "Licence suspended by the regulator."}).status_code == 200
    assert s["buyer"].get("/api/portal/documents").json()["items"] == []
    withdrawn = s["comp"].get("/api/admin/documents", params={"status": "withdrawn"}).json()["items"]
    assert withdrawn[0]["withdrawn"]["reason"] == "Licence suspended by the regulator."
    assert s["comp"].get(f"/api/admin/documents/{v2['id']}/file").status_code == 200  # still on record


# ---------------------------------------------------------------- orders and shipments


@pytest.fixture
def order_flow(cs, h):
    """An accepted quotation with released stock, everything eligible, and a sales order waiting for review."""
    s = dict(cs)
    h.grant_eligibility([s["c"]["p_both"]])
    _, loc = make_warehouse(s["inv"])
    release(s["comp"], receive(s["inv"], s["c"]["p_both"], "LOT-C1", loc["A-01"], qty=50, expires_in=600)["id"])
    q = pending_quotation(s, h)
    q = s["finance"].post(f"/api/admin/quotations/{q['id']}/approve", json={}).json()["quotation"]
    r = s["buyer"].post(f"/api/portal/quotations/{q['id']}/accept", json={"accept_terms": True, "revision": 1, "purchase_order_reference": "PO-88"})
    assert r.status_code == 200, r.text
    s["q"] = q
    s["o"] = create_order(s)
    return s


def test_order_approvals_and_dispatch_follow_the_compliance_gate(order_flow, h):
    s = order_flow
    oid = s["o"]["id"]
    record = h.find_one("product_eligibility", {"product_id": s["c"]["p_both"], "country_code": "NP"})
    h.update("product_eligibility", {"_id": record["_id"]}, {"$set": {"status": "information_required", "note": "Send the latest CoPP."}})
    assert s["sales"].post(f"/api/admin/orders/{oid}/review/sales", json={"decision": "approve"}).status_code == 200
    r = s["comp"].post(f"/api/admin/orders/{oid}/review/compliance", json={"decision": "approve"})
    assert r.status_code == 409 and r.json()["error"]["message"] == "The compliance approval is blocked: 1 compliance check is incomplete."
    assert "waiting for information" in r.json()["error"]["reasons"][0] and "Send the latest CoPP." in r.json()["error"]["reasons"][0]
    assert s["comp"].get(f"/api/admin/orders/{oid}").json()["order"]["compliance_blocks"] == r.json()["error"]["reasons"]
    h.update("product_eligibility", {"_id": record["_id"]}, {"$set": {"status": "approved", "note": "Received."}})

    assert s["comp"].post(f"/api/admin/orders/{oid}/review/compliance", json={"decision": "approve"}).status_code == 200
    assert s["inv"].post(f"/api/admin/orders/{oid}/allocate", json={}).status_code == 200
    assert s["finance"].post(f"/api/admin/orders/{oid}/review/finance", json={"decision": "approve"}).status_code == 200
    order = s["boss"].post(f"/api/admin/orders/{oid}/review/final", json={"decision": "approve"}).json()["order"]
    assert order["status"] == "approved" and order["compliance_blocks"] == []

    # The destination then adds a mandatory certificate of origin for shipments.
    p = profile(s["comp"], "NP")
    s["comp"].post("/api/admin/compliance/countries/NP/requirements",
                   json={"version": p["version"], "scope": "shipment", "document_type": "certificate_of_origin", "reason": "Needed at the border."})
    verify_profile(s["comp"], "NP")
    h.update("product_eligibility", {"_id": record["_id"]}, {"$set": {"rules_version": profile(s["comp"], "NP")["rules_version"]}})

    sh = s["ops"].post(f"/api/admin/orders/{oid}/shipments", json={"shipping_method": "air", "carrier": "Example Air Cargo"}).json()["shipment"]
    sid = sh["id"]
    s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "preparing"})
    for doc_type in ("commercial_invoice", "packing_list"):
        assert upload(s["ops"], "shipment", sid, doc_type).status_code == 201
    checklist = s["ops"].get(f"/api/admin/compliance/shipments/{sid}/export-documents").json()
    rows = {r["document_type"]: r for r in checklist["items"]}
    assert rows["certificate_of_origin"]["mandatory"] and rows["certificate_of_origin"]["source"] == "country_rule"
    assert rows["certificate_of_origin"]["issuer_type"] == "issuing_body" and rows["commercial_invoice"]["state"] == "pending"
    assert checklist["problems"] == ["This shipment: the certificate of origin required by the destination's rules is not on file."]
    r = s["ops"].post(f"/api/admin/compliance/export-documents/{rows['certificate_of_origin']['id']}", json={"not_applicable": True, "reason": "Trying to skip it."})
    assert r.json()["error"]["code"] == "mandatory_document"
    r = s["ops"].post(f"/api/admin/compliance/export-documents/{rows['certificate_of_analysis']['id']}",
                      json={"not_applicable": True, "reason": "Batch CoA travels with the goods."})
    assert r.status_code == 200 and {x["document_type"]: x["state"] for x in r.json()["items"]}["certificate_of_analysis"] == "not_applicable"
    r = s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "ready_for_dispatch"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "compliance_blocked"

    coo = upload(s["ops"], "shipment", sid, "certificate_of_origin", title="Certificate of origin (from the issuing body)").json()["document"]
    assert s["comp"].post(f"/api/admin/documents/{coo['id']}/verify", json={"decision": "verified", "note": "Original seen."}).status_code == 200
    assert s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "ready_for_dispatch"}).status_code == 200

    # Dispatch re-checks product eligibility: an approval withdrawn in the meantime stops the goods.
    h.update("product_eligibility", {"_id": record["_id"]}, {"$set": {"status": "rejected", "note": "Registration cancelled."}})
    sh = s["ops"].get(f"/api/admin/shipments/{sid}").json()["shipment"]
    s["ops"].patch(f"/api/admin/shipments/{sid}", json={"version": sh["version"], "tracking_reference": "AWB 999-0001"})
    r = s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "dispatched"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "compliance_blocked"
    assert "Registration cancelled." in r.json()["error"]["reasons"][0]
    assert h.find_one("batches", {"batch_number": "LOT-C1"})["reserved"] == 10  # nothing left the warehouse
    trail = s["comp"].get("/api/admin/audit-logs", params={"target_type": "shipment", "target_id": sid}).json()["items"]
    update = next(x for x in trail if x["action"] == "export_document.updated")
    assert update["before"]["not_applicable"] is False and update["after"]["not_applicable"] is True
    assert update["reason"] == "Batch CoA travels with the goods."
