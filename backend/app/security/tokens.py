"""Opaque tokens and CSRF token signing.

Session, email-verification and password-reset tokens are random values given
to the client once; only their SHA-256 digests are stored.
"""

import hashlib
import hmac
import secrets


def new_token() -> str:
    return secrets.token_urlsafe(32)


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _csrf_sig(secret: str, nonce: str, binding: str) -> str:
    return hmac.new(secret.encode(), f"{nonce}|{binding}".encode(), hashlib.sha256).hexdigest()


def make_csrf_token(secret: str, binding: str) -> str:
    """Signed double-submit token bound to the session (or "anon" before sign-in)."""
    nonce = secrets.token_urlsafe(18)
    return f"{nonce}.{_csrf_sig(secret, nonce, binding)}"


def csrf_token_valid(secret: str, token: str, binding: str) -> bool:
    nonce, _, sig = token.partition(".")
    if not nonce or not sig:
        return False
    return hmac.compare_digest(sig, _csrf_sig(secret, nonce, binding))
