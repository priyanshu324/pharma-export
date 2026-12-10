"""Roles and permissions (least privilege).

A public visitor has no session and therefore no permissions. Every other role
gets only the permissions it needs. Buyer catalogue access additionally
requires an approved organisation and a verified email (see deps.py).
"""

from enum import StrEnum


class Role(StrEnum):
    BUYER = "buyer"
    BUYER_ADMIN = "buyer_admin"
    SALES_ADMIN = "sales_admin"
    COMPLIANCE_ADMIN = "compliance_admin"
    INVENTORY_ADMIN = "inventory_admin"
    FINANCE_ADMIN = "finance_admin"
    OPERATIONS_ADMIN = "operations_admin"
    SUPER_ADMIN = "super_admin"


BUYER_ROLES = frozenset({Role.BUYER, Role.BUYER_ADMIN})
STAFF_ROLES = frozenset(set(Role) - BUYER_ROLES)


class Permission(StrEnum):
    CATALOGUE_VIEW = "catalogue:view"
    ORG_VIEW_OWN = "organization:view_own"
    ORG_MANAGE_OWN = "organization:manage_own"
    ADMIN_ACCESS = "admin:access"
    BUYERS_VIEW = "buyers:view"
    BUYER_DOCUMENTS_VIEW = "buyers:documents:view"
    BUYERS_VERIFY = "buyers:verify"
    BUYERS_SUSPEND = "buyers:suspend"
    STAFF_MANAGE = "staff:manage"
    AUDIT_VIEW = "audit:view"
    # Phase 5: requests for quotation and quotations.
    RFQS_CREATE = "rfqs:create"  # buyer: submit RFQs for the own company
    QUOTATIONS_RESPOND = "quotations:respond"  # buyer: accept, reject or negotiate the company's quotations
    RFQS_VIEW = "rfqs:view"  # staff: read RFQs and quotations, add internal notes
    RFQS_ASSIGN = "rfqs:assign"  # staff: assign RFQs to sales staff
    RFQS_MANAGE = "rfqs:manage"  # staff: review, approve, reject, request information
    QUOTATIONS_PREPARE = "quotations:prepare"  # staff: draft, revise and submit quotations
    QUOTATIONS_APPROVE = "quotations:approve"  # staff: approve quotations for sending (never their own)
    QUOTATIONS_WITHDRAW = "quotations:withdraw"  # staff: withdraw a sent, unanswered quotation, with a reason
    # Phase 6: orders, payments and shipments. Each approval step has its own permission.
    ORDERS_VIEW = "orders:view"
    ORDERS_CREATE = "orders:create"  # create a sales order from an accepted quotation
    ORDERS_CANCEL = "orders:cancel"
    ORDERS_REVIEW_SALES = "orders:review_sales"
    ORDERS_REVIEW_COMPLIANCE = "orders:review_compliance"
    ORDERS_CONFIRM_INVENTORY = "orders:confirm_inventory"  # allocate and reserve batches
    ORDERS_REVIEW_FINANCE = "orders:review_finance"
    ORDERS_APPROVE = "orders:approve"  # final approval
    PAYMENTS_VIEW = "payments:view"
    PAYMENTS_RECORD = "payments:record"
    PAYMENTS_VERIFY = "payments:verify"  # confirm against the bank (never a payment you recorded)
    PAYMENTS_VOID = "payments:void"  # void a payment still awaiting verification, with a reason (never one you recorded)
    PAYMENTS_REFUND = "payments:refund"  # P6: request, approve and record refunds of verified payments (four eyes per refund)
    PAYMENTS_SUBMIT_OWN = "payments:submit_own"  # buyer: report a payment for the own company's order
    SHIPMENTS_VIEW = "shipments:view"
    SHIPMENTS_MANAGE = "shipments:manage"
    # Phase 7: catalogue administration and inventory.
    INVENTORY_VIEW = "inventory:view"
    INVENTORY_MANAGE = "inventory:manage"  # receive, transfer, reserve and release stock
    INVENTORY_ADJUST = "inventory:adjust"  # correct quantities, always with a reason
    INVENTORY_RELEASE = "inventory:release"  # quality decisions; release or block batches
    WAREHOUSES_MANAGE = "warehouses:manage"
    PRODUCTS_MANAGE = "products:manage"
    MANUFACTURERS_VIEW = "manufacturers:view"
    MANUFACTURERS_MANAGE = "manufacturers:manage"  # create, edit and archive manufacturers; record licences and documents
    MANUFACTURERS_VERIFY = "manufacturers:verify"  # verification decision on a manufacturer (compliance)
    # Phase 8: regulatory compliance and controlled documents.
    COMPLIANCE_VIEW = "compliance:view"  # read country profiles, the eligibility matrix and export checklists
    COMPLIANCE_MANAGE = "compliance:manage"  # edit country rules, decide eligibility, verify documents
    # Public website enquiries (contact and quote forms) and full enquiry management.
    ENQUIRIES_MANAGE = "enquiries:manage"
    ENQUIRIES_VIEW = "enquiries:view"
    ENQUIRIES_CREATE = "enquiries:create"
    ENQUIRIES_EDIT = "enquiries:edit"
    ENQUIRIES_DELETE = "enquiries:delete"
    ENQUIRIES_ARCHIVE = "enquiries:archive"
    ENQUIRIES_RESTORE = "enquiries:restore"
    ENQUIRIES_ASSIGN = "enquiries:assign"
    ENQUIRIES_STATUS = "enquiries:change_status"
    ENQUIRIES_PRIORITY = "enquiries:change_priority"
    ENQUIRIES_NOTES_ADD = "enquiries:add_notes"
    ENQUIRIES_NOTES_VIEW = "enquiries:view_notes"
    ENQUIRIES_EXPORT = "enquiries:export"
    ENQUIRIES_PERMISSIONS = "enquiries:manage_permissions"


P = Permission

BUYER_ONLY = frozenset({P.ORG_VIEW_OWN, P.ORG_MANAGE_OWN, P.RFQS_CREATE, P.QUOTATIONS_RESPOND, P.PAYMENTS_SUBMIT_OWN})

ENQUIRY_PERMISSIONS: tuple[Permission, ...] = (
    P.ENQUIRIES_VIEW,
    P.ENQUIRIES_CREATE,
    P.ENQUIRIES_EDIT,
    P.ENQUIRIES_DELETE,
    P.ENQUIRIES_ARCHIVE,
    P.ENQUIRIES_RESTORE,
    P.ENQUIRIES_ASSIGN,
    P.ENQUIRIES_STATUS,
    P.ENQUIRIES_PRIORITY,
    P.ENQUIRIES_NOTES_ADD,
    P.ENQUIRIES_NOTES_VIEW,
    P.ENQUIRIES_EXPORT,
    P.ENQUIRIES_PERMISSIONS,
)
ENQUIRY_PERMISSION_SET = frozenset(ENQUIRY_PERMISSIONS)
_SALES_ENQUIRY_DEFAULTS = frozenset({
    P.ENQUIRIES_VIEW,
    P.ENQUIRIES_CREATE,
    P.ENQUIRIES_EDIT,
    P.ENQUIRIES_ARCHIVE,
    P.ENQUIRIES_RESTORE,
    P.ENQUIRIES_ASSIGN,
    P.ENQUIRIES_STATUS,
    P.ENQUIRIES_PRIORITY,
    P.ENQUIRIES_NOTES_ADD,
    P.ENQUIRIES_NOTES_VIEW,
    P.ENQUIRIES_EXPORT,
})

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    # Registered buyer: a member of an approved buyer company.
    # Registered buyer: browses, submits RFQs and reads the company's quotations.
    Role.BUYER: frozenset({P.CATALOGUE_VIEW, P.ORG_VIEW_OWN, P.RFQS_CREATE}),
    # Buyer administrator: the company's account owner; manages its verification file
    # and is the only buyer role that can commit the company by accepting a quotation.
    Role.BUYER_ADMIN: frozenset(
        {P.CATALOGUE_VIEW, P.ORG_VIEW_OWN, P.ORG_MANAGE_OWN, P.RFQS_CREATE, P.QUOTATIONS_RESPOND, P.PAYMENTS_SUBMIT_OWN}
    ),
    # Sales: sees buyer companies (not their documents) and the catalogue; handles RFQs and prepares quotations.
    # Also answers enquiries sent from the public website.
    # Orders: creates them from accepted quotations and gives the sales review.
    Role.SALES_ADMIN: frozenset(
        {P.ADMIN_ACCESS, P.BUYERS_VIEW, P.CATALOGUE_VIEW, P.RFQS_VIEW, P.RFQS_ASSIGN, P.RFQS_MANAGE, P.QUOTATIONS_PREPARE,
         P.QUOTATIONS_WITHDRAW, P.ORDERS_VIEW, P.ORDERS_CREATE, P.ORDERS_CANCEL, P.ORDERS_REVIEW_SALES, P.PAYMENTS_VIEW, P.SHIPMENTS_VIEW,
         P.COMPLIANCE_VIEW, P.ENQUIRIES_MANAGE}
        | _SALES_ENQUIRY_DEFAULTS
    ),
    # Compliance: verifies buyers, reads their documents, suspends access, reads the audit trail.
    # Also gives the compliance review of orders, makes quality decisions on batches and verifies manufacturers.
    Role.COMPLIANCE_ADMIN: frozenset(
        {P.ADMIN_ACCESS, P.BUYERS_VIEW, P.BUYER_DOCUMENTS_VIEW, P.BUYERS_VERIFY, P.BUYERS_SUSPEND, P.AUDIT_VIEW,
         P.ORDERS_VIEW, P.ORDERS_REVIEW_COMPLIANCE, P.INVENTORY_VIEW, P.INVENTORY_RELEASE, P.MANUFACTURERS_VIEW,
         P.MANUFACTURERS_MANAGE, P.MANUFACTURERS_VERIFY, P.COMPLIANCE_VIEW, P.COMPLIANCE_MANAGE}
    ),
    # Inventory: products, batches, warehouses and stock (receiving, adjustments, reservations); confirms orders by
    # allocating batches, so stock is ready for dispatch. Shipments belong to Operations: no shipment permissions here.
    # Keeps the manufacturer directory (profiles, licences, documents) but cannot verify a manufacturer (compliance does).
    Role.INVENTORY_ADMIN: frozenset(
        {P.ADMIN_ACCESS, P.CATALOGUE_VIEW, P.RFQS_VIEW, P.ORDERS_VIEW, P.ORDERS_CONFIRM_INVENTORY, P.INVENTORY_VIEW,
         P.INVENTORY_MANAGE, P.INVENTORY_ADJUST, P.WAREHOUSES_MANAGE, P.PRODUCTS_MANAGE, P.MANUFACTURERS_VIEW,
         P.MANUFACTURERS_MANAGE, P.COMPLIANCE_VIEW}
    ),
    # Finance approves quotation pricing, gives the finance review of orders, and records, verifies and voids payments
    # (voiding only while a payment awaits verification).
    Role.FINANCE_ADMIN: frozenset(
        {P.ADMIN_ACCESS, P.RFQS_VIEW, P.QUOTATIONS_APPROVE, P.ORDERS_VIEW, P.ORDERS_REVIEW_FINANCE, P.PAYMENTS_VIEW,
         P.PAYMENTS_RECORD, P.PAYMENTS_VERIFY, P.PAYMENTS_VOID, P.PAYMENTS_REFUND, P.SHIPMENTS_VIEW, P.COMPLIANCE_VIEW}
    ),
    # Operations: the only staff role (besides super admin) that manages shipments: creation, shipping documents,
    # carrier and tracking details, dispatch and delivery. Reads what dispatch depends on (stock, payments, export
    # checklists) but cannot approve, price, pay or change stock.
    Role.OPERATIONS_ADMIN: frozenset(
        {P.ADMIN_ACCESS, P.ORDERS_VIEW, P.SHIPMENTS_VIEW, P.SHIPMENTS_MANAGE, P.INVENTORY_VIEW, P.PAYMENTS_VIEW,
         P.COMPLIANCE_VIEW}
    ),
    # Everything staff can do, and the only role with final order approval. Buyer-only permissions are
    # meaningless without a company. Segregation of duties still applies to each order and payment.
    Role.SUPER_ADMIN: frozenset(Permission) - BUYER_ONLY,
}


def permissions_for(role: str) -> frozenset[Permission]:
    try:
        return ROLE_PERMISSIONS[Role(role)]
    except ValueError:
        return frozenset()


def is_staff(role: str) -> bool:
    return role in STAFF_ROLES


def apply_enquiry_policy(role: str, configured: list[str] | None) -> frozenset[Permission]:
    """Merge a stored enquiry role policy onto the role's baseline permissions."""
    base = permissions_for(role)
    if configured is None or role not in STAFF_ROLES:
        return base
    valid = {p.value: p for p in ENQUIRY_PERMISSIONS}
    granted = frozenset(valid[item] for item in configured if item in valid)
    if role == Role.SUPER_ADMIN:
        granted |= {P.ENQUIRIES_PERMISSIONS}
    return (base - ENQUIRY_PERMISSION_SET - {P.ENQUIRIES_MANAGE}) | granted


async def resolve_permissions(db, role: str) -> frozenset[Permission]:
    """Effective permissions for `role`, including saved enquiry role policies."""
    if role not in STAFF_ROLES:
        return permissions_for(role)
    doc = await db.rbac_policies.find_one({"scope": "enquiries", "role": role}, {"permissions": 1})
    return apply_enquiry_policy(role, doc.get("permissions") if doc else None)


async def resolve_all_role_permissions(db) -> dict[Role, frozenset[Permission]]:
    """Effective permissions for every staff role."""
    policies = {
        doc["role"]: doc.get("permissions")
        async for doc in db.rbac_policies.find({"scope": "enquiries"}, {"role": 1, "permissions": 1})
    }
    return {
        role: apply_enquiry_policy(role.value, policies.get(role.value))
        for role in Role
    }
