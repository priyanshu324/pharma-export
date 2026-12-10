"""One-off data migrations. Dry run by default; applied only on request, always backed up and audited.

legacy-order-format (Dec 2026): orders saved before the five-step approval model have a generic
`pending_approval` status, approvals stored as a list with long step names, and `destination` instead of
`destination_country`/`delivery_location`. They fail the orders schema, so they cannot be opened or changed
(the collection validates strictly on every update).

The conversion only uses what the record itself says:
- the status comes from the approvals list (the first step still pending is the one the order waits for);
- approvals keep their original person, time and note; no approval, history entry or audit record is invented;
- the creation history entry keeps its time and actor; its status becomes the status every order starts in, and
  the original value is kept on the entry as `legacy_status`;
- fields the current code does not use are left in place, untouched, except the legacy payment flag (below); the
  original values of every changed or removed field are kept on the order under `migration.original`, and the whole
  record is exported before the change.

Payment terms: on the business's instruction the order moves to the standard 70/30 policy (70% advance verified before
dispatch, 30% balance after delivery). Both amounts are calculated from the order's confirmed total, which must agree
with its own lines and charges and with the accepted quotation it came from. The legacy terms text and the legacy flag
`payment_required_before_dispatch` (which the running code never reads, and which would contradict the new terms) are
kept in `migration.original`, the backup and the audit record; the flag is removed from the live record.
Anything that cannot be mapped this way stops the migration for that order.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from bson import ObjectId, json_util
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from . import audit, money
from .db import SCHEMAS
from .domain import APPROVAL_STEPS, MARKETS, ORDER_STATUSES, PAYMENT_POLICIES, OrderStatus
from .orders import build_payment_schedule

MIGRATION_ID = "legacy-order-format-2026-12"
LEGACY_STATUS = "pending_approval"
# Legacy approval step name -> current step name, in the order the steps must be given.
LEGACY_STEPS = {"sales_review": "sales", "compliance_review": "compliance", "inventory_confirmation": "inventory",
                "finance_review": "finance", "final_approval": "final"}
PAYMENT_POLICY = "standard_70_30"  # the business's standard terms, applied to migrated orders
LEGACY_PAYMENT_FLAG = "payment_required_before_dispatch"
BACKUP_DIR = Path(__file__).resolve().parent.parent / "migration-backups"
JSON = json_util.JSONOptions(json_mode=json_util.JSONMode.RELAXED, tz_aware=True, tzinfo=UTC)


@dataclass
class OrderPlan:
    order_id: ObjectId
    reference: str
    version: int
    fingerprint: str
    changes: dict[str, Any] = field(default_factory=dict)  # field -> new value ($set)
    original: dict[str, Any] = field(default_factory=dict)  # field -> old value (absent fields are None)
    removals: list[str] = field(default_factory=list)  # fields taken off the live record (kept in migration.original)
    issues: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def safe(self) -> bool:
        return not self.issues


def is_legacy_order(o: dict[str, Any]) -> bool:
    return isinstance(o.get("approvals"), list) or o.get("status") == LEGACY_STATUS


def fingerprint(o: dict[str, Any]) -> str:
    """A short sha256 of a document. A safe plan's fingerprint hashes the stored record together with the proposed
    changes, so --apply runs only the exact transformation, on the exact record, that was reviewed."""
    return hashlib.sha256(json_util.dumps(o, json_options=JSON, sort_keys=True).encode()).hexdigest()[:16]


def _utc(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _confirmed_total(o: dict[str, Any], quotation: dict[str, Any] | None, issue) -> Decimal | None:
    """The order total, only if it agrees with its own lines and charges and with the accepted quotation it came from."""
    code = o.get("currency")
    try:
        total, subtotal, charges_total = (money.from_bson(o[k]) for k in ("total", "subtotal", "charges_total"))
        lines = [(ln["quantity"], money.from_bson(ln["unit_price"]), money.from_bson(ln["line_total"])) for ln in o["lines"]]
        charges = [money.from_bson(c["amount"]) for c in o.get("charges") or []]
        money.currency(code)
    except (KeyError, TypeError, ValueError):
        issue("the order's amounts or currency are incomplete, so no payment schedule can be calculated.")
        return None
    if None in (total, subtotal, charges_total) or any(None in ln for ln in lines) or None in charges:
        issue("an order amount is missing, so no payment schedule can be calculated.")
        return None
    for i, (qty, price, line_total) in enumerate(lines, start=1):
        if money.line_total(qty, price, code) != line_total:
            issue(f"line {i}: {qty} x {price} does not equal its line total {line_total}.")
    if money.totals([lt for *_, lt in lines], charges, code) != {"subtotal": subtotal, "charges_total": charges_total, "total": total}:
        issue("the lines and charges do not add up to the order's subtotal, charges total and total.")
    if quotation is None:
        issue("the quotation this order came from was not found, so its total cannot be confirmed.")
    else:
        published = quotation.get("published") or {}
        if quotation.get("status") != "accepted" or published.get("revision") != o.get("quotation_revision"):
            issue("the quotation is not accepted at the revision the order was created from.")
        elif money.from_bson((published.get("content") or {}).get("total")) != total:
            issue("the order total differs from the accepted quotation's total.")
    if total <= 0:
        issue("the order total is not a positive amount.")
    return total


def plan_legacy_order(o: dict[str, Any], rfq: dict[str, Any] | None, quotation: dict[str, Any] | None = None, *,
                      policy: str = PAYMENT_POLICY) -> OrderPlan:
    plan = OrderPlan(o["_id"], o.get("reference", "?"), o.get("version", 0), fingerprint(o))
    issue, note = plan.issues.append, plan.notes.append

    # ---- approvals: exactly the five legacy steps, in order, approved ones first.
    approvals = o.get("approvals")
    if not isinstance(approvals, list):
        issue("approvals are not a legacy list; nothing to convert.")
        return plan
    names = [a.get("step") if isinstance(a, dict) else None for a in approvals]
    if names != list(LEGACY_STEPS):
        issue(f"approval steps {names} are not the five legacy steps in their fixed order.")
        return plan
    statuses = [a.get("status") for a in approvals]
    if any(s not in ("approved", "pending") for s in statuses):
        issue(f"approval statuses {statuses} include values other than approved/pending; their meaning is unknown.")
        return plan
    given = 0
    while given < len(statuses) and statuses[given] == "approved":
        given += 1
    if "approved" in statuses[given:]:
        issue("a later approval step is approved while an earlier one is pending; the current sequence cannot represent that.")
    new_approvals: dict[str, Any] = {}
    created_at = _utc(o.get("created_at"))
    previous = created_at
    actors: list[ObjectId] = []
    for legacy, step in LEGACY_STEPS.items():
        a = approvals[names.index(legacy)]
        if a["status"] == "pending":
            if a.get("actor_id") is not None or a.get("at") is not None:
                issue(f"{legacy} is pending but has an actor or a time.")
            new_approvals[step] = None
            continue
        at = _utc(a.get("at"))
        if not isinstance(a.get("actor_id"), ObjectId) or at is None:
            issue(f"{legacy} is approved without a person or a time.")
            continue
        if previous is not None and at < previous:
            issue(f"{legacy} was approved at {at.isoformat()}, before the order was created or the previous step.")
        previous = at
        actors.append(a["actor_id"])
        note_text = a.get("note")
        if note_text is not None and not isinstance(note_text, str):
            issue(f"{legacy} has a note that is not text.")
        new_approvals[step] = {"by": a["actor_id"], "at": at, "note": note_text}
    if len(set(actors)) != len(actors):
        issue("the same person gave two approval steps; that breaks segregation of duties and must be reviewed by hand.")
    if given == len(LEGACY_STEPS):
        issue("every step is approved; the legacy record does not say whether the order then moved on (approved, in fulfilment).")

    # ---- status: only the generic legacy value, and only together with the approvals above.
    if o.get("status") != LEGACY_STATUS:
        issue(f"status {o.get('status')!r} is not the legacy {LEGACY_STATUS!r}; no safe mapping.")
    if o.get("approved_at") is not None or o.get("cancelled_reason") is not None:
        issue("approved_at or cancelled_reason is set; the order may have left the approval stage.")
    new_status = APPROVAL_STEPS[min(given, len(APPROVAL_STEPS) - 1)][1].value

    # ---- destination: split, and confirmed against the RFQ the order came from.
    dest = o.get("destination") if isinstance(o.get("destination"), dict) else {}
    country, location = dest.get("country"), dest.get("location")
    if "destination_country" in o:
        country = o["destination_country"]
    elif country not in MARKETS:
        issue(f"destination country {country!r} is not one of the markets {MARKETS}.")
    if rfq is None:
        issue("the RFQ this order came from was not found, so the destination cannot be confirmed.")
    else:
        if rfq.get("destination_country") != country:
            issue(f"destination {country!r} differs from the RFQ's {rfq.get('destination_country')!r}.")
        if location is not None and rfq.get("delivery_location") not in (None, location):
            issue(f"delivery location {location!r} differs from the RFQ's {rfq.get('delivery_location')!r}.")

    # ---- history: only the creation entry may carry the legacy status.
    history = list(o.get("history") or [])
    new_history = []
    first_approval = next((v["at"] for v in new_approvals.values() if v), None)
    for i, h in enumerate(history):
        status = h.get("status")
        if status in ORDER_STATUSES:
            new_history.append(h)
            continue
        at = _utc(h.get("at"))
        if status == LEGACY_STATUS and i == 0 and at is not None and at == created_at and (first_approval is None or at <= first_approval):
            new_history.append({**h, "status": OrderStatus.PENDING_SALES.value, "legacy_status": LEGACY_STATUS})
        else:
            issue(f"history entry {i} has status {status!r} that cannot be mapped without guessing.")
    if len(history) == 1 and given:
        note(f"The record has no history entries for the {given} approval(s) given; none are added. "
             "The approvals themselves keep their original person, time and note.")

    # ---- payment terms: the business's standard policy, from the confirmed total only.
    total = _confirmed_total(o, quotation, issue)

    if plan.issues:
        return plan

    def change(name: str, value: Any) -> None:
        plan.original[name] = o.get(name)
        plan.changes[name] = value

    change("status", new_status)
    change("approvals", new_approvals)
    change("history", new_history)
    if "destination_country" not in o:
        change("destination_country", country)
    if "delivery_location" not in o:
        change("delivery_location", location)
    rule = PAYMENT_POLICIES[policy]
    schedule = build_payment_schedule(total, o["currency"], policy, now=datetime.now(UTC), set_by=None, source=MIGRATION_ID)
    change("payment_terms", rule["terms"])
    change("payment_schedule", schedule)
    change("prepayment_required", schedule["advance_amount"])
    note(f"Payment terms change from {o.get('payment_terms')!r} to the standard policy {rule['terms']!r}: advance "
         f"{money.from_bson(schedule['advance_amount'])} + balance {money.from_bson(schedule['balance_amount'])} = total {total} "
         f"{o['currency']}. Finance still gives the finance review; dispatch needs the advance verified; the balance stays "
         "outstanding until it is paid and verified after delivery.")
    if LEGACY_PAYMENT_FLAG in o:
        plan.original[LEGACY_PAYMENT_FLAG] = o[LEGACY_PAYMENT_FLAG]
        plan.removals.append(LEGACY_PAYMENT_FLAG)
        note(f"{LEGACY_PAYMENT_FLAG}={o[LEGACY_PAYMENT_FLAG]!r} is removed from the live record (no code reads it, and it "
             "contradicts the 70% advance); its value is kept in migration.original, the backup and the audit record.")
    if "allocation_lock" not in o:
        change("allocation_lock", None)
    if "closed_at" not in o:
        change("closed_at", None)
    kept = sorted(k for k in ("destination", "approved_at", "cancelled_reason") if k in o)
    if any("proposed_batch_number" in line for line in o.get("lines", [])):
        kept.append("lines[].proposed_batch_number")
    if kept:
        note(f"Legacy fields left in place, unchanged: {', '.join(kept)}.")
    # The fingerprint covers the record AND the transformation, so an approval given for one reviewed proposal cannot
    # apply a different one (the schedule's set_at/set_by are filled in when applied, so they are left out).
    stable = {**plan.changes, "payment_schedule": {k: v for k, v in schedule.items() if k not in ("set_at", "set_by")}}
    plan.fingerprint = fingerprint({"record": o, "changes": stable, "removals": plan.removals})
    return plan


def proposed_document(o: dict[str, Any], plan: OrderPlan, *, actor_id: ObjectId | None, reason: str | None, backup: str | None,
                      now: datetime) -> dict[str, Any]:
    doc = {k: v for k, v in {**o, **plan.changes}.items() if k not in plan.removals}
    doc.update(version=o["version"] + 1, updated_at=now)
    if "payment_schedule" in plan.changes:
        doc["payment_schedule"] = {**plan.changes["payment_schedule"], "set_at": now, "set_by": actor_id}
    doc["migration"] = {"id": MIGRATION_ID, "at": now, "by": actor_id, "reason": reason, "backup": backup,
                        "original": {k: v for k, v in plan.original.items() if k != "history"}
                        | {"history_statuses": [h.get("status") for h in o.get("history", [])]},
                        "payment_terms_change": _terms_change(o, plan)}
    return doc


def _terms_change(o: dict[str, Any], plan: OrderPlan) -> dict[str, Any] | None:
    """What the payment terms were, what they became and why: kept on the order and in the audit record."""
    if "payment_schedule" not in plan.changes:
        return None
    sched = plan.changes["payment_schedule"]
    return {"from": o.get("payment_terms"), "to": plan.changes["payment_terms"], "policy": sched["policy"],
            "advance_percent": sched["advance_percent"], "balance_percent": sched["balance_percent"],
            "advance_amount": sched["advance_amount"], "balance_amount": sched["balance_amount"], "basis_total": sched["basis_total"],
            "legacy_flag": {LEGACY_PAYMENT_FLAG: o[LEGACY_PAYMENT_FLAG]} if LEGACY_PAYMENT_FLAG in o else None,
            "note": "Changed to the business's standard 70/30 payment policy during the legacy order migration."}


async def validate(db: AsyncDatabase, doc: dict[str, Any]) -> bool:
    """Check a document against the live orders schema without writing anything."""
    return bool([d async for d in await db.aggregate([{"$documents": [doc]}, {"$match": {"$jsonSchema": SCHEMAS["orders"]}}])])


def write_backup(o: dict[str, Any], label: str, now: datetime, suffix: str = "original") -> Path:
    BACKUP_DIR.mkdir(exist_ok=True)
    path = BACKUP_DIR / f"{now:%Y%m%dT%H%M%SZ}-{label}.{suffix}.json"
    path.write_text(json_util.dumps(o, indent=1, json_options=JSON), encoding="utf-8")
    return path


async def apply(db: AsyncDatabase, o: dict[str, Any], plan: OrderPlan, actor: dict[str, Any], reason: str, now: datetime) -> dict[str, Any]:
    """Apply a reviewed plan. Refuses if the record changed since it was planned; undoes the change if the audit fails."""
    if not plan.safe:
        raise RuntimeError(f"{plan.reference}: not migrated: " + "; ".join(plan.issues))
    backup = write_backup(o, plan.reference, now)
    doc = proposed_document(o, plan, actor_id=actor["_id"], reason=reason, backup=backup.name, now=now)
    if not await validate(db, doc):
        raise RuntimeError(f"{plan.reference}: the converted record does not pass the orders schema; nothing changed.")
    updates = {k: v for k, v in doc.items() if k != "_id" and o.get(k, object()) != v}
    update: dict[str, Any] = {"$set": {**updates, "version": o["version"] + 1}}
    if plan.removals:
        update["$unset"] = {k: "" for k in plan.removals}
    updated = await db.orders.find_one_and_update(
        {"_id": o["_id"], "version": o["version"], "approvals": {"$type": "array"}}, update, return_document=ReturnDocument.AFTER)
    if updated is None:
        raise RuntimeError(f"{plan.reference}: the order changed since it was read; nothing changed. Run the dry run again.")
    try:
        await audit.record(
            db, "order.migrated", actor=actor, target_type="order", target_id=o["_id"], reason=reason,
            before=audit.jsonable({k: o.get(k) for k in [*plan.changes, *plan.removals]} | {"version": o["version"]}),
            after=audit.jsonable({k: updated.get(k) for k in [*plan.changes, *plan.removals]} | {"version": updated["version"]}),
            migration=MIGRATION_ID, reference=plan.reference, backup_file=backup.name, via="cli",
            fields_changed=sorted(plan.changes), fields_removed=plan.removals, notes=plan.notes,
            payment_terms_change=audit.jsonable(doc["migration"]["payment_terms_change"]),
        )
    except audit.AuditWriteError:
        # The original does not pass the current schema, so it is restored without validation, exactly as it was.
        await db.orders.replace_one({"_id": o["_id"], "version": updated["version"]}, o, bypass_document_validation=True)
        raise
    return updated
