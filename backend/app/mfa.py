"""Two-step sign-in for staff: authenticator-app codes (TOTP) with single-use recovery codes.

* Secrets are encrypted at rest with AES-256-GCM. The key is MFA_ENCRYPTION_KEY, or derived from
  SECRET_KEY when that is not set (rotating SECRET_KEY then means staff must set up MFA again).
* A code is accepted once: the last used time step is stored and earlier steps are refused.
* Recovery codes are random, stored only as SHA-256 hashes and removed atomically when used.
* Sessions record whether they were created with a second factor; a session without one is not
  valid for a user who has MFA switched on.
"""

import base64
import hashlib
import secrets
from datetime import UTC, datetime
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from .config import Settings
from .security import totp
from .security.rbac import is_staff

RECOVERY_CODE_COUNT = 10
_RECOVERY_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # no 0/o, 1/l/i


def _aead(settings: Settings) -> AESGCM:
    material = (settings.mfa_encryption_key or settings.secret_key).encode()
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"pharma-export/mfa-totp/v1").derive(material)
    return AESGCM(key)


def seal(settings: Settings, secret: str) -> str:
    nonce = secrets.token_bytes(12)
    return "v1:" + base64.b64encode(nonce + _aead(settings).encrypt(nonce, secret.encode(), b"totp")).decode()


def unseal(settings: Settings, sealed: str) -> str:
    raw = base64.b64decode(sealed.removeprefix("v1:"))
    return _aead(settings).decrypt(raw[:12], raw[12:], b"totp").decode()


def state(user: dict[str, Any]) -> dict[str, Any]:
    return user.get("mfa") or {}


def enabled(user: dict[str, Any]) -> bool:
    return bool(state(user).get("enabled"))


def required_for(settings: Settings, user: dict[str, Any]) -> bool:
    return is_staff(user["role"]) and settings.require_staff_mfa


def setup_required(settings: Settings, user: dict[str, Any]) -> bool:
    return required_for(settings, user) and not enabled(user)


def summary(settings: Settings, user: dict[str, Any]) -> dict[str, Any]:
    s = state(user)
    return {
        "available": is_staff(user["role"]),
        "enabled": bool(s.get("enabled")),
        "required": required_for(settings, user),
        "setup_required": setup_required(settings, user),
        "recovery_codes_left": len(s.get("recovery") or []) if s.get("enabled") else 0,
        "enabled_at": s["enabled_at"].astimezone(UTC).isoformat() if s.get("enabled_at") else None,
    }


def _normalise_recovery(code: str) -> str:
    return "".join(ch for ch in code.lower() if ch.isalnum())


def _recovery_hash(code: str) -> str:
    return hashlib.sha256(_normalise_recovery(code).encode()).hexdigest()


def new_recovery_codes() -> tuple[list[str], list[str]]:
    """(codes to show once, hashes to store)."""
    codes = []
    for _ in range(RECOVERY_CODE_COUNT):
        raw = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(10))
        codes.append(f"{raw[:5]}-{raw[5:]}")
    return codes, [_recovery_hash(c) for c in codes]


async def start_setup(db: AsyncDatabase, settings: Settings, user: dict[str, Any]) -> tuple[str, str]:
    secret = totp.new_secret()
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"mfa.pending_secret": seal(settings, secret), "mfa.pending_at": datetime.now(UTC)}})
    return secret, totp.provisioning_uri(secret, user["email"], settings.brand_name)


async def confirm_setup(db: AsyncDatabase, settings: Settings, user: dict[str, Any], code: str) -> list[str] | None:
    """Switch MFA on when the code matches the pending secret. Returns the recovery codes, or None."""
    pending = state(user).get("pending_secret")
    if not pending:
        return None
    secret = unseal(settings, pending)
    step = totp.verify(secret, code)
    if step is None:
        return None
    codes, hashes_ = new_recovery_codes()
    now = datetime.now(UTC)
    updated = await db.users.find_one_and_update(
        {"_id": user["_id"], "mfa.pending_secret": pending},
        {"$set": {"mfa": {"enabled": True, "secret": pending, "enabled_at": now, "last_step": step,
                          "recovery": hashes_, "recovery_generated_at": now}, "updated_at": now}},
        return_document=ReturnDocument.AFTER,
    )
    return codes if updated else None


async def check_code(db: AsyncDatabase, settings: Settings, user: dict[str, Any], code: str) -> str | None:
    """Verify an authenticator code or a recovery code for a user with MFA on.
    Returns "totp" or "recovery" when accepted (and records the use atomically), else None."""
    s = state(user)
    if not s.get("enabled"):
        return None
    digits = "".join(ch for ch in code if ch.isdigit())
    if len(digits) == totp.DIGITS and len(_normalise_recovery(code)) == totp.DIGITS:
        step = totp.verify(unseal(settings, s["secret"]), digits, last_step=s.get("last_step", -1))
        if step is None:
            return None
        # Only one request can move last_step past this step, so the same code cannot be used twice in parallel.
        moved = await db.users.update_one({"_id": user["_id"], "mfa.enabled": True, "mfa.last_step": {"$lt": step}},
                                          {"$set": {"mfa.last_step": step}})
        return "totp" if moved.modified_count == 1 else None
    hashed = _recovery_hash(code)
    used = await db.users.update_one({"_id": user["_id"], "mfa.enabled": True, "mfa.recovery": hashed},
                                     {"$pull": {"mfa.recovery": hashed}})
    return "recovery" if used.modified_count == 1 else None


async def replace_recovery_codes(db: AsyncDatabase, user: dict[str, Any]) -> list[str]:
    codes, hashes_ = new_recovery_codes()
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"mfa.recovery": hashes_, "mfa.recovery_generated_at": datetime.now(UTC)}})
    return codes


async def disable(db: AsyncDatabase, user_id: Any) -> None:
    await db.users.update_one({"_id": user_id}, {"$unset": {"mfa": ""}, "$set": {"updated_at": datetime.now(UTC)}})
