"""Buyer registration, validation, email verification and database validation schemas."""

from datetime import UTC, date, datetime, timedelta

import pytest
from pymongo.errors import WriteError

from app.security.tokens import digest

from .conftest import PASSWORD, PDF, PNG, register


def test_registration_creates_pending_company_and_unverified_buyer_admin(browser, h):
    b = browser()
    r = register(b, "Buyer@Example.COM", files=[("reg.pdf", PDF, "company_registration"), ("licence.png", PNG, "importer_licence")])
    assert r.status_code == 202, r.text
    assert "Check your inbox" in r.json()["message"]

    user = h.find_one("users", {"email": "buyer@example.com"})  # normalised to lower case
    assert user["role"] == "buyer_admin"
    assert user["email_verified"] is False
    assert user["password_hash"].startswith("$argon2id$")
    assert PASSWORD not in user["password_hash"]

    org = h.find_one("organizations", {"_id": user["organization_id"]})
    assert org["verification"]["status"] == "pending"
    assert org["primary_user_id"] == user["_id"]
    assert org["importer_licence"]["number"] == "IMP-2026-001"
    assert h.count("buyer_documents.files", {"metadata.organization_id": org["_id"]}) == 2
    assert h.count("audit_logs", {"action": "buyer.registered", "target.id": org["_id"]}) == 1

    email = h.last_email("buyer@example.com")
    assert "/verify-email#token=" in email["text"]
    token = h.token_from_email("buyer@example.com")
    stored = h.find_one("auth_tokens", {"user_id": user["_id"]})
    assert stored["token_hash"] == digest(token) and stored["token_hash"] != token  # only the digest is stored


def test_sign_in_requires_verified_email_then_shows_pending_status(browser, h):
    b = browser()
    register(b, "pending@example.com")
    r = b.login("pending@example.com")
    assert r.status_code == 403 and r.json()["error"]["code"] == "email_unverified"

    token = h.token_from_email("pending@example.com")
    assert b.post("/api/auth/verify-email", json={"token": token}).status_code == 200
    again = b.post("/api/auth/verify-email", json={"token": token})
    assert again.status_code == 400 and again.json()["error"]["code"] == "invalid_token"  # single use

    r = b.login("pending@example.com")
    assert r.status_code == 200
    me = r.json()
    assert me["organization"]["verification_status"] == "pending"
    assert me["catalogue_access"] is False


def test_expired_verification_token_is_rejected(browser, h):
    b = browser()
    register(b, "late@example.com")
    token = h.token_from_email("late@example.com")
    h.update("auth_tokens", {"token_hash": digest(token)}, {"$set": {"expires_at": datetime.now(UTC) - timedelta(minutes=1)}})
    assert b.post("/api/auth/verify-email", json={"token": token}).status_code == 400


def test_resend_verification_is_generic_and_replaces_old_link(browser, h):
    b = browser()
    register(b, "resend@example.com")
    old = h.token_from_email("resend@example.com")
    r = b.post("/api/auth/resend-verification", json={"email": "resend@example.com"})
    unknown = b.post("/api/auth/resend-verification", json={"email": "nobody@example.com"})
    assert r.status_code == unknown.status_code == 202
    assert r.json() == unknown.json()
    new = h.token_from_email("resend@example.com")
    assert new != old
    assert b.post("/api/auth/verify-email", json={"token": old}).status_code == 400
    assert b.post("/api/auth/verify-email", json={"token": new}).status_code == 200


def test_duplicate_email_gets_identical_response_and_creates_nothing(browser, h):
    b = browser()
    first = register(b, "dup@example.com")
    second = register(b, "dup@example.com", **{"company.legal_name": "Another Co"})
    assert first.status_code == second.status_code == 202
    assert first.json() == second.json()
    assert h.count("users", {"email": "dup@example.com"}) == 1
    assert h.count("organizations") == 1
    assert "Registration attempt" in h.last_email("dup@example.com")["subject"]


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"account.password": "short"}, "account.password"),
        ({"account.password": "password1234"}, "account.password"),
        ({"account.password": "asha-shrestha-2026"}, "account.password"),
        ({"account.email": "not-an-email"}, "account.email"),
        ({"account.phone": "call me"}, "account.phone"),
        ({"company.country": "Atlantis"}, "company.country"),
        ({"company.country": "Other"}, "company"),
        ({"company.registration_number": ""}, "company.registration_number"),
        ({"verification.business_category": "smuggler"}, "verification.business_category"),
        ({"verification.product_interests": []}, "verification.product_interests"),
        ({"verification.product_interests": ["narcotics"]}, "verification.product_interests.0"),
        ({"verification.importer_licence_expiry": (date.today() - timedelta(days=1)).isoformat()}, "verification"),
        ({"declaration": False}, "declaration"),
        ({"company.unexpected": "x"}, "company.unexpected"),
    ],
)
def test_registration_validation_errors_are_reported_per_field(browser, h, overrides, field):
    r = register(browser(), "invalid@example.com", **overrides)
    assert r.status_code == 422, r.text
    body = r.json()["error"]
    assert body["code"] == "validation_error"
    assert field in body["fields"], body
    assert h.count("users") == 0 and h.count("organizations") == 0


def test_other_country_requires_name_and_is_stored(browser, h):
    r = register(browser(), "ug@example.com", **{"company.country": "Other", "company.country_other": "Uganda"})
    assert r.status_code == 202
    assert h.find_one("organizations", {})["country_other"] == "Uganda"


def test_documents_are_required(browser, h):
    r = register(browser(), "nodocs@example.com", files=[])
    assert r.status_code == 422 and "documents" in r.json()["error"]["fields"]
    assert h.count("users") == 0


def test_disguised_executable_is_rejected_by_signature(browser, h):
    r = register(browser(), "exe@example.com", files=[("invoice.pdf", b"MZ\x90\x00" + b"\x00" * 100, "other")])
    assert r.status_code == 415 and r.json()["error"]["code"] == "unsupported_file"
    assert h.count("users") == 0


def test_oversized_document_is_rejected(browser, h, settings):
    big = b"%PDF-" + b"0" * settings.max_upload_bytes
    r = register(browser(), "big@example.com", files=[("big.pdf", big, "other")])
    assert r.status_code == 413
    assert h.count("users") == 0


def test_unknown_document_type_is_rejected(browser, h):
    r = register(browser(), "type@example.com", files=[("a.pdf", PDF, "passport_scan")])
    assert r.status_code == 422


def test_uploaded_filename_is_sanitised(browser, h):
    register(browser(), "name@example.com", files=[("..\\..\\evil<script>.exe.pdf", PDF, "other")])
    stored = h.find_one("buyer_documents.files", {})
    assert stored["filename"].endswith(".pdf")
    assert "/" not in stored["filename"] and "\\" not in stored["filename"] and "<" not in stored["filename"]


def test_database_rejects_plaintext_passwords_and_orphan_buyers(h):
    now = datetime.now(UTC)
    base = {"email": "raw@example.com", "full_name": "Raw", "role": "buyer", "status": "active",
            "email_verified": False, "created_at": now, "updated_at": now}
    with pytest.raises(WriteError):  # plaintext password
        h.run(h.db.users.insert_one, {**base, "password_hash": "hunter2hunter2", "organization_id": None})
    with pytest.raises(WriteError):  # buyer role without an organisation
        h.run(h.db.users.insert_one, {**base, "password_hash": "$argon2id$v=19$x", "organization_id": None})
    with pytest.raises(WriteError):  # unknown role
        h.run(h.db.users.insert_one, {**base, "role": "root", "password_hash": "$argon2id$v=19$x"})


def test_database_rejects_invalid_verification_status(h):
    now = datetime.now(UTC)
    with pytest.raises(WriteError):
        h.run(h.db.organizations.insert_one, {
            "legal_name": "X Co", "country": "Kenya", "address": {"line1": "Road 1", "city": "Nairobi"},
            "registration_number": "R1", "business_category": "wholesaler", "product_interests": ["cardiovascular"],
            "verification": {"status": "vip", "history": []}, "created_at": now, "updated_at": now,
        })


def test_indexes_exist(h):
    users = h.run(h.db.users.index_information)
    assert users["email_unique"]["unique"] is True
    sessions = h.run(h.db.sessions.index_information)
    assert sessions["ttl"]["expireAfterSeconds"] == 0
    assert h.run(h.db.auth_tokens.index_information)["token_unique"]["unique"] is True
