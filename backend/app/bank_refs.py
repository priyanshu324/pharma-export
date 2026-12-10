"""P5-D: duplicate bank transfers.

A bank transfer is identified by the bank's own reference (the statement or confirmation reference the verifier enters)
and, less reliably, by the transaction reference the payer quoted. The same transfer typed twice rarely matches
character for character ("FT 24-001/A" and "ft24001a"), so both are compared by a *key*: Unicode NFKC, upper case,
with white space and the separators - _ / . : # removed. Nothing else is changed: letters and digits are never guessed
at (an O is not taken for a 0).

Rules:
* By default one bank reference verifies one payment, ever. Verifying a second payment with the same key is refused,
  audited, and reported with the payment that already holds it. The database enforces it too: a unique partial index on
  the key of verified payments makes two verifications that race each other end with exactly one.
* A matching transaction reference is a warning for the verifier, not a block (two payers can quote the same invoice
  number).
* There is no override. Who could allow one transfer to settle two payments (and on what evidence) is a business
  decision that has not been made, so the platform offers none.

Payments stored before P5-D carry no key; they are compared by normalising their stored text, so a legacy verified
payment still blocks a duplicate.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase

_SEPARATORS = re.compile(r"[\s\-_/.:#]+")
LEGACY_SCAN_LIMIT = 20000  # payments without a stored key that a lookup still normalises one by one


def key(reference: str | None) -> str | None:
    """The comparison key of a reference, or None when nothing is left of it."""
    if not reference:
        return None
    text = _SEPARATORS.sub("", unicodedata.normalize("NFKC", reference).upper())
    return text or None


async def _matches(db: AsyncDatabase, *, keyed: dict[str, Any], legacy: dict[str, Any], text_path: str, k: str,
                   exclude: ObjectId | None, limit: int) -> list[dict[str, Any]]:
    projection = {"reference": 1, "order_id": 1, "status": 1, "amount": 1, "currency": 1, "transaction_reference": 1,
                  "verification.bank_reference": 1, "created_at": 1}
    found = [p async for p in db.payments.find({**keyed, **({"_id": {"$ne": exclude}} if exclude else {})}, projection).limit(limit)]
    if len(found) < limit:
        query = {**legacy, **({"_id": {"$ne": exclude}} if exclude else {})}
        async for p in db.payments.find(query, projection).limit(LEGACY_SCAN_LIMIT):
            text = p
            for part in text_path.split("."):
                text = (text or {}).get(part)
            if key(text) == k:
                found.append(p)
                if len(found) >= limit:
                    break
    return found


async def verified_with_bank_reference(db: AsyncDatabase, bank_reference: str, *, exclude: ObjectId | None = None) -> list[dict[str, Any]]:
    """Verified payments whose bank reference has the same key."""
    k = key(bank_reference)
    if k is None:
        return []
    return await _matches(db, keyed={"status": "verified", "verification.bank_reference_key": k},
                          legacy={"status": "verified", "verification.bank_reference_key": {"$exists": False}},
                          text_path="verification.bank_reference", k=k, exclude=exclude, limit=5)


async def same_transaction_reference(db: AsyncDatabase, transaction_reference: str, *, exclude: ObjectId | None = None) -> list[dict[str, Any]]:
    """Other pending or verified payments quoting the same transaction reference (by key)."""
    k = key(transaction_reference)
    if k is None:
        return []
    live = {"$in": ["pending_verification", "verified"]}
    return await _matches(db, keyed={"status": live, "transaction_reference_key": k},
                          legacy={"status": live, "transaction_reference_key": {"$exists": False}},
                          text_path="transaction_reference", k=k, exclude=exclude, limit=10)


async def warnings(db: AsyncDatabase, p: dict[str, Any]) -> list[dict[str, Any]]:
    """What a verifier should look at before verifying `p`: other payments with the same transaction reference."""
    rows = await same_transaction_reference(db, p["transaction_reference"], exclude=p["_id"])
    orders = {o["_id"]: o["reference"] async for o in db.orders.find({"_id": {"$in": list({r["order_id"] for r in rows})}}, {"reference": 1})}
    return [{"kind": "same_transaction_reference", "payment_id": str(r["_id"]), "payment": r["reference"], "status": r["status"],
             "order": orders.get(r["order_id"]), "same_order": r["order_id"] == p["order_id"],
             "transaction_reference": r["transaction_reference"]} for r in rows]
