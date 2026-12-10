"""P5-D: one bank transfer verifies one payment; matching transaction references are flagged for the verifier."""

import asyncio
from datetime import date

import pytest
from bson import ObjectId

from app import bank_refs
from app.deps import Auth
from app.errors import ApiError
from app.models import PaymentVerifyIn
from app.routers import admin_orders
from app.security.rbac import permissions_for

from .test_orders import approve_all, create_order, flow, pay, payment_body  # noqa: F401  (fixture)
from .test_portal import approved_buyer, catalogue  # noqa: F401  (fixture)
from .test_rfqs import setup  # noqa: F401  (fixture)


def _report(s, oid, amount, ref):
    r = pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body(amount=amount, transaction_reference=ref))
    assert r.status_code == 201, r.text
    return r.json()["payment"]["id"]


def _verify(s, pid, bank_reference):
    return s["finance"].post(f"/api/admin/payments/{pid}/verify",
                             json={"bank_reference": bank_reference, "received_on": date.today().isoformat()})


@pytest.mark.parametrize("a, b", [("FT 24-001/A", "ft24001a"), ("ＦＴ２４００１Ａ", "FT24001A"), ("STMT.77:9#1", "stmt 77 9 1")])
def test_reference_keys_ignore_case_spacing_separators_and_width(a, b):
    assert bank_refs.key(a) == bank_refs.key(b)


def test_keys_never_guess_at_letters_or_digits():
    assert bank_refs.key("FT0O1") != bank_refs.key("FT001")
    assert bank_refs.key(" -/ ") is None and bank_refs.key(None) is None


def test_a_verified_bank_reference_cannot_verify_another_payment(flow, h):  # noqa: F811
    s = flow
    oid = approve_all(s, create_order(s))["id"]
    first, second = _report(s, oid, "100.00", "TT-ONE"), _report(s, oid, "100.00", "TT-TWO")
    assert _verify(s, first, "FT 24-001/A").status_code == 200
    r = _verify(s, second, "ft24001a")  # the same transfer, typed differently
    assert r.status_code == 409 and r.json()["error"]["code"] == "duplicate_bank_transfer", r.text
    assert h.find_one("payments", {"_id": ObjectId(second)})["status"] == "pending_verification"
    refused = h.find_one("audit_logs", {"action": "payment.verify_refused", "target.id": ObjectId(second)})
    assert refused and refused.get("reason") == "duplicate_bank_reference"
    # A different transfer verifies it normally.
    assert _verify(s, second, "FT 24-002").status_code == 200


def test_a_legacy_verified_payment_without_a_key_still_blocks(flow, h):  # noqa: F811
    s = flow
    oid = approve_all(s, create_order(s))["id"]
    first, second = _report(s, oid, "100.00", "TT-ONE"), _report(s, oid, "100.00", "TT-TWO")
    assert _verify(s, first, "LEGACY-REF-9").status_code == 200
    h.update("payments", {"_id": ObjectId(first)}, {"$unset": {"verification.bank_reference_key": "", "transaction_reference_key": ""}})
    r = _verify(s, second, "legacy ref 9")
    assert r.status_code == 409 and r.json()["error"]["code"] == "duplicate_bank_transfer"


def test_racing_verifications_with_one_bank_reference_verify_exactly_one(flow, h):  # noqa: F811
    s = flow
    oid = approve_all(s, create_order(s))["id"]
    pids = [_report(s, oid, "50.00", f"TT-RACE-{i}") for i in range(3)]
    user = h.find_one("users", {"role": "finance_admin"})
    auth = Auth(user=user, session={}, permissions=permissions_for("finance_admin"))
    settings = h.client.app.state.settings

    async def attempt(pid, ref):
        try:
            await admin_orders.verify_payment(pid, PaymentVerifyIn(bank_reference=ref, received_on=date.today()), None, h.db, settings, auth)
            return "ok"
        except ApiError as exc:
            return exc.code

    async def race():
        return await asyncio.gather(*(attempt(pid, ref) for pid, ref in zip(pids, ["RACE 1", "race-1", "Race/1"], strict=True)))

    outcomes = h.run(race)
    assert outcomes.count("ok") == 1, outcomes
    assert set(outcomes) - {"ok"} == {"duplicate_bank_transfer"}, outcomes
    assert h.count("payments", {"order_id": ObjectId(oid), "status": "verified"}) == 1


def test_matching_transaction_references_are_flagged_not_blocked(flow, h):  # noqa: F811
    s = flow
    oid = approve_all(s, create_order(s))["id"]
    first = _report(s, oid, "100.00", "INV 2026/77")
    second = _report(s, oid, "100.00", "inv-2026-77")
    view = s["finance"].get(f"/api/admin/payments/{second}").json()["payment"]
    [warning] = view["duplicate_warnings"]
    assert warning["payment_id"] == first and warning["same_order"] is True and warning["kind"] == "same_transaction_reference"
    assert h.find_one("payments", {"_id": ObjectId(second)})["transaction_reference_key"] == "INV202677"
    assert _verify(s, second, "STMT-2").status_code == 200  # a warning only: a different bank transfer verifies it
