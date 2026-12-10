"""In-portal notifications, one document per recipient user."""

from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase

from .accounts import iso


async def notify_organization(
    db: AsyncDatabase, organization_id: ObjectId, *, kind: str, level: str, title: str, body: str, link: str | None = None
) -> int:
    now = datetime.now(UTC)
    docs = [
        {"user_id": u["_id"], "organization_id": organization_id, "kind": kind, "level": level, "title": title[:160],
         "body": body[:2000], "link": link, "read_at": None, "created_at": now}
        async for u in db.users.find({"organization_id": organization_id, "status": "active"}, {"_id": 1})
    ]
    if docs:
        await db.notifications.insert_many(docs)
    return len(docs)


async def notify_users(
    db: AsyncDatabase, user_ids: list[ObjectId], *, organization_id: ObjectId | None, kind: str, level: str, title: str,
    body: str, link: str | None = None,
) -> int:
    now = datetime.now(UTC)
    docs = [
        {"user_id": uid, "organization_id": organization_id, "kind": kind, "level": level, "title": title[:160],
         "body": body[:2000], "link": link, "read_at": None, "created_at": now}
        for uid in user_ids
    ]
    if docs:
        await db.notifications.insert_many(docs)
    return len(docs)


def view(n: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(n["_id"]),
        "kind": n["kind"],
        "level": n["level"],
        "title": n["title"],
        "body": n["body"],
        "link": n.get("link"),
        "read": n.get("read_at") is not None,
        "created_at": iso(n["created_at"]),
    }
