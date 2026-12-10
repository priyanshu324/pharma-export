"""FastAPI application factory. Run with: uvicorn app.main:app --port 8000"""

import asyncio
import contextlib
import logging
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pymongo.asynchronous.database import AsyncDatabase

from . import errors
from .config import Settings, get_settings
from datetime import UTC, datetime

from . import audit, audited, followups, malware, monitoring, net
from .db import QUARANTINE_BUCKET, connect, document_bucket, init_db
from .routers import (
    admin,
    admin_audit,
    admin_catalogue,
    admin_compliance,
    admin_documents,
    admin_exports,
    admin_inventory,
    admin_orders,
    admin_rfqs,
    admin_staff,
    auth,
    buyer,
    enquiries,
    catalogue,
    portal,
    portal_orders,
    rfqs,
)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
}


access_log = logging.getLogger("app.access")
error_log = logging.getLogger("app.error")


def _init_monitoring(settings: Settings) -> None:
    """Optional error monitoring: set SENTRY_DSN and install `sentry-sdk` (requirements-prod.txt)."""
    if not settings.sentry_dsn:
        return
    try:
        import sentry_sdk  # type: ignore[import-not-found]
    except ImportError:  # pragma: no cover
        error_log.warning("SENTRY_DSN is set but sentry-sdk is not installed; error monitoring is off.")
        return
    # send_default_pii=False: no cookies, headers, bodies or user details leave the server.
    sentry_sdk.init(dsn=settings.sentry_dsn, environment=settings.environment, send_default_pii=False, traces_sample_rate=0.0)


async def _run_followups(db: AsyncDatabase, settings: Settings) -> None:
    try:
        counts = await followups.run_due(db, settings)
        if any(counts.values()):
            logging.getLogger("app.followups").warning("startup follow-ups: %s", counts)
    except Exception:  # noqa: BLE001  never break the app; `python -m app.cli maintenance` and the next action retry them
        logging.getLogger("app.followups").exception("startup follow-ups failed")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    _init_monitoring(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        client = connect(settings.mongodb_uri)
        await client.admin.command("ping")
        db = client[settings.mongodb_db]
        await audited.ensure_production_topology(db, settings.environment)  # P8: production refuses standalone MongoDB
        if settings.init_db_on_startup:
            await init_db(db)
        try:  # covered changes interrupted before their audit record was written (app/audited.py)
            counts = await audited.recover_all(db)
            if any(counts.values()):
                logging.getLogger("app.audited").warning("startup audit recovery: %s", counts)
        except Exception:  # noqa: BLE001  never block startup; recovery also runs inline and from the CLI
            logging.getLogger("app.audited").exception("startup audit recovery failed")
        app.state.client = client
        app.state.db = db
        # Follow-ups (stock release, notices, emails) still due after an interruption: in the background, so a slow mail
        # server cannot hold up startup. Each is idempotent; ones that keep failing are alerted on (app/followups.py).
        pending = asyncio.create_task(_run_followups(db, settings))
        yield
        pending.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await pending
        await client.close()

    production = settings.environment == "production"
    app = FastAPI(
        title="Pharma Export Platform API",
        version="0.3.0",
        lifespan=lifespan,
        docs_url=None if production else "/api/docs",
        redoc_url=None,
        openapi_url=None if production else "/api/openapi.json",
    )
    app.state.settings = settings
    errors.install(app)

    @app.exception_handler(malware.MalwareDetected)
    async def _malware(request: Request, exc: malware.MalwareDetected) -> JSONResponse:
        """P8: keep the flagged file in quarantine (once per content hash) and audit the attempt, then refuse it."""
        db = request.app.state.db
        try:
            bucket = document_bucket(db, QUARANTINE_BUCKET)
            if await db[f"{QUARANTINE_BUCKET}.files"].count_documents({"metadata.sha256": exc.sha256}, limit=1) == 0:
                await bucket.upload_from_stream(exc.filename, exc.data, metadata={
                    "sha256": exc.sha256, "signature": exc.signature, "size": len(exc.data), "path": request.url.path,
                    "quarantined_at": datetime.now(UTC)})
            from .deps import optional_auth  # the uploader, when signed in (registration uploads have no session)
            who = await optional_auth(request, db, request.app.state.settings)
            await audit.record(db, "document.malware_detected", request=request, actor=who.user if who else None,
                               outcome="denied", signature=exc.signature,
                               sha256=exc.sha256, size=len(exc.data), filename=exc.filename, path=request.url.path)
        except Exception:  # noqa: BLE001  the upload is refused either way
            error_log.exception("could not quarantine or audit a flagged upload")
        return JSONResponse({"error": {"code": exc.code, "message": exc.message, "fields": exc.fields}}, status_code=exc.status)

    # Whole-request ceiling for uploads: every allowed file at the maximum size plus form fields.
    max_body = settings.max_upload_bytes * settings.max_documents_per_request + 1024 * 1024

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        # Never return stack traces or internal details; log them with the request id instead.
        request_id = getattr(request.state, "request_id", "-")
        error_log.exception("unhandled error request_id=%s method=%s path=%s", request_id, request.method, request.url.path, exc_info=exc)
        return JSONResponse(
            {"error": {"code": "server_error", "message": "Something went wrong on our side. Please try again shortly.", "request_id": request_id}},
            status_code=500, headers={"X-Request-ID": request_id, "Cache-Control": "no-store", **SECURITY_HEADERS},
        )

    @app.middleware("http")
    async def guard_and_headers(request: Request, call_next):
        # A request id ties the access log, error log and the response together (no bodies, cookies or query strings are logged).
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if 8 <= len(incoming) <= 64 and incoming.replace("-", "").isalnum() else secrets.token_hex(8)
        request.state.request_id = request_id
        started = time.perf_counter()
        response = await _guarded(request, call_next)
        response.headers["X-Request-ID"] = request_id
        access_log.info("%s %s %s %.1fms request_id=%s", request.method, request.url.path, response.status_code,
                        (time.perf_counter() - started) * 1000, request_id)
        return response

    async def _guarded(request: Request, call_next):
        # Origin lock (PROXY_SHARED_SECRET): when the website is hosted elsewhere, only requests relayed by its proxy
        # reach the application. Health checks stay open for the host's probes; they return no business data.
        if request.app.state.settings.proxy_shared_secret and not net.is_health_check(request.url.path) \
                and not net.proxy_secret_valid(request):
            return JSONResponse({"error": {"code": "origin_required", "message": "Requests must come through the website."}},
                                403, headers={"Cache-Control": "no-store"})
        if request.method in {"POST", "PUT", "PATCH"}:
            length = request.headers.get("content-length")
            if length is None and "chunked" in request.headers.get("transfer-encoding", ""):
                return JSONResponse({"error": {"code": "length_required", "message": "Content-Length is required."}}, 411)
            if length is not None and (not length.isdigit() or int(length) > max_body):
                return JSONResponse({"error": {"code": "payload_too_large", "message": "The upload is too large."}}, 413)
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    for router in (admin_exports.router, auth.router, buyer.router, catalogue.router, portal.router, rfqs.router, portal_orders.router, admin.router,
                   admin_rfqs.router, admin_orders.router, admin_inventory.router, admin_catalogue.router, admin_compliance.router,
                   admin_documents.router, enquiries.public_router, enquiries.admin_router, admin_staff.router, admin_audit.router,
                   admin_audit.system_router):
        app.include_router(router)

    @app.get("/api/health", tags=["health"])
    async def health() -> dict[str, str]:
        """Liveness (container health check): the process answers and the database responds."""
        await app.state.client.admin.command("ping")
        return {"status": "ok"}

    @app.get("/api/health/ready", tags=["health"])
    async def ready() -> JSONResponse:
        """Readiness for uptime monitors: database reachable and, when scanning is on, the malware scanner answering
        (without it every upload is refused). No internal details."""
        try:
            await app.state.client.admin.command("ping")
            db_ok = True
        except Exception:  # noqa: BLE001
            db_ok = False
        scan_ok = settings.malware_scan == "off" or await malware.ping(settings)
        ok = db_ok and scan_ok
        return JSONResponse({"status": "ok" if ok else "unavailable", "database": db_ok, "malware_scanner": scan_ok},
                            status_code=200 if ok else 503, headers={"Cache-Control": "no-store"})

    @app.get("/api/health/worker", tags=["health"])
    async def worker() -> JSONResponse:
        """Worker freshness for uptime monitors: 503 when the maintenance worker has not completed a run recently."""
        hb = await app.state.db.heartbeats.find_one({"_id": monitoring.WORKER}, {"last_ok_at": 1}) or {}
        last = hb.get("last_ok_at")
        if last is not None and last.tzinfo is None:
            last = last.replace(tzinfo=UTC)
        minutes = round((datetime.now(UTC) - last).total_seconds() / 60) if last else None
        fresh = minutes is not None and minutes <= settings.worker_stale_minutes
        return JSONResponse({"status": "ok" if fresh else "stale", "minutes_since_last_run": minutes},
                            status_code=200 if fresh else 503, headers={"Cache-Control": "no-store"})

    return app


def __getattr__(name: str):  # lazily build `app` so importing the package needs no settings
    if name == "app":
        return create_app()
    raise AttributeError(name)
