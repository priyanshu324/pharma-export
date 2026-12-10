"""Controlled vocabularies shared by validators, API models and the frontend.

Keep these in sync with `lib/auth/options.ts` in the Next.js app.
"""

from enum import StrEnum


class VerificationStatus(StrEnum):
    PENDING = "pending"  # submitted, awaiting compliance review
    INFO_REQUESTED = "info_requested"  # reviewer asked the buyer for more information
    APPROVED = "approved"  # may access the private catalogue
    REJECTED = "rejected"
    SUSPENDED = "suspended"  # access withdrawn by an administrator


class UserStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"
    # Staff invited but not yet signed up: cannot sign in until they accept the invitation.
    INVITED = "invited"


class TokenPurpose(StrEnum):
    EMAIL_VERIFICATION = "email_verification"
    PASSWORD_RESET = "password_reset"
    MFA_LOGIN = "mfa_login"
    STAFF_INVITE = "staff_invite"


COUNTRIES = ("Nepal", "Kenya", "Other")

BUSINESS_CATEGORIES = (
    "importer_distributor",
    "wholesaler",
    "hospital_institution",
    "pharmacy_chain",
    "government_ngo_procurement",
    "other",
)

# Mirrors the public catalogue's product and therapeutic categories (lib/products.ts).
PRODUCT_INTERESTS = (
    "general_pharmaceuticals",
    "specialized_pharmaceuticals",
    "analgesics_antipyretics",
    "anti_infectives",
    "antidiabetics",
    "cardiovascular",
    "gastrointestinal",
    "respiratory_allergy",
)

DOCUMENT_TYPES = (
    "company_registration",
    "tax_registration",
    "importer_licence",
    "other",
)

# Allowed upload formats, identified by file signature (not by the client's content type).
FILE_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    "application/pdf": (b"%PDF-",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/jpeg": (b"\xff\xd8\xff",),
}


# ----------------------------------------------------------------- Phase 4: catalogue

MARKETS = ("Nepal", "Kenya")

PRODUCT_CATEGORIES = ("general", "specialized")
DOSAGE_FORMS = ("Tablet", "Capsule", "Oral liquid", "Oral powder", "Injection")
THERAPEUTIC_CATEGORIES = (
    "Analgesics & antipyretics",
    "Anti-infectives",
    "Antidiabetics",
    "Cardiovascular",
    "Gastrointestinal",
    "Respiratory & allergy",
)
PRODUCT_DOCUMENTS = ("coa", "specification", "gmp", "copp", "dossier", "stability")
DOCUMENT_AVAILABILITY = ("available", "on_request", "pending")


class ManufacturerDisclosure(StrEnum):
    BUYERS = "buyers"  # name shown to approved buyers
    ON_REQUEST = "on_request"  # name withheld; shared case by case


class BatchStatus(StrEnum):
    QUARANTINE = "quarantine"
    RELEASED = "released"  # only released batches are ever shown to buyers
    BLOCKED = "blocked"
    DEPLETED = "depleted"


# ----------------------------------------------------------------- buyer activity
# The portal dashboard reads these, always scoped to the buyer's company.


class RfqStatus(StrEnum):
    SUBMITTED = "submitted"  # waiting for the sales team
    UNDER_REVIEW = "under_review"  # assigned and being checked
    INFO_REQUESTED = "info_requested"  # sales asked the buyer for more information
    APPROVED = "approved"  # accepted for quotation; a quotation is being prepared
    REJECTED = "rejected"
    QUOTED = "quoted"  # a quotation has been sent
    CLOSED = "closed"  # the quotation was accepted, rejected or expired
    CANCELLED = "cancelled"  # withdrawn by the buyer


class QuotationStatus(StrEnum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    SENT = "sent"
    VIEWED = "viewed"
    NEGOTIATION = "negotiation"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    EXPIRED = "expired"
    WITHDRAWN = "withdrawn"  # withdrawn by staff (with a reason) while sent and unanswered; final


RFQ_STATUSES = tuple(s.value for s in RfqStatus)
PENDING_RFQ_STATUSES = ("submitted", "under_review", "info_requested", "approved")
QUOTATION_STATUSES = tuple(s.value for s in QuotationStatus)
# A buyer may accept, reject or negotiate a quotation in these states (until it expires).
OPEN_QUOTATION_STATUSES = ("sent", "viewed", "negotiation")
NOTIFICATION_LEVELS = ("info", "action", "warning")


# ----------------------------------------------------------------- Phase 5: RFQs and quotations

QUANTITY_UNITS = ("cartons", "packs", "boxes", "bottles", "vials", "units")
RFQ_DOCUMENT_TYPES = ("tender_document", "import_permit", "product_specification", "purchase_requisition", "other")
# Incoterms 2020 rules.
INCOTERMS = ("EXW", "FCA", "CPT", "CIP", "DAP", "DPU", "DDP", "FAS", "FOB", "CFR", "CIF")


# ----------------------------------------------------------------- Phase 6: orders, payments, shipments


class OrderStatus(StrEnum):
    PENDING_SALES = "pending_sales_review"
    PENDING_COMPLIANCE = "pending_compliance_review"
    PENDING_INVENTORY = "pending_inventory_confirmation"
    PENDING_FINANCE = "pending_finance_review"
    PENDING_FINAL = "pending_final_approval"
    APPROVED = "approved"  # every approval given; a shipment can now be prepared
    IN_FULFILMENT = "in_fulfilment"  # a shipment is being prepared
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


# The controlled approval sequence: (step, status while waiting for it, status after it).
APPROVAL_STEPS: tuple[tuple[str, OrderStatus, OrderStatus], ...] = (
    ("sales", OrderStatus.PENDING_SALES, OrderStatus.PENDING_COMPLIANCE),
    ("compliance", OrderStatus.PENDING_COMPLIANCE, OrderStatus.PENDING_INVENTORY),
    ("inventory", OrderStatus.PENDING_INVENTORY, OrderStatus.PENDING_FINANCE),
    ("finance", OrderStatus.PENDING_FINANCE, OrderStatus.PENDING_FINAL),
    ("final", OrderStatus.PENDING_FINAL, OrderStatus.APPROVED),
)
STEP_NAMES = tuple(step for step, _, _ in APPROVAL_STEPS)
ORDER_STATUSES = tuple(s.value for s in OrderStatus)
PENDING_APPROVAL_STATUSES = tuple(waiting.value for _, waiting, _ in APPROVAL_STEPS)
ACTIVE_ORDER_STATUSES = (*PENDING_APPROVAL_STATUSES, "approved", "in_fulfilment", "shipped")
CLOSED_ORDER_STATUSES = ("delivered", "rejected", "cancelled")


class PaymentStatus(StrEnum):
    PENDING = "pending_verification"  # reported or recorded; never counts as paid
    VERIFIED = "verified"  # confirmed against the bank by finance
    REJECTED = "rejected"
    CANCELLED = "cancelled"


PAYMENT_STATUSES = tuple(s.value for s in PaymentStatus)
PAYMENT_METHODS = ("bank_transfer", "letter_of_credit", "cheque", "other")
PAYMENT_DOCUMENT_TYPES = ("payment_advice", "swift_copy", "bank_statement", "other")

# Payment schedules: how an order's total splits into an advance (verified before dispatch) and a balance.
# Amounts are always calculated from the order's confirmed total; the balance is the total minus the rounded advance.
PAYMENT_POLICIES: dict[str, dict[str, object]] = {
    "standard_70_30": {
        "advance_percent": 70, "balance_percent": 30, "advance_due": "before_dispatch", "balance_due": "after_delivery",
        "terms": "70% advance payment before dispatch; 30% balance payment after successful delivery.",
    },
}
PAYMENT_DUE_POINTS = ("before_dispatch", "after_delivery")
# P5-A: a quotation (and the order made from it) either uses a policy above or a custom split agreed with the buyer,
# as a whole percentage or as a fixed advance amount. The default for new quotations is Settings.default_payment_policy.
CUSTOM_PAYMENT_POLICY = "custom"
PAYMENT_POLICY_KEYS = (*PAYMENT_POLICIES, CUSTOM_PAYMENT_POLICY)
PAYMENT_PLAN_BASES = ("percent", "fixed")
BALANCE_STATUSES = ("not_yet_due", "due", "paid")


class ShipmentStatus(StrEnum):
    PENDING = "pending"
    PREPARING = "preparing"
    READY = "ready_for_dispatch"
    DISPATCHED = "dispatched"
    IN_TRANSIT = "in_transit"
    DELIVERED = "delivered"
    DELAYED = "delayed"
    CANCELLED = "cancelled"


SHIPMENT_STATUSES = tuple(s.value for s in ShipmentStatus)
OPEN_SHIPMENT_STATUSES = ("pending", "preparing", "ready_for_dispatch", "dispatched", "in_transit", "delayed")
SHIPPING_METHODS = ("air", "sea", "road", "courier")
SHIPMENT_DOCUMENT_TYPES = (
    "commercial_invoice", "packing_list", "certificate_of_analysis", "air_waybill", "bill_of_lading",
    "certificate_of_origin", "insurance_certificate", "other",
)
# Must be on file before a shipment can be marked ready for dispatch.
REQUIRED_SHIPMENT_DOCUMENTS = ("commercial_invoice", "packing_list")


# ----------------------------------------------------------------- Phase 7: catalogue administration and inventory


class QualityStatus(StrEnum):
    PENDING = "pending"  # awaiting quality review; the batch stays in quarantine
    APPROVED = "approved"
    REJECTED = "rejected"


QUALITY_STATUSES = tuple(s.value for s in QualityStatus)
PRODUCT_STATUSES = ("active", "inactive", "archived")
CATALOGUE_TERM_KINDS = ("dosage_form", "therapeutic_category")
MANUFACTURER_VERIFICATION = ("unverified", "pending", "verified", "suspended")
MANUFACTURER_DOCUMENT_TYPES = ("manufacturing_licence", "gmp_certificate", "product_permission", "export_licence", "other")
LOCATION_TYPES = ("ambient", "cool", "cold_chain", "quarantine", "dispatch")
MOVEMENT_TYPES = ("receipt", "transfer", "adjustment", "reservation", "reservation_release", "dispatch", "dispatch_reversal")
ADJUSTMENT_REASONS = ("count_correction", "damaged", "expired_write_off", "quality_rejection", "sample", "other")
# Allocation never takes stock from quarantine or dispatch-staging locations.
ALLOCATABLE_LOCATION_TYPES = ("ambient", "cool", "cold_chain")


# ----------------------------------------------------------------- Phase 8: regulatory compliance and documents
# Nothing here asserts that a product is legally approved anywhere. An eligibility record is a human
# compliance decision based on verified documents; it can be withdrawn and it expires.


class EligibilityStatus(StrEnum):
    NOT_REVIEWED = "not_reviewed"
    INFORMATION_REQUIRED = "information_required"
    UNDER_REVIEW = "under_review"
    APPROVED = "approved"
    RESTRICTED = "restricted"
    REJECTED = "rejected"
    EXPIRED = "expired"


ELIGIBILITY_STATUSES = tuple(s.value for s in EligibilityStatus)
# Statuses a reviewer can set; not_reviewed and expired are set by the system only.
ELIGIBILITY_DECISIONS = ("information_required", "under_review", "approved", "restricted", "rejected")
REGISTRATION_STATUSES = ("unknown", "not_required", "not_registered", "application_pending", "registered")
PROFILE_VERIFICATION = ("unverified", "verified", "needs_review")
COUNTRY_ROLES = ("export_origin", "destination")
# Country names used across orders and RFQs -> profile codes.
COUNTRY_CODES = {"India": "IN", "Nepal": "NP", "Kenya": "KE"}
REQUIREMENT_SCOPES = ("product", "manufacturer", "buyer", "shipment")

# What each kind of controlled document can be attached to, and the document types for each.
OWNER_DOCUMENT_TYPES: dict[str, tuple[str, ...]] = {
    "manufacturer": MANUFACTURER_DOCUMENT_TYPES,
    "product": (*PRODUCT_DOCUMENTS, "product_registration", "marketing_authorisation", "import_permit", "label_artwork", "other"),
    "batch": ("certificate_of_analysis", "batch_release_record", "other"),
    "buyer": ("importer_licence", "wholesale_licence", "company_registration", "tax_registration", "other"),
    "order": ("purchase_order", "proforma_invoice", "sales_contract", "import_permit", "other"),
    "shipment": SHIPMENT_DOCUMENT_TYPES,
    "payment": PAYMENT_DOCUMENT_TYPES,
}
DOCUMENT_OWNERS = tuple(OWNER_DOCUMENT_TYPES)
# Owners that belong to one buyer company; only their documents can ever be shared with that buyer.
BUYER_LINKED_OWNERS = ("buyer", "order", "shipment", "payment")
SCOPE_OWNER = {"product": "product", "manufacturer": "manufacturer", "buyer": "buyer", "shipment": "shipment"}
DOCUMENT_STATUSES = ("active", "superseded", "withdrawn")
DOCUMENT_VERIFICATION = ("pending", "verified", "rejected")

# Export documentation checklist. The system records and checks these documents; it never generates
# one, and in particular never produces anything resembling a government-issued certificate.
EXPORT_DOCUMENT_TYPES = ("commercial_invoice", "packing_list", "certificate_of_origin", "certificate_of_analysis",
                         "insurance_certificate", "air_waybill", "bill_of_lading", "other")
EXPORT_ISSUERS = {
    "commercial_invoice": "exporter", "packing_list": "exporter", "certificate_of_origin": "issuing_body",
    "certificate_of_analysis": "manufacturer", "insurance_certificate": "insurer", "air_waybill": "carrier",
    "bill_of_lading": "carrier", "other": "other",
}
STANDARD_EXPORT_DOCUMENTS = ("commercial_invoice", "packing_list", "certificate_of_origin", "certificate_of_analysis")

# Public website enquiries (contact form, business enquiry, request a quote) and admin-logged enquiries.
# These are leads handled by sales/enquiry staff and never become orders on their own.
ENQUIRY_KINDS = ("contact", "business", "quote")
ENQUIRY_TYPES = ("sourcing", "documentation", "partnership", "consultation", "other")
# Pipeline for an enquiry. "new" is set on arrival; staff move it through validated transitions.
ENQUIRY_STATUSES = ("new", "pending", "in_progress", "contacted", "qualified", "converted", "rejected", "closed")
ENQUIRY_PRIORITIES = ("low", "medium", "high", "urgent")
ENQUIRY_STATUS_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "new": ("pending", "in_progress", "contacted", "qualified", "converted", "rejected", "closed"),
    "pending": ("in_progress", "contacted", "qualified", "converted", "rejected", "closed"),
    "in_progress": ("pending", "contacted", "qualified", "converted", "rejected", "closed"),
    "contacted": ("pending", "in_progress", "qualified", "converted", "rejected", "closed"),
    "qualified": ("pending", "in_progress", "contacted", "converted", "rejected", "closed"),
    "converted": ("closed",),
    "rejected": ("pending", "in_progress", "closed"),
    "closed": ("pending", "in_progress", "contacted"),
}
ENQUIRY_EVENTS = (
    "received",
    "created",
    "edited",
    "status_changed",
    "priority_changed",
    "assigned",
    "note_added",
    "archived",
    "restored",
    "deleted",
    "attachment_uploaded",
    "communication_logged",
    "undeleted",
)
# Contact with the enquirer, logged by staff (communication history).
ENQUIRY_CHANNELS = ("email", "phone", "meeting", "video_call", "messaging", "other")
ENQUIRY_DIRECTIONS = ("outbound", "inbound")
ENQUIRY_ATTACHMENT_TYPES = ("enquiry_attachment", "product_list", "specification", "other")

# Staff accounts. A department is descriptive only: permissions always come from the role.
DEPARTMENTS = ("sales", "compliance", "inventory", "finance", "operations", "management", "other")
# Stored invitation states; "expired" is derived (pending and past expires_at).
INVITATION_STATUSES = ("pending", "accepted", "revoked")
AUDIT_OUTCOMES = ("success", "failure", "denied")
