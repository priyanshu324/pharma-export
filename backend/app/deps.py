"""Request dependencies: database, current session, CSRF protection and authorization."""

import hmac
from dataclasses import dataclass, field
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import Depends, Request
from pymongo.asynchronous.database import AsyncDatabase

from . import mfa, ratelimit, sessions
from .config import Settings
from .domain import VerificationStatus
from .errors import ApiError
from .security.rbac import Permission, is_staff, resolve_permissions
from .security.tokens import csrf_token_valid

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_db(request: Request) -> AsyncDatabase:
    return request.app.state.db


SettingsDep = Annotated[Settings, Depends(get_settings)]
DbDep = Annotated[AsyncDatabase, Depends(get_db)]


@dataclass
class Auth:
    user: dict[str, Any]
    session: dict[str, Any]
    permissions: frozenset[Permission] = field(default_factory=frozenset)
    # Staff who must set up two-step sign-in first: signed in, but refused by every permission check.
    mfa_setup_required: bool = False

    @property
    def role(self) -> str:
        return self.user["role"]

    @property
    def is_staff(self) -> bool:
        return is_staff(self.role)


async def optional_auth(request: Request, db: DbDep, settings: SettingsDep) -> Auth | None:
    token = request.cookies.get(settings.session_cookie)
    if not token or len(token) > 200:
        return None
    resolved = await sessions.resolve(db, settings, token)
    if resolved is None:
        return None
    session, user = resolved
    if mfa.enabled(user) and not session.get("mfa"):
        return None  # a session without the second factor is not valid for an account that has one
    return Auth(user=user, session=session, permissions=await resolve_permissions(db, user["role"]),
                mfa_setup_required=mfa.setup_required(settings, user))


OptionalAuth = Annotated[Auth | None, Depends(optional_auth)]


async def require_auth(auth: OptionalAuth) -> Auth:
    if auth is None:
        raise ApiError(401, "unauthenticated", "Please sign in to continue.")
    return auth


CurrentAuth = Annotated[Auth, Depends(require_auth)]


MFA_SETUP_MESSAGE = "Set up two-step sign-in under My account before using the back office."


SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
# P6: refused attempts to change something are audited (`access.denied`); a user who keeps trying is slowed down, which
# also bounds how many denial events one account can write.
DENIAL_LIMIT, DENIAL_WINDOW = 30, 600


async def refuse(request: Request, auth: Auth, missing: list[str]) -> None:
    """Record a refused state-changing request, then answer 403 (or 429 after too many refusals)."""
    if request.method not in SAFE_METHODS:
        from . import audit

        db = request.app.state.db
        await ratelimit.enforce(db, "denied-action", str(auth.user["_id"]), limit=DENIAL_LIMIT, window_seconds=DENIAL_WINDOW)
        try:
            await audit.record(db, "access.denied", request=request, actor=auth.user, target_type="endpoint", target_id=None, outcome="denied",
                               method=request.method, path=request.url.path, missing_permissions=sorted(missing), role=auth.user.get("role"))
        except Exception:  # noqa: BLE001  the refusal stands whether or not it could be recorded
            pass
    raise ApiError(403, "forbidden", "You do not have permission to do this.")


def require_permission(*required: Permission):
    async def dependency(request: Request, auth: CurrentAuth) -> Auth:
        if auth.mfa_setup_required:
            raise ApiError(403, "mfa_setup_required", MFA_SETUP_MESSAGE)
        if not set(required) <= auth.permissions:
            await refuse(request, auth, [p.value for p in set(required) - auth.permissions])
        return auth

    return dependency


def require_any_permission(*options: Permission):
    """At least one of the permissions (for read-only views shared by several roles)."""

    async def dependency(request: Request, auth: CurrentAuth) -> Auth:
        if auth.mfa_setup_required:
            raise ApiError(403, "mfa_setup_required", MFA_SETUP_MESSAGE)
        if not set(options) & auth.permissions:
            await refuse(request, auth, [p.value for p in options])
        return auth

    return dependency


def _request_origin(request: Request) -> str | None:
    origin = request.headers.get("origin")
    if origin and origin != "null":
        return origin.rstrip("/")
    referer = request.headers.get("referer")
    if referer:
        parts = urlsplit(referer)
        if parts.scheme and parts.netloc:
            return f"{parts.scheme}://{parts.netloc}"
    return None


async def csrf_protect(request: Request, db: DbDep, settings: SettingsDep, auth: OptionalAuth) -> None:
    """Origin check plus a signed double-submit token bound to the current session, and a per-session write limit."""
    if request.method in SAFE_METHODS:
        return
    if auth:
        # Anonymous endpoints (login, registration, resets) have their own, stricter limits.
        await ratelimit.enforce(db, "write-session", auth.session["token_hash"][:32], limit=settings.write_rate_limit, window_seconds=300)
    origin = _request_origin(request)
    if origin is None or origin not in settings.allowed_origins:
        raise ApiError(403, "origin_rejected", "This request did not come from the website.")
    cookie = request.cookies.get(settings.csrf_cookie, "")
    header = request.headers.get("x-csrf-token", "")
    binding = auth.session["token_hash"] if auth else "anon"
    if (
        not cookie
        or not header
        or not hmac.compare_digest(cookie, header)
        or not csrf_token_valid(settings.secret_key, header, binding)
    ):
        raise ApiError(403, "csrf_invalid", "Your security token expired. Please try again.")


async def require_catalogue_access(
    db: DbDep, auth: Annotated[Auth, Depends(require_permission(Permission.CATALOGUE_VIEW))]
) -> Auth:
    """Staff with the permission pass; buyers also need an approved company and a verified email."""
    if auth.is_staff:
        return auth
    if not auth.user.get("email_verified"):
        raise ApiError(403, "email_unverified", "Confirm your email address to access the catalogue.")
    org = await db.organizations.find_one({"_id": auth.user.get("organization_id")}, {"verification.status": 1})
    if org is None or org["verification"]["status"] != VerificationStatus.APPROVED:
        raise ApiError(403, "buyer_not_approved", "The private catalogue opens once your company is approved.")
    return auth
