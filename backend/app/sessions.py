"""Server-side sessions.

The browser holds a random token in an HttpOnly cookie; MongoDB holds only its
SHA-256 digest. Sessions have an idle timeout and an absolute lifetime (shorter
for staff), are rotated at sign-in and revoked on sign-out, password reset,
suspension and role changes.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from bson import ObjectId
from fastapi import Request, Response
from pymongo.asynchronous.database import AsyncDatabase

from .config import Settings
from .net import client_ip
from .security.rbac import is_staff
from .security.tokens import digest, make_csrf_token, new_token

SLIDE_INTERVAL = timedelta(seconds=60)


def _lifetimes(settings: Settings, role: str) -> tuple[timedelta, timedelta]:
    if is_staff(role):
        return timedelta(minutes=settings.staff_session_idle_minutes), timedelta(hours=settings.staff_session_absolute_hours)
    return timedelta(minutes=settings.buyer_session_idle_minutes), timedelta(hours=settings.buyer_session_absolute_hours)


async def create(db: AsyncDatabase, settings: Settings, user: dict[str, Any], request: Request, *, mfa: bool = False) -> tuple[str, dict[str, Any]]:
    idle, absolute = _lifetimes(settings, user["role"])
    now = datetime.now(UTC)
    token = new_token()
    session = {
        "token_hash": digest(token),
        "user_id": user["_id"],
        "created_at": now,
        "last_seen_at": now,
        "idle_expires_at": now + idle,
        "expires_at": now + absolute,
        "revoked_at": None,
        "ip": client_ip(request),
        "user_agent": (request.headers.get("user-agent") or "")[:300],
        # True when the sign-in included a second factor (authenticator or recovery code).
        "mfa": mfa,
    }
    result = await db.sessions.insert_one(session)
    session["_id"] = result.inserted_id
    return token, session


async def resolve(db: AsyncDatabase, settings: Settings, token: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
    now = datetime.now(UTC)
    session = await db.sessions.find_one(
        {
            "token_hash": digest(token),
            "revoked_at": None,
            "expires_at": {"$gt": now},
            "idle_expires_at": {"$gt": now},
        }
    )
    if session is None:
        return None
    user = await db.users.find_one({"_id": session["user_id"], "status": "active"})
    if user is None:
        return None
    if now - session["last_seen_at"] >= SLIDE_INTERVAL:
        idle, _ = _lifetimes(settings, user["role"])
        new_idle = min(now + idle, session["expires_at"])
        await db.sessions.update_one({"_id": session["_id"]}, {"$set": {"last_seen_at": now, "idle_expires_at": new_idle}})
        session.update(last_seen_at=now, idle_expires_at=new_idle)
    return session, user


async def revoke(db: AsyncDatabase, session_id: ObjectId) -> None:
    await db.sessions.update_one({"_id": session_id, "revoked_at": None}, {"$set": {"revoked_at": datetime.now(UTC)}})


async def revoke_all(db: AsyncDatabase, user_ids: list[ObjectId]) -> int:
    result = await db.sessions.update_many(
        {"user_id": {"$in": user_ids}, "revoked_at": None}, {"$set": {"revoked_at": datetime.now(UTC)}}
    )
    return result.modified_count


def set_cookies(response: Response, settings: Settings, *, token: str, session: dict[str, Any]) -> None:
    max_age = int((session["expires_at"] - datetime.now(UTC)).total_seconds())
    response.set_cookie(
        settings.session_cookie, token, max_age=max_age, httponly=True,
        secure=settings.cookie_secure, samesite="lax", path="/",
    )
    set_csrf_cookie(response, settings, make_csrf_token(settings.secret_key, session["token_hash"]))


def set_csrf_cookie(response: Response, settings: Settings, csrf_token: str) -> None:
    # Readable by the site's own JavaScript (double-submit pattern); useless to other origins.
    response.set_cookie(
        settings.csrf_cookie, csrf_token, httponly=False, secure=settings.cookie_secure, samesite="lax", path="/",
    )


def clear_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(settings.session_cookie, path="/", secure=settings.cookie_secure, httponly=True, samesite="lax")
    set_csrf_cookie(response, settings, make_csrf_token(settings.secret_key, "anon"))
