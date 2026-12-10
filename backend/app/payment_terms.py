"""Structured payment terms (P5-A).

A quotation carries a payment plan: how its total splits into an advance, verified before dispatch, and a balance,
paid after successful delivery. The plan is structured data. The payment terms text the buyer reads is generated from
it, never the other way round, and nothing reads the text back.

When a sales order is created from the accepted quotation it copies the plan into its own ``payment_schedule``,
recalculated from the order total (which is the quotation total) and checked to match the plan to the cent. Nothing in
the application changes an order's schedule afterwards: finance reviews against it and cannot set another figure, and
there is no amendment path yet (an audited, approved amendment workflow is a backlog item).

Bases:
  percent  a whole-number split, either a named policy (``standard_70_30``) or a custom percentage. The advance is the
           total x percent, rounded half up to the currency; the balance is the remainder, so advance + balance always
           equals the total exactly.
  fixed    a fixed advance amount agreed commercially (custom policy only); the balance is the remainder. The advance
           must lie between 0 and the total.

Legacy policy (documented in docs/ADMIN_GUIDE.md and docs/DEVELOPMENT_PROGRESS_REPORT.md): an order without a
``payment_schedule`` (created before P5, or made from a quotation sent before P5, which has no plan) keeps the pre-P5
rule. Finance sets the verified amount required before dispatch at the finance review, between 0 and the order total.
Its free-text payment terms are shown as they were and never interpreted.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any

from bson import ObjectId

from . import money
from .domain import CUSTOM_PAYMENT_POLICY, PAYMENT_POLICIES

ADVANCE_DUE = "before_dispatch"
BALANCE_DUE = "after_delivery"
DESCRIPTION_MAX = 120
# Order schedule fields that must equal the quotation's plan when the order is created.
_CONTRACT_FIELDS = ("policy", "basis", "currency", "advance_percent", "balance_percent", "advance_amount", "balance_amount",
                    "basis_total", "advance_due", "balance_due")
_MONEY_FIELDS = ("advance_amount", "balance_amount", "basis_total")


class PlanMismatch(ValueError):
    """The quotation's payment plan does not reconcile with the order total."""


def default_inputs(policy: str) -> dict[str, Any]:
    return {"policy": policy, "basis": "percent", "advance_percent": None, "advance_amount": None,
            "advance_description": None, "balance_description": None}


def inputs_from_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """What the preparer chose, read back from a stored plan (to recalculate it against a new total)."""
    fixed = plan["basis"] == "fixed"
    custom_percent = plan["policy"] == CUSTOM_PAYMENT_POLICY and not fixed
    return {"policy": plan["policy"], "basis": plan["basis"],
            "advance_percent": plan["advance_percent"] if custom_percent else None,
            "advance_amount": money.from_bson(plan["advance_amount"]) if fixed else None,
            "advance_description": plan.get("advance_description"), "balance_description": plan.get("balance_description")}


def _amount_text(amount: Decimal, code: str) -> str:
    return f"{code} {money.round_money(amount, code):,}"


def terms_text(plan: dict[str, Any]) -> str:
    """The buyer-facing wording of a plan, for example
    "70% advance payment before dispatch; 30% balance payment after successful delivery."."""
    code = plan["currency"]
    if plan["basis"] == "percent":
        advance = f"{plan['advance_percent']}% advance payment before dispatch"
        balance = f"{plan['balance_percent']}% balance payment after successful delivery"
    else:
        advance = f"Advance payment of {_amount_text(money.from_bson(plan['advance_amount']), code)} before dispatch"
        balance = f"balance payment of {_amount_text(money.from_bson(plan['balance_amount']), code)} after successful delivery"
    if plan.get("advance_description"):
        advance += f" ({plan['advance_description']})"
    if plan.get("balance_description"):
        balance += f" ({plan['balance_description']})"
    return f"{advance}; {balance}."


def build(inputs: dict[str, Any], total: Decimal, code: str) -> dict[str, Any]:
    """The stored plan for a quotation total. ``total`` is the quotation's computed total (already in currency units)."""
    policy, basis = inputs["policy"], inputs["basis"]
    if policy in PAYMENT_POLICIES:
        basis, percent = "percent", int(PAYMENT_POLICIES[policy]["advance_percent"])  # type: ignore[call-overload]
    elif policy == CUSTOM_PAYMENT_POLICY:
        percent = inputs.get("advance_percent") if basis == "percent" else None
    else:
        raise ValueError(f"Unknown payment policy: {policy}")
    if basis == "percent":
        if percent is None or not 0 <= percent <= 100:
            raise ValueError("A percentage split needs an advance between 0 and 100 percent.")
        advance = money.round_money(total * Decimal(percent) / Decimal(100), code)
        advance_percent, balance_percent = percent, 100 - percent
    elif basis == "fixed":
        if inputs.get("advance_amount") is None:
            raise ValueError("A fixed split needs an advance amount.")
        advance = money.round_money(inputs["advance_amount"], code)
        advance_percent = balance_percent = None
    else:
        raise ValueError(f"Unknown payment basis: {basis}")
    plan = {
        "policy": policy, "basis": basis, "currency": code,
        "advance_percent": advance_percent, "balance_percent": balance_percent,
        "advance_amount": money.to_bson(advance), "balance_amount": money.to_bson(total - advance), "basis_total": money.to_bson(total),
        "advance_due": ADVANCE_DUE, "balance_due": BALANCE_DUE,
        "advance_description": inputs.get("advance_description"), "balance_description": inputs.get("balance_description"),
    }
    plan["terms"] = terms_text(plan)
    return plan


def problems(plan: dict[str, Any] | None, total: Decimal, code: str) -> dict[str, str]:
    """What stops a plan from being sent to the buyer (empty when it reconciles with the quotation total)."""
    if not plan:
        return {"payment_plan": "Choose the payment terms."}
    if plan.get("currency") != code:
        return {"payment_plan": "The payment terms are in another currency than the quotation. Save the quotation again."}
    advance, balance = money.from_bson(plan["advance_amount"]), money.from_bson(plan["balance_amount"])
    if advance < 0 or balance < 0:
        return {"payment_plan.advance_amount": "The advance cannot be more than the quotation total."}
    if money.from_bson(plan["basis_total"]) != total or advance + balance != total:
        return {"payment_plan": "The payment terms do not add up to the quotation total. Save the quotation again."}
    return {}


def _same(field: str, a: Any, b: Any) -> bool:
    return money.from_bson(a) == money.from_bson(b) if field in _MONEY_FIELDS else a == b


def order_schedule(plan: dict[str, Any], total: Decimal, code: str, *, now: datetime, set_by: ObjectId | None,
                   quotation_revision: int) -> dict[str, Any]:
    """The order's own contractual schedule, copied from the accepted quotation's plan. Raises PlanMismatch unless the
    plan, recalculated against the order total, is identical to what the buyer accepted and adds up to the total."""
    if problems(plan, total, code):
        raise PlanMismatch("The accepted payment terms do not reconcile with the order total.")
    again = build(inputs_from_plan(plan), total, code)
    for field in _CONTRACT_FIELDS:
        if not _same(field, again[field], plan[field]):
            raise PlanMismatch(f"The accepted payment terms do not reconcile with the order total ({field}).")
    return {
        **{field: plan[field] for field in _CONTRACT_FIELDS},
        "advance_description": plan.get("advance_description"), "balance_description": plan.get("balance_description"),
        "terms": plan["terms"], "set_at": now, "set_by": set_by, "source": "quotation", "quotation_revision": quotation_revision,
    }


def schedule_terms(schedule: dict[str, Any]) -> str:
    """The wording of an order's schedule (schedules written before P5 carry no text: use their policy's)."""
    return schedule.get("terms") or str(PAYMENT_POLICIES[schedule["policy"]]["terms"])


def advance_label(schedule: dict[str, Any]) -> str:
    return f"the {schedule['advance_percent']}% advance" if schedule.get("advance_percent") is not None else "the agreed advance"


def view(plan: dict[str, Any] | None, code: str) -> dict[str, Any] | None:
    if not plan:
        return None
    return {
        "policy": plan["policy"], "basis": plan["basis"], "currency": plan["currency"],
        "advance_percent": plan["advance_percent"], "balance_percent": plan["balance_percent"],
        "advance_amount": money.money_str(money.from_bson(plan["advance_amount"]), code),
        "balance_amount": money.money_str(money.from_bson(plan["balance_amount"]), code),
        "advance_due": plan["advance_due"], "balance_due": plan["balance_due"],
        "advance_description": plan.get("advance_description"), "balance_description": plan.get("balance_description"),
        "terms": plan["terms"],
    }
