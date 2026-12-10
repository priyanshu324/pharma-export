"""Audit log: event structure, correlation ids, filters, detail, export, access, immutability through the API,
redaction of secrets, refusing to complete an operation whose audit record cannot be written, and the
stock operations that are now audited."""

import csv
import io
from datetime import UTC, datetime, timedelta

import pytest
from bson import ObjectId
from pymongo.asynchronous.collection import AsyncCollection
from pymongo.errors import PyMongoError

from app import audit

from .conftest import PASSWORD, registered_buyer
from .test_inventory import inv_setup, receive, release  # noqa: F401  (fixture)
from .test_portal import catalogue  # noqa: F401  (fixture)
from .test_staff import invite, login

SECRET_VALUES = ("Hunter2-Not-A-Real-Password!", "tok_live_abcdefghijklmnop", "session-cookie-value-123")


def auditor(browser, h, role="compliance_admin"):
    return login(browser, h, role)


# ---------------------------------------------------------------- structure

def test_events_have_a_consistent_structure_and_correlation_id(browser, h):
    sa = login(browser, h)
    r = invite(sa)
    request_id = r.headers["X-Request-ID"]
    event = h.find_one("audit_logs", {"action": "staff.invited"})
    assert event["request_id"] == request_id
    assert event["module"] == "staff" and event["outcome"] == "success"
    assert event["actor"]["role"] == "super_admin" and event["actor"]["name"] == "Test super_admin"
    assert event["target"]["type"] == "user" and isinstance(event["target"]["id"], ObjectId)
    assert event["created_at"].tzinfo is not None and event["created_at"].utcoffset() == timedelta(0)
    assert abs(event["created_at"] - datetime.now(UTC)) < timedelta(minutes=1)


def test_login_success_failure_and_logout_are_recorded(browser, h):
    email = h.create_staff("sales_admin")
    b = browser()
    assert b.login(email, "Wrong-Password-123456").status_code == 401
    b.login(email)
    b.post("/api/auth/logout")
    events = {e["action"]: e for e in h.run(lambda: h.db.audit_logs.find({}).to_list())}
    assert events["auth.login_failed"]["outcome"] == "failure" and events["auth.login_failed"]["module"] == "authentication"
    assert events["auth.login"]["outcome"] == "success" and "auth.logout" in events


# ---------------------------------------------------------------- filters

@pytest.fixture
def populated(browser, h):
    sa = login(browser, h)
    invite(sa)  # staff.invited
    worker = login(browser, h, "finance_admin")
    sa.post(f"/api/admin/staff/{worker.user_id}/role", json={"role": "sales_admin"})  # staff.role_changed
    browser().login(worker.email, "Wrong-Password-123456")  # auth.login_failed
    sa.post(f"/api/admin/staff/{sa.user_id}/role", json={"role": "sales_admin"})  # denied
    # A record written before modules and outcomes were stored.
    h.run(h.db.audit_logs.insert_one, {"action": "auth.mfa_failed", "actor": None, "target": None, "metadata": {},
                                       "created_at": datetime.now(UTC) - timedelta(days=10)})
    return {"sa": sa, "worker": worker, "auditor": auditor(browser, h)}


def test_filters(populated, h):
    a, sa = populated["auditor"], populated["sa"]
    get = lambda q: a.get(f"/api/admin/audit-logs?{q}").json()  # noqa: E731
    assert {e["action"] for e in get("module=staff")["items"]} >= {"staff.invited", "staff.role_changed"}
    assert all(e["module"] == "staff" for e in get("module=staff")["items"])
    failures = get("outcome=failure")["items"]
    assert {e["action"] for e in failures} == {"auth.login_failed", "auth.mfa_failed"}  # including the older record
    assert [e["outcome"] for e in get("outcome=denied")["items"]] == ["denied"]
    assert all(e["action"].startswith("auth.") for e in get("action=auth")["items"])
    assert {e["action"] for e in get("action=staff.role_changed")["items"]} == {"staff.role_changed"}
    assert all(e["actor"]["id"] == sa.user_id for e in get(f"actor={sa.user_id}")["items"])
    assert all(e["actor"]["role"] == "super_admin" for e in get("role=super_admin")["items"])
    today = datetime.now(UTC).date()
    recent = get(f"from={today - timedelta(days=1)}&to={today}")
    assert "auth.mfa_failed" not in {e["action"] for e in recent["items"]}
    old = get(f"from={today - timedelta(days=11)}&to={today - timedelta(days=9)}")["items"]
    assert [e["action"] for e in old] == ["auth.mfa_failed"]
    assert a.get(f"/api/admin/audit-logs?from={today}&to={today - timedelta(days=1)}").status_code == 422
    assert a.get("/api/admin/audit-logs?module=bogus").status_code == 422
    assert a.get("/api/admin/audit-logs?outcome=maybe").status_code == 422
    # Search by event id, record id and email.
    event_id = get("action=staff.invited")["items"][0]["id"]
    assert get(f"q={event_id}")["items"][0]["id"] == event_id
    worker_events = get(f"q={populated['worker'].email}")["items"]
    assert worker_events and all(populated["worker"].user_id in (e["actor"] or {}).get("id", "") + ((e["target"] or {}).get("id") or "")
                                 for e in worker_events)


def test_search_by_business_reference(browser, h):
    browser().post("/api/enquiries", json={"kind": "contact", "name": "Asha Shrestha", "email": "asha@example.com", "message": "Hello"})
    sa = login(browser, h)
    enquiry = h.find_one("enquiries", {})
    sa.post(f"/api/admin/enquiries/{enquiry['_id']}/notes", json={"note": "Called back."})
    items = sa.get(f"/api/admin/audit-logs?q={enquiry['reference'].lower()}").json()["items"]
    assert {e["action"] for e in items} == {"enquiry.received", "enquiry.note_added"}


def test_pagination_and_order(populated):
    a = populated["auditor"]
    first = a.get("/api/admin/audit-logs?page_size=2").json()
    assert len(first["items"]) == 2 and first["total"] > 2
    oldest = a.get("/api/admin/audit-logs?order=asc&page_size=1").json()["items"][0]
    assert oldest["action"] == "auth.mfa_failed"


# ---------------------------------------------------------------- detail

def test_detail_shows_before_after_and_related_events(populated, h):
    a, worker = populated["auditor"], populated["worker"]
    event = h.find_one("audit_logs", {"action": "staff.role_changed", "outcome": "success"})
    d = a.get(f"/api/admin/audit-logs/{event['_id']}").json()["event"]
    assert d["before"]["role"] == "finance_admin" and d["after"]["role"] == "sales_admin"
    assert d["target_label"] == "Test finance_admin" and d["request_id"] == event["request_id"]
    assert d["actor"]["role"] == "super_admin" and d["outcome"] == "success"
    assert a.get(f"/api/admin/audit-logs/{ObjectId()}").status_code == 404
    assert a.get("/api/admin/audit-logs/not-an-id").status_code == 404
    # One request, several events: the detail links them through the request id.
    h.run(h.db.audit_logs.insert_one, {"action": "staff.note", "request_id": event["request_id"], "metadata": {}, "created_at": datetime.now(UTC)})
    assert [r["action"] for r in a.get(f"/api/admin/audit-logs/{event['_id']}").json()["event"]["related"]] == ["staff.note"]


# ---------------------------------------------------------------- access and immutability

def test_access_is_restricted(browser, h):
    assert browser().get("/api/admin/audit-logs").status_code == 401
    buyer = browser()
    registered_buyer(buyer, h, "buyer@example.com")
    for b in [buyer] + [login(browser, h, r) for r in ("sales_admin", "inventory_admin", "finance_admin", "operations_admin")]:
        assert b.get("/api/admin/audit-logs").status_code == 403
        assert b.get("/api/admin/audit-logs/export").status_code == 403
    for role in ("compliance_admin", "super_admin"):
        assert login(browser, h, role).get("/api/admin/audit-logs").status_code == 200


def test_no_api_can_edit_or_delete_audit_records(populated, h):
    sa = populated["sa"]
    event_id = str(h.find_one("audit_logs", {"action": "staff.invited"})["_id"])
    before = h.count("audit_logs")
    for method in ("put", "patch", "delete"):
        assert getattr(sa, method)(f"/api/admin/audit-logs/{event_id}", json={"action": "tampered"}).status_code == 405
        assert getattr(sa, method)("/api/admin/audit-logs", json={}).status_code == 405
    assert sa.post("/api/admin/audit-logs", json={"action": "forged"}).status_code == 405
    assert sa.post(f"/api/admin/audit-logs/{event_id}", json={}).status_code == 405
    assert h.find_one("audit_logs", {"_id": ObjectId(event_id)})["action"] == "staff.invited"
    assert h.count("audit_logs") == before
    routes = {(m, r.path) for r in sa.client.app.routes for m in getattr(r, "methods", set()) if "audit" in r.path}
    assert {m for m, _ in routes} <= {"GET", "HEAD"}


# ---------------------------------------------------------------- redaction

def test_sensitive_values_are_redacted():
    data = {"password": SECRET_VALUES[0], "access_token": SECRET_VALUES[1], "nested": {"session_cookie": SECRET_VALUES[2],
            "items": [{"api_key": "k"}]}, "sessions_revoked": 3, "role": "sales_admin", "raw": b"\x00"}
    clean = audit.redact(data)
    assert clean["password"] == clean["access_token"] == clean["nested"]["session_cookie"] == audit.REDACTED
    assert clean["nested"]["items"][0]["api_key"] == audit.REDACTED and clean["raw"] == audit.REDACTED
    assert clean["sessions_revoked"] == 3 and clean["role"] == "sales_admin"


def test_audit_records_hold_no_credentials(browser, h):
    sa = login(browser, h)
    invite(sa)
    token = h.token_from_email("officer@company.example.com")
    browser().post("/api/auth/accept-invitation", json={"token": token, "password": SECRET_VALUES[0]})
    browser().login(sa.email, SECRET_VALUES[0])  # failed sign-in with a password
    h.run(audit.record, h.db, "staff.test", password=SECRET_VALUES[0], token=SECRET_VALUES[1],
          before={"password_hash": "$argon2id$x"}, after={"cookie": SECRET_VALUES[2]})
    dump = repr(h.run(lambda: h.db.audit_logs.find({}).to_list()))
    for secret in (*SECRET_VALUES, token, PASSWORD, "$argon2id$"):
        assert secret not in dump, f"leaked {secret!r}"
    session_cookie = sa.session_token
    assert session_cookie and session_cookie not in dump


# ---------------------------------------------------------------- export

def test_export_is_csv_audited_and_rate_limited(populated, h):
    a = populated["auditor"]
    h.run(audit.record, h.db, "staff.test", reason="=HYPERLINK(\"http://evil.example\")")
    r = a.get("/api/admin/audit-logs/export?module=staff")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0][:3] == ["event_id", "timestamp_utc", "actor"] and len(rows) > 2
    assert any(row[-1].startswith("'=HYPERLINK") for row in rows[1:])  # formula injection neutralised
    exported = h.find_one("audit_logs", {"action": "audit.exported"})
    assert exported["metadata"]["filters"] == {"module": "staff"} and exported["metadata"]["rows"] == len(rows) - 1
    codes = [a.get("/api/admin/audit-logs/export").status_code for _ in range(10)]
    assert codes[-1] == 429


# ---------------------------------------------------------------- integrity under failure

def test_staff_change_is_undone_when_its_audit_record_cannot_be_written(browser, h, monkeypatch):
    sa = login(browser, h)
    worker = login(browser, h, "finance_admin")
    original = AsyncCollection.insert_one

    async def failing(self, document, *args, **kwargs):
        if self.name == "audit_logs":
            raise PyMongoError("audit store unavailable")
        return await original(self, document, *args, **kwargs)

    monkeypatch.setattr(AsyncCollection, "insert_one", failing)
    r = sa.post(f"/api/admin/staff/{worker.user_id}/role", json={"role": "sales_admin"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "audit_unavailable"
    assert h.find_one("users", {"email": worker.email})["role"] == "finance_admin"  # not changed
    assert worker.get("/api/auth/me").status_code == 200  # not signed out either
    r = invite(sa)
    assert r.status_code == 503 and h.find_one("users", {"email": "officer@company.example.com"}) is None
    monkeypatch.setattr(AsyncCollection, "insert_one", original)
    assert sa.post(f"/api/admin/staff/{worker.user_id}/role", json={"role": "sales_admin"}).status_code == 200


# ---------------------------------------------------------------- inventory events now audited

def test_stock_operations_are_audited(inv_setup, h):  # noqa: F811
    inv, comp, loc, c = inv_setup["inv"], inv_setup["comp"], inv_setup["loc"], inv_setup["c"]
    b = receive(inv, c["p_both"], "LOT-900", loc["Q-01"])
    release(comp, b["id"])
    inv.post(f"/api/admin/batches/{b['id']}/receive", json={"location_id": loc["Q-01"], "quantity": 10, "supplier_reference": "GRN-7"})
    inv.post(f"/api/admin/batches/{b['id']}/transfer", json={"from_location_id": loc["Q-01"], "to_location_id": loc["A-01"], "quantity": 50})
    inv.post(f"/api/admin/batches/{b['id']}/adjust", json={"location_id": loc["A-01"], "delta": -2, "reason": "damaged", "note": "Crushed."})
    res = inv.post(f"/api/admin/batches/{b['id']}/reservations", json={"location_id": loc["A-01"], "quantity": 5, "reference": "Hold"}).json()
    inv.post(f"/api/admin/reservations/{res['batch']['reservations'][0]['id']}/release")
    actions = {e["action"] for e in h.run(lambda: h.db.audit_logs.find({"target.type": "batch", "target.id": ObjectId(b["id"])}).to_list())}
    assert {"batch.created", "stock.received", "stock.transferred", "stock.adjusted", "stock.reserved", "stock.reservation_released"} <= actions
    adjusted = h.find_one("audit_logs", {"action": "stock.adjusted"})
    assert adjusted["module"] == "products_inventory" and adjusted["metadata"]["delta"] == -2
