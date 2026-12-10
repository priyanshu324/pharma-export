"""Buyer approval workflow, suspension, audit trail and staff management."""

from .conftest import PDF, registered_buyer

NOTE = "Please upload your current drug import licence."


def _compliance(browser, h):
    c = browser()
    assert c.login(h.create_staff("compliance_admin")).status_code == 200
    return c


def test_approval_requires_verified_email(browser, h):
    buyer = browser()
    org = registered_buyer(buyer, h, "unv@example.com", verify=False, login=False)
    c = _compliance(browser, h)
    r = c.post(f"/api/admin/buyers/{org}/decision", json={"action": "approve"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "email_unverified"


def test_review_queue_lists_and_filters(browser, h):
    registered_buyer(browser(), h, "q1@example.com", login=False)
    c = _compliance(browser, h)
    data = c.get("/api/admin/buyers?status=pending").json()
    assert data["total"] == 1 and data["items"][0]["document_count"] == 1
    assert data["items"][0]["contact"]["email"] == "q1@example.com"
    assert c.get("/api/admin/buyers?status=approved").json()["total"] == 0
    assert c.get("/api/admin/buyers?q=himalayan").json()["total"] == 1
    assert c.get("/api/admin/buyers?q=.*").json()["total"] == 0  # input is escaped, not a regex
    assert c.get("/api/admin/buyers?status=vip").status_code == 422


def test_request_info_resubmit_approve_then_catalogue(browser, h):
    buyer = browser()
    org = registered_buyer(buyer, h, "flow@example.com")
    c = _compliance(browser, h)

    detail = c.get(f"/api/admin/buyers/{org}").json()
    assert set(detail["allowed_actions"]) == {"approve", "reject", "request_info", "suspend"}
    doc_id = detail["documents"][0]["id"]
    assert c.get(f"/api/admin/buyers/{org}/documents/{doc_id}").content == PDF

    no_note = c.post(f"/api/admin/buyers/{org}/decision", json={"action": "request_info"})
    assert no_note.status_code == 422
    assert c.post(f"/api/admin/buyers/{org}/decision", json={"action": "request_info", "note": NOTE}).status_code == 200

    me = buyer.get("/api/auth/me").json()
    assert me["organization"]["verification_status"] == "info_requested"
    assert me["organization"]["message"] == NOTE
    assert "We need more information" in h.last_email("flow@example.com")["subject"]

    files = [("documents", ("licence.pdf", PDF, "application/pdf"))]
    up = buyer.post("/api/buyer/organization/documents", data={"document_types": ["importer_licence"]}, files=files)
    assert up.status_code == 201 and len(up.json()["documents"]) == 2
    assert buyer.post("/api/buyer/organization/resubmit", json={"note": "Uploaded the licence."}).status_code == 200
    assert buyer.post("/api/buyer/organization/resubmit", json={}).status_code == 409  # already pending

    assert c.post(f"/api/admin/buyers/{org}/decision", json={"action": "approve"}).status_code == 200
    assert buyer.get("/api/catalogue/access").status_code == 200
    assert buyer.get("/api/auth/me").json()["catalogue_access"] is True
    assert "approved" in h.last_email("flow@example.com")["subject"]

    actions = [row["action"] for row in c.get(f"/api/admin/buyers/{org}/audit").json()["items"]]
    for expected in ["buyer.registered", "buyer.info_requested", "document.uploaded", "buyer.resubmitted", "buyer.approved", "document.downloaded"]:
        assert expected in actions


def test_rejected_buyer_stays_locked_out(browser, h):
    buyer = browser()
    org = registered_buyer(buyer, h, "rej@example.com")
    c = _compliance(browser, h)
    assert c.post(f"/api/admin/buyers/{org}/decision", json={"action": "reject", "note": "Registration could not be confirmed."}).status_code == 200
    assert buyer.get("/api/catalogue/access").status_code == 403
    assert buyer.post("/api/buyer/organization/resubmit", json={}).status_code == 409
    files = [("documents", ("x.pdf", PDF, "application/pdf"))]
    assert buyer.post("/api/buyer/organization/documents", data={"document_types": ["other"]}, files=files).status_code == 409
    again = c.post(f"/api/admin/buyers/{org}/decision", json={"action": "approve"})
    assert again.status_code == 409 and again.json()["error"]["code"] == "invalid_transition"


def test_suspension_signs_buyer_out_and_reinstatement_restores_access(browser, h):
    buyer = browser()
    org = registered_buyer(buyer, h, "sus@example.com")
    c = _compliance(browser, h)
    c.post(f"/api/admin/buyers/{org}/decision", json={"action": "approve"})
    assert buyer.get("/api/catalogue/access").status_code == 200

    assert c.post(f"/api/admin/buyers/{org}/suspend", json={"note": "short"}).status_code == 422
    assert c.post(f"/api/admin/buyers/{org}/suspend", json={"note": "Licence expired; access paused."}).status_code == 200
    assert buyer.get("/api/auth/me").status_code == 401  # signed out everywhere
    buyer.login("sus@example.com")
    me = buyer.get("/api/auth/me").json()
    assert me["organization"]["verification_status"] == "suspended" and me["catalogue_access"] is False
    assert buyer.get("/api/catalogue/access").status_code == 403

    assert c.post(f"/api/admin/buyers/{org}/reinstate", json={"note": "Renewed licence received."}).status_code == 200
    assert buyer.get("/api/catalogue/access").status_code == 200
    assert h.find_one("organizations", {})["verification"]["status"] == "approved"


def test_concurrent_decisions_cannot_both_apply(browser, h):
    buyer = browser()
    org = registered_buyer(buyer, h, "race@example.com")
    a, b = _compliance(browser, h), _compliance(browser, h)
    assert a.post(f"/api/admin/buyers/{org}/decision", json={"action": "approve"}).status_code == 200
    assert b.post(f"/api/admin/buyers/{org}/decision", json={"action": "reject", "note": "Too late, already decided."}).status_code == 409


def test_super_admin_invites_staff_who_sets_their_own_password(browser, h):
    sa = browser()
    sa_email = h.create_staff("super_admin")
    sa.login(sa_email)
    r = sa.post("/api/admin/staff", json={"email": "Officer@Company.example.com", "full_name": "Compliance Officer", "role": "compliance_admin"})
    assert r.status_code == 201
    assert sa.post("/api/admin/staff", json={"email": "officer@company.example.com", "full_name": "Dup", "role": "sales_admin"}).status_code == 409
    assert sa.post("/api/admin/staff", json={"email": "x@company.example.com", "full_name": "Sneaky", "role": "buyer_admin"}).status_code == 422

    officer = browser()
    token = h.token_from_email("officer@company.example.com")
    # The invitation is not a password-reset link, and the account cannot sign in before it is accepted.
    assert officer.post("/api/auth/reset-password", json={"token": token, "password": "Desk-Review-Nepal-2026!"}).status_code == 400
    assert officer.post("/api/auth/accept-invitation", json={"token": token, "password": "Desk-Review-Nepal-2026!"}).status_code == 200
    me = officer.login("officer@company.example.com", "Desk-Review-Nepal-2026!").json()
    assert me["user"]["role"] == "compliance_admin" and me["user"]["is_staff"] is True

    user_id = me["user"]["id"]
    assert sa.patch(f"/api/admin/staff/{user_id}", json={"role": "finance_admin"}).status_code == 200
    assert officer.get("/api/auth/me").status_code == 401  # role change signs them out
    own_id = sa.get("/api/auth/me").json()["user"]["id"]
    assert sa.patch(f"/api/admin/staff/{own_id}", json={"status": "disabled"}).status_code == 409
    assert h.count("audit_logs", {"action": {"$in": ["staff.invited", "staff.role_changed"]}, "outcome": "success"}) == 2


def test_audit_log_endpoint(browser, h):
    registered_buyer(browser(), h, "aud@example.com")
    c = _compliance(browser, h)
    page = c.get("/api/admin/audit-logs?action=auth.login").json()
    assert page["total"] >= 1 and all(item["action"] == "auth.login" for item in page["items"])
