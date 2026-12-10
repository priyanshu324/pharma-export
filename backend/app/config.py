"""Runtime configuration, read from environment variables (or backend/.env).

Secrets never live in the frontend bundle: the Next.js app talks to this API
through a same-origin rewrite and never sees SECRET_KEY or the database URI.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # backend/.env is found wherever the server is started from; real environment variables win.
    model_config = SettingsConfigDict(env_file=Path(__file__).resolve().parent.parent / ".env", env_file_encoding="utf-8", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"

    # MongoDB Atlas connection string in production, e.g.
    # mongodb+srv://<user>:<password>@<cluster>/?retryWrites=true&w=majority
    mongodb_uri: str = "mongodb://127.0.0.1:27017"
    mongodb_db: str = "pharma_export"
    # Create collections, validators and indexes at startup. Disable when the app's
    # database user lacks dbAdmin rights and run `python -m app.cli init-db` instead.
    init_db_on_startup: bool = True

    # Placeholder until the company name is final (matches lib/site.ts).
    brand_name: str = "YOUR BRAND"

    # Used to sign CSRF tokens. Generate with: python -c "import secrets; print(secrets.token_urlsafe(48))"
    secret_key: str = Field(min_length=32)

    # Public origin of the Next.js site. Used for links in emails and the Origin check.
    frontend_origin: str = "http://localhost:3000"
    extra_allowed_origins: list[str] = []

    # Cookies. `cookie_secure` must be true in production (HTTPS only).
    cookie_secure: bool = False

    buyer_session_idle_minutes: int = 12 * 60
    buyer_session_absolute_hours: int = 7 * 24
    staff_session_idle_minutes: int = 60
    staff_session_absolute_hours: int = 12

    email_verification_hours: int = 48
    password_reset_minutes: int = 60
    staff_invite_hours: int = 48
    # P7: days after delivery by which the balance is due. A commercial decision not yet made: no default. While unset,
    # no balance is ever reported as overdue (app/receivables.py).
    receivable_due_days: int | None = Field(default=None, ge=1, le=365)

    # Email delivery. "console" logs messages (and keeps a dev outbox); never use it in production.
    email_backend: Literal["console", "smtp"] = "console"
    email_from: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_starttls: bool = True
    # Optional team inbox that receives a copy of every enquiry sent from the public website's contact and
    # quote forms. Staff with enquiries:manage are notified in the back office either way.
    enquiry_notify_email: str | None = None

    # Peers allowed to set X-Forwarded-For (the Next.js server in front of this API).
    trusted_proxies: list[str] = ["127.0.0.1", "::1"]

    # Origin lock, for a website hosted apart from this API (docs/VERCEL_DEPLOYMENT.md). When set, every request
    # except the health checks must carry this value in the X-Origin-Secret header, which the website's proxy adds
    # and visitors cannot set; anything else is refused. Unset (the default): no lock, as in the same-origin
    # Docker Compose deployment. Generate like SECRET_KEY and store it only in the two hosts' secret settings.
    proxy_shared_secret: str | None = Field(default=None, min_length=32)
    # With the origin lock on: the request header in which the website's proxy passes the visitor's address
    # (on Vercel, x-vercel-forwarded-for). It is read only from requests that carry the secret.
    proxy_client_ip_header: str | None = None

    # Logging and optional error monitoring (Sentry). Logs never include bodies, cookies or query strings.
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    sentry_dsn: str | None = None

    # Two-step sign-in for staff. Unset: required in production, optional elsewhere. Production refuses false.
    staff_mfa_required: bool | None = None
    # Key for encrypting authenticator secrets at rest. Unset: derived from SECRET_KEY (rotating SECRET_KEY
    # then means every staff member sets up two-step sign-in again). Generate like SECRET_KEY.
    mfa_encryption_key: str | None = Field(default=None, min_length=32)

    # Writes (POST/PUT/PATCH/DELETE) allowed per signed-in session in each 5-minute window.
    write_rate_limit: int = 300

    max_upload_bytes: int = 10 * 1024 * 1024
    # P8: malware scanning of every upload by a ClamAV daemon (app/malware.py). Production refuses "off".
    malware_scan: Literal["off", "clamav"] = "off"
    clamav_host: str = "127.0.0.1"
    clamav_port: int = Field(default=3310, ge=1, le=65535)
    clamav_timeout_seconds: float = Field(default=30, gt=0, le=300)
    # P8 monitoring: the maintenance worker counts as stale (alert, /api/health/worker 503) after this many minutes
    # without a completed run. The worker runs every 30 minutes (deploy/docker-compose.yml).
    worker_stale_minutes: int = Field(default=90, ge=5, le=1440)
    max_documents_per_request: int = 6
    max_documents_per_organization: int = 30
    # Controlled documents are kept at least this long after upload (company policy; confirm with legal advice).
    document_retention_years: int = 8
    # An approved product-country eligibility decision must be reviewed again after this many days.
    eligibility_review_days: int = 365
    # Documents expiring within this many days are flagged.
    document_expiry_warning_days: int = 60

    # P5-A: the structured payment policy every new quotation starts with (a key of domain.PAYMENT_POLICIES).
    default_payment_policy: str = "standard_70_30"

    @model_validator(mode="after")
    def _payment_policy_known(self) -> "Settings":
        from .domain import PAYMENT_POLICIES

        if self.default_payment_policy not in PAYMENT_POLICIES:
            raise ValueError(f"DEFAULT_PAYMENT_POLICY must be one of: {', '.join(PAYMENT_POLICIES)}")
        return self

    @model_validator(mode="after")
    def _origin_lock_consistent(self) -> "Settings":
        if self.proxy_client_ip_header and not self.proxy_shared_secret:
            # Without the lock anyone could send the header and choose the address their rate limits count against.
            raise ValueError("PROXY_CLIENT_IP_HEADER needs PROXY_SHARED_SECRET (the visitor address header is trusted only behind the origin lock)")
        if self.proxy_shared_secret and len(set(self.proxy_shared_secret)) < 16:
            raise ValueError("PROXY_SHARED_SECRET must be a long random value (python -c \"import secrets; print(secrets.token_urlsafe(48))\")")
        return self

    @model_validator(mode="after")
    def _production_guards(self) -> "Settings":
        if self.environment == "production":
            problems = []
            if not self.cookie_secure:
                problems.append("COOKIE_SECURE must be true")
            if self.email_backend != "smtp":
                problems.append("EMAIL_BACKEND must be smtp")
            if not self.email_from:
                problems.append("EMAIL_FROM must be set")
            if not self.frontend_origin.startswith("https://"):
                problems.append("FRONTEND_ORIGIN must use https")
            if "replace-with" in self.secret_key or len(set(self.secret_key)) < 16:
                problems.append("SECRET_KEY must be a long random value (python -c \"import secrets; print(secrets.token_urlsafe(48))\")")
            if self.staff_mfa_required is False:
                problems.append("STAFF_MFA_REQUIRED cannot be false in production")
            if self.malware_scan != "clamav":
                problems.append("MALWARE_SCAN must be clamav (every upload is scanned before it is stored)")
            if self.mongodb_uri.startswith("mongodb://127.0.0.1") or self.mongodb_uri.startswith("mongodb://localhost"):
                problems.append("MONGODB_URI must point at the production cluster (e.g. MongoDB Atlas), not localhost")
            if problems:
                raise ValueError("Unsafe production configuration: " + "; ".join(problems))
        return self

    @property
    def session_cookie(self) -> str:
        # The __Host- prefix pins the cookie to this host, path "/" and HTTPS.
        return "__Host-pe_session" if self.cookie_secure else "pe_session"

    @property
    def require_staff_mfa(self) -> bool:
        return self.staff_mfa_required if self.staff_mfa_required is not None else self.environment == "production"

    @property
    def mfa_cookie(self) -> str:
        # Short-lived challenge between the password step and the code step of a sign-in.
        return "__Host-pe_mfa" if self.cookie_secure else "pe_mfa"

    @property
    def csrf_cookie(self) -> str:
        return "__Host-pe_csrf" if self.cookie_secure else "pe_csrf"

    @property
    def allowed_origins(self) -> set[str]:
        return {self.frontend_origin.rstrip("/"), *(o.rstrip("/") for o in self.extra_allowed_origins)}


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
