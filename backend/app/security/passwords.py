"""Password hashing (Argon2id) and password policy."""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_hasher = PasswordHasher()  # Argon2id, library-recommended cost parameters

# Precomputed so a login for an unknown email costs the same as a real check.
_DUMMY_HASH = _hasher.hash("dummy-password-for-timing-equalisation")

MIN_LENGTH = 12
MAX_LENGTH = 128

_COMMON = {
    "password1234", "password12345", "password123456", "123456789012", "qwertyuiop12",
    "letmein12345", "welcome12345", "administrator", "iloveyou1234", "changeme1234",
    "passwordpassword", "qwerty123456", "abc123456789", "pharmaceutical", "pharmaexport1",
}


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    """Constant-effort verification; always runs Argon2 even without a stored hash."""
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def password_problems(password: str, *, email: str = "", full_name: str = "") -> list[str]:
    """Length plus a blocklist and personal-information check (NIST SP 800-63B style)."""
    problems: list[str] = []
    if len(password) < MIN_LENGTH:
        problems.append(f"Use at least {MIN_LENGTH} characters.")
    if len(password) > MAX_LENGTH:
        problems.append(f"Use at most {MAX_LENGTH} characters.")
    lowered = password.lower()
    if lowered in _COMMON or len(set(password)) <= 3:
        problems.append("This password is too common or too simple.")
    local = email.split("@")[0].lower()
    if len(local) >= 4 and local in lowered:
        problems.append("Do not include your email address in the password.")
    for part in full_name.lower().split():
        if len(part) >= 4 and part in lowered:
            problems.append("Do not include your name in the password.")
            break
    return problems
