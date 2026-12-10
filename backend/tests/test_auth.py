"""Sign-in, sessions, sign-out and password reset."""

from datetime import UTC, datetime, timedelta

from app.security.tokens import digest

from .conftest import PASSWORD, registered_buyer

NEW_PASSWORD = "Nairobi-Logistics-2027?"


def test_wrong_password_and_unknown_email_get_the_same_answer(browser, h):
    b = browser()
    registered_buyer(b, h, "a@example.com", login=False)
    wrong = b.login("a@example.com", "Totally-Wrong-Pass-1")
    unknown = b.login("ghost@example.com", "Totally-Wrong-Pass-1")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert h.count("audit_logs", {"action": "auth.login_failed"}) == 2


def test_session_cookie_is_httponly_lax_and_token_is_hashed_at_rest(browser, h, settings):
    b = browser()
    registered_buyer(b, h, "cookie@example.com", login=False)
    r = b.login("cookie@example.com")
    set_cookie = [v for k, v in r.headers.multi_items() if k == "set-cookie"]
    session_header = next(v for v in set_cookie if v.startswith(f"{settings.session_cookie}="))
    assert "HttpOnly" in session_header and "SameSite=lax" in session_header and "Path=/" in session_header
    csrf_header = next(v for v in set_cookie if v.startswith(f"{settings.csrf_cookie}="))
    assert "HttpOnly" not in csrf_header
    token = b.session_token
    stored = h.find_one("sessions", {"token_hash": digest(token)})
    assert stored is not None and h.find_one("sessions", {"token_hash": token}) is None


def test_me_requires_a_session(browser, h):
    r = browser().get("/api/auth/me")
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthenticated"


def test_logout_revokes_the_session_server_side(browser, h, settings):
    b = browser()
    registered_buyer(b, h, "out@example.com")
    stolen = b.session_token
    assert b.post("/api/auth/logout").status_code == 204
    assert b.get("/api/auth/me").status_code == 401
    attacker = browser()
    attacker.set_cookie(settings.session_cookie, stolen)
    assert attacker.get("/api/auth/me").status_code == 401  # the old cookie is dead, not just deleted


def test_signing_in_again_rotates_the_session(browser, h):
    b = browser()
    registered_buyer(b, h, "rotate@example.com")
    first = b.session_token
    assert b.login("rotate@example.com").status_code == 200
    assert b.session_token != first
    assert h.find_one("sessions", {"token_hash": digest(first)})["revoked_at"] is not None


def test_idle_and_absolute_expiry(browser, h):
    b = browser()
    registered_buyer(b, h, "idle@example.com")
    token_hash = digest(b.session_token)
    h.update("sessions", {"token_hash": token_hash}, {"$set": {"idle_expires_at": datetime.now(UTC) - timedelta(seconds=1)}})
    assert b.get("/api/auth/me").status_code == 401

    assert b.login("idle@example.com").status_code == 200
    h.update("sessions", {"token_hash": digest(b.session_token)}, {"$set": {"expires_at": datetime.now(UTC) - timedelta(seconds=1)}})
    assert b.get("/api/auth/me").status_code == 401


def test_staff_sessions_are_shorter_than_buyer_sessions(browser, h):
    staff = browser()
    staff.login(h.create_staff("finance_admin"))
    buyer = browser()
    registered_buyer(buyer, h, "len@example.com")
    s = h.find_one("sessions", {"token_hash": digest(staff.session_token)})
    bs = h.find_one("sessions", {"token_hash": digest(buyer.session_token)})
    assert (s["expires_at"] - s["created_at"]) < (bs["expires_at"] - bs["created_at"])


def test_list_and_revoke_other_sessions(browser, h):
    laptop, phone = browser(), browser()
    registered_buyer(laptop, h, "multi@example.com")
    phone.login("multi@example.com")
    sessions = laptop.get("/api/auth/sessions").json()["items"]
    assert len(sessions) == 2 and sum(s["current"] for s in sessions) == 1
    other = next(s for s in sessions if not s["current"])
    assert laptop.delete(f"/api/auth/sessions/{other['id']}").status_code == 204
    assert phone.get("/api/auth/me").status_code == 401
    assert laptop.get("/api/auth/me").status_code == 200


def test_cannot_revoke_someone_elses_session(browser, h):
    a, b = browser(), browser()
    registered_buyer(a, h, "one@example.com")
    registered_buyer(b, h, "two@example.com")
    b_session = b.get("/api/auth/sessions").json()["items"][0]["id"]
    assert a.delete(f"/api/auth/sessions/{b_session}").status_code == 404
    assert b.get("/api/auth/me").status_code == 200


def test_logout_everywhere(browser, h):
    a, b = browser(), browser()
    registered_buyer(a, h, "every@example.com")
    b.login("every@example.com")
    assert a.post("/api/auth/logout-all").status_code == 204
    assert a.get("/api/auth/me").status_code == 401 and b.get("/api/auth/me").status_code == 401


def test_forgot_password_does_not_reveal_accounts(browser, h):
    b = browser()
    registered_buyer(b, h, "known@example.com", login=False)
    known = b.post("/api/auth/forgot-password", json={"email": "known@example.com"})
    unknown = b.post("/api/auth/forgot-password", json={"email": "unknown@example.com"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert h.count("email_outbox", {"to": "unknown@example.com"}) == 0


def test_password_reset_flow(browser, h):
    b, other_device = browser(), browser()
    registered_buyer(b, h, "reset@example.com")
    other_device.login("reset@example.com")
    b.post("/api/auth/forgot-password", json={"email": "reset@example.com"})
    token = h.token_from_email("reset@example.com")

    weak = b.post("/api/auth/reset-password", json={"token": token, "password": "short"})
    assert weak.status_code == 422 and "password" in weak.json()["error"]["fields"]

    ok = b.post("/api/auth/reset-password", json={"token": token, "password": NEW_PASSWORD})
    assert ok.status_code == 200
    assert b.post("/api/auth/reset-password", json={"token": token, "password": NEW_PASSWORD}).status_code == 400  # single use
    assert other_device.get("/api/auth/me").status_code == 401  # every session revoked
    assert b.login("reset@example.com", PASSWORD).status_code == 401
    assert b.login("reset@example.com", NEW_PASSWORD).status_code == 200
    assert "password was changed" in h.last_email("reset@example.com")["subject"]


def test_reset_token_expires(browser, h):
    b = browser()
    registered_buyer(b, h, "exp@example.com", login=False)
    b.post("/api/auth/forgot-password", json={"email": "exp@example.com"})
    token = h.token_from_email("exp@example.com")
    h.update("auth_tokens", {"token_hash": digest(token)}, {"$set": {"expires_at": datetime.now(UTC) - timedelta(seconds=1)}})
    assert b.post("/api/auth/reset-password", json={"token": token, "password": NEW_PASSWORD}).status_code == 400


def test_disabled_account_cannot_sign_in_and_loses_sessions(browser, h):
    b = browser()
    registered_buyer(b, h, "dis@example.com")
    h.update("users", {"email": "dis@example.com"}, {"$set": {"status": "disabled"}})
    assert b.get("/api/auth/me").status_code == 401
    assert b.login("dis@example.com").status_code == 401
