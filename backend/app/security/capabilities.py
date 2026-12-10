"""Module and action capabilities: the admin panel's role-to-module-to-action matrix.

Permissions (rbac.py) stay the single source of truth and are what every API endpoint checks. This
module only names, per admin module, which permission grants each kind of action, so the frontend can
show the buttons a staff member may use and the documentation can print the matrix. An action is
allowed when the user holds ANY of the listed permissions. Workflow rules (segregation of duties,
status transitions, dependency checks) are enforced by the endpoints on top of this.

Action meanings:
    view     open the module's lists and record details
    create   add new records
    edit     change permitted fields of existing records
    archive  archive, deactivate, cancel, withdraw or suspend (never a permanent delete)
    approve  approval or verification decisions in the module's workflow
    export   download the module's records as CSV
    manage   module-specific operations (stock movements, assignments, account status)
"""

from .rbac import Permission, Role, permissions_for

P = Permission

ACTIONS = ("view", "create", "edit", "archive", "approve", "export", "manage")

MODULE_LABELS: dict[str, str] = {
    "dashboard": "Dashboard", "enquiries": "Enquiries", "buyers": "Buyers", "rfqs": "RFQs", "quotations": "Quotations",
    "orders": "Orders", "payments": "Payments", "shipments": "Shipments", "inventory": "Inventory", "products": "Products",
    "manufacturers": "Manufacturers", "warehouses": "Warehouses", "compliance": "Compliance", "eligibility": "Product eligibility",
    "documents": "Controlled documents", "staff": "Staff management", "audit": "Audit logs",
}

_ORDER_STEPS = (P.ORDERS_REVIEW_SALES, P.ORDERS_REVIEW_COMPLIANCE, P.ORDERS_CONFIRM_INVENTORY, P.ORDERS_REVIEW_FINANCE, P.ORDERS_APPROVE)
_DOCUMENT_VIEW = (P.MANUFACTURERS_VIEW, P.COMPLIANCE_VIEW, P.INVENTORY_VIEW, P.PRODUCTS_MANAGE, P.BUYER_DOCUMENTS_VIEW, P.ORDERS_VIEW,
                  P.SHIPMENTS_VIEW, P.PAYMENTS_VIEW)
_DOCUMENT_ADD = (P.MANUFACTURERS_MANAGE, P.PRODUCTS_MANAGE, P.COMPLIANCE_MANAGE, P.INVENTORY_MANAGE, P.INVENTORY_RELEASE, P.BUYERS_VERIFY,
                 P.ORDERS_CREATE, P.SHIPMENTS_MANAGE, P.PAYMENTS_RECORD)

MODULE_ACTIONS: dict[str, dict[str, tuple[Permission, ...]]] = {
    "dashboard": {"view": (P.ADMIN_ACCESS,)},
    # Public website enquiries and admin-logged leads: granular per-action permissions.
    "enquiries": {
        "view": (P.ENQUIRIES_VIEW,),
        "create": (P.ENQUIRIES_CREATE,),
        "edit": (P.ENQUIRIES_EDIT, P.ENQUIRIES_STATUS, P.ENQUIRIES_PRIORITY),
        "archive": (P.ENQUIRIES_ARCHIVE, P.ENQUIRIES_RESTORE),
        "export": (P.ENQUIRIES_EXPORT,),
        "manage": (P.ENQUIRIES_ASSIGN, P.ENQUIRIES_NOTES_ADD, P.ENQUIRIES_DELETE, P.ENQUIRIES_PERMISSIONS),
    },
    # Buyer companies register themselves; staff verify (approve or reject), suspend and reinstate. Never deleted.
    # The export holds company contact data, so it needs the verification permission, not just the list.
    "buyers": {"view": (P.BUYERS_VIEW,), "approve": (P.BUYERS_VERIFY,), "archive": (P.BUYERS_SUSPEND,), "manage": (P.BUYERS_SUSPEND,),
               "export": (P.BUYERS_VERIFY,)},
    # P7: exports go to the people who work the list (RFQ handlers; quotation preparers), not to every viewer.
    "rfqs": {"view": (P.RFQS_VIEW,), "edit": (P.RFQS_MANAGE,), "approve": (P.RFQS_MANAGE,), "manage": (P.RFQS_ASSIGN,),
             "export": (P.RFQS_MANAGE,)},
    # Quotations change only through revisions; approval is four-eyes (never your own) and needs quotations:approve.
    # Withdrawal ("archive") ends a sent, unanswered quotation with a reason; revisions and history are kept.
    "quotations": {"view": (P.RFQS_VIEW,), "create": (P.QUOTATIONS_PREPARE,), "edit": (P.QUOTATIONS_PREPARE,),
                   "approve": (P.QUOTATIONS_APPROVE,), "archive": (P.QUOTATIONS_WITHDRAW,),
                   "export": (P.QUOTATIONS_PREPARE,)},
    # Orders are created from accepted quotations; each approval step belongs to one role; "archive" is cancellation.
    "orders": {"view": (P.ORDERS_VIEW,), "create": (P.ORDERS_CREATE,), "approve": _ORDER_STEPS, "archive": (P.ORDERS_CANCEL,),
               "export": (P.ORDERS_VIEW,)},
    # Financial records are never deleted; verification is by a second person (never the one who recorded it).
    # Voiding ("archive") applies only to payments still awaiting verification, with a reason; the record is kept.
    "payments": {"view": (P.PAYMENTS_VIEW,), "create": (P.PAYMENTS_RECORD,), "approve": (P.PAYMENTS_VERIFY,), "archive": (P.PAYMENTS_VOID,),
                 "export": (P.PAYMENTS_RECORD,), "manage": (P.PAYMENTS_REFUND,)},  # manage: refunds (P6)
    # Shipments belong to Operations (and super admin) only.
    "shipments": {"view": (P.SHIPMENTS_VIEW,), "create": (P.SHIPMENTS_MANAGE,), "edit": (P.SHIPMENTS_MANAGE,), "manage": (P.SHIPMENTS_MANAGE,),
                  "export": (P.SHIPMENTS_VIEW,)},
    # Stock changes only through ledger movements (receive, transfer, adjust, reserve, release); ledger entries are never edited.
    "inventory": {"view": (P.INVENTORY_VIEW,), "create": (P.INVENTORY_MANAGE,), "manage": (P.INVENTORY_MANAGE, P.INVENTORY_ADJUST),
                  "approve": (P.INVENTORY_RELEASE,), "export": (P.INVENTORY_VIEW,)},
    "products": {"view": (P.PRODUCTS_MANAGE, P.INVENTORY_VIEW, P.MANUFACTURERS_VIEW), "create": (P.PRODUCTS_MANAGE,),
                 "edit": (P.PRODUCTS_MANAGE,), "archive": (P.PRODUCTS_MANAGE,), "export": (P.PRODUCTS_MANAGE, P.INVENTORY_VIEW)},
    # Inventory and compliance keep the directory; only compliance verifies a manufacturer.
    "manufacturers": {"view": (P.MANUFACTURERS_VIEW, P.PRODUCTS_MANAGE), "create": (P.MANUFACTURERS_MANAGE,), "edit": (P.MANUFACTURERS_MANAGE,),
                      "archive": (P.MANUFACTURERS_MANAGE,), "approve": (P.MANUFACTURERS_VERIFY,),
                      "export": (P.MANUFACTURERS_VIEW, P.PRODUCTS_MANAGE)},
    "warehouses": {"view": (P.INVENTORY_VIEW,), "create": (P.WAREHOUSES_MANAGE,), "edit": (P.WAREHOUSES_MANAGE,),
                   "archive": (P.WAREHOUSES_MANAGE,)},
    # Country rules: controlled updates and a human review decision. Nothing is declared legally eligible automatically.
    "compliance": {"view": (P.COMPLIANCE_VIEW,), "create": (P.COMPLIANCE_MANAGE,), "edit": (P.COMPLIANCE_MANAGE,),
                   "approve": (P.COMPLIANCE_MANAGE,)},
    "eligibility": {"view": (P.COMPLIANCE_VIEW,), "create": (P.COMPLIANCE_MANAGE,), "approve": (P.COMPLIANCE_MANAGE,)},
    # Documents are versioned and withdrawn, never deleted; each owner type has its own rule in registry.py.
    "documents": {"view": _DOCUMENT_VIEW, "create": _DOCUMENT_ADD, "approve": (P.COMPLIANCE_MANAGE, P.PAYMENTS_VERIFY),
                  "archive": _DOCUMENT_ADD},
    "staff": {"view": (P.STAFF_MANAGE,), "create": (P.STAFF_MANAGE,), "edit": (P.STAFF_MANAGE,), "archive": (P.STAFF_MANAGE,),
              "manage": (P.STAFF_MANAGE,)},
    # The audit trail is append-only: it can be read and exported, never edited or deleted.
    "audit": {"view": (P.AUDIT_VIEW,), "export": (P.AUDIT_VIEW,)},
}


def capabilities(permissions: frozenset[Permission]) -> dict[str, list[str]]:
    """The actions the holder of `permissions` may use, per module. A module without "view" is left out entirely."""
    out: dict[str, list[str]] = {}
    for module, actions in MODULE_ACTIONS.items():
        allowed = [a for a in ACTIONS if a in actions and permissions.intersection(actions[a])]
        if "view" in allowed:
            out[module] = allowed
    return out


def can(permissions: frozenset[Permission], module: str, action: str) -> bool:
    return bool(permissions.intersection(MODULE_ACTIONS.get(module, {}).get(action, ())))


def role_matrix() -> dict[str, dict[str, list[str]]]:
    return {r.value: capabilities(permissions_for(r)) for r in Role}
