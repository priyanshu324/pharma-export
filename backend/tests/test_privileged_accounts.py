"""P7: creating or elevating a super administrator needs a second super administrator's approval (never the
requester), every step is audited and notified; the staff access review lists, exports and records reviews."""

from datetime import UTC, datetime, timedelta

from bson import ObjectId

from app.security.rbac import BUYER_ONLY, ROLE_PERMISSIONS, Permission, Role

from .test_staff import invite, login


def test_super_admin_invitation_waits_for_a_second_super_admin(browser, h):
    a, b = login(browser, h), login(browser, h)
    r = invite(a, email="boss2@company.example.com", role="super_admin")
    assert r.status_code == 202 and r.json()["approval_required"] is True
    req = r.json()["request"]
    assert req["status"] == "pending" and req["kind"] == "invite" and req["account"] == "boss2@company.example.com"
    # No account exists yet.
    assert h.find_one("users", {"email": "boss2@company.example.com"}) is None
    # A second identical request is refused while the first is open.
    assert invite(a, email="boss2@company.example.com", role="super_admin").json()["error"]["code"] == "request_pending"
    # The requester cannot approve it (refusal audited).
    r = a.post(f"/api/admin/staff/privileged-requests/{req['id']}/decision", json={"decision": "approve", "note": "Looks right."})
    assert r.status_code == 403 and r.json()["error"]["code"] == "four_eyes"
    assert h.count("audit_logs", {"action": "staff.privileged_decision", "outcome": "denied"}) == 1
    # The other super administrator was notified, and approves.
    b_id = h.find_one("users", {"email": b.email})["_id"]
    assert h.count("notifications", {"user_id": b_id, "kind": "staff.privileged_requested"}) == 1
    r = b.post(f"/api/admin/staff/privileged-requests/{req['id']}/decision", json={"decision": "approve", "note": "Confirmed with the director."})
    assert r.status_code == 200, r.text
    assert r.json()["request"]["status"] == "approved"
    user = h.find_one("users", {"email": "boss2@company.example.com"})
    assert user["role"] == "super_admin" and user["status"] == "invited"
    event = h.find_one("audit_logs", {"action": "staff.invited", "target.id": user["_id"]})
    assert event is not None and event["metadata"]["approved_by"] == b.user_id
    assert h.count("audit_logs", {"action": "staff.privileged_requested"}) == 1
    assert h.count("audit_logs", {"action": "staff.privileged_approved"}) == 1
    # Decided once only.
    again = b.post(f"/api/admin/staff/privileged-requests/{req['id']}/decision", json={"decision": "reject", "note": "Changed mind."})
    assert again.status_code == 409


def test_elevation_to_super_admin_needs_approval_and_can_be_rejected(browser, h):
    a, b = login(browser, h), login(browser, h)
    worker = login(browser, h, "sales_admin")
    r = a.post(f"/api/admin/staff/{worker.user_id}/role", json={"role": "super_admin", "reason": "Covering for the director."})
    assert r.status_code == 202, r.text
    assert h.find_one("users", {"email": worker.email})["role"] == "sales_admin"
    # The PATCH route goes the same way (the request already open is reported).
    assert a.patch(f"/api/admin/staff/{worker.user_id}", json={"role": "super_admin"}).json()["error"]["code"] == "request_pending"
    req = r.json()["request"]
    r = b.post(f"/api/admin/staff/privileged-requests/{req['id']}/decision", json={"decision": "reject", "note": "Not needed now."})
    assert r.status_code == 200 and r.json()["request"]["status"] == "rejected"
    assert h.find_one("users", {"email": worker.email})["role"] == "sales_admin"
    # A new request after the rejection, approved this time: the role changes, sessions are revoked, the audit names both.
    req = a.post(f"/api/admin/staff/{worker.user_id}/role", json={"role": "super_admin", "reason": "Approved by the board."}).json()["request"]
    r = b.post(f"/api/admin/staff/privileged-requests/{req['id']}/decision", json={"decision": "approve", "note": "Board minute 12."})
    assert r.status_code == 200, r.text
    target = h.find_one("users", {"email": worker.email})
    assert target["role"] == "super_admin"
    event = h.find_one("audit_logs", {"action": "staff.role_changed", "target.id": target["_id"]})
    assert event["metadata"]["approved_by"] == b.user_id and event["after"]["role"] == "super_admin"
    assert worker.get("/api/auth/me").status_code == 401


def test_only_super_admins_decide_and_requests_expire_and_cancel(browser, h, monkeypatch):
    a = login(browser, h)
    worker = login(browser, h, "sales_admin")
    req = a.post(f"/api/admin/staff/{worker.user_id}/role", json={"role": "super_admin"}).json()["request"]
    # Someone with every permission who is not a super administrator still cannot decide.
    monkeypatch.setitem(ROLE_PERMISSIONS, Role.COMPLIANCE_ADMIN, frozenset(Permission) - BUYER_ONLY)
    peer = login(browser, h, "compliance_admin")
    r = peer.post(f"/api/admin/staff/privileged-requests/{req['id']}/decision", json={"decision": "approve", "note": "Fine by me."})
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"
    # Only the requester cancels.
    assert peer.post(f"/api/admin/staff/privileged-requests/{req['id']}/cancel").status_code == 409
    r = a.post(f"/api/admin/staff/privileged-requests/{req['id']}/cancel")
    assert r.status_code == 200 and r.json()["request"]["status"] == "cancelled"
    # An expired request cannot be approved.
    req = a.post(f"/api/admin/staff/{worker.user_id}/role", json={"role": "super_admin"}).json()["request"]
    h.update("privileged_requests", {"_id": ObjectId(req["id"])}, {"$set": {"expires_at": datetime.now(UTC) - timedelta(minutes=1)}})
    b = login(browser, h)
    r = b.post(f"/api/admin/staff/privileged-requests/{req['id']}/decision", json={"decision": "approve", "note": "Too late now."})
    assert r.status_code == 409 and r.json()["error"]["code"] == "request_expired"
    assert h.find_one("users", {"email": worker.email})["role"] == "sales_admin"
    listed = b.get("/api/admin/staff/privileged-requests").json()
    assert listed["can_decide"] is True and {x["status"] for x in listed["items"]} == {"cancelled"}


def test_other_roles_are_not_affected(browser, h):
    a = login(browser, h)
    assert invite(a, email="ops9@company.example.com").status_code == 201
    worker = login(browser, h, "sales_admin")
    assert a.post(f"/api/admin/staff/{worker.user_id}/role", json={"role": "finance_admin"}).status_code == 200


def test_access_review_lists_flags_exports_and_records(browser, h):
    a = login(browser, h)
    login(browser, h, "finance_admin")
    r = a.get("/api/admin/staff/access-review")
    assert r.status_code == 200
    data = r.json()
    assert data["summary"]["staff"] >= 2 and data["last_review"] is None
    assert any("Two-step sign-in not set up" in x["flags"] for x in data["items"])
    csv = a.get("/api/admin/staff/access-review?format=csv")
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv") and csv.text.startswith("Name,Email,Role")
    assert a.post("/api/admin/staff/access-review", json={"note": "short"}).status_code == 422
    r = a.post("/api/admin/staff/access-review", json={"note": "Quarterly review: all accounts confirmed with managers."})
    assert r.status_code == 201
    assert h.count("audit_logs", {"action": "staff.access_reviewed"}) == 1
    assert a.get("/api/admin/staff/access-review").json()["last_review"]["note"].startswith("Quarterly")
    # Roles without staff management cannot see it.
    fin = login(browser, h, "finance_admin")
    assert fin.get("/api/admin/staff/access-review").status_code == 403
