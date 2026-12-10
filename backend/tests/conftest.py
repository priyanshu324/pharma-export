"""Test harness: one app instance against a throwaway MongoDB database.

Set TEST_MONGODB_URI to point elsewhere (default: local mongod). The database
is dropped when the session ends.
"""

import io
import json
import os
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import seed_catalogue_terms, seed_country_profiles
from app.main import create_app
from app.security.passwords import hash_password

ORIGIN = "http://testserver"
PASSWORD = "Kathmandu-Supply-2026!"
PDF = b"%PDF-1.7\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
SAFE = {"GET", "HEAD", "OPTIONS"}


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="test",
        mongodb_uri=os.environ.get("TEST_MONGODB_URI", "mongodb://127.0.0.1:27017"),
        mongodb_db=f"pharma_test_{uuid.uuid4().hex[:10]}",
        secret_key="test-secret-" + "x" * 40,
        frontend_origin=ORIGIN,
        email_backend="console",
        max_upload_bytes=256 * 1024,
    )


@pytest.fixture(scope="session")
def client(settings: Settings):
    app = create_app(settings)
    with TestClient(app, base_url=ORIGIN) as c:
        yield c
        c.portal.call(app.state.client.drop_database, settings.mongodb_db)


class Harness:
    """Database access from tests, run on the app's own event loop."""

    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.db = client.app.state.db  # type: ignore[attr-defined]

    def run(self, fn, *args: Any, **kwargs: Any) -> Any:
        async def call():
            return await fn(*args, **kwargs)

        return self.client.portal.call(call)  # type: ignore[union-attr]

    def find_one(self, collection: str, query: dict) -> dict | None:
        return self.run(self.db[collection].find_one, query)

    def update(self, collection: str, query: dict, update: dict) -> None:
        self.run(self.db[collection].update_one, query, update)

    def count(self, collection: str, query: dict | None = None) -> int:
        return self.run(self.db[collection].count_documents, query or {})

    def last_email(self, to: str) -> dict:
        async def latest():
            return await self.db.email_outbox.find_one({"to": to}, sort=[("_id", -1)])

        doc = self.run(latest)
        assert doc, f"no email sent to {to}"
        return doc

    def token_from_email(self, to: str) -> str:
        match = re.search(r"#token=([\w\-]+)", self.last_email(to)["text"])
        assert match, "email has no token link"
        return match.group(1)

    def create_staff(self, role: str, email: str | None = None) -> str:
        email = email or f"{role}-{uuid.uuid4().hex[:6]}@staff.example.com"
        now = datetime.now(UTC)
        self.run(
            self.db.users.insert_one,
            {"email": email, "password_hash": hash_password(PASSWORD), "full_name": f"Test {role}", "phone": None,
             "role": role, "status": "active", "email_verified": True, "email_verified_at": now, "organization_id": None,
             "last_login_at": None, "password_changed_at": now, "created_by": None, "created_at": now, "updated_at": now},
        )
        return email

    def clear(self) -> None:
        async def wipe():
            for name in await self.db.list_collection_names():
                if not name.startswith("system."):
                    await self.db[name].delete_many({})
            await seed_catalogue_terms(self.db)  # reference data that init_db provides in every real database
            await seed_country_profiles(self.db)

        self.run(wipe)


    def grant_eligibility(self, product_ids: list, codes: tuple[str, ...] = ("NP", "KE")) -> None:
        """Test shortcut for flows that are not about compliance: what a compliance reviewer would have recorded.
        Verified country profiles (no document rules), verified manufacturers and approved eligibility."""
        async def go():
            now = datetime.now(UTC)
            await self.db.country_profiles.update_many({}, {"$set": {"verification_status": "verified"}})
            products = [p async for p in self.db.products.find({"_id": {"$in": list(product_ids)}})]
            await self.db.manufacturers.update_many({"_id": {"$in": [p["manufacturer_id"] for p in products]}},
                                                    {"$set": {"verification": {"status": "verified", "note": "Test fixture.", "at": now}}})
            for p in products:
                for code in codes:
                    profile = await self.db.country_profiles.find_one({"code": code})
                    await self.db.product_eligibility.update_one(
                        {"product_id": p["_id"], "country_code": code},
                        {"$set": {"manufacturer_id": p["manufacturer_id"], "registration_status": "not_required", "status": "approved",
                                  "note": "Test fixture.", "approved_at": now, "decided_at": now, "valid_until": now + timedelta(days=365),
                                  "rules_version": profile["rules_version"], "evidence": [], "version": 1, "created_at": now, "updated_at": now}},
                        upsert=True)

        self.run(go)


@pytest.fixture
def h(client: TestClient) -> Harness:
    harness = Harness(client)
    harness.clear()
    client.cookies.clear()
    return harness


class Browser:
    """One user's cookie jar over the shared TestClient, with automatic CSRF handling."""

    def __init__(self, client: TestClient, settings: Settings) -> None:
        self.client = client
        self.settings = settings
        self.jar = httpx.Cookies()

    def request(self, method: str, url: str, *, csrf: bool = True, origin: str | None = ORIGIN, _retried: bool = False,
                **kwargs: Any) -> httpx.Response:
        explicit = dict(kwargs.pop("headers", {}) or {})
        headers = dict(explicit)
        self.client.cookies = self.jar
        if method.upper() not in SAFE:
            if origin:
                headers.setdefault("origin", origin)
            if csrf:
                token = self.client.cookies.get(self.settings.csrf_cookie)
                if not token:
                    token = self.client.get("/api/auth/csrf").json()["csrf_token"]
                headers.setdefault("x-csrf-token", token)
        response = self.client.request(method, url, headers=headers, **kwargs)
        if csrf and response.status_code == 403 and response.json().get("error", {}).get("code") == "csrf_invalid"                 and "x-csrf-token" not in explicit and not _retried:
            # Like the website's API client: a token bound to an expired session is refreshed once.
            self.jar = httpx.Cookies(self.client.cookies)
            self.jar.delete(self.settings.csrf_cookie)
            return self.request(method, url, csrf=csrf, origin=origin, _retried=True, headers=explicit, **kwargs)
        self.jar = httpx.Cookies(self.client.cookies)
        return response

    def get(self, url: str, **kw: Any) -> httpx.Response:
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw: Any) -> httpx.Response:
        return self.request("POST", url, **kw)

    def put(self, url: str, **kw: Any) -> httpx.Response:
        return self.request("PUT", url, **kw)

    def patch(self, url: str, **kw: Any) -> httpx.Response:
        return self.request("PATCH", url, **kw)

    def delete(self, url: str, **kw: Any) -> httpx.Response:
        return self.request("DELETE", url, **kw)

    def login(self, email: str, password: str = PASSWORD) -> httpx.Response:
        return self.post("/api/auth/login", json={"email": email, "password": password})

    def set_cookie(self, name: str, value: str) -> None:
        self.jar.delete(name)
        self.jar.set(name, value, domain="testserver.local")

    @property
    def session_token(self) -> str | None:
        return self.jar.get(self.settings.session_cookie)


@pytest.fixture
def browser(client: TestClient, settings: Settings, h: Harness):
    def make() -> Browser:
        return Browser(client, settings)

    return make


def registration_payload(email: str, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "account": {"full_name": "Asha Shrestha", "email": email, "phone": "+977 1 4400000", "password": PASSWORD},
        "company": {
            "legal_name": "Himalayan Health Imports Pvt. Ltd.",
            "country": "Nepal",
            "address": {"line1": "Ward 4, Example Marg", "city": "Kathmandu", "region": "Bagmati"},
            "registration_number": "REG-12345",
            "tax_id": "PAN-987654",
        },
        "verification": {
            "importer_licence_number": "IMP-2026-001",
            "importer_licence_authority": "Department of Drug Administration",
            "business_category": "importer_distributor",
            "product_interests": ["general_pharmaceuticals", "anti_infectives"],
        },
        "declaration": True,
    }
    for path, value in overrides.items():
        node = payload
        *parents, leaf = path.split(".")
        for part in parents:
            node = node[part]
        node[leaf] = value
    return payload


def register(b: Browser, email: str, *, files: list[tuple[str, bytes, str]] | None = None, **overrides: Any) -> httpx.Response:
    files = files if files is not None else [("registration.pdf", PDF, "company_registration")]
    return b.post(
        "/api/auth/register",
        data={"payload": json.dumps(registration_payload(email, **overrides)), "document_types": [t for *_, t in files]},
        files=[("documents", (name, io.BytesIO(data), "application/octet-stream")) for name, data, _ in files] or None,
    )


def registered_buyer(b: Browser, h: Harness, email: str, *, verify: bool = True, login: bool = True) -> str:
    """Register a buyer company and return its organisation id."""
    assert register(b, email).status_code == 202
    if verify:
        assert b.post("/api/auth/verify-email", json={"token": h.token_from_email(email)}).status_code == 200
    if login:
        assert b.login(email).status_code == 200
    user = h.find_one("users", {"email": email})
    return str(user["organization_id"])
