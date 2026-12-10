"""Public website enquiries: submission, validation, spam and duplicate protection, notifications (including
delivery failures), and staff follow-up (status, assignment, internal notes) with RBAC and audit records."""

from datetime import UTC, date, datetime, timedelta

import csv
import io
import pytest

from app import emailer
from app.routers import enquiries as enquiries_router

from .conftest import PDF, registered_buyer

YEAR = datetime.now(UTC).year

CONTACT = {"kind": "contact", "name": "Asha Shrestha", "email": "Asha@Example.com", "message": "Do you ship to Pokhara?"}
BUSINESS = {"kind": "business", "name": "Asha Shrestha", "email": "asha@himalayan.example", "phone": "+977 1 4000000",
            "company": "Himalayan Health Imports", "country": "Nepal", "enquiry_type": "sourcing",
            "message": "We need amoxicillin capsules every quarter."}
QUOTE = {"kind": "quote", "name": "Peter Otieno", "email": "peter@nairobi-pharma.example", "company": "Nairobi Pharma Distributors",
         "country": "Kenya", "product_interests": ["Amoxicillin Capsules 500 mg"], "quantity": "200,000 capsules", "message": ""}
STAFF_ONLY = ("assigned_to", "notes", "history", "notification", "fingerprint", "client_token", "source_ip_hash", "status")


def staff(browser, h, role="sales_admin"):
    b = browser()
    email = h.create_staff(role)
    assert b.login(email).status_code == 200
    b.user_id = str(h.find_one("users", {"email": email})["_id"])
    return b


def submit(b, payload, **kw):
    return b.post("/api/enquiries", json=payload, **kw)


def only_enquiry(h):
    return h.find_one("enquiries", {})


# ---------------------------------------------------------------- submission

@pytest.mark.parametrize("payload", [CONTACT, BUSINESS, QUOTE], ids=["contact", "business", "quote"])
def test_visitor_submits_each_kind(browser, h, payload):
    r = submit(browser(), payload)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body == {"reference": f"ENQ-{YEAR}-00001", "duplicate": False, "message": body["message"]}
    assert not any(field in r.text for field in STAFF_ONLY)
    stored = h.find_one("enquiries", {"reference": body["reference"]})
    assert stored["kind"] == payload["kind"] and stored["status"] == "new" and stored["version"] == 1
    assert stored["email"] == payload["email"].lower()
    assert stored["assigned_to"] is None and stored["notes"] == []
    assert [e["event"] for e in stored["history"]] == ["received"]
    assert isinstance(stored["created_at"], datetime)
    assert len(stored["source_ip_hash"]) == 32 and len(stored["fingerprint"]) == 64
    assert h.count("audit_logs", {"action": "enquiry.received"}) == 1


def test_all_spec_fields_are_stored(browser, h):
    submit(browser(), BUSINESS)
    submit(browser(), {**QUOTE, "phone": "+254 20 1234567", "product_interests": ["Paracetamol 500 mg", "Cetirizine 10 mg"]})
    business = h.find_one("enquiries", {"kind": "business"})
    assert (business["phone"], business["company"], business["country"], business["enquiry_type"]) == \
        ("+977 1 4000000", "Himalayan Health Imports", "Nepal", "sourcing")
    quote = h.find_one("enquiries", {"kind": "quote"})
    assert quote["product_interests"] == ["Paracetamol 500 mg", "Cetirizine 10 mg"] and quote["quantity"] == "200,000 capsules"


def test_references_are_sequential(browser, h):
    b = browser()
    refs = [submit(b, {**CONTACT, "email": f"v{i}@example.com"}).json()["reference"] for i in range(3)]
    assert refs == [f"ENQ-{YEAR}-0000{i}" for i in (1, 2, 3)]


def test_fields_of_other_kinds_are_not_stored(browser, h):
    r = submit(browser(), {**CONTACT, "company": "Ignored Ltd", "product_interests": ["x"], "quantity": "9", "enquiry_type": "other"})
    assert r.status_code == 201
    stored = only_enquiry(h)
    assert stored["company"] is None and stored["product_interests"] == [] and stored["quantity"] is None and stored["enquiry_type"] is None


def test_text_is_sanitised(browser, h):
    submit(browser(), {**CONTACT, "name": "  Asha Shrestha  ", "message": "Line one\r\nLine two\x07\x00 end  "})
    stored = only_enquiry(h)
    assert stored["name"] == "Asha Shrestha" and stored["message"] == "Line one\nLine two end"


@pytest.mark.parametrize(
    ("payload", "missing"),
    [
        ({**CONTACT, "message": "  "}, {"message"}),
        ({**BUSINESS, "company": "", "country": None, "enquiry_type": None}, {"company", "country", "enquiry_type"}),
        ({**QUOTE, "product_interests": [], "quantity": " "}, {"product_interests", "quantity"}),
    ],
    ids=["contact", "business", "quote"],
)
def test_required_fields_per_kind(browser, h, payload, missing):
    r = submit(browser(), payload)
    assert r.status_code == 422
    assert set(r.json()["error"]["fields"]) == missing
    assert h.count("enquiries") == 0


@pytest.mark.parametrize(
    ("change", "field"),
    [({"kind": "complaint"}, "kind"), ({"email": "not-an-email"}, "email"), ({"name": "A"}, "name"),
     ({"message": "x" * 2001}, "message"), ({"enquiry_type": "bribe"}, "enquiry_type"), ({"admin": True}, "admin"),
     ({"phone": "call me"}, "phone"), ({"name": "Asha\r\nBcc: victim@example.com"}, "name"), ({"company": "Acme\x00Ltd"}, "company"),
     ({"client_token": "short"}, "client_token")],
    ids=["kind", "email", "name", "message_length", "enquiry_type", "extra_field", "phone", "newline_in_name", "control_char",
         "client_token"],
)
def test_invalid_input_is_rejected_with_field_errors(browser, h, change, field):
    r = submit(browser(), {**BUSINESS, **change})
    assert r.status_code == 422
    assert field in r.json()["error"]["fields"]
    assert h.count("enquiries") == 0


def test_too_many_product_interests(browser, h):
    r = submit(browser(), {**QUOTE, "product_interests": [f"Product {i}" for i in range(11)]})
    assert r.status_code == 422 and "product_interests" in r.json()["error"]["fields"]


def test_honeypot_rejects_automated_submissions(browser, h):
    r = submit(browser(), {**CONTACT, "website": "http://spam.example"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "submission_rejected"
    assert h.count("enquiries") == 0
    assert h.count("audit_logs", {"action": "enquiry.rejected_spam"}) == 1


def test_cross_origin_and_missing_csrf_are_refused(browser, h):
    assert submit(browser(), CONTACT, origin="https://evil.example").status_code == 403
    assert submit(browser(), CONTACT, csrf=False).status_code == 403
    assert h.count("enquiries") == 0


def test_rate_limited_per_ip_and_per_email(browser, h):
    b = browser()
    for i in range(3):
        assert submit(b, {**CONTACT, "message": f"Question {i}"}).status_code == 201
    r = submit(b, {**CONTACT, "message": "Question 3"})  # fourth from the same email within the hour
    assert r.status_code == 429 and "Retry-After" in r.headers
    assert submit(b, {**CONTACT, "email": "other@example.com"}).status_code == 201
    assert submit(b, {**CONTACT, "email": "third@example.com"}).status_code == 429  # sixth from this IP
    assert h.count("enquiries") == 4


# ---------------------------------------------------------------- duplicates

def test_same_client_token_returns_the_stored_enquiry(browser, h):
    b = browser()
    payload = {**QUOTE, "client_token": "3f1c2b7e-9a41-4d1e-8c55-0f2b6d1a9e77"}
    first = submit(b, payload)
    again = submit(b, payload)  # a double click or a retry after a dropped connection
    assert first.status_code == 201 and again.status_code == 200
    assert again.json()["duplicate"] is True and again.json()["reference"] == first.json()["reference"]
    assert h.count("enquiries") == 1
    assert h.count("audit_logs", {"action": "enquiry.duplicate"}) == 1


def test_same_answers_within_a_day_are_not_stored_twice(browser, h):
    first = submit(browser(), BUSINESS)
    again = submit(browser(), {**BUSINESS, "email": "ASHA@himalayan.example", "message": "  We need amoxicillin   capsules every QUARTER."})
    assert again.status_code == 200 and again.json() == {**again.json(), "duplicate": True, "reference": first.json()["reference"]}
    assert h.count("enquiries") == 1
    h.update("enquiries", {}, {"$set": {"created_at": datetime.now(UTC) - timedelta(hours=25)}})
    assert submit(browser(), BUSINESS).status_code == 201  # a day later it is a new enquiry
    assert h.count("enquiries") == 2


def test_reused_token_with_new_answers_is_a_new_enquiry(browser, h):
    token = "8d0a6c3e-1b2f-4e5d-9a7b-c1d2e3f40516"
    submit(browser(), {**CONTACT, "client_token": token})
    r = submit(browser(), {**CONTACT, "message": "A different question", "client_token": token})
    assert r.status_code == 201 and r.json()["duplicate"] is False
    assert h.count("enquiries") == 2 and h.count("enquiries", {"client_token": None}) == 1


def test_duplicates_do_not_use_up_the_rate_limit(browser, h):
    b = browser()
    for _ in range(8):
        assert submit(b, CONTACT).status_code in (200, 201)
    assert submit(b, {**CONTACT, "message": "Another question"}).status_code == 201
    assert h.count("enquiries") == 2


# ---------------------------------------------------------------- notifications

def test_enquiry_staff_are_notified_in_app_and_by_email(browser, h):
    sales = staff(browser, h)
    inventory = staff(browser, h, "inventory_admin")
    submit(browser(), QUOTE)
    stored = only_enquiry(h)
    notes = sales.get("/api/admin/notifications").json()["items"]
    assert notes[0]["kind"] == "enquiry.received" and f"ENQ-{YEAR}-00001" in notes[0]["title"]
    assert notes[0]["link"] == f"/admin/enquiries/{stored['_id']}"
    assert all(n["kind"] != "enquiry.received" for n in inventory.get("/api/admin/notifications").json()["items"])
    sales_email = h.find_one("users", {"role": "sales_admin"})["email"]
    mail = h.last_email(sales_email)
    assert mail["subject"] == f"New website enquiry ENQ-{YEAR}-00001"  # visitor input never reaches a header
    assert "Nairobi Pharma Distributors" in mail["text"] and f"/admin/enquiries/{stored['_id']}" in mail["text"]
    assert h.count("email_outbox", {"to": h.find_one("users", {"role": "inventory_admin"})["email"]}) == 0
    assert stored["notification"]["status"] == "sent" and stored["notification"]["emails_sent"] == 1


def test_nothing_is_emailed_to_the_visitor(browser, h):
    staff(browser, h)
    submit(browser(), CONTACT)
    assert h.count("email_outbox", {"to": CONTACT["email"].lower()}) == 0


def test_team_inbox_gets_a_copy_when_configured(browser, h, settings, monkeypatch):
    monkeypatch.setattr(settings, "enquiry_notify_email", "sales@company.example")
    submit(browser(), QUOTE)
    assert h.last_email("sales@company.example")["subject"] == f"New website enquiry ENQ-{YEAR}-00001"
    assert only_enquiry(h)["notification"]["status"] == "sent"


def test_email_failure_keeps_the_enquiry_and_is_recorded(browser, h, monkeypatch):
    staff(browser, h)

    async def broken(*args, **kwargs):
        raise OSError("SMTP relay unreachable")

    monkeypatch.setattr(emailer, "send", broken)
    r = submit(browser(), QUOTE)
    assert r.status_code == 201 and r.json()["duplicate"] is False
    stored = only_enquiry(h)
    assert stored["reference"] == r.json()["reference"]
    n = stored["notification"]
    assert n["status"] == "partial" and n["in_app"] == 1 and n["emails_failed"] == 1 and "OSError" in n["error"]
    assert "relay" not in n["error"]  # only the error type is kept, never server details


def test_total_notification_failure_still_stores_the_enquiry(browser, h, monkeypatch):
    staff(browser, h)

    async def broken(*args, **kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr(emailer, "send", broken)
    monkeypatch.setattr(enquiries_router, "notify_staff", broken)
    r = submit(browser(), CONTACT)
    assert r.status_code == 201
    assert only_enquiry(h)["notification"]["status"] == "failed"


def test_no_recipients_is_flagged(browser, h):
    submit(browser(), CONTACT)
    n = only_enquiry(h)["notification"]
    assert n["status"] == "failed" and "no staff" in n["error"]


# ---------------------------------------------------------------- staff: list and detail

def test_staff_list_filter_and_search(browser, h):
    v = browser()
    for payload in (CONTACT, BUSINESS, QUOTE):
        submit(v, payload)
    sales = staff(browser, h)
    data = sales.get("/api/admin/enquiries").json()
    assert data["total"] == 3 and data["status_counts"] == {
        "new": 3, "pending": 0, "in_progress": 0, "contacted": 0, "qualified": 0, "converted": 0, "rejected": 0, "closed": 0
    }
    assert data["summary"] == {
        "total": 3, "active": 3, "archived": 0,
        "new": 3, "pending": 0, "in_progress": 0, "contacted": 0, "qualified": 0, "converted": 0, "rejected": 0, "closed": 0, "deleted": 0,
    }
    assert [e["kind"] for e in data["items"]] == ["quote", "business", "contact"]  # newest first
    assert sales.get("/api/admin/enquiries?kind=quote").json()["total"] == 1
    assert sales.get("/api/admin/enquiries?q=nairobi").json()["items"][0]["kind"] == "quote"
    assert sales.get("/api/admin/enquiries?q=4000000").json()["items"][0]["kind"] == "business"  # phone
    assert sales.get("/api/admin/enquiries?q=.*").json()["total"] == 0  # the search is literal, not a regex
    assert sales.get("/api/admin/enquiries?assigned=unassigned").json()["total"] == 3
    assert sales.get("/api/admin/enquiries?assigned=me").json()["total"] == 0
    assert sales.get("/api/admin/enquiries?status=bogus").status_code == 422
    for field in ("fingerprint", "client_token", "source_ip_hash"):
        assert field not in str(data)


def test_staff_detail(browser, h):
    sales = staff(browser, h)
    submit(browser(), {**QUOTE, "phone": "+254 20 1234567"})
    e = sales.get("/api/admin/enquiries").json()["items"][0]
    detail = sales.get(f"/api/admin/enquiries/{e['id']}").json()["enquiry"]
    assert detail["phone"] == "+254 20 1234567" and detail["product_interests"] == ["Amoxicillin Capsules 500 mg"]
    assert detail["history"][0]["event"] == "received" and detail["notes"] == []
    assert detail["notification"]["status"] == "sent"
    assert "fingerprint" not in detail and "source_ip_hash" not in detail
    assert sales.get("/api/admin/enquiries/000000000000000000000000").status_code == 404
    assert sales.get("/api/admin/enquiries/not-an-id").status_code == 404


# ---------------------------------------------------------------- staff: status, assignment, notes

def _first(sales):
    return sales.get("/api/admin/enquiries").json()["items"][0]["id"]


def test_status_updates_are_versioned_and_audited(browser, h):
    submit(browser(), BUSINESS)
    sales = staff(browser, h)
    eid = _first(sales)
    r = sales.post(f"/api/admin/enquiries/{eid}/status", json={"status": "contacted", "note": "Replied with a price list.", "version": 1})
    assert r.status_code == 200
    e = r.json()["enquiry"]
    assert e["status"] == "contacted" and e["version"] == 2
    assert e["history"][-1] == {**e["history"][-1], "event": "status_changed", "detail": "New → Contacted", "by": "Test sales_admin"}
    assert e["notes"][0]["text"] == "Replied with a price list."
    assert sales.post(f"/api/admin/enquiries/{eid}/status", json={"status": "qualified", "version": 1}).status_code == 409
    assert sales.post(f"/api/admin/enquiries/{eid}/status", json={"status": "contacted", "version": 2}).status_code == 422  # unchanged
    assert sales.post(f"/api/admin/enquiries/{eid}/status", json={"status": "new", "version": 2}).status_code == 422  # never back to new
    for version, status in ((2, "qualified"), (3, "converted"), (4, "closed")):
        assert sales.post(f"/api/admin/enquiries/{eid}/status", json={"status": status, "version": version}).json()["enquiry"]["status"] == status
    logs = [a for a in h.run(lambda: h.db.audit_logs.find({"action": "enquiry.status_changed"}).sort("_id", 1).to_list())]
    assert [(a["before"]["status"], a["after"]["status"]) for a in logs] == \
        [("new", "contacted"), ("contacted", "qualified"), ("qualified", "converted"), ("converted", "closed")]
    assert logs[0]["reason"] == "Replied with a price list."


def test_assign_staff(browser, h):
    submit(browser(), QUOTE)
    sales = staff(browser, h)
    colleague = staff(browser, h)
    inventory = staff(browser, h, "inventory_admin")
    eid = _first(sales)
    people = sales.get("/api/admin/enquiries/assignees").json()["items"]
    assert {p["id"] for p in people} == {sales.user_id, colleague.user_id}  # only staff who handle enquiries
    r = sales.post(f"/api/admin/enquiries/{eid}/assign", json={"user_id": colleague.user_id, "version": 1})
    assert r.status_code == 200
    e = r.json()["enquiry"]
    assert e["assigned_to"]["id"] == colleague.user_id and e["history"][-1]["event"] == "assigned"
    assert colleague.get("/api/admin/notifications").json()["items"][0]["kind"] == "enquiry.assigned"
    assert colleague.get("/api/admin/enquiries?assigned=me").json()["total"] == 1
    bad = sales.post(f"/api/admin/enquiries/{eid}/assign", json={"user_id": inventory.user_id, "version": 2})
    assert bad.status_code == 422 and "user_id" in bad.json()["error"]["fields"]
    assert sales.post(f"/api/admin/enquiries/{eid}/assign", json={"user_id": colleague.user_id, "version": 2}).status_code == 422
    assert sales.post(f"/api/admin/enquiries/{eid}/assign", json={"user_id": None, "version": 1}).status_code == 409
    unassigned = sales.post(f"/api/admin/enquiries/{eid}/assign", json={"user_id": None, "version": 2}).json()["enquiry"]
    assert unassigned["assigned_to"] is None and unassigned["history"][-1]["detail"] == "Unassigned"
    assert h.count("audit_logs", {"action": "enquiry.assigned"}) == 2


def test_internal_notes(browser, h):
    submit(browser(), CONTACT)
    sales = staff(browser, h)
    eid = _first(sales)
    assert sales.post(f"/api/admin/enquiries/{eid}/notes", json={"note": "   "}).status_code == 422
    sales.post(f"/api/admin/enquiries/{eid}/notes", json={"note": "Called; they will send a product list."})
    e = sales.post(f"/api/admin/enquiries/{eid}/notes", json={"note": "List received."}).json()["enquiry"]
    assert [n["text"] for n in e["notes"]] == ["List received.", "Called; they will send a product list."]  # newest first
    assert e["history"][-1]["event"] == "note_added" and e["version"] == 3
    assert h.count("audit_logs", {"action": "enquiry.note_added"}) == 2
    # Internal notes never reach the public API: a repeat submission answers only with the reference.
    again = submit(browser(), CONTACT).json()
    assert set(again) == {"reference", "duplicate", "message"}


# ---------------------------------------------------------------- access

def test_admin_access_is_limited_to_enquiry_staff(browser, h):
    submit(browser(), CONTACT)
    eid = str(only_enquiry(h)["_id"])
    paths = ["/api/admin/enquiries", "/api/admin/enquiries/assignees", f"/api/admin/enquiries/{eid}"]
    writes = [(f"/api/admin/enquiries/{eid}/status", {"status": "contacted", "version": 1}),
              (f"/api/admin/enquiries/{eid}/assign", {"user_id": None, "version": 1}),
              (f"/api/admin/enquiries/{eid}/notes", {"note": "x"})]
    anonymous = browser()
    for path in paths:
        assert anonymous.get(path).status_code == 401
    buyer = browser()
    registered_buyer(buyer, h, "buyer@example.com")
    others = [buyer] + [staff(browser, h, role) for role in ("compliance_admin", "inventory_admin", "finance_admin")]
    for b in others:
        for path in paths:
            assert b.get(path).status_code == 403, path
        for path, body in writes:
            assert b.post(path, json=body).status_code == 403, path
    assert staff(browser, h, "super_admin").get(f"/api/admin/enquiries/{eid}").status_code == 200
    stored = only_enquiry(h)
    assert stored["status"] == "new" and stored["notes"] == [] and stored["version"] == 1


# ---------------------------------------------------------------- full enquiry management (create, edit, priority, archive, delete, export, permissions)

def test_create_and_edit_enquiry_with_versioning_and_audit(browser, h):
    sales = staff(browser, h, "sales_admin")
    r = sales.post(
        "/api/admin/enquiries",
        json={
            "kind": "business",
            "name": " =Nairobi Hospital",
            "contact_person": "Dr. Jane Wanjiku",
            "company": "Nairobi Regional Hospital",
            "email": "procurement@nairobi.example",
            "phone": "+254 20 5550199",
            "country": "Kenya",
            "city": "Nairobi",
            "address": "Upper Hill Road",
            "enquiry_type": "sourcing",
            "subject": "Quarterly anti-infectives supply",
            "product_interests": ["Amoxicillin 500 mg"],
            "quantity": "100,000 capsules",
            "message": "Please share availability and documentation requirements.",
            "priority": "high",
            "status": "pending",
            "follow_up_date": "2027-01-15",
            "assigned_to": sales.user_id,
        },
    )
    assert r.status_code == 201, r.text
    e = r.json()["enquiry"]
    assert e["reference"] == f"ENQ-{YEAR}-00001"
    assert e["priority"] == "high" and e["status"] == "pending"
    assert e["city"] == "Nairobi" and e["address"] == "Upper Hill Road"
    assert e["contact_person"] == "Dr. Jane Wanjiku" and e["subject"] == "Quarterly anti-infectives supply"
    assert e["follow_up_date"] == "2027-01-15"
    assert e["created_by"]["id"] == sales.user_id and e["updated_by"]["id"] == sales.user_id
    assert e["notification"]["status"] == "not_applicable"
    assert h.count("audit_logs", {"action": "enquiry.created"}) == 1

    # Edit with stale version -> 409; valid version -> 200 and clears optional field to null.
    eid = e["id"]
    assert sales.patch(f"/api/admin/enquiries/{eid}", json={"version": 99, "city": "Mombasa"}).status_code == 409
    edited = sales.patch(
        f"/api/admin/enquiries/{eid}",
        json={"version": 1, "city": "Mombasa", "follow_up_date": None, "subject": "Updated subject"},
    )
    assert edited.status_code == 200, edited.text
    updated = edited.json()["enquiry"]
    assert updated["city"] == "Mombasa" and updated["follow_up_date"] is None and updated["subject"] == "Updated subject"
    assert updated["version"] == 2
    edit_log = h.find_one("audit_logs", {"action": "enquiry.edited"})
    assert edit_log["before"]["city"] == "Nairobi" and edit_log["after"]["city"] == "Mombasa"


def test_priority_and_validated_status_transitions(browser, h):
    submit(browser(), BUSINESS)
    sales = staff(browser, h)
    eid = _first(sales)

    pr = sales.post(f"/api/admin/enquiries/{eid}/priority", json={"priority": "urgent", "reason": "Tender deadline.", "version": 1})
    assert pr.status_code == 200 and pr.json()["enquiry"]["priority"] == "urgent"
    assert sales.post(f"/api/admin/enquiries/{eid}/priority", json={"priority": "urgent", "version": 2}).status_code == 422
    assert h.count("audit_logs", {"action": "enquiry.priority_changed"}) == 1

    # Move through new -> in_progress -> qualified -> converted; converted cannot go back to rejected.
    assert sales.post(f"/api/admin/enquiries/{eid}/status", json={"status": "in_progress", "version": 2}).status_code == 200
    assert sales.post(f"/api/admin/enquiries/{eid}/status", json={"status": "qualified", "version": 3}).status_code == 200
    assert sales.post(f"/api/admin/enquiries/{eid}/status", json={"status": "converted", "version": 4}).status_code == 200
    bad = sales.post(f"/api/admin/enquiries/{eid}/status", json={"status": "rejected", "version": 5})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_transition"


def test_archive_restore_and_retention_protected_delete(browser, h):
    submit(browser(), BUSINESS)
    submit(browser(), CONTACT)
    sales = staff(browser, h, "sales_admin")
    boss = staff(browser, h, "super_admin")

    rows = sales.get("/api/admin/enquiries").json()["items"]
    biz_id = next(x["id"] for x in rows if x["kind"] == "business")
    con_id = next(x["id"] for x in rows if x["kind"] == "contact")

    # Archive business enquiry -> disappears from active list, appears in archived list, blocks edits.
    arc = sales.post(f"/api/admin/enquiries/{biz_id}/archive", json={"reason": "Duplicate distributor request.", "version": 1})
    assert arc.status_code == 200 and arc.json()["enquiry"]["archived"] is True
    assert arc.json()["enquiry"]["archived_by"]["id"] == sales.user_id
    assert sales.get("/api/admin/enquiries").json()["total"] == 1
    assert sales.get("/api/admin/enquiries?archived=archived").json()["total"] == 1
    assert sales.patch(f"/api/admin/enquiries/{biz_id}", json={"version": 2, "subject": "Blocked"}).status_code == 409

    # Restore -> back in active queue.
    res = sales.post(f"/api/admin/enquiries/{biz_id}/restore", json={"reason": "Buyer followed up again.", "version": 2})
    assert res.status_code == 200 and res.json()["enquiry"]["archived"] is False
    assert res.json()["enquiry"]["restored_by"]["id"] == sales.user_id
    assert sales.get("/api/admin/enquiries").json()["total"] == 2

    # Sales lacks delete permission by default.
    assert sales.delete(f"/api/admin/enquiries/{con_id}", json={"reason": "Spam test", "version": 1}).status_code == 403

    # Active enquiry cannot be deleted even by super_admin until closed/rejected/archived.
    assert boss.delete(f"/api/admin/enquiries/{con_id}", json={"reason": "Remove active", "version": 1}).status_code == 409

    # Qualified/converted enquiries can NEVER be deleted even if archived.
    sales.post(f"/api/admin/enquiries/{biz_id}/status", json={"status": "qualified", "version": 3})
    sales.post(f"/api/admin/enquiries/{biz_id}/archive", json={"reason": "Old qualified record.", "version": 4})
    assert boss.delete(f"/api/admin/enquiries/{biz_id}", json={"reason": "Trying to purge", "version": 5}).status_code == 409

    # Rejected enquiry CAN be soft-deleted by super_admin and keeps audit/DB record.
    sales.post(f"/api/admin/enquiries/{con_id}/status", json={"status": "rejected", "version": 1})
    deleted = boss.delete(f"/api/admin/enquiries/{con_id}", json={"reason": "Out of scope spam inquiry.", "version": 2})
    assert deleted.status_code == 200 and deleted.json()["deleted"] is True
    assert boss.get(f"/api/admin/enquiries/{con_id}").status_code == 404
    assert h.find_one("enquiries", {"reference": f"ENQ-{YEAR}-00002"})["deleted_at"] is not None
    assert h.count("audit_logs", {"action": "enquiry.deleted"}) == 1


def test_list_filters_sorting_attachments_and_csv_export(browser, h):
    sales = staff(browser, h, "sales_admin")
    sales.post(
        "/api/admin/enquiries",
        json={"kind": "quote", "name": "=EvilName", "email": "alpha@ke.example", "country": "Kenya", "priority": "urgent", "message": "Need quote"},
    )
    sales.post(
        "/api/admin/enquiries",
        json={"kind": "business", "name": "Beta Pharma", "email": "beta@np.example", "country": "Nepal", "priority": "low", "message": "Need dossier"},
    )
    assert sales.get("/api/admin/enquiries?country=Kenya&priority=urgent").json()["total"] == 1
    today = date.today().isoformat()
    assert sales.get(f"/api/admin/enquiries?from={today}&to={today}").json()["total"] == 2
    ordered = [x["name"] for x in sales.get("/api/admin/enquiries?sort=name&order=asc").json()["items"]]
    assert ordered == ["=EvilName", "Beta Pharma"]

    # Attachments upload & download
    eid = sales.get("/api/admin/enquiries?country=Kenya").json()["items"][0]["id"]
    up = sales.post(
        f"/api/admin/enquiries/{eid}/attachments",
        data={"document_types": ["product_list"]},
        files=[("documents", ("list.pdf", PDF, "application/pdf"))],
    )
    assert up.status_code == 201 and len(up.json()["enquiry"]["attachments"]) == 1
    att_id = up.json()["enquiry"]["attachments"][0]["id"]
    dl = sales.get(f"/api/admin/enquiries/{eid}/attachments/{att_id}")
    assert dl.status_code == 200 and dl.content == PDF

    # CSV export escapes spreadsheet formulas and audits export
    exp = sales.get("/api/admin/exports/enquiries?country=Kenya")
    assert exp.status_code == 200 and exp.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(exp.text)))
    assert rows[0][0] == "reference" and len(rows) == 2
    assert rows[1][4].startswith("'=EvilName")
    assert h.count("audit_logs", {"action": "enquiry.exported"}) == 1


def test_role_permission_management_view_only_and_escalation_guard(browser, h):
    submit(browser(), BUSINESS)
    sales = staff(browser, h, "sales_admin")
    boss = staff(browser, h, "super_admin")
    inv = staff(browser, h, "inventory_admin")
    eid = _first(sales)
    sales.post(f"/api/admin/enquiries/{eid}/notes", json={"note": "Confidential pricing call."})

    # Sales cannot manage permissions.
    assert sales.get("/api/admin/enquiries/permissions").status_code == 403
    assert sales.put("/api/admin/enquiries/permissions/inventory_admin", json={"permissions": ["enquiries:view"]}).status_code == 403

    # Grant inventory_admin ONLY enquiries:view (no view_notes, no edit, no assign, no export).
    upd = boss.put(
        "/api/admin/enquiries/permissions/inventory_admin",
        json={"permissions": ["enquiries:view"], "reason": "Read-only enquiry visibility for stock check."},
    )
    assert upd.status_code == 200
    assert "enquiries:view" in inv.get("/api/auth/me").json()["user"]["permissions"]

    # Inventory admin can view list and detail, but internal notes are hidden!
    assert inv.get("/api/admin/enquiries").status_code == 200
    detail = inv.get(f"/api/admin/enquiries/{eid}").json()["enquiry"]
    assert detail["notes"] == [] and detail["notes_hidden"] is True

    # View-only staff cannot call any mutation or export endpoint directly (403).
    assert inv.post("/api/admin/enquiries", json={"kind": "contact", "name": "X", "email": "x@e.com", "message": "hi"}).status_code == 403
    assert inv.patch(f"/api/admin/enquiries/{eid}", json={"version": 2, "subject": "Hack"}).status_code == 403
    assert inv.post(f"/api/admin/enquiries/{eid}/status", json={"status": "contacted", "version": 2}).status_code == 403
    assert inv.post(f"/api/admin/enquiries/{eid}/priority", json={"priority": "high", "version": 2}).status_code == 403
    assert inv.post(f"/api/admin/enquiries/{eid}/assign", json={"user_id": None, "version": 2}).status_code == 403
    assert inv.post(f"/api/admin/enquiries/{eid}/notes", json={"note": "Unauthorized"}).status_code == 403
    assert inv.post(f"/api/admin/enquiries/{eid}/archive", json={"reason": "Unauthorized", "version": 2}).status_code == 403
    assert inv.delete(f"/api/admin/enquiries/{eid}", json={"reason": "Unauthorized", "version": 2}).status_code == 403
    assert inv.get("/api/admin/exports/enquiries").status_code == 403

    # Escalation guard: give compliance_admin manage_permissions (without delete), then verify it cannot grant delete.
    boss.put(
        "/api/admin/enquiries/permissions/compliance_admin",
        json={"permissions": ["enquiries:view", "enquiries:manage_permissions"]},
    )
    comp = staff(browser, h, "compliance_admin")
    esc = comp.put(
        "/api/admin/enquiries/permissions/finance_admin",
        json={"permissions": ["enquiries:view", "enquiries:delete"]},
    )
    assert esc.status_code == 403 and esc.json()["error"]["code"] == "escalation"
    assert h.count("audit_logs", {"action": "enquiry.permissions_updated", "outcome": "denied"}) == 1

    # Super admin cannot strip manage_permissions from super_admin.
    lockout = boss.put("/api/admin/enquiries/permissions/super_admin", json={"permissions": ["enquiries:view"]})
    assert lockout.status_code == 409


def test_communication_log_is_staff_only_and_permissioned(browser, h):
    submit(browser(), BUSINESS)
    sales = staff(browser, h, "sales_admin")
    boss = staff(browser, h, "super_admin")
    eid = _first(sales)
    today = date.today().isoformat()
    logged = sales.post(f"/api/admin/enquiries/{eid}/communications",
                        json={"channel": "phone", "direction": "outbound", "summary": "Called the buyer; they want a dossier."})
    assert logged.status_code == 200, logged.text
    comm = logged.json()["enquiry"]["communications"]
    assert comm == [{"channel": "phone", "direction": "outbound", "summary": "Called the buyer; they want a dossier.",
                     "occurred_on": today, "by": "Test sales_admin", "at": comm[0]["at"]}]
    assert logged.json()["enquiry"]["history"][-1]["event"] == "communication_logged"
    # Validation: unknown channel, too short, future date.
    tomorrow2 = (date.today() + timedelta(days=3)).isoformat()
    for bad in ({"channel": "fax", "summary": "Sent a fax today."}, {"channel": "email", "summary": "Hi"},
                {"channel": "email", "summary": "Emailed the price list.", "occurred_on": tomorrow2}):
        assert sales.post(f"/api/admin/enquiries/{eid}/communications", json=bad).status_code == 422
    # The audit keeps what happened, never the summary text.
    entry = h.find_one("audit_logs", {"action": "enquiry.communication_logged"})
    assert entry["metadata"]["channel"] == "phone" and "dossier" not in str(entry)
    # A view-only role cannot log, and does not see the communication history.
    boss.put("/api/admin/enquiries/permissions/inventory_admin", json={"permissions": ["enquiries:view"], "reason": "Read-only access."})
    inv = staff(browser, h, "inventory_admin")
    assert inv.post(f"/api/admin/enquiries/{eid}/communications", json={"channel": "email", "summary": "Not allowed here."}).status_code == 403
    assert inv.get(f"/api/admin/enquiries/{eid}").json()["enquiry"]["communications"] == []
    # Archived enquiries are read-only.
    version = sales.get(f"/api/admin/enquiries/{eid}").json()["enquiry"]["version"]
    sales.post(f"/api/admin/enquiries/{eid}/archive", json={"reason": "No longer active.", "version": version})
    assert sales.post(f"/api/admin/enquiries/{eid}/communications", json={"channel": "email", "summary": "After archive."}).status_code == 409


def test_deleted_enquiries_can_be_listed_and_restored_with_permission(browser, h):
    submit(browser(), CONTACT)
    sales = staff(browser, h, "sales_admin")
    boss = staff(browser, h, "super_admin")
    eid = _first(sales)
    sales.post(f"/api/admin/enquiries/{eid}/status", json={"status": "rejected", "version": 1})
    assert boss.delete(f"/api/admin/enquiries/{eid}", json={"reason": "Spam submission.", "version": 2}).status_code == 200
    assert sales.get("/api/admin/enquiries").json()["total"] == 0
    # Sales holds the restore permission by default; a role without it cannot list or restore deleted enquiries.
    deleted = sales.get("/api/admin/enquiries?archived=deleted").json()
    assert deleted["total"] == 1 and deleted["items"][0]["delete_reason"] == "Spam submission." and deleted["summary"]["deleted"] == 1
    boss.put("/api/admin/enquiries/permissions/inventory_admin", json={"permissions": ["enquiries:view"], "reason": "Read-only access."})
    inv = staff(browser, h, "inventory_admin")
    assert inv.get("/api/admin/enquiries?archived=deleted").status_code == 403
    assert inv.get("/api/admin/enquiries").json()["summary"]["deleted"] is None
    assert inv.post(f"/api/admin/enquiries/{eid}/undelete", json={"reason": "Trying to restore."}).status_code == 403
    # Restore needs a reason, brings it back as it was, and is audited.
    assert sales.post(f"/api/admin/enquiries/{eid}/undelete", json={"reason": "no"}).status_code == 422
    back = sales.post(f"/api/admin/enquiries/{eid}/undelete", json={"reason": "Deleted by mistake."})
    assert back.status_code == 200 and back.json()["enquiry"]["status"] == "rejected"
    assert back.json()["enquiry"]["history"][-1]["event"] == "undeleted"
    assert sales.get("/api/admin/enquiries").json()["total"] == 1
    assert sales.post(f"/api/admin/enquiries/{eid}/undelete", json={"reason": "Deleted by mistake."}).status_code == 409
    e = h.find_one("audit_logs", {"action": "enquiry.undeleted"})
    assert e["reason"] == "Deleted by mistake." and e["before"]["delete_reason"] == "Spam submission."


def test_only_super_admin_changes_the_super_admin_role_policy(browser, h):
    boss = staff(browser, h, "super_admin")
    all_perms = [p["key"] for p in boss.get("/api/admin/enquiries/permissions").json()["permissions"]]
    # Give sales every enquiry permission, including managing permissions.
    assert boss.put("/api/admin/enquiries/permissions/sales_admin", json={"permissions": all_perms}).status_code == 200
    sales = staff(browser, h, "sales_admin")
    attempt = sales.put("/api/admin/enquiries/permissions/super_admin",
                        json={"permissions": ["enquiries:view", "enquiries:manage_permissions"]})
    assert attempt.status_code == 403 and attempt.json()["error"]["code"] == "protected_role"
    assert h.count("audit_logs", {"action": "enquiry.permissions_updated", "outcome": "denied"}) == 1
    # Sales can still configure the other roles within its own scope.
    assert sales.put("/api/admin/enquiries/permissions/finance_admin", json={"permissions": ["enquiries:view"]}).status_code == 200
