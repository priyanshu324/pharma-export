"""Minimum remaining shelf life by destination country (P5-C).

Compliance records each rule from a regulatory requirement it has checked: the destination market, what it covers
(every product, one therapeutic category or one product), the minimum number of days of shelf life a batch must still
have on the day it leaves the warehouse, the regulatory basis, and the date it applies from. A rule counts only once a
*second* compliance user approves it (four eyes); proposals, rejected and retired rules never count.

The platform never invents a threshold. When no approved rule covers a product for a destination:

* allocation is allowed (stock may be reserved) but shows that the rule is unconfigured;
* **dispatch is refused** until Compliance approves a rule. An unset threshold is never treated as approval.

Which rule applies: the most specific approved rule in effect on the day (product, then category, then the whole
market); within the same scope the one with the latest `effective_from`. The check runs at allocation (batches that would
fail are not proposed and cannot be chosen) and again at dispatch, against the dispatch date.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase

RULE_SCOPES = ("market", "category", "product")
RULE_STATUSES = ("proposed", "approved", "rejected", "retired")
_SPECIFICITY = {"product": 0, "category": 1, "market": 2}


def _day(value: date | datetime) -> date:
    return value.date() if isinstance(value, datetime) else value


def as_datetime(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=UTC)


async def _product(db: AsyncDatabase, product_id: ObjectId) -> dict[str, Any]:
    return await db.products.find_one({"_id": product_id}, {"name": 1, "therapeutic_category": 1}) or {"_id": product_id}


async def applicable_rule(db: AsyncDatabase, *, market: str, product_id: ObjectId, on: date,
                          product: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """The approved rule that governs this product for this destination on `on`, or None (unconfigured)."""
    product = product or await _product(db, product_id)
    scopes: list[dict[str, Any]] = [{"scope": "market"}, {"scope": "product", "product_id": product_id}]
    if product.get("therapeutic_category"):
        scopes.append({"scope": "category", "therapeutic_category": product["therapeutic_category"]})
    rules = [r async for r in db.shelf_life_rules.find(
        {"market": market, "status": "approved", "effective_from": {"$lte": as_datetime(on)}, "$or": scopes})]
    if not rules:
        return None
    rules.sort(key=lambda r: (_SPECIFICITY[r["scope"]], -r["effective_from"].timestamp()))
    return rules[0]


def remaining_days(expiry: date | datetime, on: date) -> int:
    return (_day(expiry) - on).days


def describe(rule: dict[str, Any]) -> str:
    what = {"market": "all products", "category": f"category {rule.get('therapeutic_category')}",
            "product": "this product"}[rule["scope"]]
    return f"the {rule['market']} rule for {what} requires at least {rule['min_remaining_days']} days"


async def batch_problem(db: AsyncDatabase, *, market: str, batch: dict[str, Any], on: date, require_rule: bool,
                        product: dict[str, Any] | None = None) -> str | None:
    """Why this batch cannot leave for `market` on `on` under the shelf-life rules, or None.

    `require_rule`: True at dispatch (no approved rule = refused), False at allocation (no rule = allowed)."""
    product = product or await _product(db, batch["product_id"])
    rule = await applicable_rule(db, market=market, product_id=batch["product_id"], on=on, product=product)
    name = product.get("name") or "this product"
    if rule is None:
        if not require_rule:
            return None
        return (f"No Compliance-approved minimum shelf-life rule covers {name} for {market}. Dispatch is blocked until "
                "Compliance records and approves one.")
    left = remaining_days(batch["expiry_date"], on)
    if left < rule["min_remaining_days"]:
        return f"Batch {batch['batch_number']} has {max(left, 0)} days of shelf life left on {on.isoformat()}; {describe(rule)}."
    return None


async def min_expiry(db: AsyncDatabase, *, market: str, product_id: ObjectId, on: date) -> datetime | None:
    """The earliest expiry an allocatable batch may have under the approved rule (None when unconfigured)."""
    rule = await applicable_rule(db, market=market, product_id=product_id, on=on)
    if rule is None:
        return None
    return as_datetime(on + timedelta(days=rule["min_remaining_days"]))


def view(rule: dict[str, Any], names: dict[ObjectId, str] | None = None) -> dict[str, Any]:
    names = names or {}

    def who(key: str) -> dict[str, Any] | None:
        uid = rule.get(key)
        return {"id": str(uid), "name": names.get(uid)} if uid else None

    return {
        "id": str(rule["_id"]), "market": rule["market"], "scope": rule["scope"],
        "product_id": str(rule["product_id"]) if rule.get("product_id") else None, "product": rule.get("product_name"),
        "therapeutic_category": rule.get("therapeutic_category"), "min_remaining_days": rule["min_remaining_days"],
        "basis": rule["basis"], "effective_from": _day(rule["effective_from"]).isoformat(), "status": rule["status"],
        "proposed_by": who("proposed_by"), "proposed_at": rule["proposed_at"].isoformat(),
        "decided_by": who("decided_by"), "decided_at": rule["decided_at"].isoformat() if rule.get("decided_at") else None,
        "decision_note": rule.get("decision_note"), "version": rule["version"],
        "history": [{"status": h["status"], "at": h["at"].isoformat(), "note": h.get("note"),
                     "actor": {"id": str(h["actor_id"]), "name": names.get(h["actor_id"])} if h.get("actor_id") else None}
                    for h in rule.get("history", [])],
    }
