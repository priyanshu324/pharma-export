"""Role permissions and protected routes."""

import pytest

from app.security.rbac import BUYER_ROLES, ROLE_PERMISSIONS, STAFF_ROLES, Permission, Role

from .conftest import PDF, registered_buyer


def test_permission_matrix_is_least_privilege():
    perms = ROLE_PERMISSIONS
    assert set(perms) == set(Role)
    buyer_only = {Permission.ORG_VIEW_OWN, Permission.ORG_MANAGE_OWN, Permission.RFQS_CREATE, Permission.QUOTATIONS_RESPOND,
                  Permission.PAYMENTS_SUBMIT_OWN}
    assert perms[Role.SUPER_ADMIN] == frozenset(Permission) - buyer_only
    for role in BUYER_ROLES:
        assert Permission.ADMIN_ACCESS not in perms[role]
    for role in STAFF_ROLES:
        assert Permission.ADMIN_ACCESS in perms[role]
        assert Permission.ORG_MANAGE_OWN not in perms[role]
    assert Permission.ORG_MANAGE_OWN in perms[Role.BUYER_ADMIN] and Permission.ORG_MANAGE_OWN not in perms[Role.BUYER]
    assert Permission.QUOTATIONS_APPROVE in perms[Role.FINANCE_ADMIN] and Permission.PAYMENTS_VERIFY in perms[Role.FINANCE_ADMIN]
    # Phase 6: each order approval step belongs to exactly one staff role (plus super admin for the final one).
    step_owner = {Permission.ORDERS_REVIEW_SALES: Role.SALES_ADMIN, Permission.ORDERS_REVIEW_COMPLIANCE: Role.COMPLIANCE_ADMIN,
                  Permission.ORDERS_CONFIRM_INVENTORY: Role.INVENTORY_ADMIN, Permission.ORDERS_REVIEW_FINANCE: Role.FINANCE_ADMIN,
                  Permission.ORDERS_APPROVE: Role.SUPER_ADMIN}
    for permission, owner in step_owner.items():
        assert {r for r in STAFF_ROLES if permission in perms[r]} - {Role.SUPER_ADMIN} == ({owner} - {Role.SUPER_ADMIN})
    assert Permission.INVENTORY_RELEASE in perms[Role.COMPLIANCE_ADMIN] and Permission.INVENTORY_RELEASE not in perms[Role.INVENTORY_ADMIN]
    assert Permission.PAYMENTS_SUBMIT_OWN in perms[Role.BUYER_ADMIN] and Permission.PAYMENTS_SUBMIT_OWN not in perms[Role.BUYER]
    assert not ({Permission.PAYMENTS_VIEW, Permission.PAYMENTS_VERIFY} & perms[Role.INVENTORY_ADMIN])
    # Phase 5: only the buyer administrator commits the company; sales prepares, finance approves, neither does both.
    assert Permission.QUOTATIONS_RESPOND in perms[Role.BUYER_ADMIN] and Permission.QUOTATIONS_RESPOND not in perms[Role.BUYER]
    assert Permission.RFQS_CREATE in perms[Role.BUYER] and Permission.RFQS_CREATE in perms[Role.BUYER_ADMIN]
    assert Permission.QUOTATIONS_PREPARE in perms[Role.SALES_ADMIN] and Permission.QUOTATIONS_APPROVE not in perms[Role.SALES_ADMIN]
    assert Permission.QUOTATIONS_PREPARE not in perms[Role.FINANCE_ADMIN]
    assert Permission.RFQS_VIEW in perms[Role.INVENTORY_ADMIN] and Permission.RFQS_MANAGE not in perms[Role.INVENTORY_ADMIN]
    assert not ({Permission.RFQS_VIEW, Permission.RFQS_MANAGE} & perms[Role.COMPLIANCE_ADMIN])
    for role in STAFF_ROLES:
        assert not (buyer_only & perms[role])
    assert Permission.BUYER_DOCUMENTS_VIEW not in perms[Role.SALES_ADMIN]
    # Shipments are run by Operations (and super admin) only; Inventory has no shipment permissions at all.
    assert {r for r in STAFF_ROLES if Permission.SHIPMENTS_MANAGE in perms[r]} == {Role.OPERATIONS_ADMIN, Role.SUPER_ADMIN}
    assert not ({Permission.SHIPMENTS_VIEW, Permission.SHIPMENTS_MANAGE} & perms[Role.INVENTORY_ADMIN])
    assert {Permission.ORDERS_CONFIRM_INVENTORY, Permission.INVENTORY_MANAGE, Permission.INVENTORY_ADJUST} <= perms[Role.INVENTORY_ADMIN]
    # Website enquiries are sales leads: sales (and super admin) only.
    assert {r for r in STAFF_ROLES if Permission.ENQUIRIES_MANAGE in perms[r]} == {Role.SALES_ADMIN, Role.SUPER_ADMIN}
    only_super = {Permission.STAFF_MANAGE}
    for role in set(Role) - {Role.SUPER_ADMIN}:
        assert not (only_super & perms[role])


@pytest.mark.parametrize(
    "path",
    ["/api/auth/me", "/api/auth/sessions", "/api/buyer/organization", "/api/catalogue/access", "/api/admin/buyers", "/api/admin/staff"],
)
def test_public_visitor_is_refused(browser, h, path):
    r = browser().get(path)
    assert r.status_code == 401


def test_buyer_cannot_reach_admin_routes(browser, h):
    b = browser()
    org = registered_buyer(b, h, "buyer@example.com")
    for path in ["/api/admin/buyers", f"/api/admin/buyers/{org}", "/api/admin/staff", "/api/admin/audit-logs"]:
        assert b.get(path).status_code == 403, path
    r = b.post(f"/api/admin/buyers/{org}/decision", json={"action": "approve"})
    assert r.status_code == 403  # a buyer cannot approve their own company


def test_pending_buyer_cannot_open_private_catalogue(browser, h):
    b = browser()
    registered_buyer(b, h, "wait@example.com")
    r = b.get("/api/catalogue/access")
    assert r.status_code == 403 and r.json()["error"]["code"] == "buyer_not_approved"


@pytest.mark.parametrize(
    ("role", "list_buyers", "catalogue", "staff"),
    [
        ("sales_admin", 200, 200, 403),
        ("compliance_admin", 200, 403, 403),
        ("inventory_admin", 403, 200, 403),
        ("finance_admin", 403, 403, 403),
        ("super_admin", 200, 200, 200),
    ],
)
def test_staff_role_access(browser, h, role, list_buyers, catalogue, staff):
    s = browser()
    assert s.login(h.create_staff(role)).status_code == 200
    assert s.get("/api/admin/buyers").status_code == list_buyers
    assert s.get("/api/catalogue/access").status_code == catalogue
    assert s.get("/api/admin/staff").status_code == staff


def test_sales_sees_buyers_but_not_their_documents_or_decisions(browser, h):
    buyer = browser()
    org = registered_buyer(buyer, h, "s@example.com")
    doc_id = buyer.get("/api/buyer/organization").json()["documents"][0]["id"]
    sales = browser()
    sales.login(h.create_staff("sales_admin"))
    detail = sales.get(f"/api/admin/buyers/{org}").json()
    assert detail["documents"] is None and detail["allowed_actions"] == []
    assert sales.get(f"/api/admin/buyers/{org}/documents/{doc_id}").status_code == 403
    assert sales.post(f"/api/admin/buyers/{org}/decision", json={"action": "approve"}).status_code == 403
    assert sales.post(f"/api/admin/buyers/{org}/suspend", json={"note": "Suspending for testing."}).status_code == 403
    assert sales.get(f"/api/admin/buyers/{org}/audit").status_code == 403


def test_buyer_cannot_read_another_companys_documents(browser, h):
    a, b = browser(), browser()
    registered_buyer(a, h, "a@example.com")
    registered_buyer(b, h, "b@example.com")
    b_doc = b.get("/api/buyer/organization").json()["documents"][0]["id"]
    assert a.get(f"/api/buyer/organization/documents/{b_doc}").status_code == 404
    own = b.get(f"/api/buyer/organization/documents/{b_doc}")
    assert own.status_code == 200 and own.content == PDF
    assert own.headers["content-disposition"].startswith("attachment;")


def test_registered_buyer_role_cannot_manage_company_file(browser, h):
    b = browser()
    registered_buyer(b, h, "member@example.com")
    h.update("users", {"email": "member@example.com"}, {"$set": {"role": "buyer"}})
    assert b.get("/api/buyer/organization").status_code == 200
    files = [("documents", ("x.pdf", PDF, "application/pdf"))]
    r = b.post("/api/buyer/organization/documents", data={"document_types": ["other"]}, files=files)
    assert r.status_code == 403


def test_role_changes_take_effect_immediately(browser, h):
    s = browser()
    email = h.create_staff("compliance_admin")
    s.login(email)
    assert s.get("/api/admin/buyers").status_code == 200
    h.update("users", {"email": email}, {"$set": {"role": "finance_admin"}})
    assert s.get("/api/admin/buyers").status_code == 403  # permissions are read from the user on every request
