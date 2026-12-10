"""Staff management: invitations (valid, invalid, expired, resent, revoked), profiles, roles, account status,
self-change and escalation guards, last super administrator protection, listing, and RBAC of the new role."""

import re
from datetime import UTC, datetime, timedelta

import pytest

from app.security.rbac import BUYER_ONLY, ROLE_PERMISSIONS, Permission, Role

from .conftest import PASSWORD, registered_buyer

NEW_PASSWORD = "Godown-Inspection-Route-2026!"


def login(browser, h, role="super_admin", email=None):
    b = browser()
    email = email or h.create_staff(role)
    assert b.login(email).status_code == 200
    b.email = email
    b.user_id = str(h.find_one("users", {"email": email})["_id"])
    return b


def invite(sa, email="officer@company.example.com", **over):
    body = {"email": email, "full_name": "Ops Officer", "phone": "+91 22 4000 1234", "department": "operations",
            "role": "operations_admin", **over}
    return sa.post("/api/admin/staff", json=body)


def invite_token(h, email):
    text = h.last_email(email)["text"]
    match = re.search(r"/accept-invitation#token=([\w\-]+)", text)
    assert match, "the email has no invitation link"
    return match.group(1)


# ---------------------------------------------------------------- invitations

def test_invitation_creates_an_account_that_cannot_sign_in_until_accepted(browser, h):
    sa = login(browser, h)
    r = invite(sa, email="Officer@Company.example.com")
    assert r.status_code == 201, r.text
    staff = r.json()["user"]
    assert (staff["status"], staff["invitation_status"], staff["department"], staff["phone"]) == \
        ("invited", "pending", "operations", "+91 22 4000 1234")
    stored = h.find_one("users", {"email": "officer@company.example.com"})
    assert stored["invitation"]["invited_by"] is not None and stored["password_hash"].startswith("$argon2id$")
    token = invite_token(h, "officer@company.example.com")

    newcomer = browser()
    assert newcomer.login("officer@company.example.com", PASSWORD).status_code == 401  # nothing to sign in with yet
    details = newcomer.post("/api/auth/invitation", json={"token": token}).json()["invitation"]
    assert details == {"full_name": "Ops Officer", "email": "officer@company.example.com", "role": "operations_admin"}
    weak = newcomer.post("/api/auth/accept-invitation", json={"token": token, "password": "short"})
    assert weak.status_code == 422 and "password" in weak.json()["error"]["fields"]
    assert newcomer.post("/api/auth/accept-invitation", json={"token": token, "password": NEW_PASSWORD}).status_code == 200
    me = newcomer.login("officer@company.example.com", NEW_PASSWORD).json()["user"]
    assert me["role"] == "operations_admin" and me["is_staff"] is True
    # Single use: the same link never works twice.
    assert browser().post("/api/auth/accept-invitation", json={"token": token, "password": NEW_PASSWORD}).status_code == 400
    accepted = h.find_one("users", {"email": "officer@company.example.com"})
    assert accepted["status"] == "active" and accepted["invitation"]["status"] == "accepted" and accepted["email_verified"] is True
    assert h.count("audit_logs", {"action": "staff.invited", "outcome": "success"}) == 1
    assert h.count("audit_logs", {"action": "auth.account_activated", "metadata.via": "invitation"}) == 1


def test_invitation_validation(browser, h):
    sa = login(browser, h)
    assert invite(sa).status_code == 201
    assert invite(sa).status_code == 409  # email taken
    assert invite(sa, email="b@company.example.com", role="buyer_admin").status_code == 422
    assert invite(sa, email="c@company.example.com", department="marketing").status_code == 422
    assert invite(sa, email="d@company.example.com", phone="call me").status_code == 422
    assert invite(sa, email="e@company.example.com", full_name="Name\r\nInjected").status_code == 422


def test_invalid_invitation_token(browser, h):
    v = browser()
    bogus = "x" * 43
    assert v.post("/api/auth/invitation", json={"token": bogus}).status_code == 400
    r = v.post("/api/auth/accept-invitation", json={"token": bogus, "password": NEW_PASSWORD})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_token"
    assert h.count("audit_logs", {"action": "auth.invitation_failed", "outcome": "failure"}) == 1
    # A password-reset token is not an invitation.
    sa = login(browser, h)
    browser().post("/api/auth/forgot-password", json={"email": sa.email})
    reset_token = h.token_from_email(sa.email)
    assert v.post("/api/auth/accept-invitation", json={"token": reset_token, "password": NEW_PASSWORD}).status_code == 400


def test_expired_invitation_can_be_resent(browser, h):
    sa = login(browser, h)
    staff_id = invite(sa).json()["user"]["id"]
    old_token = invite_token(h, "officer@company.example.com")
    past = datetime.now(UTC) - timedelta(hours=1)
    h.update("users", {"email": "officer@company.example.com"}, {"$set": {"invitation.expires_at": past}})
    assert browser().post("/api/auth/accept-invitation", json={"token": old_token, "password": NEW_PASSWORD}).status_code == 400
    listed = sa.get("/api/admin/staff?invitation=expired").json()
    assert listed["total"] == 1 and listed["items"][0]["invitation_status"] == "expired"

    resent = sa.post(f"/api/admin/staff/{staff_id}/invitation/resend").json()["user"]
    assert resent["invitation_status"] == "pending" and resent["invitation"]["sent_count"] == 2
    new_token = invite_token(h, "officer@company.example.com")
    assert new_token != old_token
    assert browser().post("/api/auth/accept-invitation", json={"token": old_token, "password": NEW_PASSWORD}).status_code == 400
    assert browser().post("/api/auth/accept-invitation", json={"token": new_token, "password": NEW_PASSWORD}).status_code == 200
    assert sa.post(f"/api/admin/staff/{staff_id}/invitation/resend").status_code == 409  # already accepted
    assert h.count("audit_logs", {"action": "staff.invitation_resent"}) == 1


def test_revoked_invitation_stops_working(browser, h):
    sa = login(browser, h)
    staff_id = invite(sa).json()["user"]["id"]
    token = invite_token(h, "officer@company.example.com")
    r = sa.post(f"/api/admin/staff/{staff_id}/invitation/revoke", json={"reason": "Sent to the wrong person."})
    assert r.status_code == 200 and r.json()["user"]["invitation_status"] == "revoked"
    assert browser().post("/api/auth/accept-invitation", json={"token": token, "password": NEW_PASSWORD}).status_code == 400
    assert sa.post(f"/api/admin/staff/{staff_id}/invitation/revoke", json={}).status_code == 409
    log = h.find_one("audit_logs", {"action": "staff.invitation_revoked"})
    assert log["reason"] == "Sent to the wrong person." and log["after"] == {"invitation": "revoked"}
    # Status changes do not apply to invitations; the invitation can be sent again.
    assert sa.post(f"/api/admin/staff/{staff_id}/status", json={"status": "active"}).status_code == 409
    assert sa.post(f"/api/admin/staff/{staff_id}/invitation/resend").json()["user"]["invitation_status"] == "pending"


def test_resend_is_rate_limited(browser, h):
    sa = login(browser, h)
    staff_id = invite(sa).json()["user"]["id"]
    codes = [sa.post(f"/api/admin/staff/{staff_id}/invitation/resend").status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]


# ---------------------------------------------------------------- roles and status

def test_role_assignment_is_audited_with_permissions_and_signs_the_user_out(browser, h):
    sa = login(browser, h)
    sales = login(browser, h, "sales_admin")
    r = sa.post(f"/api/admin/staff/{sales.user_id}/role", json={"role": "finance_admin", "reason": "Moved to the finance team."})
    assert r.status_code == 200 and r.json()["user"]["role"] == "finance_admin"
    assert sales.get("/api/auth/me").status_code == 401
    log = h.find_one("audit_logs", {"action": "staff.role_changed"})
    assert log["before"]["role"] == "sales_admin" and "rfqs:manage" in log["before"]["permissions"]
    assert log["after"]["role"] == "finance_admin" and "payments:verify" in log["after"]["permissions"]
    assert log["reason"] == "Moved to the finance team." and log["actor"]["role"] == "super_admin"
    assert sa.post(f"/api/admin/staff/{sales.user_id}/role", json={"role": "finance_admin"}).status_code == 422  # unchanged
    assert sa.post(f"/api/admin/staff/{sales.user_id}/role", json={"role": "buyer"}).status_code == 422


@pytest.mark.parametrize("role", ["sales_admin", "compliance_admin", "inventory_admin", "finance_admin", "operations_admin"])
def test_unauthorized_role_modification(browser, h, role):
    target = login(browser, h, "sales_admin")
    actor = login(browser, h, role)
    assert actor.post(f"/api/admin/staff/{target.user_id}/role", json={"role": "super_admin"}).status_code == 403
    assert actor.patch(f"/api/admin/staff/{target.user_id}", json={"role": "super_admin"}).status_code == 403
    assert actor.post(f"/api/admin/staff/{target.user_id}/status", json={"status": "disabled"}).status_code == 403
    assert actor.post("/api/admin/staff", json={"email": "x@company.example.com", "full_name": "X Y", "role": "super_admin"}).status_code == 403
    assert h.find_one("users", {"email": target.email})["role"] == "sales_admin"


def test_nobody_changes_their_own_role_or_status(browser, h):
    sa = login(browser, h)
    assert sa.post(f"/api/admin/staff/{sa.user_id}/role", json={"role": "sales_admin"}).status_code == 409
    assert sa.post(f"/api/admin/staff/{sa.user_id}/status", json={"status": "disabled"}).status_code == 409
    denied = h.find_one("audit_logs", {"outcome": "denied", "metadata.refused": "self_change"})
    assert denied is not None and denied["action"] in {"staff.role_changed", "auth.account_deactivated"}
    # Own profile details are fine.
    assert sa.patch(f"/api/admin/staff/{sa.user_id}", json={"phone": "+91 22 4000 9999"}).status_code == 200


def test_cannot_grant_permissions_you_do_not_hold(browser, h, monkeypatch):
    # A role that can manage staff but holds fewer permissions than a super administrator.
    monkeypatch.setitem(ROLE_PERMISSIONS, Role.SALES_ADMIN, ROLE_PERMISSIONS[Role.SALES_ADMIN] | {Permission.STAFF_MANAGE})
    manager = login(browser, h, "sales_admin")
    target = login(browser, h, "sales_admin")  # an account the manager may manage
    boss = login(browser, h, "super_admin")
    r = manager.post(f"/api/admin/staff/{target.user_id}/role", json={"role": "super_admin"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "escalation"
    assert manager.post(f"/api/admin/staff/{boss.user_id}/status", json={"status": "disabled"}).status_code == 403  # more permissions than the actor
    assert invite(manager, role="super_admin").status_code == 403
    assert h.count("audit_logs", {"outcome": "denied", "metadata.refused": {"$in": ["escalation", "forbidden"]}}) == 3


def test_last_active_super_admin_is_protected(browser, h, monkeypatch):
    # Someone with every staff permission who is not a super administrator: the only route by which the
    # last super administrator could be removed (super administrators cannot change themselves).
    monkeypatch.setitem(ROLE_PERMISSIONS, Role.COMPLIANCE_ADMIN, frozenset(Permission) - BUYER_ONLY)
    only_super = login(browser, h, "super_admin")
    peer = login(browser, h, "compliance_admin")
    r = peer.post(f"/api/admin/staff/{only_super.user_id}/role", json={"role": "sales_admin"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "last_super_admin"
    assert peer.post(f"/api/admin/staff/{only_super.user_id}/status", json={"status": "disabled"}).json()["error"]["code"] == "last_super_admin"
    assert h.find_one("users", {"email": only_super.email})["role"] == "super_admin"
    # With a second active super administrator the change is allowed.
    second = login(browser, h, "super_admin")
    assert peer.post(f"/api/admin/staff/{only_super.user_id}/role", json={"role": "sales_admin"}).status_code == 200
    assert second.get("/api/admin/staff").status_code == 200


def test_super_admin_can_demote_another_while_staying_super(browser, h):
    a = login(browser, h)
    b = login(browser, h)
    assert a.post(f"/api/admin/staff/{b.user_id}/role", json={"role": "sales_admin"}).status_code == 200
    assert h.count("users", {"role": "super_admin", "status": "active"}) == 1


def test_deactivation_signs_out_and_blocks_sign_in(browser, h):
    sa = login(browser, h)
    worker = login(browser, h, "inventory_admin")
    r = sa.post(f"/api/admin/staff/{worker.user_id}/status", json={"status": "disabled", "reason": "Left the company."})
    assert r.status_code == 200 and r.json()["user"]["status"] == "disabled"
    assert worker.get("/api/auth/me").status_code == 401
    assert browser().login(worker.email).status_code == 401
    assert sa.post(f"/api/admin/staff/{worker.user_id}/status", json={"status": "disabled"}).status_code == 422
    assert sa.post(f"/api/admin/staff/{worker.user_id}/status", json={"status": "active"}).status_code == 200
    assert browser().login(worker.email).status_code == 200
    account_events = {"action": {"$regex": "^auth\\.account_"}, "outcome": "success"}
    actions = [a["action"] for a in h.run(lambda: h.db.audit_logs.find(account_events).sort("_id", 1).to_list())]
    assert actions == ["auth.account_deactivated", "auth.account_activated"]
    assert h.find_one("audit_logs", {"action": "auth.account_deactivated"})["module"] == "authentication"


def test_profile_changes_are_audited(browser, h):
    sa = login(browser, h)
    worker = login(browser, h, "finance_admin")
    r = sa.patch(f"/api/admin/staff/{worker.user_id}", json={"full_name": "Asha Accounts", "department": "finance", "phone": "+91 22 4000 5555"})
    assert r.status_code == 200
    u = r.json()["user"]
    assert (u["full_name"], u["department"], u["phone"]) == ("Asha Accounts", "finance", "+91 22 4000 5555")
    log = h.find_one("audit_logs", {"action": "staff.updated"})
    assert log["before"]["full_name"] == "Test finance_admin" and log["after"]["department"] == "finance"
    assert sa.patch(f"/api/admin/staff/{worker.user_id}", json={"department": "astrology"}).status_code == 422


# ---------------------------------------------------------------- listing and detail

def test_list_filters_sorting_and_pagination(browser, h):
    sa = login(browser, h)
    for i, (role, dept) in enumerate([("sales_admin", "sales"), ("finance_admin", "finance"), ("operations_admin", "operations")]):
        invite(sa, email=f"p{i}@company.example.com", full_name=f"Person {chr(67 - i)}", role=role, department=dept)
    login(browser, h, "compliance_admin")
    all_ = sa.get("/api/admin/staff").json()
    assert all_["total"] == 5 and all_["status_counts"] == {"active": 2, "disabled": 0, "invited": 3}
    assert sa.get("/api/admin/staff?role=finance_admin").json()["total"] == 1
    assert sa.get("/api/admin/staff?department=operations").json()["items"][0]["role"] == "operations_admin"
    assert sa.get("/api/admin/staff?status=invited&invitation=pending").json()["total"] == 3
    assert sa.get("/api/admin/staff?q=p1@company").json()["items"][0]["email"] == "p1@company.example.com"
    assert sa.get("/api/admin/staff?q=.*").json()["total"] == 0  # literal search
    names = [s["full_name"] for s in sa.get("/api/admin/staff?status=invited&sort=name&order=desc").json()["items"]]
    assert names == ["Person C", "Person B", "Person A"]
    page2 = sa.get("/api/admin/staff?page=2&page_size=2").json()
    assert page2["page"] == 2 and len(page2["items"]) == 2
    assert sa.get("/api/admin/staff?role=buyer").status_code == 422


def test_profile_detail_has_permissions_and_activity(browser, h):
    sa = login(browser, h)
    worker = login(browser, h, "operations_admin")
    sa.patch(f"/api/admin/staff/{worker.user_id}", json={"department": "operations"})
    d = sa.get(f"/api/admin/staff/{worker.user_id}").json()
    assert "shipments:manage" in d["user"]["permissions"] and "staff:manage" not in d["user"]["permissions"]
    assert {"auth.login", "staff.updated"} <= {a["action"] for a in d["activity"]}
    roles = sa.get("/api/admin/staff/roles").json()
    assert [r["role"] for r in roles["roles"]][0] == "super_admin" and "operations" in roles["departments"]
    assert sa.get("/api/admin/staff/000000000000000000000000").status_code == 404


# ---------------------------------------------------------------- RBAC

def test_staff_management_needs_staff_manage(browser, h):
    paths = ["/api/admin/staff", "/api/admin/staff/roles"]
    assert browser().get(paths[0]).status_code == 401
    buyer = browser()
    registered_buyer(buyer, h, "buyer@example.com")
    for b in [buyer] + [login(browser, h, r) for r in ("sales_admin", "compliance_admin", "inventory_admin", "finance_admin", "operations_admin")]:
        for path in paths:
            assert b.get(path).status_code == 403, path


def test_operations_admin_permissions():
    ops = ROLE_PERMISSIONS[Role.OPERATIONS_ADMIN]
    assert {Permission.SHIPMENTS_MANAGE, Permission.SHIPMENTS_VIEW, Permission.ORDERS_VIEW} <= ops
    assert not ops & {Permission.STAFF_MANAGE, Permission.AUDIT_VIEW, Permission.PAYMENTS_VERIFY, Permission.QUOTATIONS_APPROVE,
                      Permission.ORDERS_APPROVE, Permission.INVENTORY_ADJUST, Permission.BUYERS_VERIFY, Permission.ENQUIRIES_MANAGE}


def test_operations_admin_is_enforced_on_the_server(browser, h):
    ops = login(browser, h, "operations_admin")
    assert ops.get("/api/admin/shipments").status_code == 200
    assert ops.get("/api/admin/orders").status_code == 200
    assert ops.get("/api/admin/audit-logs").status_code == 403
    assert ops.get("/api/admin/enquiries").status_code == 403
    assert ops.get("/api/admin/buyers").status_code == 403
    assert ops.post("/api/admin/products", json={}).status_code == 403
    assert ops.post("/api/admin/batches/000000000000000000000000/adjust", json={}).status_code == 403  # no stock changes


def test_inventory_admin_has_no_shipment_access(browser, h):
    inv = login(browser, h, "inventory_admin")
    assert inv.get("/api/admin/shipments").status_code == 403
    assert inv.post("/api/admin/orders/000000000000000000000000/shipments", json={}).status_code == 403
    assert inv.get("/api/admin/inventory/alerts").status_code == 200  # stock work is unchanged
