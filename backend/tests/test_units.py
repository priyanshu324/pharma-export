"""Unit tests for pure security and validation helpers (no database)."""

import pytest

from app.documents import _sniff, safe_filename
from app.net import is_trusted
from app.ratelimit import subject_key
from app.security.passwords import hash_password, password_problems, verify_password
from app.security.tokens import csrf_token_valid, digest, make_csrf_token, new_token

SECRET = "unit-test-secret-" + "x" * 40


@pytest.mark.parametrize("data, expected", [
    (b"%PDF-1.7\n...", "application/pdf"),
    (b"\x89PNG\r\n\x1a\n" + b"\x00" * 8, "image/png"),
    (b"\xff\xd8\xff\xe0" + b"\x00" * 8, "image/jpeg"),
    (b"<html><script>alert(1)</script>", None),
    (b"MZ\x90\x00", None),  # Windows executable
    (b"PK\x03\x04", None),  # zip / docx
])
def test_uploads_are_identified_by_content_not_by_name(data, expected):
    assert _sniff(data) == expected


@pytest.mark.parametrize("name, content_type, expected", [
    ("../../etc/passwd", "application/pdf", "passwd.pdf"),
    ("C:\\Users\\me\\scan.exe", "image/png", "scan.png"),
    ("report<script>.pdf", "application/pdf", "report_script_.pdf"),
    (None, "image/jpeg", "document.jpg"),
    ("...", "application/pdf", "document.pdf"),
])
def test_stored_file_names_are_safe(name, content_type, expected):
    assert safe_filename(name, content_type) == expected


def test_passwords_are_hashed_with_argon2id_and_verified():
    hashed = hash_password("Kathmandu-Supply-2026!")
    assert hashed.startswith("$argon2id$") and "Kathmandu" not in hashed
    assert verify_password(hashed, "Kathmandu-Supply-2026!")
    assert not verify_password(hashed, "kathmandu-supply-2026!")


def test_password_policy_rejects_short_common_and_personal_passwords():
    assert password_problems("short")
    assert password_problems("password1234")
    assert password_problems("asha.shrestha2026", email="asha.shrestha@example.com", full_name="Asha Shrestha")
    assert password_problems("Kathmandu-Supply-2026!") == []


def test_csrf_tokens_are_signed_and_bound():
    token = make_csrf_token(SECRET, "session-a")
    assert csrf_token_valid(SECRET, token, "session-a")
    assert not csrf_token_valid(SECRET, token, "session-b")
    assert not csrf_token_valid("another-secret-" + "y" * 40, token, "session-a")
    assert not csrf_token_valid(SECRET, token + "x", "session-a")


def test_session_tokens_are_random_and_stored_only_as_digests():
    a, b = new_token(), new_token()
    assert a != b and len(a) >= 32
    assert digest(a) != a and digest(a) == digest(a)


def test_rate_limit_keys_hold_no_personal_data():
    key = subject_key("  Buyer@Example.com ")
    assert key == subject_key("buyer@example.com") and "example" not in key and len(key) == 32


def test_trusted_proxies_accept_addresses_and_cidr_ranges():
    entries = ["127.0.0.1", "::1", "172.16.0.0/12"]
    assert is_trusted("127.0.0.1", entries) and is_trusted("::1", entries)
    assert is_trusted("172.18.0.5", entries)  # a container on the private bridge network
    assert not is_trusted("203.0.113.7", entries)
    assert not is_trusted("testclient", entries) and not is_trusted("not-an-ip", entries)
