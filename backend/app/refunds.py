"""P6: refunds of verified payments.

A refund is money paid back against one verified payment: never more than that payment still holds, never by one
person alone, and never by changing or deleting the payment. The payment keeps its amount, verification and history;
two counters on it track the refunds against it:

* ``refund_committed``: refunds requested, approved or paid (what is no longer available to refund);
* ``refunded``: refunds paid out (what no longer counts as received: verified totals are net of it).

Every step is an audited change of the *payment* (app/audited.py), guarded by the payment's own history entries for
that refund, so the eligible amount, the four-eyes rule and the order of the steps hold even when two people act at
once. The refund record itself (collection ``refunds``) follows durably (app/followups.py ``record.insert`` /
``record.transition``) and is what staff list and read.

Steps: requested (finance) → approved or rejected (another finance user) → paid (anyone in finance except the requester,
with the bank reference of the outgoing transfer). A requested refund can be cancelled. Nothing is ever deleted.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from bson import Decimal128, ObjectId
from pymongo.asynchronous.database import AsyncDatabase

from . import audit, audited, followups, money
from .errors import ApiError
from .rfqs import next_reference, staff_with
from .security.rbac import Permission

STATUSES = ("requested", "approved", "rejected", "cancelled", "paid")
FINAL = ("rejected", "cancelled", "paid")


def committed(p: dict[str, Any]) -> Decimal:
    return money.from_bson(p.get("refund_committed") or Decimal128("0"))


def refunded(p: dict[str, Any]) -> Decimal:
    return money.from_bson(p.get("refunded") or Decimal128("0"))


def eligible(p: dict[str, Any]) -> Decimal:
    """What can still be refunded against this payment (0 unless it is verified)."""
    if p["status"] != "verified":
        return Decimal(0)
    return max(money.from_bson(p["amount"]) - committed(p), Decimal(0))


def _steps(rid: ObjectId, *, has: dict[str, Any] | None = None, lacks: list[str]) -> list[dict[str, Any]]:
    """Payment-history guards for refund `rid`: one entry matching `has` exists, none with a status in `lacks`."""
    out: list[dict[str, Any]] = [{"history": {"$not": {"$elemMatch": {"refund_id": rid, "refund_status": {"$in": lacks}}}}}]
    if has is not None:
        out.append({"history": {"$elemMatch": {"refund_id": rid, **has}}})
    return out


def _entry(rid: ObjectId, status: str, note: str | None, actor: dict[str, Any], now: datetime) -> dict[str, Any]:
    return {"status": "verified", "note": note, "actor_id": actor["_id"], "at": now, "refund_id": rid, "refund_status": status}


async def request(db: AsyncDatabase, p: dict[str, Any], o: dict[str, Any], *, amount: Decimal, reason: str, actor: dict[str, Any],
                  req: Any) -> dict[str, Any]:
    if p["status"] != "verified":
        raise ApiError(409, "not_refundable", "Only a verified payment can be refunded. A payment awaiting verification is voided instead.")
    amount = money.round_money(amount, p["currency"])
    if amount <= 0:
        raise ApiError(422, "validation_error", "Enter an amount above zero.", fields={"amount": "Enter an amount above zero."})
    left = eligible(p)
    if amount > left:
        await audit.record(db, "payment.refund_refused", request=req, actor=actor, target_type="payment", target_id=p["_id"],
                           reason="above_eligible", amount=money.money_str(amount, p["currency"]), eligible=money.money_str(left, p["currency"]))
        raise ApiError(409, "refund_exceeds_eligible",
                       f"At most {money.money_str(left, p['currency'])} {p['currency']} can still be refunded against this payment.")
    now = datetime.now(UTC)
    rid = ObjectId()
    ref = await next_reference(db, "RF")
    doc = {
        "_id": rid, "reference": ref, "order_id": p["order_id"], "organization_id": p["organization_id"], "payment_id": p["_id"],
        "payment_reference": p["reference"], "amount": money.to_bson(amount), "currency": p["currency"], "reason": reason,
        "status": "requested", "requested_by": actor["_id"], "requested_at": now, "decided_by": None, "decided_at": None,
        "decision_note": None, "paid": None, "cancelled": None,
        "history": [{"status": "requested", "note": reason, "actor_id": actor["_id"], "at": now}],
        "version": 1, "created_at": now, "updated_at": now,
    }
    ev_pay = audit.build_event("payment.refund_requested", request=req, actor=actor, target_type="payment", target_id=p["_id"],
                               refund=ref, amount=money.money_str(amount, p["currency"]), currency=p["currency"], reason=reason,
                               order=o["reference"])
    ev_refund = audit.build_event("refund.requested", request=req, actor=actor, target_type="refund", target_id=rid, payment=p["reference"],
                                  amount=money.money_str(amount, p["currency"]), order=o["reference"], reason=reason)
    after = [followups.spec("record.insert", collection="refunds", document=doc, event=ev_refund)]
    after += followups.staff_notice(await staff_with(db, Permission.PAYMENTS_REFUND), exclude=actor["_id"], kind="refund.requested",
                                    level="action", title=f"Refund {ref} to approve",
                                    body=f"{o['reference']} · {money.money_str(amount, p['currency'])} {p['currency']} against {p['reference']}",
                                    link=f"/admin/payments/{p['_id']}")
    updated = await audited.apply(
        db, "payments",
        query={"_id": p["_id"], "status": "verified",
               "$expr": {"$lte": [{"$add": [{"$ifNull": ["$refund_committed", Decimal128("0")]}, money.to_bson(amount)]}, "$amount"]}},
        update={"$set": {"status": "verified", "updated_at": now}, "$inc": {"refund_committed": money.to_bson(amount)},
                "$push": {"history": _entry(rid, "requested", reason, actor, now)}},
        event=ev_pay, follow_ups=after)
    if updated is None:
        raise ApiError(409, "refund_exceeds_eligible", "This payment changed while you were requesting the refund (another refund may have "
                                                       "been requested). Reload it and check what can still be refunded.")
    return doc


async def _transition(db: AsyncDatabase, r: dict[str, Any], *, to: str, expect: list[str], guard: list[dict[str, Any]],
                      inc: dict[str, Any] | None, note: str | None, actor: dict[str, Any], req: Any, set_refund: dict[str, Any],
                      notices: list[dict[str, Any]] | None = None, **meta: Any) -> None:
    now = datetime.now(UTC)
    amount = money.money_str(money.from_bson(r["amount"]), r["currency"])
    ev_pay = audit.build_event(f"payment.refund_{to}", request=req, actor=actor, target_type="payment", target_id=r["payment_id"],
                               refund=r["reference"], amount=amount, currency=r["currency"], note=note, **meta)
    ev_refund = audit.build_event(f"refund.{to}", request=req, actor=actor, target_type="refund", target_id=r["_id"],
                                  before={"status": r["status"]}, after={"status": to}, payment=r["payment_reference"], amount=amount,
                                  reason=note, **meta)
    after = [followups.spec("record.transition", collection="refunds", id=r["_id"], expect=expect, to=to, history_field="history",
                            set={**set_refund}, entry={"status": to, "note": note, "actor_id": actor["_id"], "at": now, "audit_id": ev_refund["_id"]},
                            event=ev_refund), *(notices or [])]
    update: dict[str, Any] = {"$set": {"status": "verified", "updated_at": now}, "$push": {"history": _entry(r["_id"], to, note, actor, now)}}
    if inc:
        update["$inc"] = inc
    done = await audited.apply(db, "payments", query={"_id": r["payment_id"], "status": "verified", "$and": guard}, update=update,
                               event=ev_pay, follow_ups=after)
    if done is None:
        raise ApiError(409, "invalid_transition", "This refund has already moved on, or you may not take this step. Reload it.")


def _four_eyes(r: dict[str, Any], actor: dict[str, Any], what: str) -> None:
    if r["requested_by"] == actor["_id"]:
        raise ApiError(403, "four_eyes", f"You requested this refund, so another finance user has to {what} it.")


async def decide(db: AsyncDatabase, r: dict[str, Any], *, approve: bool, note: str, actor: dict[str, Any], req: Any) -> None:
    if r["requested_by"] == actor["_id"]:
        await audit.record(db, "refund.decision_refused", request=req, actor=actor, target_type="refund", target_id=r["_id"], reason="four_eyes")
    _four_eyes(r, actor, "decide")
    if r["status"] != "requested":
        raise ApiError(409, "invalid_transition", "This refund has already been decided.")
    others = {"refund_status": "requested", "actor_id": {"$ne": actor["_id"]}}
    guard = _steps(r["_id"], has=others, lacks=["approved", *FINAL])
    now = datetime.now(UTC)
    if approve:
        await _transition(db, r, to="approved", expect=["requested"], guard=guard, inc=None, note=note, actor=actor, req=req,
                          set_refund={"decided_by": actor["_id"], "decided_at": now, "decision_note": note})
    else:
        await _transition(db, r, to="rejected", expect=["requested"], guard=guard, inc={"refund_committed": Decimal128(-money.from_bson(r["amount"]))},
                          note=note, actor=actor, req=req, set_refund={"decided_by": actor["_id"], "decided_at": now, "decision_note": note})


async def cancel(db: AsyncDatabase, r: dict[str, Any], *, reason: str, actor: dict[str, Any], req: Any) -> None:
    if r["status"] != "requested":
        raise ApiError(409, "invalid_transition", "Only a refund that is still awaiting approval can be cancelled.")
    now = datetime.now(UTC)
    await _transition(db, r, to="cancelled", expect=["requested"], guard=_steps(r["_id"], has={"refund_status": "requested"},
                                                                                   lacks=["approved", *FINAL]),
                      inc={"refund_committed": Decimal128(-money.from_bson(r["amount"]))}, note=reason, actor=actor, req=req,
                      set_refund={"cancelled": {"by": actor["_id"], "at": now, "reason": reason}})


async def mark_paid(db: AsyncDatabase, r: dict[str, Any], *, bank_reference: str, paid_on: date, note: str | None,
                    actor: dict[str, Any], req: Any) -> None:
    """Record that the approved refund left the bank. Never by the person who requested it."""
    if r["requested_by"] == actor["_id"]:
        await audit.record(db, "refund.paid_refused", request=req, actor=actor, target_type="refund", target_id=r["_id"], reason="four_eyes")
    _four_eyes(r, actor, "record as paid")
    if r["status"] != "approved":
        raise ApiError(409, "invalid_transition", "Only an approved refund can be recorded as paid.")
    now = datetime.now(UTC)
    amount = money.money_str(money.from_bson(r["amount"]), r["currency"])
    notices = followups.org_notice(r["organization_id"], kind="refund.paid", title=f"Refund {r['reference']} sent",
                                   body=f"We have sent a refund of {amount} {r['currency']} for payment {r['payment_reference']} "
                                        f"(bank reference {bank_reference}).", link=f"/portal/orders/{r['order_id']}")
    await _transition(db, r, to="paid", expect=["approved"],
                      guard=_steps(r["_id"], has={"refund_status": "approved"}, lacks=list(FINAL)) +
                      [{"history": {"$not": {"$elemMatch": {"refund_id": r["_id"], "refund_status": "requested", "actor_id": actor["_id"]}}}}],
                      inc={"refunded": money.to_bson(money.from_bson(r["amount"]))}, note=note, actor=actor, req=req,
                      set_refund={"paid": {"by": actor["_id"], "at": now, "bank_reference": bank_reference,
                                           "paid_on": datetime.combine(paid_on, datetime.min.time(), tzinfo=UTC), "note": note}},
                      notices=notices, bank_reference=bank_reference)


def view(r: dict[str, Any], names: dict[ObjectId, str] | None = None) -> dict[str, Any]:
    names = names or {}

    def iso(v: datetime | None) -> str | None:
        return v.isoformat() if v else None

    paid = r.get("paid") or None
    return {
        "id": str(r["_id"]), "reference": r["reference"], "order_id": str(r["order_id"]), "payment_id": str(r["payment_id"]),
        "payment_reference": r["payment_reference"], "amount": money.money_str(money.from_bson(r["amount"]), r["currency"]),
        "currency": r["currency"], "reason": r["reason"], "status": r["status"], "requested_by": names.get(r["requested_by"]),
        "requested_by_id": str(r["requested_by"]), "requested_at": iso(r["requested_at"]), "decided_by": names.get(r.get("decided_by")),
        "decided_at": iso(r.get("decided_at")), "decision_note": r.get("decision_note"), "version": r["version"],
        "paid": {"by": names.get(paid["by"]), "at": iso(paid["at"]), "bank_reference": paid["bank_reference"],
                 "paid_on": paid["paid_on"].date().isoformat(), "note": paid.get("note")} if paid else None,
        "history": [{"status": h["status"], "note": h.get("note"), "actor": names.get(h.get("actor_id")), "at": iso(h["at"])}
                    for h in r.get("history", [])],
    }
