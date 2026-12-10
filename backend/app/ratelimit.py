"""Fixed-window rate limiting stored in MongoDB, so limits hold across API instances."""

import hashlib
from datetime import UTC, datetime, timedelta

from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from .errors import ApiError


def subject_key(value: str) -> str:
    """Hash identifiers such as emails so rate-limit keys hold no personal data."""
    return hashlib.sha256(value.strip().lower().encode()).hexdigest()[:32]


async def enforce(db: AsyncDatabase, name: str, subject: str, *, limit: int, window_seconds: int) -> None:
    now = datetime.now(UTC)
    bucket = int(now.timestamp() // window_seconds)
    window_end = datetime.fromtimestamp((bucket + 1) * window_seconds, UTC)
    key = f"{name}:{subject}:{bucket}"
    update = {"$inc": {"count": 1}, "$setOnInsert": {"expires_at": window_end + timedelta(seconds=60)}}
    for _ in range(2):  # a concurrent first hit can race the upsert
        try:
            doc = await db.rate_limits.find_one_and_update(
                {"_id": key}, update, upsert=True, return_document=ReturnDocument.AFTER
            )
            break
        except DuplicateKeyError:
            continue
    else:  # pragma: no cover
        doc = {"count": limit + 1}
    if doc["count"] > limit:
        retry_after = max(1, int((window_end - now).total_seconds()))
        raise ApiError(
            429,
            "rate_limited",
            "Too many attempts. Please wait and try again.",
            headers={"Retry-After": str(retry_after)},
        )
