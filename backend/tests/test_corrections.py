"""P7: controlled corrections. Batch details (lot number, dates) while quarantined, unreserved and never allocated, asked
by inventory and approved by another quality user, audited before/after. Buyer company details by buyers:verify with a
reason; a material change sends an approved company back to verification; orders keep their own snapshot."""

from bson import ObjectId

from .test_inventory import day, inv_setup, make_warehouse, receive, release  # noqa: F401  (fixture)
from .test_portal import approved_buyer, catalogue  # noqa: F401  (fixture)
from .test_rfqs import staff


# ---------------------------------------------------------------- batches

def test_batch_correction_needs_quality_approval_and_is_audited(inv_setup, h, browser):
    s = inv_setup
    b = receive(s["inv"], s["c"]["p_both"], "LOT-TYPO", s["loc"]["A-01"], qty=20)
    r = s["inv"].post(f"/api/admin/batches/{b['id']}/corrections",
                      json={"batch_number": "lot-fixed", "expiry_date": day(500), "reason": "Lot number typed wrong at receipt."})
    assert r.status_code == 201, r.text
    c = r.json()["correction"]
    assert c["after"]["batch_number"] == "LOT-FIXED" and c["before"]["batch_number"] == "LOT-TYPO"
    # Nothing changed yet; one open request per batch.
    assert h.find_one("batches", {"_id": ObjectId(b["id"])})["batch_number"] == "LOT-TYPO"
    assert s["inv"].post(f"/api/admin/batches/{b['id']}/corrections", json={"batch_number": "LOT-X1", "reason": "Second attempt at it."}).status_code == 409
    # Inventory cannot approve (no inventory:release); a quality user can, but never their own request.
    assert s["inv"].post(f"/api/admin/batch-corrections/{c['id']}/decision", json={"decision": "approve", "note": "Fine."}).status_code == 403
    r = s["comp"].post(f"/api/admin/batch-corrections/{c['id']}/decision", json={"decision": "approve", "note": "Checked against the CoA."})
    assert r.status_code == 200, r.text
    assert r.json()["correction"]["status"] == "approved"
    batch = h.find_one("batches", {"_id": ObjectId(b["id"])})
    assert batch["batch_number"] == "LOT-FIXED" and batch["expiry_date"].date().isoformat() == day(500)
    assert batch["on_hand"] == 20  # quantities untouched
    event = h.find_one("audit_logs", {"action": "batch.details_corrected", "target.id": batch["_id"]})
    assert event["before"]["batch_number"] == "LOT-TYPO" and event["after"]["batch_number"] == "LOT-FIXED"
    listed = s["inv"].get(f"/api/admin/batches/{b['id']}/corrections").json()
    assert [x["status"] for x in listed["items"]] == ["approved"]


def test_batch_correction_four_eyes_and_preconditions(inv_setup, h, browser):
    s = inv_setup
    # A quality user who also manages inventory cannot approve their own request.
    boss = staff(browser, h, "super_admin")
    b = receive(s["inv"], s["c"]["p_both"], "LOT-A1", s["loc"]["A-01"], qty=5)
    c = boss.post(f"/api/admin/batches/{b['id']}/corrections", json={"batch_number": "LOT-A2", "reason": "Lot number typed wrong."}).json()["correction"]
    r = boss.post(f"/api/admin/batch-corrections/{c['id']}/decision", json={"decision": "approve", "note": "Mine, approving."})
    assert r.status_code == 403 and r.json()["error"]["code"] == "four_eyes"
    assert h.count("audit_logs", {"action": "batch.correction_refused", "outcome": "denied"}) == 1
    r = s["comp"].post(f"/api/admin/batch-corrections/{c['id']}/decision", json={"decision": "reject", "note": "No evidence attached."})
    assert r.status_code == 200 and r.json()["correction"]["status"] == "rejected"
    assert h.find_one("batches", {"_id": ObjectId(b["id"])})["batch_number"] == "LOT-A1"
    # Validation: nothing to change, dates in the wrong order.
    assert s["inv"].post(f"/api/admin/batches/{b['id']}/corrections", json={"batch_number": "LOT-A1", "reason": "Same value again."}).status_code == 422
    assert s["inv"].post(f"/api/admin/batches/{b['id']}/corrections",
                         json={"expiry_date": day(-60), "reason": "Expiry before manufacture."}).status_code == 422
    # A released batch cannot be corrected.
    released = release(s["comp"], b["id"])
    r = s["inv"].post(f"/api/admin/batches/{released['id']}/corrections", json={"batch_number": "LOT-A3", "reason": "Lot number typed wrong."})
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_quarantined"
    # A request whose batch changed meanwhile fails at approval and changes nothing.
    b2 = receive(s["inv"], s["c"]["p_both"], "LOT-B1", s["loc"]["A-01"], qty=5)
    c2 = s["inv"].post(f"/api/admin/batches/{b2['id']}/corrections", json={"batch_number": "LOT-B2", "reason": "Lot number typed wrong."}).json()["correction"]
    h.update("batches", {"_id": ObjectId(b2["id"])}, {"$set": {"status": "blocked"}})
    r = s["comp"].post(f"/api/admin/batch-corrections/{c2['id']}/decision", json={"decision": "approve", "note": "Approving it now."})
    assert r.status_code == 409 and h.find_one("batch_corrections", {"_id": ObjectId(c2["id"])})["status"] == "failed"
    assert h.find_one("batches", {"_id": ObjectId(b2["id"])})["batch_number"] == "LOT-B1"
    # The requester can cancel an open request; nobody else can.
    h.update("batches", {"_id": ObjectId(b2["id"])}, {"$set": {"status": "quarantine"}})
    c3 = s["inv"].post(f"/api/admin/batches/{b2['id']}/corrections", json={"batch_number": "LOT-B3", "reason": "Lot number typed wrong."}).json()["correction"]
    assert boss.post(f"/api/admin/batch-corrections/{c3['id']}/cancel", json={"reason": "Not my request to cancel."}).status_code == 409
    assert s["inv"].post(f"/api/admin/batch-corrections/{c3['id']}/cancel", json={"reason": "Typed the wrong value."}).status_code == 200


def test_batch_used_on_an_order_is_never_rewritten(inv_setup, h):
    s = inv_setup
    b = receive(s["inv"], s["c"]["p_both"], "LOT-USED", s["loc"]["A-01"], qty=5)
    # Only the allocation reference matters for this rule, so a minimal order is written straight into the isolated test
    # database, bypassing the order schema (building a full order flow here would not test anything more).
    h.run(h.db.orders.insert_one, {"lines": [{"allocations": [{"batch_id": ObjectId(b["id"])}]}], "reference": "SO-TEST-1"},
          bypass_document_validation=True)
    r = s["inv"].post(f"/api/admin/batches/{b['id']}/corrections", json={"batch_number": "LOT-NEW", "reason": "Lot number typed wrong."})
    assert r.status_code == 409 and r.json()["error"]["code"] == "batch_in_use"


# ---------------------------------------------------------------- buyer company details

def test_buyer_correction_minor_and_material(browser, h):
    buyer, org_id = approved_buyer(browser, h, "fixme@buyer.example.com")
    comp = staff(browser, h, "compliance_admin")
    sales = staff(browser, h, "sales_admin")
    body = {"address": {"line1": "Ward 4, Teku Road", "city": "Kathmandu", "postal_code": "44600"}, "reason": "Street name was misspelt."}
    assert sales.post(f"/api/admin/buyers/{org_id}/correct", json=body).status_code == 403
    r = comp.post(f"/api/admin/buyers/{org_id}/correct", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["returned_to_review"] is False
    org = h.find_one("organizations", {"_id": org_id})
    assert org["address"]["line1"] == "Ward 4, Teku Road" and org["verification"]["status"] == "approved"
    event = h.find_one("audit_logs", {"action": "buyer.details_corrected", "target.id": org_id})
    assert event["after"]["address"]["line1"] == "Ward 4, Teku Road" and event["metadata"]["material"] is False
    assert h.count("notifications", {"organization_id": org_id, "kind": "buyer.details_corrected"}) == 1
    # A material change sends the approved company back to verification.
    r = comp.post(f"/api/admin/buyers/{org_id}/correct", json={"legal_name": "Himal Pharma Traders Pvt. Ltd.", "reason": "Legal name per certificate."})
    assert r.status_code == 200 and r.json()["returned_to_review"] is True
    org = h.find_one("organizations", {"_id": org_id})
    assert org["legal_name"] == "Himal Pharma Traders Pvt. Ltd." and org["verification"]["status"] == "pending"
    assert org["verification"]["history"][-1]["note"].startswith("Company details corrected by our team (legal name)")
    # Empty fields (as the admin form sends them) change nothing; removing a tax ID must be asked for explicitly.
    comp.post(f"/api/admin/buyers/{org_id}/correct", json={"tax_id": "PAN-1234", "reason": "Tax ID per certificate."})
    r = comp.post(f"/api/admin/buyers/{org_id}/correct", json={"legal_name": "Himal Pharma Traders Private Limited", "tax_id": None,
                                                                "importer_licence_number": None, "reason": "Full legal name per certificate."})
    assert r.status_code == 200, r.text
    org = h.find_one("organizations", {"_id": org_id})
    assert org["tax_id"] == "PAN-1234" and org["legal_name"] == "Himal Pharma Traders Private Limited"
    assert comp.post(f"/api/admin/buyers/{org_id}/correct", json={"clear": ["tax_id"], "reason": "Tax ID was entered in error."}).status_code == 200
    assert h.find_one("organizations", {"_id": org_id})["tax_id"] is None
    assert comp.post(f"/api/admin/buyers/{org_id}/correct",
                     json={"tax_id": "X-1", "clear": ["tax_id"], "reason": "Both at once is refused."}).status_code == 422
    # Nothing to change, a reason that is too short, and a rejected company are refused.
    assert comp.post(f"/api/admin/buyers/{org_id}/correct", json={"legal_name": "Himal Pharma Traders Private Limited", "reason": "Same name again."}).status_code == 422
    assert comp.post(f"/api/admin/buyers/{org_id}/correct", json={"tax_id": "123", "reason": "short"}).status_code == 422
    h.update("organizations", {"_id": org_id}, {"$set": {"verification.status": "rejected"}})
    assert comp.post(f"/api/admin/buyers/{org_id}/correct", json={"tax_id": "PAN-1234", "reason": "Tax ID per certificate."}).json()["error"]["code"] == "not_correctable"
