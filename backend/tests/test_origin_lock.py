"""Origin lock for a website hosted apart from the API (docs/VERCEL_DEPLOYMENT.md): PROXY_SHARED_SECRET and
PROXY_CLIENT_IP_HEADER. Off by default; these tests switch it on for the shared app and restore it afterwards."""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from starlette.requests import Request

from app.config import Settings
from app.net import PROXY_SECRET_HEADER, client_ip

from .test_production import GOOD_PRODUCTION

LOCK = "Lock-" + "q8ZbN3vT7xK2mR9wP4cY6hJ1sD5fG0aE"  # 37 characters, 30+ distinct
IP_HEADER = "x-vercel-forwarded-for"


def _settings(**overrides) -> Settings:
    base = {"environment": "test", "secret_key": "test-secret-" + "x" * 40, "mongodb_uri": "mongodb://127.0.0.1:27017"}
    return Settings(_env_file=None, **{**base, **overrides})  # type: ignore[call-arg]


def _request(settings: Settings, headers: dict[str, str], peer: str = "198.51.100.4") -> Request:
    app = SimpleNamespace(state=SimpleNamespace(settings=settings))
    return Request({"type": "http", "method": "GET", "path": "/", "app": app, "client": (peer, 40000),
                    "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]})


@contextmanager
def lock_on(client, settings, *, ip_header: str | None = IP_HEADER, send_secret: bool = True):
    """Turn the lock on for the shared app; optionally make every test request carry the secret, like the proxy."""
    old = settings.proxy_shared_secret, settings.proxy_client_ip_header
    settings.proxy_shared_secret, settings.proxy_client_ip_header = LOCK, ip_header
    if send_secret:
        client.headers[PROXY_SECRET_HEADER] = LOCK
    try:
        yield
    finally:
        settings.proxy_shared_secret, settings.proxy_client_ip_header = old
        client.headers.pop(PROXY_SECRET_HEADER, None)


# --- configuration -------------------------------------------------------------------------------------------

def test_the_lock_is_off_by_default():
    s = _settings()
    assert s.proxy_shared_secret is None and s.proxy_client_ip_header is None


def test_visitor_address_header_requires_the_lock():
    with pytest.raises(ValidationError, match="PROXY_CLIENT_IP_HEADER needs PROXY_SHARED_SECRET"):
        _settings(proxy_client_ip_header=IP_HEADER)


@pytest.mark.parametrize("secret", ["short-secret", "a" * 48, "ab" * 24])
def test_weak_or_short_secrets_are_refused(secret):
    with pytest.raises(ValidationError):
        _settings(proxy_shared_secret=secret)


def test_production_accepts_the_lock():
    s = Settings(_env_file=None, **GOOD_PRODUCTION, proxy_shared_secret=LOCK, proxy_client_ip_header=IP_HEADER)  # type: ignore[call-arg]
    assert s.proxy_shared_secret == LOCK


# --- visitor address ---------------------------------------------------------------------------------------------

def test_without_the_lock_the_vercel_header_is_ignored():
    r = _request(_settings(), {IP_HEADER: "203.0.113.5", PROXY_SECRET_HEADER: LOCK})
    assert client_ip(r) == "198.51.100.4"


def test_with_the_secret_the_stated_visitor_address_is_used():
    s = _settings(proxy_shared_secret=LOCK, proxy_client_ip_header=IP_HEADER)
    assert client_ip(_request(s, {IP_HEADER: "203.0.113.5", PROXY_SECRET_HEADER: LOCK})) == "203.0.113.5"
    assert client_ip(_request(s, {IP_HEADER: "2001:db8::7, 10.0.0.1", PROXY_SECRET_HEADER: LOCK})) == "2001:db8::7"


@pytest.mark.parametrize("headers", [
    {IP_HEADER: "203.0.113.5"},                                    # no secret: a visitor talking to the API directly
    {IP_HEADER: "203.0.113.5", PROXY_SECRET_HEADER: LOCK + "x"},   # wrong secret
    {IP_HEADER: "not-an-address", PROXY_SECRET_HEADER: LOCK},      # malformed value
    {PROXY_SECRET_HEADER: LOCK},                                   # header missing
])
def test_the_stated_address_is_never_believed_otherwise(headers):
    s = _settings(proxy_shared_secret=LOCK, proxy_client_ip_header=IP_HEADER)
    assert client_ip(_request(s, headers)) == "198.51.100.4"


def test_the_lock_does_not_change_x_forwarded_for_handling_from_trusted_peers():
    s = _settings(proxy_shared_secret=LOCK)  # no visitor address header configured
    r = _request(s, {"x-forwarded-for": "203.0.113.9", PROXY_SECRET_HEADER: LOCK}, peer="127.0.0.1")
    assert client_ip(r) == "203.0.113.9"


# --- the running application ---------------------------------------------------------------------------------

def test_requests_without_the_secret_are_refused(client, settings):
    with lock_on(client, settings, send_secret=False):
        missing = client.get("/api/auth/csrf")
        wrong = client.get("/api/auth/csrf", headers={PROXY_SECRET_HEADER: "x" * 40})
        post = client.post("/api/auth/login", json={"email": "a@example.com", "password": "x"})
    for r in (missing, wrong, post):
        assert r.status_code == 403 and r.json()["error"]["code"] == "origin_required"
        assert r.headers["cache-control"] == "no-store" and r.headers["x-request-id"]


def test_health_checks_stay_open_for_the_hosts_probes(client, settings):
    with lock_on(client, settings, send_secret=False):
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/health/ready").status_code in (200, 503)  # never 403
        assert client.get("/api/health/worker").status_code in (200, 503)
        assert client.get("/api/healthz").status_code == 403  # only the health paths themselves


def test_requests_through_the_proxy_work_normally(client, settings, browser, h):
    with lock_on(client, settings):
        assert client.get("/api/auth/csrf").status_code == 200
        r = browser().login("nobody-lock@example.com", "Wrong-Password-123")
    assert r.status_code == 401


def test_sign_in_limits_count_each_visitor_separately_behind_the_lock(client, settings, browser, h):
    with lock_on(client, settings):
        b = browser()
        for i in range(20):
            b.post("/api/auth/login", json={"email": f"lock{i}@example.com", "password": "Wrong-Password-123"},
                   headers={IP_HEADER: "203.0.113.61"})
        same = b.post("/api/auth/login", json={"email": "lock-x@example.com", "password": "Wrong-Password-123"},
                      headers={IP_HEADER: "203.0.113.61"})
        other = b.post("/api/auth/login", json={"email": "lock-y@example.com", "password": "Wrong-Password-123"},
                       headers={IP_HEADER: "203.0.113.62"})
    assert same.status_code == 429  # the limit holds for the visitor who hit it
    assert other.status_code == 401  # and does not lock out everyone else arriving through the same proxy
