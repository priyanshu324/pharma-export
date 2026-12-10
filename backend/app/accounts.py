"""Account helpers shared by the auth and admin routers: one-time tokens, emails, views."""

from datetime import UTC, datetime, timedelta
from typing import Any

from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase

from . import emailer
from .config import Settings
from .domain import TokenPurpose, VerificationStatus
from .errors import ApiError
from .security.capabilities import capabilities
from .security.rbac import is_staff, resolve_permissions
from .security.tokens import digest, new_token


def iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat() if value else None


def parse_id(value: str) -> ObjectId:
    if not ObjectId.is_valid(value):
        raise ApiError(404, "not_found", "Not found.")
    return ObjectId(value)


async def issue_token(db: AsyncDatabase, user_id: ObjectId, purpose: TokenPurpose, ttl: timedelta) -> str:
    """Create a single-use token; any earlier unused token of the same purpose stops working."""
    now = datetime.now(UTC)
    await db.auth_tokens.delete_many({"user_id": user_id, "purpose": purpose.value, "used_at": None})
    token = new_token()
    await db.auth_tokens.insert_one(
        {"token_hash": digest(token), "user_id": user_id, "purpose": purpose.value, "created_at": now,
         "expires_at": now + ttl, "used_at": None}
    )
    return token


async def peek_token(db: AsyncDatabase, token: str, purpose: TokenPurpose) -> dict[str, Any] | None:
    return await db.auth_tokens.find_one(
        {"token_hash": digest(token), "purpose": purpose.value, "used_at": None, "expires_at": {"$gt": datetime.now(UTC)}}
    )


async def consume_token(db: AsyncDatabase, token: str, purpose: TokenPurpose) -> dict[str, Any] | None:
    """Atomically mark a valid token used, so it works exactly once."""
    now = datetime.now(UTC)
    return await db.auth_tokens.find_one_and_update(
        {"token_hash": digest(token), "purpose": purpose.value, "used_at": None, "expires_at": {"$gt": now}},
        {"$set": {"used_at": now}},
    )


def _link(settings: Settings, path: str, token: str) -> str:
    # The token travels in the URL fragment, which browsers never send to servers
    # or put in Referer headers, so it stays out of access logs.
    return f"{settings.frontend_origin.rstrip('/')}{path}#token={token}"


async def send_verification(db: AsyncDatabase, settings: Settings, user: dict[str, Any]) -> None:
    token = await issue_token(db, user["_id"], TokenPurpose.EMAIL_VERIFICATION, timedelta(hours=settings.email_verification_hours))
    await emailer.send(
        db, settings, to=user["email"], subject=f"Confirm your email address — {settings.brand_name}",
        text=(
            f"Hello {user['full_name']},\n\n"
            f"Confirm your email address to continue your buyer registration with {settings.brand_name}:\n\n"
            f"{_link(settings, '/verify-email', token)}\n\n"
            f"This link expires in {settings.email_verification_hours} hours. If you did not register, you can ignore this email."
        ),
    )


async def send_password_reset(db: AsyncDatabase, settings: Settings, user: dict[str, Any], *, invite: bool = False) -> None:
    hours = settings.staff_invite_hours if invite else None
    ttl = timedelta(hours=hours) if hours else timedelta(minutes=settings.password_reset_minutes)
    token = await issue_token(db, user["_id"], TokenPurpose.PASSWORD_RESET, ttl)
    link = _link(settings, "/reset-password", token)
    if invite:
        subject = f"Set up your {settings.brand_name} staff account"
        body = f"An administrator created a staff account for you. Choose your password here:\n\n{link}\n\nThis link expires in {hours} hours."
    else:
        subject = f"Reset your password — {settings.brand_name}"
        body = (
            f"We received a request to reset your password. Choose a new one here:\n\n{link}\n\n"
            f"This link expires in {settings.password_reset_minutes} minutes and works once. "
            "If you did not ask for this, ignore this email; your password stays the same."
        )
    await emailer.send(db, settings, to=user["email"], subject=subject, text=f"Hello {user['full_name']},\n\n{body}")


async def send_staff_invitation(db: AsyncDatabase, settings: Settings, user: dict[str, Any]) -> datetime:
    """Issue a new single-use invitation link (any earlier one stops working) and email it. Returns its expiry."""
    ttl = timedelta(hours=settings.staff_invite_hours)
    token = await issue_token(db, user["_id"], TokenPurpose.STAFF_INVITE, ttl)
    link = _link(settings, "/accept-invitation", token)
    await emailer.send(
        db, settings, to=user["email"], subject=f"You are invited to the {settings.brand_name} staff back office",
        text=(f"Hello {user['full_name']},\n\nAn administrator invited you to the staff back office. Accept the invitation and "
              f"choose your password here:\n\n{link}\n\nThe link works once and expires in {settings.staff_invite_hours} hours. "
              "If you did not expect this invitation, ignore this email."),
    )
    return datetime.now(UTC) + ttl


async def notify(db: AsyncDatabase, settings: Settings, user: dict[str, Any], subject: str, body: str) -> None:
    await emailer.send(db, settings, to=user["email"], subject=f"{subject} — {settings.brand_name}",
                       text=f"Hello {user['full_name']},\n\n{body}")


def organization_summary(org: dict[str, Any] | None) -> dict[str, Any] | None:
    if org is None:
        return None
    status = org["verification"]["status"]
    show_note = status in {VerificationStatus.INFO_REQUESTED, VerificationStatus.REJECTED, VerificationStatus.SUSPENDED}
    return {
        "id": str(org["_id"]),
        "legal_name": org["legal_name"],
        "verification_status": status,
        "message": org["verification"].get("note") if show_note else None,
    }


async def me_view(db: AsyncDatabase, user: dict[str, Any], session: dict[str, Any], settings: Settings | None = None) -> dict[str, Any]:
    from . import mfa

    org = await db.organizations.find_one({"_id": user["organization_id"]}) if user.get("organization_id") else None
    perms = await resolve_permissions(db, user["role"])
    approved = org is not None and org["verification"]["status"] == VerificationStatus.APPROVED
    return {
        "user": {
            "id": str(user["_id"]),
            "full_name": user["full_name"],
            "email": user["email"],
            "role": user["role"],
            "is_staff": is_staff(user["role"]),
            "email_verified": user["email_verified"],
            "permissions": sorted(perms),
            # What the admin panel may show: module -> allowed actions (the API checks permissions again on every call).
            "capabilities": capabilities(perms) if is_staff(user["role"]) else {},
        },
        "organization": organization_summary(org),
        "catalogue_access": "catalogue:view" in perms and (is_staff(user["role"]) or (approved and user["email_verified"])),
        "session": {"expires_at": iso(session["expires_at"]), "idle_expires_at": iso(session["idle_expires_at"])},
        "mfa": mfa.summary(settings, user) if settings else None,
    }
