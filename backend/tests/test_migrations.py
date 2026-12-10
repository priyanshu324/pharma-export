"""The legacy order format migration: safe mapping only, nothing invented, backed up, audited, workflow intact."""

import copy
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from bson import ObjectId

from app import migrations as m
from app import money
from app.orders import build_payment_schedule, summarize_payments

from .conftest import PDF
from .test_orders import create_order, flow, pay, payment_body  # noqa: F401  (fixture)
from .test_portal import approved_buyer, catalogue  # noqa: F401  (fixture)
from .test_rfqs import setup  # noqa: F401  (fixture)


@pytest.fixture(autouse=True)
def backups(tmp_path, monkeypatch):
    monkeypatch.setattr(m, "BACKUP_DIR", tmp_path)
    return tmp_path


def make_legacy(h, oid: str) -> dict:
    """Rewrite a current order (sales and compliance approved) into the shape SO-2026-00001 was stored in."""
    o = h.find_one("orders", {"_id": ObjectId(oid)})
    ap = o["approvals"]
    # SO-2026-00001 was stored before structured payment schedules existed (P5-A), so the legacy shape has none.
    legacy = {k: v for k, v in o.items() if k not in ("destination_country", "delivery_location", "prepayment_required", "allocation_lock", "closed_at",
                                                      "payment_schedule")}
    legacy.update(
        status="pending_approval",
        destination={"country": o["destination_country"], "location": o.get("delivery_location")},
        payment_required_before_dispatch=False, approved_at=None, cancelled_reason=None,
        history=[{**o["history"][0], "status": "pending_approval"}],
        approvals=[
            {"step": "sales_review", "status": "approved", "actor_id": ap["sales"]["by"], "note": ap["sales"]["note"], "at": ap["sales"]["at"]},
            {"step": "compliance_review", "status": "approved", "actor_id": ap["compliance"]["by"], "note": "Buyer licence valid.", "at": ap["compliance"]["at"]},
            *({"step": s, "status": "pending", "actor_id": None, "note": None, "at": None}
              for s in ("inventory_confirmation", "finance_review", "final_approval")),
        ],
    )
    h.run(h.db.orders.replace_one, {"_id": o["_id"]}, legacy, bypass_document_validation=True)
    return h.find_one("orders", {"_id": o["_id"]})


@pytest.fixture
def legacy(flow, h):  # noqa: F811
    s = flow
    oid = create_order(s)["id"]
    assert s["sales"].post(f"/api/admin/orders/{oid}/review/sales", json={"decision": "approve"}).status_code == 200
    assert s["comp"].post(f"/api/admin/orders/{oid}/review/compliance", json={"decision": "approve", "note": "Buyer licence valid."}).status_code == 200
    return s, make_legacy(h, oid)


def quotation_of(h, o):
    return h.find_one("quotations", {"_id": o["quotation_id"]})


def plan_for(h, o, quotation=None):
    return m.plan_legacy_order(o, h.find_one("rfqs", {"_id": o["rfq_id"]}), quotation or quotation_of(h, o))


def test_payment_schedule_splits_the_confirmed_total_70_30():
    now = datetime.now(UTC)
    for total, advance, balance in (("3644.12", "2550.88", "1093.24"),  # SO-2026-00001: 2550.884 rounds down
                                    ("373.46", "261.42", "112.04"), ("0.05", "0.04", "0.01"), ("100.00", "70.00", "30.00")):
        s = build_payment_schedule(Decimal(total), "USD", "standard_70_30", now=now, set_by=None, source="test")
        assert (money.from_bson(s["advance_amount"]), money.from_bson(s["balance_amount"])) == (Decimal(advance), Decimal(balance))
        assert money.from_bson(s["advance_amount"]) + money.from_bson(s["balance_amount"]) == Decimal(total)
        assert (s["advance_percent"], s["balance_percent"], s["advance_due"], s["balance_due"]) == (70, 30, "before_dispatch", "after_delivery")
    for bad in (None, Decimal(0), Decimal("-1")):  # never a schedule without a real total
        with pytest.raises(ValueError):
            build_payment_schedule(bad, "USD", "standard_70_30", now=now, set_by=None, source="test")


def test_only_verified_money_meets_the_advance():
    order = {"currency": "USD", "total": money.to_bson(Decimal("373.46")), "status": "in_fulfilment", "prepayment_required": None,
             "payment_schedule": build_payment_schedule(Decimal("373.46"), "USD", "standard_70_30", now=datetime.now(UTC), set_by=None, source="t")}
    assert summarize_payments(order, Decimal(0), Decimal("373.46"))["prepayment_met"] is False  # reported in full, none verified
    assert summarize_payments(order, Decimal("261.41"), Decimal("0.01"))["prepayment_met"] is False
    s = summarize_payments(order, Decimal("261.42"), Decimal(0))
    assert s["prepayment_met"] is True and s["schedule"]["advance_outstanding"] == "0.00"
    assert (s["schedule"]["balance_outstanding"], s["schedule"]["balance_status"]) == ("112.04", "not_yet_due")
    # A lower figure from finance never lowers the advance; a higher one raises it.
    assert summarize_payments({**order, "prepayment_required": money.to_bson(Decimal("10"))}, Decimal("100"), Decimal(0))["prepayment_met"] is False
    assert summarize_payments({**order, "prepayment_required": money.to_bson(Decimal("300"))}, Decimal("261.42"), Decimal(0))["prepayment_met"] is False
    delivered = {**order, "status": "delivered"}
    assert summarize_payments(delivered, Decimal("261.42"), Decimal(0))["schedule"]["balance_status"] == "due"
    assert summarize_payments(delivered, Decimal("373.46"), Decimal(0))["schedule"]["balance_status"] == "paid"


def test_legacy_order_maps_from_its_own_approvals_without_inventing_anything(legacy, h):
    _, o = legacy
    plan = plan_for(h, o)
    assert plan.safe, plan.issues
    assert plan.changes["status"] == "pending_inventory_confirmation"
    assert plan.changes["approvals"]["sales"]["by"] == o["approvals"][0]["actor_id"]
    assert plan.changes["approvals"]["compliance"]["note"] == "Buyer licence valid."
    assert [plan.changes["approvals"][k] for k in ("inventory", "finance", "final")] == [None, None, None]
    # One history entry before, one after: relabelled with the original kept, no approval events added.
    assert plan.changes["history"] == [{**o["history"][0], "status": "pending_sales_review", "legacy_status": "pending_approval"}]
    assert "destination" not in plan.changes


def test_legacy_order_moves_to_the_standard_70_30_terms_from_its_confirmed_total(legacy, h):
    _, o = legacy
    plan = plan_for(h, o)
    sched = plan.changes["payment_schedule"]
    assert money.from_bson(sched["basis_total"]) == money.from_bson(o["total"]) == Decimal("373.46")
    assert (money.from_bson(sched["advance_amount"]), money.from_bson(sched["balance_amount"])) == (Decimal("261.42"), Decimal("112.04"))
    assert plan.changes["prepayment_required"] == sched["advance_amount"]
    assert plan.changes["payment_terms"] == "70% advance payment before dispatch; 30% balance payment after successful delivery."
    # The legacy flag goes from the live record but is kept, with the old terms, in the migration record.
    assert plan.removals == ["payment_required_before_dispatch"] and plan.original["payment_required_before_dispatch"] is False
    assert plan.original["payment_terms"] == o["payment_terms"]
    doc = m.proposed_document(o, plan, actor_id=None, reason=None, backup=None, now=datetime.now(UTC))
    assert "payment_required_before_dispatch" not in doc
    change = doc["migration"]["payment_terms_change"]
    assert change["from"] == o["payment_terms"] and change["to"] == plan.changes["payment_terms"] and change["policy"] == "standard_70_30"
    assert change["legacy_flag"] == {"payment_required_before_dispatch": False} and "70/30" in change["note"]


@pytest.mark.parametrize("damage, expected", [
    (lambda o, q: o["lines"][0].update(line_total=money.to_bson(money.from_bson(o["lines"][0]["line_total"]) + 1)), "does not equal its line total"),
    (lambda o, q: o.update(total=money.to_bson(money.from_bson(o["total"]) + 1)), "do not add up"),
    (lambda o, q: q["published"]["content"].update(total=money.to_bson(Decimal("1.00"))), "differs from the accepted quotation"),
    (lambda o, q: q.update(status="sent"), "not accepted at the revision"),
    (lambda o, q: o.update(quotation_revision=o["quotation_revision"] + 1), "not accepted at the revision"),
])
def test_no_payment_schedule_without_a_confirmed_total(legacy, h, damage, expected):
    _, o = legacy
    o, q = copy.deepcopy(o), copy.deepcopy(quotation_of(h, o))
    damage(o, q)
    plan = plan_for(h, o, q)
    assert not plan.safe and any(expected in i for i in plan.issues), plan.issues
    assert "payment_schedule" not in plan.changes


def test_fingerprint_binds_the_record_and_the_reviewed_transformation(legacy, h):
    _, o = legacy
    first, again = plan_for(h, o), plan_for(h, o)
    assert first.fingerprint == again.fingerprint  # stable between the dry run and --apply
    assert first.fingerprint != m.fingerprint(o)  # not the record alone: a review of another transformation does not carry over
    changed = copy.deepcopy(o)
    changed["lines"][0]["packaging"] = "Changed packaging"
    assert plan_for(h, changed).fingerprint != first.fingerprint


def test_missing_quotation_stops_the_migration(legacy, h):
    _, o = legacy
    plan = m.plan_legacy_order(o, h.find_one("rfqs", {"_id": o["rfq_id"]}), None)
    assert not plan.safe and any("quotation this order came from was not found" in i for i in plan.issues)


def test_dry_run_proposal_passes_the_live_schema_and_the_original_does_not(legacy, h):
    _, o = legacy
    plan = plan_for(h, o)
    doc = m.proposed_document(o, plan, actor_id=None, reason=None, backup=None, now=datetime.now(UTC))
    assert h.run(m.validate, h.db, doc) is True
    assert h.run(m.validate, h.db, o) is False
    assert h.find_one("orders", {"_id": o["_id"]})["status"] == "pending_approval"  # planning writes nothing


@pytest.mark.parametrize("damage, expected", [
    (lambda o: o["approvals"][2].update(status="approved", actor_id=ObjectId(), at=datetime.now(UTC)) or o["approvals"][1].update(status="pending", actor_id=None, at=None),
     "later approval step is approved"),
    (lambda o: o["approvals"][1].update(actor_id=o["approvals"][0]["actor_id"]), "same person gave two approval steps"),
    (lambda o: o["approvals"][1].update(status="rejected"), "other than approved/pending"),
    (lambda o: o.update(status="on_hold"), "no safe mapping"),
    (lambda o: o.update(approved_at=datetime.now(UTC)), "may have left the approval stage"),
    (lambda o: o["destination"].update(country="Kenya"), "differs from the RFQ"),
    (lambda o: o["history"].append({"status": "pending_approval", "at": datetime.now(UTC)}), "cannot be mapped without guessing"),
])
def test_anything_ambiguous_stops_the_migration(legacy, h, damage, expected):
    _, o = legacy
    o = copy.deepcopy(o)
    damage(o)
    plan = plan_for(h, o)
    assert not plan.safe and any(expected in i for i in plan.issues), plan.issues
    with pytest.raises(RuntimeError):
        h.run(m.apply, h.db, o, plan, h.find_one("users", {"role": "super_admin"}), "Converting the legacy record.", datetime.now(UTC))


def test_apply_backs_up_audits_and_the_order_works_again(legacy, h, backups):
    s, o = legacy
    oid = str(o["_id"])
    boss = h.find_one("users", {"role": "super_admin"})
    plan = plan_for(h, o)
    updated = h.run(m.apply, h.db, o, plan, boss, "Convert the legacy order so it can be processed.", datetime.now(UTC))
    assert updated["status"] == "pending_inventory_confirmation" and updated["version"] == o["version"] + 1
    assert updated["_id"] == o["_id"] and updated["reference"] == o["reference"] and updated["total"] == o["total"]
    assert updated["destination"] == o["destination"]  # kept as it was
    assert "payment_required_before_dispatch" not in updated  # the contradicting legacy flag is gone from the live record...
    assert updated["migration"]["original"]["payment_required_before_dispatch"] is False  # ...and kept in the migration record
    assert updated["migration"]["by"] == boss["_id"] and updated["migration"]["original"]["status"] == "pending_approval"
    assert updated["migration"]["original"]["approvals"] == o["approvals"]
    assert updated["migration"]["original"]["payment_terms"] == o["payment_terms"]
    assert updated["payment_schedule"]["set_by"] == boss["_id"] and updated["migration"]["payment_terms_change"]["from"] == o["payment_terms"]
    # Backup is the exact original.
    (backup,) = list(backups.glob("*.original.json"))
    assert updated["migration"]["backup"] == backup.name and str(o["_id"]) in backup.read_text(encoding="utf-8")
    # One clearly identified audit event with the person, the reason and before/after.
    events = h.run(lambda: h.db.audit_logs.find({"action": "order.migrated"}).to_list())
    assert len(events) == 1
    event = events[0]
    assert event["actor"]["id"] == boss["_id"] and event["reason"] == "Convert the legacy order so it can be processed."
    assert event["target"] == {"type": "order", "id": o["_id"]} and event["metadata"]["migration"] == m.MIGRATION_ID
    assert event["before"]["status"] == "pending_approval" and event["after"]["status"] == "pending_inventory_confirmation"
    assert event["before"]["payment_required_before_dispatch"] is False and event["after"]["payment_required_before_dispatch"] is None
    assert event["metadata"]["fields_removed"] == ["payment_required_before_dispatch"]
    terms = event["metadata"]["payment_terms_change"]
    assert terms["from"] == o["payment_terms"] and terms["policy"] == "standard_70_30" and terms["advance_amount"] == "261.42"
    # The order page opens for every role that may see orders.
    for role in ("sales", "comp", "inv", "finance", "boss", "ops"):
        r = s[role].get(f"/api/admin/orders/{oid}")
        assert r.status_code == 200, (role, r.text)
        assert r.json()["order"]["status"] == "pending_inventory_confirmation"
    # The approval rules still hold: finance cannot jump the queue, and the inventory step proceeds normally.
    r = s["finance"].post(f"/api/admin/orders/{oid}/review/finance", json={"decision": "approve", "prepayment_required": "0"})
    assert r.json()["error"]["code"] == "invalid_transition"
    assert s["inv"].post(f"/api/admin/orders/{oid}/allocate", json={}).status_code == 200
    assert h.find_one("orders", {"_id": o["_id"]})["status"] == "pending_finance_review"
    # Nothing left in the legacy format.
    assert h.count("orders", {"approvals": {"$type": "array"}}) == 0


def test_migrated_order_dispatches_only_after_the_verified_70_percent_advance(legacy, h):
    s, o = legacy
    oid = str(o["_id"])
    h.run(m.apply, h.db, o, plan_for(h, o), h.find_one("users", {"role": "super_admin"}), "Convert the legacy order.", datetime.now(UTC))
    assert s["inv"].post(f"/api/admin/orders/{oid}/allocate", json={}).status_code == 200
    # Finance still reviews, but cannot set a different figure from the scheduled advance.
    for other in ("0", "100.00", "373.46"):
        r = s["finance"].post(f"/api/admin/orders/{oid}/review/finance", json={"decision": "approve", "prepayment_required": other})
        assert r.status_code == 422 and "261.42" in r.json()["error"]["message"], other
    r = s["finance"].post(f"/api/admin/orders/{oid}/review/finance", json={"decision": "approve"})
    assert r.status_code == 200, r.text
    assert r.json()["order"]["payments"]["prepayment_required"] == "261.42"
    # Final approval still needs someone who gave no earlier step.
    assert s["finance"].post(f"/api/admin/orders/{oid}/review/final", json={"decision": "approve"}).status_code == 403
    order = s["boss"].post(f"/api/admin/orders/{oid}/review/final", json={"decision": "approve"}).json()["order"]
    sched = order["payments"]["schedule"]
    assert (sched["advance_amount"], sched["advance_outstanding"], sched["balance_amount"], sched["balance_status"]) == \
        ("261.42", "261.42", "112.04", "not_yet_due")

    sid = s["ops"].post(f"/api/admin/orders/{oid}/shipments", json={"shipping_method": "air", "carrier": "Example Air Cargo"}).json()["shipment"]["id"]
    s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "preparing"})
    s["ops"].post(f"/api/admin/shipments/{sid}/documents", data={"document_types": ["commercial_invoice", "packing_list"]},
                  files=[("documents", ("invoice.pdf", PDF, "application/pdf")), ("documents", ("packing.pdf", PDF, "application/pdf"))])
    s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "ready_for_dispatch"})
    sh = s["ops"].get(f"/api/admin/shipments/{sid}").json()["shipment"]
    s["ops"].patch(f"/api/admin/shipments/{sid}", json={"version": sh["version"], "tracking_reference": "AWB 123-4567",
                                                        "eta": (date.today() + timedelta(days=5)).isoformat()})

    def dispatch():
        return s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "dispatched"})

    def verify(pid, ref):
        r = s["finance"].post(f"/api/admin/payments/{pid}/verify", json={"bank_reference": ref, "received_on": date.today().isoformat()})
        assert r.status_code == 200, r.text

    r = dispatch()
    assert r.json()["error"]["code"] == "payment_required" and "70% advance of 261.42" in r.json()["error"]["message"]
    # Reported but not verified never counts.
    part = pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body(amount="261.41")).json()["payment"]
    assert dispatch().json()["error"]["code"] == "payment_required"
    verify(part["id"], "STMT-1")  # verified, one cent short
    assert dispatch().json()["error"]["code"] == "payment_required"
    cent = pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body(amount="0.01", transaction_reference="TT-2")).json()["payment"]
    assert dispatch().json()["error"]["code"] == "payment_required"  # the last cent is pending
    verify(cent["id"], "STMT-2")
    d = dispatch()
    assert d.status_code == 200 and d.json()["shipment"]["status"] == "dispatched", d.text

    # The 30% stays outstanding through delivery until it is paid and verified.
    for status in ("in_transit", "delivered"):
        s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": status, "location": "Kathmandu"})
    sched = s["finance"].get(f"/api/admin/orders/{oid}").json()["order"]["payments"]["schedule"]
    assert (sched["advance_met"], sched["balance_outstanding"], sched["balance_status"]) == (True, "112.04", "due")
    bal = pay(s["buyer"], f"/api/portal/orders/{oid}/payments", payment_body(amount="112.04", transaction_reference="TT-3")).json()["payment"]
    assert s["finance"].get(f"/api/admin/orders/{oid}").json()["order"]["payments"]["schedule"]["balance_status"] == "due"  # pending
    verify(bal["id"], "STMT-3")
    final = s["buyer"].get(f"/api/portal/orders/{oid}").json()["order"]["payments"]
    assert final["status"] == "paid" and final["schedule"]["balance_status"] == "paid" and final["schedule"]["balance_outstanding"] == "0.00"


def test_apply_refuses_a_record_that_changed_after_the_review(legacy, h):
    _, o = legacy
    plan = plan_for(h, o)
    h.run(h.db.orders.update_one, {"_id": o["_id"]}, {"$inc": {"version": 1}}, bypass_document_validation=True)
    with pytest.raises(RuntimeError, match="changed since it was read"):
        h.run(m.apply, h.db, o, plan, h.find_one("users", {"role": "super_admin"}), "Convert the legacy order.", datetime.now(UTC))
    assert h.find_one("orders", {"_id": o["_id"]})["status"] == "pending_approval"
    assert h.count("audit_logs", {"action": "order.migrated"}) == 0
