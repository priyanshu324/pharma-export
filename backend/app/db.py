"""MongoDB connection, collection validation schemas and indexes.

`init_db` is idempotent: it creates missing collections, refreshes validators
with collMod and ensures indexes. Run it at startup in development, or once
per deploy with `python -m app.cli init-db` (needs a dbAdmin-capable user).
"""

from typing import Any

from gridfs import AsyncGridFSBucket
from pymongo import ASCENDING, DESCENDING, AsyncMongoClient, IndexModel
from pymongo.asynchronous.database import AsyncDatabase

from .domain import (
    AUDIT_OUTCOMES,
    PAYMENT_DUE_POINTS,
    PAYMENT_PLAN_BASES,
    PAYMENT_POLICY_KEYS,
    DEPARTMENTS,
    INVITATION_STATUSES,
    ENQUIRY_CHANNELS,
    ENQUIRY_DIRECTIONS,
    ENQUIRY_EVENTS,
    ENQUIRY_KINDS,
    ENQUIRY_PRIORITIES,
    ENQUIRY_STATUSES,
    ENQUIRY_TYPES,
    COUNTRY_ROLES,
    DOCUMENT_OWNERS,
    DOCUMENT_STATUSES,
    DOCUMENT_VERIFICATION,
    ELIGIBILITY_STATUSES,
    EXPORT_DOCUMENT_TYPES,
    PROFILE_VERIFICATION,
    REGISTRATION_STATUSES,
    REQUIREMENT_SCOPES,
    ACTIVE_ORDER_STATUSES,
    CATALOGUE_TERM_KINDS,
    LOCATION_TYPES,
    MANUFACTURER_DOCUMENT_TYPES,
    MANUFACTURER_VERIFICATION,
    MOVEMENT_TYPES,
    PAYMENT_METHODS,
    PAYMENT_STATUSES,
    PRODUCT_STATUSES,
    QUALITY_STATUSES,
    SHIPPING_METHODS,
    STEP_NAMES,
    BUSINESS_CATEGORIES,
    DOCUMENT_AVAILABILITY,
    INCOTERMS,
    MARKETS,
    QUANTITY_UNITS,
    NOTIFICATION_LEVELS,
    ORDER_STATUSES,
    PRODUCT_CATEGORIES,
    PRODUCT_DOCUMENTS,
    QUOTATION_STATUSES,
    RFQ_STATUSES,
    SHIPMENT_STATUSES,
    BatchStatus,
    ManufacturerDisclosure,
    COUNTRIES,
    DOCUMENT_TYPES,
    PRODUCT_INTERESTS,
    TokenPurpose,
    UserStatus,
    VerificationStatus,
)
from .money import CURRENCIES
from .security.rbac import BUYER_ROLES, ENQUIRY_PERMISSIONS, STAFF_ROLES, Role

DOCUMENT_BUCKET = "buyer_documents"
RFQ_DOCUMENT_BUCKET = "rfq_documents"
PAYMENT_DOCUMENT_BUCKET = "payment_documents"
SHIPMENT_DOCUMENT_BUCKET = "shipment_documents"
PRODUCT_DOCUMENT_BUCKET = "product_documents"
MANUFACTURER_DOCUMENT_BUCKET = "manufacturer_documents"
ENQUIRY_DOCUMENT_BUCKET = "enquiry_documents"
# Private store for controlled (versioned) documents. Files are served only through authorized, audited
# API endpoints; there are no public, guessable or signed URLs.
CONTROLLED_BUCKET = "controlled_files"
# GridFS bucket -> the metadata field that names the record each file belongs to.
OWNED_BUCKETS = {
    PAYMENT_DOCUMENT_BUCKET: "payment_id",
    SHIPMENT_DOCUMENT_BUCKET: "shipment_id",
    PRODUCT_DOCUMENT_BUCKET: "product_id",
    MANUFACTURER_DOCUMENT_BUCKET: "manufacturer_id",
    ENQUIRY_DOCUMENT_BUCKET: "enquiry_id",
}


def _str(min_len: int = 0, max_len: int = 500) -> dict[str, Any]:
    return {"bsonType": "string", "minLength": min_len, "maxLength": max_len}


def _opt_str(max_len: int = 500) -> dict[str, Any]:
    return {"bsonType": ["string", "null"], "maxLength": max_len}


DATE = {"bsonType": "date"}
OPT_DATE = {"bsonType": ["date", "null"]}
OID = {"bsonType": "objectId"}
OPT_OID = {"bsonType": ["objectId", "null"]}
STATUS_ENUM = {"enum": [s.value for s in VerificationStatus]}

SCHEMAS: dict[str, dict[str, Any]] = {
    "users": {
        "bsonType": "object",
        "required": ["email", "password_hash", "full_name", "role", "status", "email_verified", "created_at", "updated_at"],
        "properties": {
            "email": {"bsonType": "string", "pattern": r"^[^@\s]+@[^@\s]+$", "maxLength": 254},
            # Only Argon2id hashes are accepted: a plaintext password can never be stored.
            "password_hash": {"bsonType": "string", "pattern": r"^\$argon2id\$"},
            "full_name": _str(1, 120),
            "phone": _opt_str(32),
            "department": {"enum": [*DEPARTMENTS, None]},
            "role": {"enum": [r.value for r in Role]},
            "status": {"enum": [s.value for s in UserStatus]},
            "email_verified": {"bsonType": "bool"},
            "email_verified_at": OPT_DATE,
            "organization_id": OPT_OID,
            "last_login_at": OPT_DATE,
            "password_changed_at": OPT_DATE,
            "created_by": OPT_OID,
            # Staff invitations (accounts created by an administrator). The account cannot sign in until the
            # invitee accepts with the single-use, time-limited link and chooses a password.
            "invitation": {
                "bsonType": ["object", "null"],
                "required": ["status", "invited_by", "invited_at", "expires_at"],
                "properties": {
                    "status": {"enum": list(INVITATION_STATUSES)},
                    "invited_by": OPT_OID,
                    "invited_at": DATE,
                    "expires_at": DATE,
                    "sent_count": {"bsonType": ["int", "long"], "minimum": 1},
                    "last_sent_at": OPT_DATE,
                    "accepted_at": OPT_DATE,
                    "revoked_at": OPT_DATE,
                    "revoked_by": OPT_OID,
                },
            },
            "created_at": DATE,
            "updated_at": DATE,
        },
        # Buyers must belong to an organisation; staff must not.
        "oneOf": [
            {"properties": {"role": {"enum": sorted(BUYER_ROLES)}, "organization_id": OID}, "required": ["organization_id"]},
            {"properties": {"role": {"enum": sorted(STAFF_ROLES)}, "organization_id": {"bsonType": "null"}}},
        ],
    },
    "organizations": {
        "bsonType": "object",
        "required": [
            "legal_name", "country", "address", "registration_number", "business_category",
            "product_interests", "verification", "created_at", "updated_at",
        ],
        "properties": {
            "legal_name": _str(2, 200),
            "country": {"enum": list(COUNTRIES)},
            "country_other": _opt_str(80),
            "address": {
                "bsonType": "object",
                "required": ["line1", "city"],
                "properties": {
                    "line1": _str(2, 200),
                    "line2": _opt_str(200),
                    "city": _str(1, 100),
                    "region": _opt_str(100),
                    "postal_code": _opt_str(20),
                },
            },
            "registration_number": _str(2, 64),
            "tax_id": _opt_str(64),
            "importer_licence": {
                "bsonType": ["object", "null"],
                "properties": {
                    "number": _str(2, 64),
                    "issuing_authority": _opt_str(120),
                    "expiry_date": _opt_str(10),
                },
            },
            "business_category": {"enum": list(BUSINESS_CATEGORIES)},
            "product_interests": {
                "bsonType": "array",
                "minItems": 1,
                "uniqueItems": True,
                "items": {"enum": list(PRODUCT_INTERESTS)},
            },
            "primary_user_id": OPT_OID,
            "verification": {
                "bsonType": "object",
                "required": ["status", "history"],
                "properties": {
                    "status": STATUS_ENUM,
                    "submitted_at": OPT_DATE,
                    "decided_at": OPT_DATE,
                    "decided_by": OPT_OID,
                    "note": _opt_str(2000),
                    "suspended_from": {"enum": [*(s.value for s in VerificationStatus), None]},
                    "history": {
                        "bsonType": "array",
                        "items": {
                            "bsonType": "object",
                            "required": ["status", "at"],
                            "properties": {
                                "status": STATUS_ENUM,
                                "note": _opt_str(2000),
                                "actor_id": OPT_OID,
                                "at": DATE,
                            },
                        },
                    },
                },
            },
            "created_at": DATE,
            "updated_at": DATE,
        },
    },
    "sessions": {
        "bsonType": "object",
        "required": ["token_hash", "user_id", "created_at", "last_seen_at", "idle_expires_at", "expires_at"],
        "properties": {
            "token_hash": {"bsonType": "string", "pattern": "^[0-9a-f]{64}$"},
            "user_id": OID,
            "created_at": DATE,
            "last_seen_at": DATE,
            "idle_expires_at": DATE,
            "expires_at": DATE,
            "revoked_at": OPT_DATE,
            "ip": _opt_str(64),
            "user_agent": _opt_str(300),
        },
    },
    "auth_tokens": {
        "bsonType": "object",
        "required": ["token_hash", "user_id", "purpose", "created_at", "expires_at"],
        "properties": {
            "token_hash": {"bsonType": "string", "pattern": "^[0-9a-f]{64}$"},
            "user_id": OID,
            "purpose": {"enum": [p.value for p in TokenPurpose]},
            "created_at": DATE,
            "expires_at": DATE,
            "used_at": OPT_DATE,
        },
    },
    "audit_logs": {
        "bsonType": "object",
        "required": ["action", "created_at"],
        "properties": {
            "action": _str(3, 80),
            "actor": {
                "bsonType": ["object", "null"],
                "properties": {"id": OPT_OID, "role": _opt_str(40), "name": _opt_str(120)},
            },
            # Added with the audit log module: the business area, whether the action succeeded, and the
            # request id that ties every event of one request together (also returned as X-Request-ID).
            "module": _opt_str(40),
            "outcome": {"enum": [*AUDIT_OUTCOMES, None]},
            "request_id": _opt_str(64),
            "target": {
                "bsonType": ["object", "null"],
                "properties": {"type": _str(1, 40), "id": OPT_OID},
            },
            "ip": _opt_str(64),
            "user_agent": _opt_str(300),
            "metadata": {"bsonType": "object"},
            # Phase 8: the record's state before and after the change, and the reason given.
            "before": {"bsonType": ["object", "null"]},
            "after": {"bsonType": ["object", "null"]},
            "reason": _opt_str(2000),
            "created_at": DATE,
        },
    },
    "rate_limits": {
        "bsonType": "object",
        "required": ["count", "expires_at"],
        "properties": {"count": {"bsonType": "int"}, "expires_at": DATE},
    },
    "email_outbox": {
        "bsonType": "object",
        "required": ["to", "subject", "text", "created_at"],
        "properties": {"to": _str(3, 254), "subject": _str(1, 200), "text": _str(1, 10000), "created_at": DATE},
    },
}

INDEXES: dict[str, list[IndexModel]] = {
    "users": [
        IndexModel([("email", ASCENDING)], unique=True, name="email_unique"),
        IndexModel([("organization_id", ASCENDING)], name="organization"),
        IndexModel([("role", ASCENDING), ("status", ASCENDING)], name="role_status"),
        IndexModel([("invitation.status", ASCENDING), ("invitation.expires_at", ASCENDING)], name="invitation", sparse=True),
    ],
    "organizations": [
        IndexModel([("verification.status", ASCENDING), ("verification.submitted_at", DESCENDING)], name="status_submitted"),
        IndexModel([("country", ASCENDING), ("registration_number", ASCENDING)], name="country_registration"),
        IndexModel([("legal_name", "text"), ("registration_number", "text")], name="search_text"),
    ],
    "sessions": [
        IndexModel([("token_hash", ASCENDING)], unique=True, name="token_unique"),
        IndexModel([("user_id", ASCENDING), ("revoked_at", ASCENDING)], name="user_active"),
        IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl"),
    ],
    "auth_tokens": [
        IndexModel([("token_hash", ASCENDING)], unique=True, name="token_unique"),
        IndexModel([("user_id", ASCENDING), ("purpose", ASCENDING)], name="user_purpose"),
        IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl"),
    ],
    "audit_logs": [
        IndexModel([("created_at", DESCENDING)], name="recent"),
        IndexModel([("target.type", ASCENDING), ("target.id", ASCENDING), ("created_at", DESCENDING)], name="target"),
        IndexModel([("actor.id", ASCENDING), ("created_at", DESCENDING)], name="actor"),
        IndexModel([("action", ASCENDING), ("created_at", DESCENDING)], name="action"),
        IndexModel([("module", ASCENDING), ("created_at", DESCENDING)], name="module"),
        IndexModel([("outcome", ASCENDING), ("created_at", DESCENDING)], name="outcome"),
        IndexModel([("actor.role", ASCENDING), ("created_at", DESCENDING)], name="actor_role"),
        IndexModel([("request_id", ASCENDING)], name="request_id", sparse=True),
        IndexModel([("metadata.reference", ASCENDING)], name="reference", sparse=True),
    ],
    "rate_limits": [IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl")],
    "email_outbox": [IndexModel([("created_at", ASCENDING)], expireAfterSeconds=7 * 24 * 3600, name="ttl")],
}


# ---------------------------------------------------------------- Phase 4: catalogue and buyer activity
#
# Fields prefixed "internal_" (purchase costs, supplier agreements, notes) are
# operational data. Portal queries never project them (see app/catalogue.py).

MARKET_LIST = {"bsonType": "array", "uniqueItems": True, "items": {"enum": list(MARKETS)}}
NON_NEG_INT = {"bsonType": ["int", "long"], "minimum": 0}
REFERENCE = {"bsonType": "string", "pattern": r"^[A-Z0-9][A-Z0-9\-/]{2,39}$"}
POS_INT = {"bsonType": ["int", "long"], "minimum": 1}
MONEY = {"bsonType": "decimal"}
OPT_MONEY = {"bsonType": ["decimal", "null"]}

PRODUCT_SNAPSHOT = {
    "bsonType": "object",
    "required": ["name", "generic_name", "strength", "dosage_form"],
    "properties": {
        "slug": _opt_str(120),
        "name": _str(2, 160),
        "generic_name": _str(2, 160),
        "strength": _str(1, 60),
        "dosage_form": _str(2, 60),
    },
}

MESSAGES = {
    "bsonType": "array",
    "items": {
        "bsonType": "object",
        "required": ["side", "author_id", "body", "at"],
        "properties": {"side": {"enum": ["buyer", "staff"]}, "author_id": OID, "body": _str(2, 2000), "at": DATE},
    },
}


def _history(statuses: tuple[str, ...]) -> dict[str, Any]:
    return {
        "bsonType": "array",
        "items": {
            "bsonType": "object",
            "required": ["status", "at"],
            "properties": {
                "status": {"enum": list(statuses)},
                "note": _opt_str(2000),
                "actor_id": OPT_OID,
                "revision": {"bsonType": ["int", "long", "null"]},
                "at": DATE,
            },
        },
    }


# P5-A: structured payment terms on a quotation (see app/payment_terms.py). Percentages are null for a fixed split.
PAYMENT_PLAN = {
    "bsonType": ["object", "null"],
    "required": ["policy", "basis", "currency", "advance_percent", "balance_percent", "advance_amount", "balance_amount",
                 "basis_total", "advance_due", "balance_due", "terms"],
    "properties": {
        "policy": {"enum": list(PAYMENT_POLICY_KEYS)},
        "basis": {"enum": list(PAYMENT_PLAN_BASES)},
        "currency": _str(3, 3),
        "advance_percent": {"bsonType": ["int", "long", "null"], "minimum": 0, "maximum": 100},
        "balance_percent": {"bsonType": ["int", "long", "null"], "minimum": 0, "maximum": 100},
        "advance_amount": {"bsonType": "decimal"},
        "balance_amount": {"bsonType": "decimal"},
        "basis_total": {"bsonType": "decimal"},
        "advance_due": {"enum": list(PAYMENT_DUE_POINTS)},
        "balance_due": {"enum": list(PAYMENT_DUE_POINTS)},
        "advance_description": _opt_str(120),
        "balance_description": _opt_str(120),
        "terms": _str(10, 500),
    },
}

QUOTATION_CONTENT = {
    "bsonType": "object",
    "required": ["lines", "charges", "subtotal", "charges_total", "total", "validity_days", "terms"],
    "properties": {
        "lines": {
            "bsonType": "array",
            "minItems": 1,
            "maxItems": 25,
            "items": {
                "bsonType": "object",
                "required": ["product_id", "product", "quantity", "unit", "packaging", "unit_price", "line_total"],
                "properties": {
                    "product_id": OID,
                    "product": PRODUCT_SNAPSHOT,
                    "quantity": POS_INT,
                    "unit": {"enum": list(QUANTITY_UNITS)},
                    "packaging": _str(2, 200),
                    "unit_price": OPT_MONEY,
                    "line_total": OPT_MONEY,
                    "batch_id": OPT_OID,
                    "batch_number": _opt_str(40),
                    "notes": _opt_str(300),
                },
            },
        },
        "charges": {
            "bsonType": "array",
            "maxItems": 5,
            "items": {
                "bsonType": "object",
                "required": ["label", "amount"],
                "properties": {"label": _str(2, 60), "amount": MONEY},
            },
        },
        "subtotal": MONEY,
        "charges_total": MONEY,
        "total": MONEY,
        "incoterm": {"enum": [*INCOTERMS, None]},
        "incoterm_place": _opt_str(120),
        "payment_terms": _opt_str(500),
        "payment_plan": PAYMENT_PLAN,
        "delivery_estimate": _opt_str(200),
        "validity_days": {"bsonType": ["int", "long"], "minimum": 7, "maximum": 90},
        "terms": _str(0, 6000),
        "notes": _opt_str(1000),
    },
}

BUYER_SNAPSHOT = {
    "bsonType": "object",
    "required": ["legal_name", "country", "address", "registration_number"],
    "properties": {
        "legal_name": _str(2, 200),
        "country": _str(2, 80),
        "address": {"bsonType": "string", "maxLength": 600},
        "registration_number": _str(2, 64),
        "tax_id": _opt_str(64),
        "contact_name": _opt_str(120),
        "contact_email": _opt_str(254),
    },
}

SCHEMAS.update(
    {
        "manufacturers": {
            "bsonType": "object",
            "required": ["name", "country", "disclosure", "is_demo", "created_at", "updated_at"],
            "properties": {
                "name": _str(2, 200),
                "legal_name": _opt_str(200),
                "country": _str(2, 80),
                "disclosure": {"enum": [d.value for d in ManufacturerDisclosure]},
                "status": {"enum": ["active", "archived"]},
                "archived_at": OPT_DATE,
                "contact": {
                    "bsonType": ["object", "null"],
                    "properties": {
                        "name": _opt_str(120), "email": _opt_str(254), "phone": _opt_str(40), "address": _opt_str(400),
                        "website": _opt_str(200),
                    },
                },
                # Licences and permissions as recorded by staff from the manufacturer's documents.
                "permissions": {
                    "bsonType": "array",
                    "maxItems": 50,
                    "items": {
                        "bsonType": "object",
                        "required": ["type", "number"],
                        "properties": {
                            "type": {"enum": list(MANUFACTURER_DOCUMENT_TYPES)},
                            "number": _str(2, 80),
                            "issued_by": _opt_str(160),
                            "valid_until": OPT_DATE,
                            "scope": _opt_str(300),
                        },
                    },
                },
                "verification": {
                    "bsonType": ["object", "null"],
                    "required": ["status"],
                    "properties": {
                        "status": {"enum": list(MANUFACTURER_VERIFICATION)},
                        "note": _opt_str(2000),
                        "by": OPT_OID,
                        "at": OPT_DATE,
                    },
                },
                "is_demo": {"bsonType": "bool"},
                "internal_agreement_ref": _opt_str(120),
                "internal_notes": _opt_str(2000),
                "created_at": DATE,
                "updated_at": DATE,
            },
        },
        "products": {
            "bsonType": "object",
            "required": [
                "slug", "name", "generic_name", "strength", "dosage_form", "therapeutic_category", "category",
                "description", "packaging", "storage", "documentation", "manufacturer_id", "eligible_countries",
                "status", "is_demo", "created_at", "updated_at",
            ],
            "properties": {
                "slug": {"bsonType": "string", "pattern": "^[a-z0-9]+(?:-[a-z0-9]+)*$", "maxLength": 120},
                "name": _str(2, 160),
                "generic_name": _str(2, 160),
                "strength": _str(1, 60),
                # Controlled by the catalogue_terms collection (validated by the API).
                "dosage_form": _str(2, 80),
                "therapeutic_category": _str(2, 80),
                "category": {"enum": list(PRODUCT_CATEGORIES)},
                "description": _str(10, 2000),
                "packaging": _str(3, 400),
                "storage": _str(3, 300),
                "documentation": {"bsonType": "array", "uniqueItems": True, "items": {"enum": list(PRODUCT_DOCUMENTS)}},
                "manufacturer_id": OID,
                "eligible_countries": MARKET_LIST,
                "status": {"enum": list(PRODUCT_STATUSES)},
                # Low-stock alert threshold (available units across released, in-date batches).
                "reorder_level": {"bsonType": ["int", "long", "null"], "minimum": 0},
                "is_demo": {"bsonType": "bool"},
                "internal_reference_cost": {"bsonType": ["object", "null"]},
                "internal_notes": _opt_str(2000),
                "archived_at": OPT_DATE,
                "created_at": DATE,
                "updated_at": DATE,
            },
        },
        "batches": {
            "bsonType": "object",
            "required": [
                "product_id", "batch_number", "manufacturing_date", "expiry_date", "quantity_available", "unit",
                "storage_conditions", "packaging", "status", "country_restrictions", "documents", "is_demo",
                "created_at", "updated_at",
            ],
            "properties": {
                "product_id": OID,
                "manufacturer_id": OPT_OID,
                "batch_number": REFERENCE,
                "manufacturing_date": DATE,
                "expiry_date": DATE,
                # Totals over every location. quantity_available = on_hand - reserved (see EXTRA_VALIDATORS).
                "received_quantity": NON_NEG_INT,
                "on_hand": NON_NEG_INT,
                "reserved": NON_NEG_INT,
                "quantity_available": NON_NEG_INT,
                "dispatched": NON_NEG_INT,
                # Per-location stock. Changed only by app/inventory.py, one atomic update per movement.
                "stock": {
                    "bsonType": "array",
                    "items": {
                        "bsonType": "object",
                        "required": ["location_id", "warehouse_id", "on_hand", "reserved", "available"],
                        "properties": {
                            "location_id": OID,
                            "warehouse_id": OID,
                            "on_hand": NON_NEG_INT,
                            "reserved": NON_NEG_INT,
                            "available": NON_NEG_INT,
                        },
                    },
                },
                # Incremented by every stock movement; the ledger holds one entry per value.
                "ledger_seq": NON_NEG_INT,
                "last_movement_id": OPT_OID,
                "unit": _str(2, 40),
                "storage_conditions": _str(3, 300),
                "packaging": _str(3, 400),
                # Release status. Only released batches are ever shown to buyers or allocated.
                "status": {"enum": [s.value for s in BatchStatus]},
                "quality_status": {"enum": list(QUALITY_STATUSES)},
                "quality_note": _opt_str(2000),
                "supplier_reference": _opt_str(80),
                "received_at": OPT_DATE,
                # Empty = every market the product is eligible for.
                "country_restrictions": MARKET_LIST,
                "documents": {
                    "bsonType": "array",
                    "items": {
                        "bsonType": "object",
                        "required": ["type", "availability"],
                        "properties": {
                            "type": {"enum": list(PRODUCT_DOCUMENTS)},
                            "availability": {"enum": list(DOCUMENT_AVAILABILITY)},
                        },
                    },
                },
                "is_demo": {"bsonType": "bool"},
                "internal_purchase_cost": {"bsonType": ["object", "null"]},
                "internal_supplier_agreement_ref": _opt_str(120),
                "internal_notes": _opt_str(2000),
                "created_at": DATE,
                "updated_at": DATE,
            },
        },
        "batch_allocations": {
            "bsonType": "object",
            "required": ["batch_id", "organization_id", "quantity", "status", "created_at"],
            "properties": {
                "batch_id": OID,
                "organization_id": OID,
                "quantity": NON_NEG_INT,
                "status": {"enum": ["reserved", "released", "shipped"]},
                "created_at": DATE,
            },
        },
        "rfqs": {
            "bsonType": "object",
            "required": [
                "organization_id", "reference", "status", "created_by", "destination_country", "delivery_location",
                "items", "item_count", "messages", "internal_notes", "history", "created_at", "updated_at",
            ],
            "properties": {
                "organization_id": OID,
                "reference": REFERENCE,
                "status": {"enum": list(RFQ_STATUSES)},
                "created_by": OID,
                "buyer_reference": _opt_str(60),
                "destination_country": {"enum": list(MARKETS)},
                "delivery_location": _str(2, 120),
                "required_by": OPT_DATE,
                "preferred_incoterm": {"enum": [*INCOTERMS, None]},
                "delivery_requirements": _opt_str(2000),
                "items": {
                    "bsonType": "array",
                    "minItems": 1,
                    "maxItems": 25,
                    "items": {
                        "bsonType": "object",
                        "required": ["product_id", "product", "quantity", "unit", "packaging"],
                        "properties": {
                            "product_id": OID,
                            "product": PRODUCT_SNAPSHOT,
                            "quantity": POS_INT,
                            "unit": {"enum": list(QUANTITY_UNITS)},
                            "packaging": _str(2, 200),
                            "notes": _opt_str(500),
                        },
                    },
                },
                "item_count": NON_NEG_INT,
                "assigned_to": OPT_OID,
                "assigned_at": OPT_DATE,
                # Conversation the buyer can read: information requests and replies.
                "messages": MESSAGES,
                # Staff only; never returned by a buyer endpoint.
                "internal_notes": {
                    "bsonType": "array",
                    "items": {
                        "bsonType": "object",
                        "required": ["author_id", "body", "at"],
                        "properties": {"author_id": OID, "body": _str(2, 2000), "at": DATE},
                    },
                },
                "history": _history(RFQ_STATUSES),
                "quotation_id": OPT_OID,
                "outcome": {"enum": ["accepted", "rejected", "expired", "withdrawn", None]},
                "submitted_at": OPT_DATE,
                "decided_at": OPT_DATE,
                "created_at": DATE,
                "updated_at": DATE,
            },
        },
        "quotations": {
            "bsonType": "object",
            "required": [
                "organization_id", "rfq_id", "reference", "status", "revision", "version", "currency", "content",
                "buyer", "messages", "history", "prepared_by", "created_at", "updated_at",
            ],
            "properties": {
                "organization_id": OID,
                "rfq_id": OID,
                "reference": REFERENCE,
                "status": {"enum": list(QUOTATION_STATUSES)},
                "revision": POS_INT,
                # Incremented on every write; edits must name the version they started from.
                "version": POS_INT,
                "currency": {"enum": sorted(CURRENCIES)},
                # The working copy staff edit.
                "content": QUOTATION_CONTENT,
                # Buyer details frozen into the quotation document.
                "buyer": BUYER_SNAPSHOT,
                # What the buyer sees: the last approved and sent revision. Drafts never reach buyers.
                "published": {
                    "bsonType": ["object", "null"],
                    "required": ["revision", "content", "buyer", "sent_at", "valid_until"],
                    "properties": {
                        "revision": POS_INT,
                        "content": QUOTATION_CONTENT,
                        "buyer": BUYER_SNAPSHOT,
                        "sent_at": DATE,
                        "valid_until": DATE,
                    },
                },
                "valid_until": OPT_DATE,
                "sent_at": OPT_DATE,
                "viewed_at": OPT_DATE,
                "prepared_by": OID,
                "submitted_by": OPT_OID,
                "submitted_at": OPT_DATE,
                "approved_by": OPT_OID,
                "approved_at": OPT_DATE,
                "approval_note": _opt_str(2000),
                # Withdrawn by staff while sent and unanswered. Revisions, the published copy and history are kept.
                "withdrawal": {
                    "bsonType": ["object", "null"],
                    "required": ["by", "at", "reason", "revision"],
                    "properties": {"by": OID, "at": DATE, "reason": _str(10, 1000), "revision": POS_INT},
                },
                "messages": MESSAGES,
                "buyer_response": {
                    "bsonType": ["object", "null"],
                    "required": ["decision", "by", "at"],
                    "properties": {
                        "decision": {"enum": ["accepted", "rejected"]},
                        "note": _opt_str(2000),
                        "purchase_order_reference": _opt_str(60),
                        "by": OID,
                        "at": DATE,
                    },
                },
                "history": _history(QUOTATION_STATUSES),
                "created_at": DATE,
                "updated_at": DATE,
            },
        },
        # Yearly sequences for RFQ and quotation numbers: {_id: "rfq:2026", seq: 41}.
        "counters": {
            "bsonType": "object",
            "required": ["seq"],
            "properties": {"seq": NON_NEG_INT},
        },
        "orders": {
            "bsonType": "object",
            "required": [
                "organization_id", "quotation_id", "rfq_id", "reference", "status", "currency", "buyer", "lines",
                "charges", "subtotal", "charges_total", "total", "destination_country", "approvals", "history",
                "created_by", "version", "created_at", "updated_at",
            ],
            "properties": {
                "organization_id": OID,
                "quotation_id": OID,
                "rfq_id": OID,
                "quotation_reference": REFERENCE,
                "quotation_revision": POS_INT,
                "reference": REFERENCE,
                "status": {"enum": list(ORDER_STATUSES)},
                "currency": {"enum": sorted(CURRENCIES)},
                "buyer": BUYER_SNAPSHOT,
                "buyer_po_reference": _opt_str(60),
                "lines": {
                    "bsonType": "array",
                    "minItems": 1,
                    "maxItems": 25,
                    "items": {
                        "bsonType": "object",
                        "required": ["product_id", "product", "quantity", "unit", "packaging", "unit_price", "line_total", "allocations"],
                        "properties": {
                            "product_id": OID,
                            "product": PRODUCT_SNAPSHOT,
                            "quantity": POS_INT,
                            "unit": {"enum": list(QUANTITY_UNITS)},
                            "packaging": _str(2, 200),
                            "unit_price": MONEY,
                            "line_total": MONEY,
                            "allocations": {
                                "bsonType": "array",
                                "items": {
                                    "bsonType": "object",
                                    "required": ["reservation_id", "batch_id", "batch_number", "expiry_date", "location_id", "quantity"],
                                    "properties": {
                                        "reservation_id": OID,
                                        "batch_id": OID,
                                        "batch_number": REFERENCE,
                                        "expiry_date": DATE,
                                        "location_id": OID,
                                        "quantity": POS_INT,
                                    },
                                },
                            },
                        },
                    },
                },
                "charges": QUOTATION_CONTENT["properties"]["charges"],
                "subtotal": MONEY,
                "charges_total": MONEY,
                "total": MONEY,
                "payment_terms": _opt_str(500),
                "incoterm": {"enum": [*INCOTERMS, None]},
                "incoterm_place": _opt_str(120),
                "delivery_estimate": _opt_str(200),
                "destination_country": {"enum": list(MARKETS)},
                "delivery_location": _opt_str(120),
                # Verified payments must reach this amount before a shipment can be dispatched (set by finance).
                "prepayment_required": OPT_MONEY,
                # Structured payment terms (for example 70% advance before dispatch, 30% after delivery). When present,
                # dispatch needs verified payments of at least advance_amount, whatever prepayment_required says.
                "payment_schedule": {
                    "bsonType": ["object", "null"],
                    "required": ["policy", "advance_percent", "balance_percent", "advance_amount", "balance_amount", "basis_total",
                                 "advance_due", "balance_due", "set_at"],
                    "properties": {
                        "policy": {"enum": list(PAYMENT_POLICY_KEYS)},
                        # Null for a fixed-amount split (P5-A).
                        "advance_percent": {"bsonType": ["int", "long", "null"], "minimum": 0, "maximum": 100},
                        "balance_percent": {"bsonType": ["int", "long", "null"], "minimum": 0, "maximum": 100},
                        "advance_amount": MONEY,
                        "balance_amount": MONEY,
                        "basis_total": MONEY,
                        "advance_due": {"enum": list(PAYMENT_DUE_POINTS)},
                        "balance_due": {"enum": list(PAYMENT_DUE_POINTS)},
                        "set_at": DATE,
                        "set_by": OPT_OID,
                        "source": _opt_str(60),
                        # P5-A: copied from the accepted quotation's plan when the order is created.
                        "basis": {"enum": list(PAYMENT_PLAN_BASES)},
                        "currency": _str(3, 3),
                        "advance_description": _opt_str(120),
                        "balance_description": _opt_str(120),
                        "terms": _opt_str(500),
                        "quotation_revision": {"bsonType": ["int", "long"], "minimum": 1},
                    },
                },
                "approvals": {
                    "bsonType": "object",
                    "properties": {
                        step: {
                            "bsonType": ["object", "null"],
                            "required": ["by", "at"],
                            "properties": {"by": OID, "at": DATE, "note": _opt_str(2000)},
                        }
                        for step in STEP_NAMES
                    },
                },
                "allocation_lock": OPT_DATE,
                "history": _history(ORDER_STATUSES),
                "created_by": OID,
                "version": POS_INT,
                "closed_at": OPT_DATE,
                "created_at": DATE,
                "updated_at": DATE,
            },
        },
        "payments": {
            "bsonType": "object",
            "required": [
                "reference", "order_id", "organization_id", "amount", "currency", "payment_date", "method",
                "transaction_reference", "status", "source", "recorded_by", "history", "created_at", "updated_at",
            ],
            "properties": {
                "reference": REFERENCE,
                "order_id": OID,
                "organization_id": OID,
                "amount": MONEY,
                "currency": {"enum": sorted(CURRENCIES)},
                "payment_date": DATE,
                "method": {"enum": list(PAYMENT_METHODS)},
                "transaction_reference": _str(2, 80),
                "status": {"enum": list(PAYMENT_STATUSES)},
                "source": {"enum": ["buyer", "staff"]},
                "recorded_by": OID,
                "note": _opt_str(1000),
                # A payment is only ever verified with the bank's own confirmation reference.
                "verification": {
                    "bsonType": ["object", "null"],
                    "required": ["by", "at", "bank_reference", "received_on"],
                    "properties": {
                        "by": OID, "at": DATE, "bank_reference": _str(2, 80), "received_on": DATE, "note": _opt_str(1000),
                        "bank_reference_key": {"bsonType": ["string", "null"], "maxLength": 80},
                    },
                },
                "rejection": {
                    "bsonType": ["object", "null"],
                    "required": ["by", "at", "reason"],
                    "properties": {"by": OID, "at": DATE, "reason": _str(5, 1000)},
                },
                # Voided while awaiting verification (entered in error, duplicate, withdrawn report). Never deleted.
                "void": {
                    "bsonType": ["object", "null"],
                    "required": ["by", "at", "reason"],
                    "properties": {"by": OID, "at": DATE, "reason": _str(10, 1000)},
                },
                "history": _history(PAYMENT_STATUSES),
                "created_at": DATE,
                "updated_at": DATE,
            },
        },
        "shipments": {
            "bsonType": "object",
            "required": ["organization_id", "order_id", "reference", "status", "destination", "lines", "events", "created_by", "version", "created_at", "updated_at"],
            "properties": {
                "organization_id": OID,
                "order_id": OID,
                "reference": REFERENCE,
                "status": {"enum": list(SHIPMENT_STATUSES)},
                "destination": {
                    "bsonType": "object",
                    "required": ["country"],
                    "properties": {"country": {"enum": list(MARKETS)}, "location": _opt_str(120)},
                },
                "shipping_method": {"enum": [*SHIPPING_METHODS, None]},
                "carrier": _opt_str(120),
                "tracking_reference": _opt_str(80),
                "dispatch_date": OPT_DATE,
                "eta": OPT_DATE,
                "delivered_at": OPT_DATE,
                "delay_reason": _opt_str(1000),
                "lines": {
                    "bsonType": "array",
                    "items": {
                        "bsonType": "object",
                        "required": ["product_id", "product", "batch_id", "batch_number", "quantity", "unit", "reservation_id"],
                        "properties": {
                            "product_id": OID, "product": PRODUCT_SNAPSHOT, "batch_id": OID, "batch_number": REFERENCE,
                            "expiry_date": OPT_DATE, "quantity": POS_INT, "unit": _str(2, 40), "reservation_id": OID,
                        },
                    },
                },
                "events": {
                    "bsonType": "array",
                    "items": {
                        "bsonType": "object",
                        "required": ["status", "at"],
                        "properties": {
                            "status": {"enum": list(SHIPMENT_STATUSES)}, "at": DATE, "note": _opt_str(1000),
                            "location": _opt_str(120), "actor_id": OPT_OID,
                        },
                    },
                },
                "last_event": {
                    "bsonType": ["object", "null"],
                    "required": ["description", "at"],
                    "properties": {"description": _str(2, 300), "location": _opt_str(120), "at": DATE},
                },
                "created_by": OID,
                "version": POS_INT,
                "created_at": DATE,
                "updated_at": DATE,
            },
        },
        "warehouses": {
            "bsonType": "object",
            "required": ["code", "name", "country", "status", "is_demo", "created_at", "updated_at"],
            "properties": {
                "code": {"bsonType": "string", "pattern": "^[A-Z0-9][A-Z0-9-]{1,19}$"},
                "name": _str(2, 120),
                "country": _str(2, 80),
                "address": _opt_str(400),
                "licence_reference": _opt_str(120),
                "status": {"enum": ["active", "inactive"]},
                "is_demo": {"bsonType": "bool"},
                "created_at": DATE,
                "updated_at": DATE,
            },
        },
        "locations": {
            "bsonType": "object",
            "required": ["warehouse_id", "code", "type", "status", "is_demo", "created_at", "updated_at"],
            "properties": {
                "warehouse_id": OID,
                "code": {"bsonType": "string", "pattern": "^[A-Z0-9][A-Z0-9-]{0,29}$"},
                "type": {"enum": list(LOCATION_TYPES)},
                "description": _opt_str(200),
                "temperature_range": _opt_str(60),
                "status": {"enum": ["active", "inactive"]},
                "is_demo": {"bsonType": "bool"},
                "created_at": DATE,
                "updated_at": DATE,
            },
        },
        # The inventory ledger: append-only, one entry per quantity change, numbered per batch.
        "stock_movements": {
            "bsonType": "object",
            "required": ["batch_id", "product_id", "seq", "type", "quantity", "delta_on_hand", "delta_reserved", "balance_after", "created_at"],
            "properties": {
                "batch_id": OID,
                "product_id": OID,
                "seq": POS_INT,
                "type": {"enum": list(MOVEMENT_TYPES)},
                "quantity": POS_INT,
                "location_id": OPT_OID,
                "to_location_id": OPT_OID,
                "delta_on_hand": {"bsonType": ["int", "long"]},
                "delta_reserved": {"bsonType": ["int", "long"]},
                "balance_after": {
                    "bsonType": "object",
                    "required": ["on_hand", "reserved", "available"],
                    "properties": {"on_hand": NON_NEG_INT, "reserved": NON_NEG_INT, "available": NON_NEG_INT},
                },
                "reason": _opt_str(40),
                "note": _opt_str(1000),
                "reference": {
                    "bsonType": ["object", "null"],
                    "properties": {"type": _str(2, 40), "id": OPT_OID, "label": _opt_str(120)},
                },
                "actor_id": OPT_OID,
                "is_demo": {"bsonType": "bool"},
                "created_at": DATE,
            },
        },
        "stock_reservations": {
            "bsonType": "object",
            "required": ["batch_id", "product_id", "location_id", "quantity", "purpose", "status", "created_by", "created_at"],
            "properties": {
                "batch_id": OID,
                "product_id": OID,
                "location_id": OID,
                "quantity": POS_INT,
                "purpose": {"enum": ["order", "manual"]},
                "order_id": OPT_OID,
                "shipment_id": OPT_OID,
                "reference": _opt_str(120),
                "status": {"enum": ["active", "released", "dispatched"]},
                "note": _opt_str(1000),
                "created_by": OPT_OID,
                "closed_by": OPT_OID,
                "closed_at": OPT_DATE,
                "is_demo": {"bsonType": "bool"},
                "created_at": DATE,
            },
        },
        "catalogue_terms": {
            "bsonType": "object",
            "required": ["kind", "value", "status", "order", "created_at"],
            "properties": {
                "kind": {"enum": list(CATALOGUE_TERM_KINDS)},
                "value": _str(2, 80),
                "status": {"enum": ["active", "archived"]},
                "order": {"bsonType": ["int", "long"]},
                "created_at": DATE,
            },
        },
        "notifications": {
            "bsonType": "object",
            "required": ["user_id", "organization_id", "kind", "level", "title", "body", "created_at"],
            "properties": {
                "user_id": OID,
                "organization_id": OPT_OID,
                "kind": _str(3, 60),
                "level": {"enum": list(NOTIFICATION_LEVELS)},
                "title": _str(2, 160),
                "body": _str(1, 2000),
                "link": {"bsonType": ["string", "null"], "pattern": "^/[^/]", "maxLength": 300},
                "read_at": OPT_DATE,
                "created_at": DATE,
                # Follow-up notices (app/followups.py): "<follow-up id>:<user id>", unique, so a retry never repeats one.
                "key": _opt_str(80),
            },
        },
    }
)

# Cross-field rules that $jsonSchema cannot express.
EXTRA_VALIDATORS: dict[str, dict[str, Any]] = {
    "batches": {
        "$and": [
            {"$expr": {"$gt": ["$expiry_date", "$manufacturing_date"]}},
            # Batches managed by the ledger keep their totals consistent: available = on hand - reserved.
            {"$or": [
                {"on_hand": {"$exists": False}},
                {"$expr": {"$eq": ["$quantity_available", {"$subtract": ["$on_hand", "$reserved"]}]}},
            ]},
        ]
    },
    "payments": {"$expr": {"$gt": ["$amount", 0]}},
}

_ACTIVITY_INDEXES = {
    name: [
        IndexModel([("reference", ASCENDING)], unique=True, name="reference_unique"),
        IndexModel([("organization_id", ASCENDING), ("status", ASCENDING), ("updated_at", DESCENDING)], name="org_status_recent"),
        # Phase 9: unfiltered staff lists sort by recency; buyer lists sort by creation within the company.
        IndexModel([("updated_at", DESCENDING), ("_id", DESCENDING)], name="recent"),
        IndexModel([("organization_id", ASCENDING), ("created_at", DESCENDING)], name="org_created"),
    ]
    for name in ("rfqs", "quotations", "orders", "shipments")
}
_ACTIVITY_INDEXES["rfqs"] += [
    IndexModel([("status", ASCENDING), ("submitted_at", DESCENDING)], name="status_submitted"),
    IndexModel([("assigned_to", ASCENDING), ("status", ASCENDING)], name="assignee"),
]
_ACTIVITY_INDEXES["orders"] += [
    # One sales order per accepted quotation.
    IndexModel([("quotation_id", ASCENDING)], unique=True, name="quotation_unique"),
    IndexModel([("status", ASCENDING), ("updated_at", DESCENDING)], name="status_recent"),
]
_ACTIVITY_INDEXES["shipments"] += [
    IndexModel([("order_id", ASCENDING), ("status", ASCENDING)], name="order_status"),
    IndexModel([("status", ASCENDING), ("updated_at", DESCENDING)], name="status_recent"),
    # Batch 2 search: the created / ETA sorts and date ranges, and exact tracking-reference lookups.
    IndexModel([("created_at", DESCENDING), ("_id", DESCENDING)], name="created"),
    IndexModel([("eta", ASCENDING), ("_id", ASCENDING)], name="eta"),
    IndexModel([("tracking_reference", ASCENDING)], name="tracking_reference"),
]
_ACTIVITY_INDEXES["quotations"] += [
    # One quotation per RFQ; revisions are made in place and kept in its history.
    IndexModel([("rfq_id", ASCENDING)], unique=True, name="rfq_unique"),
    IndexModel([("status", ASCENDING), ("updated_at", DESCENDING)], name="status_recent"),
    IndexModel([("status", ASCENDING), ("valid_until", ASCENDING)], name="expiry"),
]

INDEXES.update(
    {
        "manufacturers": [IndexModel([("name", ASCENDING)], name="name")],
        "products": [
            IndexModel([("slug", ASCENDING)], unique=True, name="slug_unique"),
            IndexModel([("status", ASCENDING), ("name", ASCENDING)], name="status_name"),
            IndexModel(
                [("status", ASCENDING), ("category", ASCENDING), ("therapeutic_category", ASCENDING), ("dosage_form", ASCENDING)],
                name="filters",
            ),
            IndexModel([("eligible_countries", ASCENDING)], name="eligibility"),
            IndexModel([("manufacturer_id", ASCENDING)], name="manufacturer"),
        ],
        "batches": [
            IndexModel([("product_id", ASCENDING), ("batch_number", ASCENDING)], unique=True, name="product_batch_unique"),
            IndexModel([("product_id", ASCENDING), ("status", ASCENDING), ("expiry_date", ASCENDING)], name="visible"),
            IndexModel([("status", ASCENDING), ("expiry_date", ASCENDING)], name="status_expiry"),
            IndexModel([("manufacturer_id", ASCENDING)], name="manufacturer"),
        ],
        "batch_allocations": [
            IndexModel([("batch_id", ASCENDING)], name="batch"),
            IndexModel([("organization_id", ASCENDING)], name="organization"),
        ],
        **_ACTIVITY_INDEXES,
        "payments": [
            IndexModel([("reference", ASCENDING)], unique=True, name="reference_unique"),
            IndexModel([("order_id", ASCENDING), ("status", ASCENDING)], name="order_status"),
            IndexModel([("organization_id", ASCENDING), ("created_at", DESCENDING)], name="org_recent"),
            IndexModel([("status", ASCENDING), ("created_at", DESCENDING)], name="status_recent"),
            # Batch 2 search: the default and payment-date sorts and date ranges, and transaction-reference lookups.
            IndexModel([("created_at", DESCENDING), ("_id", DESCENDING)], name="recent"),
            IndexModel([("payment_date", DESCENDING), ("_id", DESCENDING)], name="paid"),
            IndexModel([("transaction_reference", ASCENDING)], name="transaction_reference"),
        ],
        "warehouses": [IndexModel([("code", ASCENDING)], unique=True, name="code_unique")],
        "locations": [IndexModel([("warehouse_id", ASCENDING), ("code", ASCENDING)], unique=True, name="warehouse_code_unique")],
        "stock_movements": [
            IndexModel([("batch_id", ASCENDING), ("seq", ASCENDING)], unique=True, name="batch_seq_unique"),
            IndexModel([("created_at", DESCENDING)], name="recent"),
            IndexModel([("product_id", ASCENDING), ("created_at", DESCENDING)], name="product_recent"),
            IndexModel([("reference.id", ASCENDING)], name="reference"),
            IndexModel([("type", ASCENDING), ("created_at", DESCENDING)], name="type_recent"),
        ],
        "stock_reservations": [
            IndexModel([("batch_id", ASCENDING), ("status", ASCENDING)], name="batch_status"),
            IndexModel([("order_id", ASCENDING), ("status", ASCENDING)], name="order_status"),
        ],
        "catalogue_terms": [IndexModel([("kind", ASCENDING), ("value", ASCENDING)], unique=True, name="kind_value_unique")],
        "notifications": [
            IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="user_recent"),
            IndexModel([("user_id", ASCENDING), ("read_at", ASCENDING)], name="user_unread"),
            IndexModel([("key", ASCENDING)], unique=True, name="followup_key", partialFilterExpression={"key": {"$type": "string"}}),
            IndexModel([("created_at", ASCENDING)], expireAfterSeconds=365 * 24 * 3600, name="ttl"),
        ],
    }
)

assert set(ACTIVE_ORDER_STATUSES) <= set(ORDER_STATUSES)



# ---------------------------------------------------------------- Phase 8: regulatory compliance and controlled documents

SCHEMAS.update(
    {
        "country_profiles": {
            "bsonType": "object",
            "required": ["code", "name", "roles", "authority", "required_documents", "product_restrictions", "source_references",
                         "verification_status", "version", "rules_version", "created_at", "updated_at"],
            "properties": {
                "code": {"bsonType": "string", "pattern": "^[A-Z]{2}$"},
                "name": _str(2, 80),
                "roles": {"bsonType": "array", "minItems": 1, "uniqueItems": True, "items": {"enum": list(COUNTRY_ROLES)}},
                "authority": {"bsonType": "object", "required": ["name"], "properties": {"name": _str(2, 200), "website": _opt_str(300)}},
                "product_registration_requirements": _opt_str(4000),
                "importer_licence_requirements": _opt_str(4000),
                "required_documents": {"bsonType": "array", "maxItems": 60, "items": {
                    "bsonType": "object", "required": ["id", "scope", "document_type", "mandatory"],
                    "properties": {"id": OID, "scope": {"enum": list(REQUIREMENT_SCOPES)}, "document_type": _str(2, 60),
                                   "mandatory": {"bsonType": "bool"}, "note": _opt_str(500)}}},
                "product_restrictions": {"bsonType": "array", "maxItems": 100, "items": {
                    "bsonType": "object", "required": ["id", "rule"],
                    "properties": {"id": OID, "product_id": OPT_OID, "therapeutic_category": _opt_str(80), "rule": _str(3, 1000)}}},
                "source_references": {"bsonType": "array", "maxItems": 50, "items": {
                    "bsonType": "object", "required": ["id", "title"],
                    "properties": {"id": OID, "title": _str(2, 300), "url": _opt_str(500), "accessed_on": OPT_DATE}}},
                "verification_status": {"enum": list(PROFILE_VERIFICATION)},
                "review_note": _opt_str(2000),
                "last_reviewed_at": OPT_DATE,
                "reviewed_by": OPT_OID,
                "version": POS_INT,
                "rules_version": POS_INT,
                "created_at": DATE,
                "updated_at": DATE,
            },
        },
        "product_eligibility": {
            "bsonType": "object",
            "required": ["product_id", "manufacturer_id", "country_code", "registration_status", "status", "evidence", "version",
                         "created_at", "updated_at"],
            "properties": {
                "product_id": OID,
                "manufacturer_id": OID,
                "country_code": {"bsonType": "string", "pattern": "^[A-Z]{2}$"},
                "registration_status": {"enum": list(REGISTRATION_STATUSES)},
                "registration_number": _opt_str(80),
                "registration_expiry": OPT_DATE,
                "status": {"enum": list(ELIGIBILITY_STATUSES)},
                "note": _opt_str(2000),
                "reviewer_id": OPT_OID,
                "decided_at": OPT_DATE,
                "approved_at": OPT_DATE,
                "valid_until": OPT_DATE,
                "rules_version": {"bsonType": ["int", "long", "null"]},
                "evidence": {"bsonType": "array", "items": {
                    "bsonType": "object", "required": ["document_id", "document_type", "version"],
                    "properties": {"document_id": OID, "document_type": _str(2, 60), "version": POS_INT, "expiry_date": OPT_DATE}}},
                "created_by": OPT_OID,
                "version": POS_INT,
                "created_at": DATE,
                "updated_at": DATE,
            },
        },
        "controlled_documents": {
            "bsonType": "object",
            "required": ["owner_type", "owner_id", "document_type", "title", "lineage_id", "version", "status", "file_id", "filename",
                         "content_type", "size", "sha256", "buyer_visible", "verification", "uploaded_by", "uploaded_at", "retention_until"],
            "properties": {
                "owner_type": {"enum": list(DOCUMENT_OWNERS)},
                "owner_id": OID,
                "organization_id": OPT_OID,
                "document_type": _str(2, 60),
                "title": _str(2, 200),
                "reference_number": _opt_str(120),
                "issued_by": _opt_str(200),
                "issue_date": OPT_DATE,
                "expiry_date": OPT_DATE,
                "lineage_id": OID,
                "version": POS_INT,
                "supersedes": OPT_OID,
                "status": {"enum": list(DOCUMENT_STATUSES)},
                "file_id": OID,
                "filename": _str(1, 200),
                "content_type": {"enum": ["application/pdf", "image/png", "image/jpeg"]},
                "size": POS_INT,
                "sha256": {"bsonType": "string", "pattern": "^[0-9a-f]{64}$"},
                "buyer_visible": {"bsonType": "bool"},
                "verification": {"bsonType": "object", "required": ["status"], "properties": {
                    "status": {"enum": list(DOCUMENT_VERIFICATION)}, "by": OPT_OID, "at": OPT_DATE, "note": _opt_str(1000)}},
                "withdrawn": {"bsonType": ["object", "null"]},
                "superseded_at": OPT_DATE,
                "uploaded_by": OID,
                "uploaded_at": DATE,
                "retention_until": DATE,
            },
        },
        "export_documents": {
            "bsonType": "object",
            "required": ["shipment_id", "order_id", "document_type", "issuer_type", "mandatory", "source", "not_applicable", "created_at", "updated_at"],
            "properties": {
                "shipment_id": OID,
                "order_id": OID,
                "document_type": {"enum": list(EXPORT_DOCUMENT_TYPES)},
                "issuer_type": _str(2, 40),
                "mandatory": {"bsonType": "bool"},
                "source": {"enum": ["standard", "country_rule"]},
                "not_applicable": {"bsonType": "bool"},
                "not_applicable_reason": _opt_str(1000),
                "created_at": DATE,
                "updated_at": DATE,
            },
        },
    }
)

INDEXES.update(
    {
        "country_profiles": [IndexModel([("code", ASCENDING)], unique=True, name="code_unique")],
        "product_eligibility": [
            IndexModel([("product_id", ASCENDING), ("country_code", ASCENDING)], unique=True, name="product_country_unique"),
            IndexModel([("country_code", ASCENDING), ("status", ASCENDING)], name="country_status"),
            IndexModel([("status", ASCENDING), ("valid_until", ASCENDING)], name="status_validity"),
        ],
        "controlled_documents": [
            IndexModel([("owner_type", ASCENDING), ("owner_id", ASCENDING), ("document_type", ASCENDING), ("status", ASCENDING)], name="owner"),
            IndexModel([("lineage_id", ASCENDING), ("version", ASCENDING)], unique=True, name="lineage_version_unique"),
            IndexModel([("organization_id", ASCENDING), ("buyer_visible", ASCENDING), ("status", ASCENDING)], name="buyer_shared"),
            IndexModel([("status", ASCENDING), ("expiry_date", ASCENDING)], name="expiry"),
        ],
        "export_documents": [IndexModel([("shipment_id", ASCENDING), ("document_type", ASCENDING)], unique=True, name="shipment_type_unique")],
    }
)

# Public website enquiries: contact messages, business enquiries and quote requests from visitors
# without an account. Kept as business records (no TTL); only the hash of the sender's IP is stored.
SCHEMAS["enquiries"] = {
    "bsonType": "object",
    "required": ["reference", "kind", "status", "name", "email", "message", "product_interests", "fingerprint", "assigned_to",
                 "notes", "history", "notification", "version", "created_at", "updated_at"],
    "properties": {
        "reference": {"bsonType": "string", "pattern": "^ENQ-[0-9]{4}-[0-9]{5,}$"},
        "kind": {"enum": list(ENQUIRY_KINDS)},
        "status": {"enum": list(ENQUIRY_STATUSES)},
        "priority": {"enum": [*ENQUIRY_PRIORITIES, None]},
        "name": _str(2, 120),
        "contact_person": _opt_str(120),
        "email": _str(3, 254),
        "phone": _opt_str(24),
        "company": _opt_str(160),
        "country": _opt_str(80),
        "city": _opt_str(100),
        "address": _opt_str(300),
        "enquiry_type": {"enum": [*ENQUIRY_TYPES, None]},
        "subject": _opt_str(200),
        "source_page": _opt_str(120),
        "product_interests": {"bsonType": "array", "maxItems": 10, "items": _str(1, 200)},
        "quantity": _opt_str(120),
        "message": {"bsonType": "string", "maxLength": 2000},
        "follow_up_date": _opt_str(10),
        "source_ip_hash": _opt_str(64),
        # SHA-256 of the answers: the same enquiry sent twice within a day is recognised, not stored again.
        "fingerprint": {"bsonType": "string", "pattern": "^[0-9a-f]{64}$"},
        "client_token": _opt_str(64),
        "assigned_to": OPT_OID,
        "archived": {"bsonType": ["bool", "null"]},
        "archived_at": OPT_DATE,
        "archived_by": OPT_OID,
        "archive_reason": _opt_str(1000),
        "restored_at": OPT_DATE,
        "restored_by": OPT_OID,
        "restore_reason": _opt_str(1000),
        "deleted_at": OPT_DATE,
        "deleted_by": OPT_OID,
        "delete_reason": _opt_str(1000),
        "created_by": OPT_OID,
        "updated_by": OPT_OID,
        "notes": {
            "bsonType": "array",
            "maxItems": 500,
            "items": {"bsonType": "object", "required": ["text", "by", "at"],
                      "properties": {"text": _str(1, 2000), "by": OID, "by_name": _opt_str(120), "at": DATE}},
        },
        # Calls, emails and meetings with the enquirer (staff-only, like notes). Appended, never edited.
        "communications": {
            "bsonType": "array",
            "maxItems": 500,
            "items": {"bsonType": "object", "required": ["channel", "direction", "summary", "occurred_on", "by", "at"],
                      "properties": {"channel": {"enum": list(ENQUIRY_CHANNELS)}, "direction": {"enum": list(ENQUIRY_DIRECTIONS)},
                                     "summary": _str(1, 2000), "occurred_on": {"bsonType": "string", "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"},
                                     "by": OID, "by_name": _opt_str(120), "at": DATE}},
        },
        "history": {
            "bsonType": "array",
            "maxItems": 1000,
            "items": {
                "bsonType": "object",
                "required": ["event", "at"],
                "properties": {"event": {"enum": list(ENQUIRY_EVENTS)}, "detail": _opt_str(300), "by": OPT_OID,
                               "by_name": _opt_str(120), "at": DATE},
            },
        },
        # Staff notification outcome. Delivery runs after the enquiry is stored and never undoes it.
        "notification": {
            "bsonType": "object",
            "required": ["status"],
            "properties": {"status": {"enum": ["pending", "sent", "partial", "failed", "not_applicable"]}, "in_app": NON_NEG_INT,
                           "emails_sent": NON_NEG_INT, "emails_failed": NON_NEG_INT, "error": _opt_str(300),
                           "at": OPT_DATE},
        },
        "version": POS_INT,
        "created_at": DATE,
        "updated_at": DATE,
    },
}
INDEXES["enquiries"] = [
    IndexModel([("reference", ASCENDING)], unique=True, name="reference_unique"),
    IndexModel([("status", ASCENDING), ("created_at", DESCENDING)], name="status_recent"),
    IndexModel([("priority", ASCENDING), ("created_at", DESCENDING)], name="priority_recent"),
    IndexModel([("archived", ASCENDING), ("deleted_at", ASCENDING), ("created_at", DESCENDING)], name="archive_deleted_recent"),
    IndexModel([("country", ASCENDING), ("created_at", DESCENDING)], name="country_recent"),
    IndexModel([("assigned_to", ASCENDING), ("status", ASCENDING), ("created_at", DESCENDING)], name="assignee"),
    IndexModel([("created_at", DESCENDING)], name="recent"),
    IndexModel([("fingerprint", ASCENDING), ("created_at", DESCENDING)], name="fingerprint"),
    IndexModel([("client_token", ASCENDING)], unique=True, name="client_token_unique",
               partialFilterExpression={"client_token": {"$type": "string"}}),
]

# Configurable per-role permission overrides (currently enquiry permissions). Kept alongside rbac.py defaults.
SCHEMAS["rbac_policies"] = {
    "bsonType": "object",
    "required": ["scope", "role", "permissions", "updated_at"],
    "properties": {
        "scope": {"enum": ["enquiries"]},
        "role": {"enum": sorted(STAFF_ROLES)},
        "permissions": {"bsonType": "array", "uniqueItems": True, "items": {"enum": [p.value for p in ENQUIRY_PERMISSIONS]}},
        "updated_by": OPT_OID,
        "updated_at": DATE,
    },
}
INDEXES["rbac_policies"] = [
    IndexModel([("scope", ASCENDING), ("role", ASCENDING)], unique=True, name="scope_role_unique"),
]

# Starter profiles: the regulator's name only. Requirements, sources and verification are left for
# compliance staff to record from official sources; nothing here is presented as verified.
COUNTRY_SEED = (
    ("IN", "India", ["export_origin"], "Central Drugs Standard Control Organisation (CDSCO)"),
    ("NP", "Nepal", ["destination"], "Department of Drug Administration (DDA)"),
    ("KE", "Kenya", ["destination"], "Pharmacy and Poisons Board (PPB)"),
)


async def seed_country_profiles(db: AsyncDatabase) -> None:
    """Create the starter profiles once. Never overwrites a profile that already exists."""
    from datetime import UTC, datetime

    now = datetime.now(UTC)
    for code, name, roles, authority in COUNTRY_SEED:
        await db.country_profiles.update_one(
            {"code": code},
            {"$setOnInsert": {
                "code": code, "name": name, "roles": roles, "authority": {"name": authority, "website": None},
                "product_registration_requirements": None, "importer_licence_requirements": None,
                "required_documents": [], "product_restrictions": [], "source_references": [],
                "verification_status": "unverified",
                "review_note": "Starter profile. Record the current requirements from official sources, then verify it.",
                "last_reviewed_at": None, "reviewed_by": None, "version": 1, "rules_version": 1, "created_at": now, "updated_at": now,
            }},
            upsert=True,
        )


async def seed_catalogue_terms(db: AsyncDatabase) -> None:
    """Make sure the built-in dosage forms and therapeutic categories exist (never removes or renames)."""
    from datetime import UTC, datetime

    from .domain import DOSAGE_FORMS, THERAPEUTIC_CATEGORIES

    now = datetime.now(UTC)
    for kind, values in (("dosage_form", DOSAGE_FORMS), ("therapeutic_category", THERAPEUTIC_CATEGORIES)):
        for order, value in enumerate(values):
            await db.catalogue_terms.update_one(
                {"kind": kind, "value": value},
                {"$setOnInsert": {"kind": kind, "value": value, "status": "active", "order": order, "created_at": now}},
                upsert=True,
            )


# Audited business actions (app/audited.py). On standalone MongoDB a covered change (payment void, verification and
# rejection; quotation withdrawal; order step approval and rejection) is saved together with a `pending_audit` marker
# holding its audit event, which is removed as soon as the event is stored. A marker that stays means the audit event
# still has to be written by recovery (`python -m app.cli recover-audits`, also run at startup).
PENDING_AUDIT = {
    "bsonType": "object",
    "required": ["id", "action", "at", "event"],
    "properties": {
        "id": OID,  # the audit event's _id, fixed before the change
        "action": _str(3, 80),
        "at": DATE,  # the change's updated_at and history timestamp
        "status": {"bsonType": ["string", "null"]},
        "version": {"bsonType": ["int", "long", "null"]},  # the record version the change produced (versioned records)
        "event": {"bsonType": "object"},
        "follow_ups": {"bsonType": "array", "items": {"bsonType": "object"}},  # the change's follow-ups, stored with the event
    },
}
# Collections whose changes go through app/audited.py, and the follow-up kinds of app/followups.py (kept in step).
AUDITED_COLLECTIONS = ("payments", "quotations", "orders", "shipments", "shelf_life_rules", "organizations", "product_eligibility",
                       "controlled_documents", "batches")
FOLLOW_UP_KINDS = ("order.release_stock", "rfq.close", "notify.organization", "notify.users", "email.organization",
                   "record.transition", "record.insert", "audit.event", "rfq.quoted", "email.users")
# P6: buyer verification, eligibility decisions, document decisions and stock adjustments are audited changes too.
for _name in ("payments", "quotations", "orders", "organizations", "product_eligibility", "controlled_documents", "batches"):
    SCHEMAS[_name]["properties"]["pending_audit"] = PENDING_AUDIT
    INDEXES[_name] = [*INDEXES[_name], IndexModel([("pending_audit.id", ASCENDING)], name="pending_audit",
                                                  partialFilterExpression={"pending_audit": {"$exists": True}})]

# Follow-ups of audited changes (app/followups.py): stock release, RFQ close, notices and emails that must run exactly
# because a covered change was stored. Stored with the change and its audit event; run, retried and alerted from here.
SCHEMAS["follow_ups"] = {
    "bsonType": "object",
    "required": ["source", "seq", "kind", "payload", "at", "status", "attempts", "next_attempt_at", "created_at"],
    "properties": {
        "source": {
            "bsonType": "object",
            "required": ["collection", "id", "action", "audit_id"],
            "properties": {"collection": {"enum": list(AUDITED_COLLECTIONS)}, "id": OID, "action": _str(3, 80),
                           "audit_id": OID},
        },
        "seq": {"bsonType": ["int", "long"], "minimum": 0},
        "kind": {"enum": list(FOLLOW_UP_KINDS)},
        "payload": {"bsonType": "object"},
        "guard": {"bsonType": ["object", "null"]},
        "actor_id": OPT_OID,
        "at": DATE,  # the time of the change it follows
        "status": {"enum": ["pending", "running", "done", "skipped", "failed"]},
        "attempts": {"bsonType": ["int", "long"], "minimum": 0},
        "next_attempt_at": DATE,
        "lease": OPT_OID,
        "lease_until": OPT_DATE,
        "last_error": _opt_str(500),
        "delivered": {"bsonType": "array", "items": OID},  # emails: recipients already sent to
        "created_at": DATE,
        "done_at": OPT_DATE,
    },
}
INDEXES["follow_ups"] = [
    IndexModel([("status", ASCENDING), ("next_attempt_at", ASCENDING)], name="due"),
    IndexModel([("source.id", ASCENDING), ("status", ASCENDING)], name="source"),
]

# P2: order-level payment locks (app/payment_locks.py). `_id` is the order's `_id`, so the unique `_id` index allows one
# lock per order. The document is kept after release so `fence` keeps increasing; expiry is judged by `$$NOW` on the
# server and an expired lock is taken over by the next acquirer (no TTL index: correctness never waits for a cleanup).
SCHEMAS["payment_locks"] = {
    "bsonType": "object",
    "required": ["_id", "fence"],
    "properties": {
        "_id": OID,  # the order
        "owner": {"bsonType": ["string", "null"]},  # random ownership token of the current holder (null: free)
        "fence": {"bsonType": ["int", "long"], "minimum": 0},  # 0 when created; incremented on every acquisition
        "holder": OPT_OID,  # the user whose request holds it (information only)
        "acquired_at": OPT_DATE,
        "expires_at": OPT_DATE,  # server clock
        "released_at": OPT_DATE,
        "previous": {"bsonType": ["object", "null"]},  # the lock as it was before the last acquisition (takeover diagnostics)
        # A payment being recorded under the lock: the full payment, its audit event and follow-ups. Written by one
        # fenced update, then rolled forward (never discarded) by its writer, the next holder or recovery.
        "intent": {
            "bsonType": ["object", "null"],
            "required": ["payment", "event", "fence"],
            "properties": {"payment": {"bsonType": "object"}, "event": {"bsonType": "object"},
                           "follow_ups": {"bsonType": "array", "items": {"bsonType": "object"}}, "fence": {"bsonType": ["int", "long"]}},
        },
    },
}
INDEXES["payment_locks"] = [
    IndexModel([("intent.payment._id", ASCENDING)], name="intent_payment",
               partialFilterExpression={"intent": {"$type": "object"}}),
]
# Payment submissions carry an idempotency key (`client_token`): one payment per order, recorder and key.
SCHEMAS["payments"]["properties"]["client_token"] = {"bsonType": ["string", "null"], "pattern": "^[A-Za-z0-9-]{16,64}$"}
INDEXES["payments"] = [*INDEXES["payments"], IndexModel(
    [("order_id", ASCENDING), ("recorded_by", ASCENDING), ("client_token", ASCENDING)], unique=True, name="client_token_unique",
    partialFilterExpression={"client_token": {"$type": "string"}})]


# ---------------------------------------------------------------- P5-D: duplicate bank transfers (app/bank_refs.py)

SCHEMAS["payments"]["properties"]["transaction_reference_key"] = {"bsonType": ["string", "null"], "maxLength": 80}
INDEXES["payments"] = [
    *INDEXES["payments"],
    IndexModel([("transaction_reference_key", ASCENDING)], name="transaction_reference_key"),
    # One bank transfer verifies one payment: two verified payments can never share a bank reference key.
    IndexModel([("verification.bank_reference_key", ASCENDING)], unique=True, name="one_payment_per_bank_transfer",
               partialFilterExpression={"status": "verified", "verification.bank_reference_key": {"$type": "string"}}),
]


# ---------------------------------------------------------------- P7: privileged account approvals and access reviews

SCHEMAS["privileged_requests"] = {
    "bsonType": "object",
    "required": ["kind", "key", "role", "status", "requested_by", "requested_at", "expires_at", "history", "created_at", "updated_at"],
    "properties": {
        "kind": {"enum": ["invite", "elevate"]}, "key": _str(3, 300), "role": {"enum": ["super_admin"]},
        "status": {"enum": ["pending", "approved", "rejected", "cancelled", "failed"]},
        "invite": {"bsonType": ["object", "null"]}, "target_user_id": OPT_OID, "reason": _opt_str(500),
        "requested_by": OID, "requested_at": DATE, "expires_at": DATE, "decided_by": OPT_OID, "decided_at": OPT_DATE,
        "decision_note": _opt_str(500), "history": {"bsonType": "array"}, "created_at": DATE, "updated_at": DATE,
    },
}
INDEXES["privileged_requests"] = [
    # One open request per account (an invitation's email or the account being elevated).
    IndexModel([("key", ASCENDING)], unique=True, name="one_pending_per_account", partialFilterExpression={"status": "pending"}),
    IndexModel([("status", ASCENDING), ("created_at", DESCENDING)], name="status_recent"),
]
SCHEMAS["access_reviews"] = {
    "bsonType": "object",
    "required": ["reviewed_by", "note", "staff", "flagged", "snapshot", "created_at"],
    "properties": {"reviewed_by": OID, "note": _str(10, 2000), "staff": {"bsonType": ["int", "long"]}, "flagged": {"bsonType": ["int", "long"]},
                   "snapshot": {"bsonType": "array"}, "created_at": DATE},
}
INDEXES["access_reviews"] = [IndexModel([("created_at", DESCENDING)], name="recent")]


# ---------------------------------------------------------------- P7: payment-schedule amendments (app/schedule_amendments.py)

SCHEMAS["schedule_amendments"] = {
    "bsonType": "object",
    "required": ["order_id", "order_reference", "organization_id", "status", "proposed", "previous", "base_set_at", "reason",
                 "buyer_agreement", "requested_by", "requested_at", "history", "version", "created_at", "updated_at"],
    "properties": {
        "order_id": OID, "order_reference": REFERENCE, "organization_id": OID,
        "status": {"enum": ["requested", "approving", "approved", "rejected", "cancelled", "failed"]},
        "proposed": {"bsonType": "object"}, "previous": {"bsonType": "object"}, "base_set_at": DATE,
        "reason": _str(10, 1000), "buyer_agreement": _str(3, 200), "requested_by": OID, "requested_at": DATE,
        "decided_by": OPT_OID, "decided_at": OPT_DATE, "decision_note": _opt_str(1000), "failure": _opt_str(500),
        "history": {"bsonType": "array"}, "version": {"bsonType": ["int", "long"], "minimum": 1}, "created_at": DATE, "updated_at": DATE,
    },
}
INDEXES["schedule_amendments"] = [
    # One open amendment per order (requested, or being applied).
    IndexModel([("order_id", ASCENDING)], unique=True, name="one_open_per_order",
               partialFilterExpression={"status": {"$in": ["requested", "approving"]}}),
    IndexModel([("order_id", ASCENDING), ("created_at", DESCENDING)], name="order_recent"),
]
# Orders keep every replaced schedule (P7): orders.payment_schedule_history[] (the schedule as it was, plus replaced_at
# and replaced_by_amendment). Schedules set by an amendment carry source "amendment" and amendment_id.


# P7: receivables. orders.balance_reminders[] = {at, by, outstanding, audit_id, note}; maintenance_marks holds one
# document per once-a-day job run ("receivables-digest:YYYY-MM-DD").
SCHEMAS["maintenance_marks"] = {"bsonType": "object", "required": ["_id", "at"], "properties": {"_id": _str(3, 100), "at": DATE}}
INDEXES["maintenance_marks"] = [IndexModel([("at", DESCENDING)], name="recent")]


# ---------------------------------------------------------------- P7: batch detail corrections (app/batch_corrections.py)

SCHEMAS["batch_corrections"] = {
    "bsonType": "object",
    "required": ["batch_id", "product_id", "status", "before", "after", "reason", "requested_by", "requested_at", "history", "created_at",
                 "updated_at"],
    "properties": {
        "batch_id": OID, "product_id": OID, "status": {"enum": ["requested", "approving", "approved", "rejected", "cancelled", "failed"]},
        "before": {"bsonType": "object"}, "after": {"bsonType": "object"}, "reason": _str(10, 1000), "requested_by": OID, "requested_at": DATE,
        "decided_by": OPT_OID, "decided_at": OPT_DATE, "decision_note": _opt_str(1000), "failure": _opt_str(500),
        "history": {"bsonType": "array"}, "created_at": DATE, "updated_at": DATE,
    },
}
INDEXES["batch_corrections"] = [
    IndexModel([("batch_id", ASCENDING)], unique=True, name="one_open_per_batch",
               partialFilterExpression={"status": {"$in": ["requested", "approving"]}}),
    IndexModel([("batch_id", ASCENDING), ("created_at", DESCENDING)], name="batch_recent"),
    IndexModel([("status", ASCENDING), ("created_at", DESCENDING)], name="status_recent"),
]


# ---------------------------------------------------------------- P6: refunds (app/refunds.py)

SCHEMAS["payments"]["properties"]["refund_committed"] = {"bsonType": ["decimal", "null"]}
SCHEMAS["payments"]["properties"]["refunded"] = {"bsonType": ["decimal", "null"]}
SCHEMAS["refunds"] = {
    "bsonType": "object",
    "required": ["reference", "order_id", "organization_id", "payment_id", "payment_reference", "amount", "currency", "reason",
                 "status", "requested_by", "requested_at", "history", "version", "created_at", "updated_at"],
    "properties": {
        "reference": REFERENCE, "order_id": OID, "organization_id": OID, "payment_id": OID, "payment_reference": REFERENCE,
        "amount": MONEY, "currency": {"enum": sorted(CURRENCIES)}, "reason": _str(10, 1000),
        "status": {"enum": ["requested", "approved", "rejected", "cancelled", "paid"]},
        "requested_by": OID, "requested_at": DATE, "decided_by": OPT_OID, "decided_at": OPT_DATE, "decision_note": _opt_str(1000),
        "paid": {"bsonType": ["object", "null"], "required": ["by", "at", "bank_reference", "paid_on"],
                 "properties": {"by": OID, "at": DATE, "bank_reference": _str(2, 80), "paid_on": DATE, "note": _opt_str(1000)}},
        "cancelled": {"bsonType": ["object", "null"]},
        "history": {"bsonType": "array"}, "version": {"bsonType": "int", "minimum": 1}, "created_at": DATE, "updated_at": DATE,
    },
}
EXTRA_VALIDATORS["refunds"] = {"$expr": {"$gt": ["$amount", 0]}}
INDEXES["refunds"] = [
    IndexModel([("reference", ASCENDING)], unique=True, name="reference_unique"),
    IndexModel([("payment_id", ASCENDING), ("status", ASCENDING)], name="payment_status"),
    IndexModel([("order_id", ASCENDING)], name="order"),
    IndexModel([("status", ASCENDING), ("created_at", DESCENDING)], name="status_recent"),
]


# ---------------------------------------------------------------- P5: dispatch integrity, shelf life, shipments

# Dispatch intent on a shipment (app/dispatch.py): set when a standalone-MongoDB dispatch starts, removed when it is
# settled. A reservation claimed by a dispatch is `dispatching` until its stock has left.
SCHEMAS["shipments"]["properties"].update({
    "pending_audit": PENDING_AUDIT,
    "dispatch_intent": {
        "bsonType": "object",
        "required": ["id", "owner", "fence", "lease_until", "phase", "lines", "finish"],
        "properties": {"id": OID, "owner": OID, "fence": {"bsonType": ["int", "long"], "minimum": 1}, "lease_until": DATE,
                       "phase": {"enum": ["claiming", "applying", "reverting", "finished"]},
                       "lines": {"bsonType": "array", "items": {"bsonType": "object"}}, "finish": {"bsonType": "object"}},
    },
    # Set while the shipment is open (not cancelled): a unique index allows one open shipment per order (P5-E).
    "open_order_id": OPT_OID,
    "creation": {"bsonType": "object"},
})
INDEXES["shipments"] = [*INDEXES.get("shipments", []),
    IndexModel([("pending_audit.id", ASCENDING)], name="pending_audit", partialFilterExpression={"pending_audit": {"$exists": True}}),
    IndexModel([("dispatch_intent.id", ASCENDING)], name="dispatch_intent", partialFilterExpression={"dispatch_intent": {"$exists": True}}),
    IndexModel([("open_order_id", ASCENDING)], unique=True, name="one_open_shipment_per_order",
               partialFilterExpression={"open_order_id": {"$type": "objectId"}}),
]
SCHEMAS["stock_reservations"]["properties"]["status"] = {"enum": ["active", "dispatching", "released", "dispatched"]}
SCHEMAS["stock_reservations"]["properties"]["dispatch_intent_id"] = OID
INDEXES["stock_reservations"] = [*INDEXES["stock_reservations"],
    IndexModel([("dispatch_intent_id", ASCENDING)], name="dispatch_intent", partialFilterExpression={"dispatch_intent_id": {"$exists": True}})]
INDEXES["batches"] = [*INDEXES.get("batches", []),
    IndexModel([("pending_dispatch.op", ASCENDING)], name="pending_dispatch", partialFilterExpression={"pending_dispatch.0": {"$exists": True}})]

# Minimum remaining shelf life by destination (app/shelf_life.py): proposed by one compliance user, approved by another.
SCHEMAS["shelf_life_rules"] = {
    "bsonType": "object",
    "required": ["market", "scope", "min_remaining_days", "basis", "effective_from", "status", "proposed_by", "proposed_at",
                 "history", "version", "created_at", "updated_at"],
    "properties": {
        "market": {"enum": list(MARKETS)},
        "scope": {"enum": ["market", "category", "product"]},
        "product_id": OPT_OID,
        "product_name": _opt_str(200),
        "therapeutic_category": _opt_str(80),
        "min_remaining_days": {"bsonType": ["int", "long"], "minimum": 0, "maximum": 3650},
        "basis": _str(10, 2000),
        "effective_from": DATE,
        "status": {"enum": ["proposed", "approved", "rejected", "retired"]},
        "proposed_by": OID,
        "proposed_at": DATE,
        "decided_by": OPT_OID,
        "decided_at": OPT_DATE,
        "decision_note": _opt_str(2000),
        "history": _history(("proposed", "approved", "rejected", "retired")),
        "pending_audit": PENDING_AUDIT,
        "version": POS_INT,
        "created_at": DATE,
        "updated_at": DATE,
    },
}
INDEXES["shelf_life_rules"] = [
    IndexModel([("market", ASCENDING), ("status", ASCENDING), ("scope", ASCENDING)], name="market_status"),
    IndexModel([("pending_audit.id", ASCENDING)], name="pending_audit", partialFilterExpression={"pending_audit": {"$exists": True}}),
]


async def init_db(db: AsyncDatabase) -> None:
    existing = set(await db.list_collection_names())
    for name, schema in SCHEMAS.items():
        validator: dict[str, Any] = {"$jsonSchema": schema}
        if name in EXTRA_VALIDATORS:
            validator = {"$and": [validator, EXTRA_VALIDATORS[name]]}
        options = {"validator": validator, "validationLevel": "strict", "validationAction": "error"}
        if name in existing:
            await db.command("collMod", name, **options)
        else:
            await db.create_collection(name, **options)
    for name, indexes in INDEXES.items():
        await db[name].create_indexes(indexes)
    # GridFS file metadata: look up an organisation's documents quickly.
    await db[f"{DOCUMENT_BUCKET}.files"].create_index(
        [("metadata.organization_id", ASCENDING), ("uploadDate", DESCENDING)], name="organization"
    )
    await db[f"{RFQ_DOCUMENT_BUCKET}.files"].create_index([("metadata.rfq_id", ASCENDING), ("uploadDate", ASCENDING)], name="rfq")
    for bucket, owner in OWNED_BUCKETS.items():
        await db[f"{bucket}.files"].create_index([(f"metadata.{owner}", ASCENDING), ("uploadDate", ASCENDING)], name="owner")
    await seed_catalogue_terms(db)
    await seed_country_profiles(db)


def connect(uri: str) -> AsyncMongoClient:
    return AsyncMongoClient(uri, tz_aware=True, appname="pharma-export-api", serverSelectionTimeoutMS=8000)


# P8 monitoring (app/monitoring.py): the maintenance worker's heartbeat and the last alert sent.
SCHEMAS["heartbeats"] = {"bsonType": "object", "required": ["_id"], "properties": {"_id": {"enum": ["maintenance", "alerts"]}}}

# P8: uploads the malware scanner flagged. Never served by any endpoint; kept for the security review.
QUARANTINE_BUCKET = "quarantine"


def document_bucket(db: AsyncDatabase, name: str = DOCUMENT_BUCKET) -> AsyncGridFSBucket:
    return AsyncGridFSBucket(db, bucket_name=name)
