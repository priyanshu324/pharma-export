"""Two-step sign-in (TOTP + recovery codes) for staff: enrolment, enforcement, sign-in, replay protection,
brute-force limits, recovery, disabling, super-admin reset and encryption at rest."""

import base64
import time
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.security import totp

from .conftest import PASSWORD, registered_buyer
from .test_production import GOOD_PRODUCTION

RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


@pytest.mark.parametrize("when, code", [(59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (2000000000, "279037")])
def test_totp_matches_rfc6238_test_vectors(when, code):
    assert totp.code_at(RFC_SECRET, now=when) == code


def test_totp_accepts_one_step_of_drift_and_refuses_reuse():
    now = 1_700_000_000
    step = totp.current_step(now)
    assert totp.verify(RFC_SECRET, totp.code_at(RFC_SECRET, now - 30), now=now) == step - 1
    assert totp.verify(RFC_SECRET, totp.code_at(RFC_SECRET, now - 90), now=now) is None
    assert totp.verify(RFC_SECRET, totp.code_at(RFC_SECRET, now), last_step=step, now=now) is None
    assert totp.verify(RFC_SECRET, "12345", now=now) is None


def test_production_refuses_optional_staff_mfa():
    with pytest.raises(ValidationError) as err:
        Settings(_env_file=None, **{**GOOD_PRODUCTION, "staff_mfa_required": False})  # type: ignore[call-arg]
    assert "STAFF_MFA_REQUIRED" in str(err.value)
    assert Settings(_env_file=None, **GOOD_PRODUCTION).require_staff_mfa  # type: ignore[call-arg]


@pytest.fixture
def required(settings):
    old = settings.staff_mfa_required
    settings.staff_mfa_required = True
    yield settings
    settings.staff_mfa_required = old


def _staff(browser, h, role="compliance_admin"):
    email = h.create_staff(role)
    b = browser()
    assert b.login(email).status_code == 200
    return b, email


def _enrol(b):
    """Set up the authenticator app; returns (secret, recovery codes)."""
    secret = b.post("/api/auth/mfa/setup", json={"password": PASSWORD}).json()["secret"]
    r = b.post("/api/auth/mfa/enable", json={"code": totp.code_at(secret)})
    assert r.status_code == 200, r.text
    return secret, r.json()["recovery_codes"]


def _next_code(secret):
    """The code for the next 30-second step (accepted thanks to drift; never reuses the step just used)."""
    return totp.code_at(secret, time.time() + totp.STEP_SECONDS)


def _wrong(secret):
    return "000000" if _next_code(secret) != "000000" else "999999"


def test_staff_without_mfa_are_held_at_setup_when_it_is_required(browser, h, required):
    b, _ = _staff(browser, h)
    me = b.get("/api/auth/me").json()
    assert me["mfa"]["available"] and me["mfa"]["required"] and me["mfa"]["setup_required"] and not me["mfa"]["enabled"]
    r = b.get("/api/admin/compliance/countries")
    assert r.status_code == 403 and r.json()["error"]["code"] == "mfa_setup_required"
    assert b.get("/api/auth/sessions").status_code == 200  # the account area stays usable

    _enrol(b)
    assert b.get("/api/admin/compliance/countries").status_code == 200  # same session, now with the second factor


def test_buyers_are_not_affected_and_cannot_enrol(browser, h, required):
    b = browser()
    registered_buyer(b, h, "mfa.buyer@example.com")
    assert b.get("/api/auth/me").json()["mfa"]["setup_required"] is False
    assert b.post("/api/auth/mfa/setup", json={"password": PASSWORD}).status_code == 403


def test_setup_needs_the_password_and_a_matching_code_and_secret_is_encrypted(browser, h, required):
    b, email = _staff(browser, h)
    assert b.post("/api/auth/mfa/setup", json={"password": "wrong-password-123"}).status_code == 403
    secret = b.post("/api/auth/mfa/setup", json={"password": PASSWORD}).json()["secret"]
    assert b.post("/api/auth/mfa/enable", json={"code": "000000" if totp.code_at(secret) != "000000" else "111111"}).status_code == 422

    other = browser()
    assert other.login(email).status_code == 200  # a second session before MFA is switched on
    r = b.post("/api/auth/mfa/enable", json={"code": totp.code_at(secret)})
    codes = r.json()["recovery_codes"]
    assert len(codes) == 10 and len(set(codes)) == 10
    assert other.get("/api/auth/me").status_code == 401  # other sessions were signed out

    stored = h.find_one("users", {"email": email})["mfa"]
    assert stored["secret"].startswith("v1:") and secret not in str(stored)
    assert all(c not in str(stored) for c in codes)  # recovery codes are stored hashed


def test_sign_in_needs_a_fresh_code_after_the_password(browser, h, required):
    b, email = _staff(browser, h)
    secret, _ = _enrol(b)

    c = browser()
    first = c.login(email)
    assert first.status_code == 200 and first.json() == {"mfa_required": True}
    assert c.get("/api/auth/me").status_code == 401  # no session yet
    assert c.post("/api/auth/login/mfa", json={"code": _wrong(secret)}).status_code == 401
    ok = c.post("/api/auth/login/mfa", json={"code": _next_code(secret)})
    assert ok.status_code == 200 and ok.json()["user"]["email"] == email
    assert c.get("/api/admin/compliance/countries").status_code == 200

    # The same code cannot be used again, even within its 30 seconds.
    d = browser()
    d.login(email)
    r = d.post("/api/auth/login/mfa", json={"code": _next_code(secret)})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_code"


def test_code_step_needs_a_recent_password_step(browser, h, required):
    b, email = _staff(browser, h)
    secret, _ = _enrol(b)
    anon = browser()
    r = anon.post("/api/auth/login/mfa", json={"code": _next_code(secret)})
    assert r.status_code == 401 and r.json()["error"]["code"] == "mfa_expired"

    late = browser()
    late.login(email)
    h.update("auth_tokens", {"purpose": "mfa_login", "used_at": None}, {"$set": {"expires_at": datetime.now(UTC) - timedelta(seconds=1)}})
    assert late.post("/api/auth/login/mfa", json={"code": _next_code(secret)}).json()["error"]["code"] == "mfa_expired"


def test_guessing_codes_is_rate_limited(browser, h, required):
    b, email = _staff(browser, h)
    secret, _ = _enrol(b)
    c = browser()
    c.login(email)
    codes = [c.post("/api/auth/login/mfa", json={"code": _wrong(secret)}).status_code for _ in range(7)]
    assert codes[:6] == [401] * 6 and codes[6] == 429
    assert h.count("audit_logs", {"action": "auth.mfa_failed"}) == 6


def test_recovery_codes_work_once(browser, h, required):
    b, email = _staff(browser, h)
    _, codes = _enrol(b)
    c = browser()
    c.login(email)
    r = c.post("/api/auth/login/mfa", json={"code": codes[0].upper().replace("-", " ")})  # forgiving about case and separators
    assert r.status_code == 200 and r.json()["mfa"]["recovery_codes_left"] == 9
    d = browser()
    d.login(email)
    assert d.post("/api/auth/login/mfa", json={"code": codes[0]}).status_code == 401
    assert h.count("audit_logs", {"action": "auth.login", "metadata.method": "recovery"}) == 1


def test_regenerating_recovery_codes_replaces_the_old_ones(browser, h, required):
    b, email = _staff(browser, h)
    secret, old = _enrol(b)
    r = b.post("/api/auth/mfa/recovery-codes", json={"password": PASSWORD, "code": _next_code(secret)})
    new = r.json()["recovery_codes"]
    assert len(new) == 10 and not set(new) & set(old)
    c = browser()
    c.login(email)
    assert c.post("/api/auth/login/mfa", json={"code": old[1]}).status_code == 401


def test_a_session_without_the_second_factor_is_not_valid(browser, h, required):
    b, email = _staff(browser, h)
    _enrol(b)
    h.update("sessions", {"user_id": h.find_one("users", {"email": email})["_id"], "revoked_at": None}, {"$set": {"mfa": False}})
    assert b.get("/api/auth/me").status_code == 401


def test_staff_cannot_switch_mfa_off_when_required_but_can_when_optional(browser, h, settings):
    old = settings.staff_mfa_required
    settings.staff_mfa_required = True
    try:
        b, email = _staff(browser, h)
        secret, _ = _enrol(b)
        r = b.post("/api/auth/mfa/disable", json={"password": PASSWORD, "code": _next_code(secret)})
        assert r.status_code == 409 and r.json()["error"]["code"] == "mfa_required"
        settings.staff_mfa_required = False
        r = b.post("/api/auth/mfa/disable", json={"password": PASSWORD, "code": _next_code(secret)})
        assert r.status_code == 200 and r.json()["mfa"]["enabled"] is False
        assert "mfa" not in h.find_one("users", {"email": email})
    finally:
        settings.staff_mfa_required = old


def test_super_admin_resets_a_lost_device_and_cannot_reset_themselves(browser, h, required):
    staff_b, staff_email = _staff(browser, h, "finance_admin")
    _enrol(staff_b)
    boss, boss_email = _staff(browser, h, "super_admin")
    _enrol(boss)
    staff_id = str(h.find_one("users", {"email": staff_email})["_id"])
    boss_id = str(h.find_one("users", {"email": boss_email})["_id"])

    assert boss.post(f"/api/admin/staff/{boss_id}/mfa/reset", json={"note": "Testing a self reset."}).status_code == 409
    r = boss.post(f"/api/admin/staff/{staff_id}/mfa/reset", json={"note": "Lost phone and recovery codes; identity checked by phone call."})
    assert r.status_code == 200 and r.json()["user"]["mfa_enabled"] is False
    assert staff_b.get("/api/auth/me").status_code == 401  # signed out everywhere
    again = browser()
    assert again.login(staff_email).json()["mfa"]["setup_required"] is True  # must set it up again
    assert h.count("audit_logs", {"action": "staff.mfa_reset"}) == 1

    sales, _ = _staff(browser, h, "sales_admin")
    _enrol(sales)
    assert sales.post(f"/api/admin/staff/{staff_id}/mfa/reset", json={"note": "Not allowed for sales."}).status_code == 403
