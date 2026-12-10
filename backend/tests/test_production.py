"""Phase 9: production hardening. Error handling, request ids, write limits, configuration guards,
private document delivery and access control on the document and compliance APIs."""

import pytest
from pydantic import ValidationError

from app.config import Settings

from .conftest import ORIGIN
from .test_compliance import cs, upload  # noqa: F401  (fixture)
from .test_portal import catalogue  # noqa: F401  (fixture used by cs)


def test_unhandled_errors_return_a_generic_json_500_with_a_request_id(client, browser, h):
    async def boom():
        raise RuntimeError("database password is hunter2")  # must never reach the client

    client.app.add_api_route("/api/_test/boom", boom, methods=["GET"])
    from fastapi.testclient import TestClient

    # Not used as a context manager: that would run the app's shutdown and close the shared database client.
    r = TestClient(client.app, base_url=ORIGIN, raise_server_exceptions=False).get("/api/_test/boom")
    assert r.status_code == 500
    body = r.json()["error"]
    assert body["code"] == "server_error" and "hunter2" not in r.text and "Traceback" not in r.text
    assert body["request_id"] == r.headers["x-request-id"]
    assert r.headers["cache-control"] == "no-store" and r.headers["x-content-type-options"] == "nosniff"


def test_every_response_carries_a_request_id(browser, h):
    b = browser()
    own = b.get("/api/auth/csrf", headers={"x-request-id": "trace-12345678"})
    assert own.headers["x-request-id"] == "trace-12345678"
    junk = b.get("/api/auth/csrf", headers={"x-request-id": "<script>"})
    assert junk.headers["x-request-id"] != "<script>" and len(junk.headers["x-request-id"]) == 16


def test_signed_in_writes_are_rate_limited_per_session(cs, settings):
    comp = cs["comp"]
    old = settings.write_rate_limit
    settings.write_rate_limit = 3
    try:
        codes = [comp.post("/api/admin/compliance/countries", json={}).status_code for _ in range(4)]
    finally:
        settings.write_rate_limit = old
    assert codes[:3] == [422, 422, 422]  # counted even when the body is invalid
    assert codes[3] == 429


GOOD_PRODUCTION = {"environment": "production", "secret_key": "Zq8-random-ABCDEFGHIJKLMNOPQRSTUVWXYZx9",
                   "mongodb_uri": "mongodb+srv://app:pw@cluster0.example.mongodb.net/", "cookie_secure": True,
                   "frontend_origin": "https://shop.example.com", "email_backend": "smtp", "email_from": "orders@shop.example.com",
                   "malware_scan": "clamav"}


@pytest.mark.parametrize("override, problem", [
    ({"secret_key": "replace-with-a-long-random-value-0123456789"}, "SECRET_KEY"),
    ({"secret_key": "a" * 48}, "SECRET_KEY"),
    ({"mongodb_uri": "mongodb://127.0.0.1:27017"}, "MONGODB_URI"),
    ({"cookie_secure": False}, "COOKIE_SECURE"),
    ({"frontend_origin": "http://shop.example.com"}, "FRONTEND_ORIGIN"),
    ({"email_backend": "console"}, "EMAIL_BACKEND"),
])
def test_production_configuration_refuses_unsafe_values(override, problem):
    Settings(_env_file=None, **GOOD_PRODUCTION)  # type: ignore[call-arg]
    with pytest.raises(ValidationError) as err:
        Settings(_env_file=None, **{**GOOD_PRODUCTION, **override})  # type: ignore[call-arg]
    assert problem in str(err.value)


def test_api_docs_are_hidden_in_production():
    from app.main import create_app

    app = create_app(Settings(_env_file=None, **GOOD_PRODUCTION))  # type: ignore[call-arg]
    paths = {getattr(r, "path", "") for r in app.routes}
    assert "/api/docs" not in paths and "/api/openapi.json" not in paths


def test_private_documents_are_attachments_sandboxed_permission_checked_and_logged(cs, h):
    comp, buyer = cs["comp"], cs["buyer"]
    r = upload(comp, "product", cs["c"]["p_both"], "coa", title="CoA lot 1")
    assert r.status_code == 201, r.text
    doc_id = r.json()["document"]["id"]

    got = comp.get(f"/api/admin/documents/{doc_id}/file")
    assert got.status_code == 200 and got.content.startswith(b"%PDF")
    assert got.headers["content-disposition"].startswith("attachment;")
    assert "sandbox" in got.headers["content-security-policy"] and got.headers["cache-control"] == "private, no-store"
    assert h.count("audit_logs", {"action": "document.downloaded", "target.id": h.find_one("controlled_documents", {})["_id"]}) == 1

    # Buyers cannot reach staff document routes, and a product document is never shared with them.
    assert buyer.get(f"/api/admin/documents/{doc_id}/file").status_code == 403
    assert buyer.get(f"/api/portal/documents/{doc_id}/file").status_code == 404
    # No storage identifiers are exposed in API responses.
    detail = comp.get(f"/api/admin/documents/{doc_id}").json()
    assert "file_id" not in str(detail)


def test_compliance_api_is_staff_only_and_changes_need_the_manage_permission(cs):
    assert cs["buyer"].get("/api/admin/compliance/countries").status_code == 403
    sales = cs["sales"]
    assert sales.get("/api/admin/compliance/countries").status_code == 200  # sales may read why a quotation is blocked
    r = sales.post("/api/admin/compliance/countries/NP/review", json={"version": 1, "status": "verified", "note": "Trying to verify."})
    assert r.status_code == 403


def test_production_refuses_a_standalone_server(h):
    """P8: production needs transactions. The check runs against the test server's real topology, so the standalone
    run proves the refusal and the replica-set run proves production starts (each topology covers one branch)."""
    from app import audited

    async def check(environment: str) -> str | None:
        try:
            await audited.ensure_production_topology(h.db, environment)
        except audited.TopologyError as exc:
            return str(exc)
        return None

    replica = h.run(audited.supports_transactions, h.db)
    assert h.run(check, "development") is None and h.run(check, "test") is None  # both paths stay usable in development
    refused = h.run(check, "production")
    if replica:
        assert refused is None
    else:
        assert refused and "standalone" in refused
