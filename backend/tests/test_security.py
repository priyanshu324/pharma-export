"""CSRF, Origin checks, rate limiting, headers and request limits."""

from .conftest import PASSWORD, registered_buyer


def test_state_changing_requests_need_a_csrf_token(browser, h):
    r = browser().post("/api/auth/login", json={"email": "x@example.com", "password": PASSWORD}, csrf=False)
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_invalid"


def test_header_must_match_cookie(browser, h):
    b = browser()
    b.get("/api/auth/csrf")
    forged = b.post("/api/auth/login", json={"email": "x@example.com", "password": PASSWORD}, headers={"x-csrf-token": "abc.def"})
    assert forged.status_code == 403


def test_self_made_cookie_and_header_pair_is_rejected(browser, h, settings):
    b = browser()
    b.set_cookie(settings.csrf_cookie, "attacker.chosen")  # e.g. cookie tossing from a sibling subdomain
    r = b.post("/api/auth/login", json={"email": "x@example.com", "password": PASSWORD}, headers={"x-csrf-token": "attacker.chosen"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_invalid"


def test_csrf_token_is_bound_to_the_session(browser, h, settings):
    b = browser()
    registered_buyer(b, h, "bind@example.com", login=False)
    anon_token = b.get("/api/auth/csrf").json()["csrf_token"]
    b.login("bind@example.com")
    b.set_cookie(settings.csrf_cookie, anon_token)  # replay the pre-sign-in token
    r = b.post("/api/auth/logout", headers={"x-csrf-token": anon_token})
    assert r.status_code == 403
    assert b.get("/api/auth/me").status_code == 200


def test_cross_origin_requests_are_rejected(browser, h):
    b = browser()
    evil = b.post("/api/auth/login", json={"email": "x@example.com", "password": PASSWORD}, origin="https://evil.example")
    assert evil.status_code == 403 and evil.json()["error"]["code"] == "origin_rejected"
    missing = b.post("/api/auth/login", json={"email": "x@example.com", "password": PASSWORD}, origin=None)
    assert missing.status_code == 403


def test_login_is_rate_limited_per_email(browser, h):
    b = browser()
    for _ in range(8):
        assert b.login("target@example.com", "Wrong-Password-123").status_code == 401
    r = b.login("target@example.com", "Wrong-Password-123")
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    assert int(r.headers["retry-after"]) > 0
    # Rate-limit keys are hashed: the email address is not stored in clear.
    assert h.count("rate_limits", {"_id": {"$regex": "target@example.com"}}) == 0


def test_forgot_password_is_rate_limited(browser, h):
    b = browser()
    codes = [b.post("/api/auth/forgot-password", json={"email": "f@example.com"}).status_code for _ in range(4)]
    assert codes == [202, 202, 202, 429]


def test_registration_is_rate_limited_per_ip(browser, h):
    from .conftest import register

    b = browser()
    codes = [register(b, f"r{i}@example.com").status_code for i in range(6)]
    assert codes[:5] == [202] * 5 and codes[5] == 429


def test_security_headers_and_no_store(browser, h):
    r = browser().get("/api/auth/csrf")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["cache-control"] == "no-store"


def test_oversized_request_is_refused_before_parsing(browser, h, settings):
    too_big = settings.max_upload_bytes * settings.max_documents_per_request + 2 * 1024 * 1024
    r = browser().post("/api/auth/register", content=b"x", headers={"content-length": str(too_big), "content-type": "multipart/form-data; boundary=x"})
    assert r.status_code == 413


def test_x_forwarded_for_is_only_trusted_from_the_proxy(browser, h):
    b = browser()
    for i in range(20):
        b.login(f"spoof{i}@example.com", "Wrong-Password-123")
    # The test client is not a trusted proxy, so a spoofed header does not dodge the per-IP limit.
    r = b.post("/api/auth/login", json={"email": "spoof99@example.com", "password": "Wrong-Password-123"},
               headers={"x-forwarded-for": "203.0.113.9"})
    assert r.status_code == 429
