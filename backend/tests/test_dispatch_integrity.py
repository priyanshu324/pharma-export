"""P5-B atomic and recoverable dispatch, P5-C expiry and minimum shelf life at dispatch, P5-E crash-safe shipment creation.

Crashes are simulated by replacing the named checkpoints (`app.dispatch.checkpoint`,
`app.routers.admin_orders.shipment_checkpoint`) with one that raises at a given point: nothing after it runs, exactly as if
the process stopped there. On a replica set the dispatch runs in one transaction, so any crash leaves nothing behind; on
standalone MongoDB the dispatch intent is completed or undone by recovery. Both outcomes are asserted per topology.
"""

import asyncio
from datetime import UTC, date, datetime, timedelta

import pytest
from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from app import audited, dispatch, followups, inventory
from app.deps import Auth
from app.errors import ApiError
from app.models import ShipmentCreateIn, ShipmentStatusIn
from app.routers import admin_orders
from app.security.rbac import permissions_for

from .test_orders import approve_all, batch, create_order, flow, shelf_life_rule  # noqa: F401  (fixture)
from .test_payment_policy import _ready_shipment, _verified_payment
from .test_portal import approved_buyer, catalogue  # noqa: F401  (fixture)
from .test_rfqs import setup  # noqa: F401  (fixture)


class Crash(Exception):
    """The process stopping at a checkpoint (never caught by the code under test)."""


def _tx(h) -> bool:
    return h.run(audited.supports_transactions, h.db)


def _settings(h):
    return h.client.app.state.settings


def _auth(h, role="operations_admin"):
    user = h.find_one("users", {"role": role})
    return Auth(user=user, session={}, permissions=permissions_for(role))


def _find(h, collection, query):
    async def fetch():
        return await h.db[collection].find(query).sort("_id", 1).to_list(None)
    return h.run(fetch)


async def _dispatch(h, sid, *, auth, token=None):
    """The dispatch route, called directly (no HTTP) so a simulated crash reaches the test. Runs on the app's loop."""
    body = ShipmentStatusIn(status="dispatched", client_token=token)
    return await admin_orders.shipment_status(str(sid), body, None, h.db, _settings(h), auth)


def dispatch_now(h, sid, **kw):
    return h.run(_dispatch, h, sid, auth=_auth(h), **kw)


def crash_at(monkeypatch, point, module=dispatch, name="checkpoint"):
    async def cp(p):
        if p == point:
            raise Crash(p)
    monkeypatch.setattr(module, name, cp)


def ready(s, h):
    """An approved order with its shipment ready for dispatch (FEFO: LOT-EARLY 6, LOT-LATE 4) and the 70% advance verified."""
    oid = approve_all(s, create_order(s))["id"]
    sid = _ready_shipment(s, oid)
    _verified_payment(s, oid, "261.42", "TT-ADV")
    return s, oid, ObjectId(sid)


def recover(h):
    """What startup, `python -m app.cli recover-audits` and maintenance run: settle intents, then the due follow-ups."""
    counts = h.run(audited.recover_all, h.db)
    h.run(followups.run_due, h.db, _settings(h))
    return counts


def expire_intent(h, sid):
    h.update("shipments", {"_id": sid}, {"$set": {"dispatch_intent.lease_until": datetime.now(UTC) - timedelta(seconds=1)}})


def balances(h):
    return {n: (b["on_hand"], b["reserved"], b.get("dispatched", 0), b["quantity_available"])
            for n in ("LOT-EARLY", "LOT-LATE") for b in [batch(h, n)]}


def assert_untouched(h, sid, before):
    """Nothing moved: shipment ready, no intent, reservations active, batches as before, ledger reconciles."""
    s = h.find_one("shipments", {"_id": sid})
    assert s["status"] == "ready_for_dispatch" and "dispatch_intent" not in s
    assert {r["status"] for r in _find(h, "stock_reservations", {"order_id": s["order_id"]})} == {"active"}
    assert balances(h) == before
    assert h.count("stock_movements", {"reference.id": sid}) == 0
    assert h.run(inventory.discrepancies, h.db) == []


def assert_dispatched(h, sid):
    """Everything moved exactly once and the records agree."""
    s = h.find_one("shipments", {"_id": sid})
    o = h.find_one("orders", {"_id": s["order_id"]})
    assert s["status"] == "dispatched" and "dispatch_intent" not in s and "pending_audit" not in s
    assert o["status"] == "shipped"
    assert {r["status"] for r in _find(h, "stock_reservations", {"order_id": o["_id"]})} == {"dispatched"}
    assert h.count("stock_movements", {"reference.id": sid, "type": "dispatch"}) == 2
    assert h.count("stock_movements", {"reference.id": sid, "type": "dispatch_reversal"}) == 0
    b = balances(h)
    assert b["LOT-EARLY"][:3] == (0, 0, 6) and b["LOT-LATE"][:3] == (46, 0, 4)
    assert h.count("batches", {"pending_dispatch.0": {"$exists": True}}) == 0
    assert h.count("audit_logs", {"action": "shipment.dispatched", "target.id": sid}) == 1
    assert h.count("audit_logs", {"action": "order.shipped", "target.id": o["_id"]}) == 1
    assert h.run(inventory.discrepancies, h.db) == []


# ---------------------------------------------------------------- P5-B: the normal path and repeats


def test_dispatch_moves_every_line_once_with_audit(flow, h):  # noqa: F811
    s, oid, sid = ready(flow, h)
    out = dispatch_now(h, sid, token="tok-1234567890abcdef")
    assert out["shipment"]["status"] == "dispatched"
    h.run(followups.run_due, h.db, _settings(h))
    assert_dispatched(h, sid)
    # The same request again (same idempotency key) returns the dispatched shipment and moves nothing.
    again = dispatch_now(h, sid, token="tok-1234567890abcdef")
    assert again.get("replayed") is True and again["shipment"]["status"] == "dispatched"
    # Without the key a repeat is refused; still nothing moves twice.
    with pytest.raises(ApiError) as e:
        dispatch_now(h, sid)
    assert e.value.code == "invalid_transition"
    assert_dispatched(h, sid)


def test_concurrent_dispatches_move_stock_once(flow, h):  # noqa: F811
    s, oid, sid = ready(flow, h)
    auth = _auth(h)

    async def attempt():
        try:
            await _dispatch(h, sid, auth=auth)
            return "ok"
        except ApiError as exc:
            return exc.code

    async def race():
        return await asyncio.gather(*(attempt() for _ in range(4)))

    outcomes = h.run(race)
    assert outcomes.count("ok") == 1, outcomes
    assert set(outcomes) - {"ok"} <= {"dispatch_in_progress", "invalid_transition", "reservation_changed", "dispatch_pending"}, outcomes
    h.run(followups.run_due, h.db, _settings(h))
    assert_dispatched(h, sid)


def test_insufficient_advance_or_changed_reservation_is_refused_without_movement(flow, h):  # noqa: F811
    s = flow
    oid = approve_all(s, create_order(s))["id"]
    sid = ObjectId(_ready_shipment(s, oid))
    before = balances(h)
    r = s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "dispatched"})
    assert r.json()["error"]["code"] == "payment_required"
    _verified_payment(s, oid, "261.42", "TT-ADV")
    # A reservation released behind the shipment's back: refused with the reason, audited, nothing moved.
    res = _find(h, "stock_reservations", {"order_id": ObjectId(oid)})[1]
    h.run(inventory.release_reservation, h.db, res["_id"], actor=None, note="test: released elsewhere")
    r = s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "dispatched"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "dispatch_blocked", r.text
    assert any("released" in x for x in r.json()["error"]["reasons"]), r.json()
    assert h.count("audit_logs", {"action": "shipment.dispatch_refused", "target.id": sid}) == 1
    assert h.count("stock_movements", {"reference.id": sid}) == 0
    assert balances(h)["LOT-EARLY"] == before["LOT-EARLY"]


# ---------------------------------------------------------------- P5-B: crashes at every point


@pytest.mark.parametrize("point", ["before_intent", "after_intent", "after_first_claim"])
def test_crash_before_any_stock_moved_leaves_or_restores_nothing(point, flow, h, monkeypatch):  # noqa: F811
    s, oid, sid = ready(flow, h)
    before = balances(h)
    crash_at(monkeypatch, point)
    with pytest.raises(Crash):
        dispatch_now(h, sid)
    monkeypatch.undo()
    if not _tx(h) and point != "before_intent":
        assert h.find_one("shipments", {"_id": sid})["dispatch_intent"]["phase"] == "claiming"
        expire_intent(h, sid)
    recover(h)
    assert_untouched(h, sid, before)
    dispatch_now(h, sid)  # and it can simply be dispatched again
    h.run(followups.run_due, h.db, _settings(h))
    assert_dispatched(h, sid)


@pytest.mark.parametrize("point", ["after_first_line", "during_ledger", "before_shipment_update", "before_intent_cleared",
                                   "before_audit"])
def test_crash_after_stock_started_moving_is_completed_by_recovery(point, flow, h, monkeypatch):  # noqa: F811
    s, oid, sid = ready(flow, h)
    before = balances(h)
    if point == "before_intent_cleared" and _tx(h):
        pytest.skip("transaction path: the intent is removed in the same write as the status change (no such point)")
    if point == "before_audit" and not _tx(h):
        async def dies(*_a, **_k):  # the change is stored with its pending_audit marker; the audit insert never happens
            raise Crash(point)
        monkeypatch.setattr(audited, "_insert_audit", dies)
    else:
        crash_at(monkeypatch, point)
    with pytest.raises(Crash):
        dispatch_now(h, sid)
    monkeypatch.undo()
    if _tx(h):  # one transaction: the crash aborted all of it, and it can be dispatched again
        recover(h)
        assert_untouched(h, sid, before)
        dispatch_now(h, sid)
        h.run(followups.run_due, h.db, _settings(h))
    else:
        shipment = h.find_one("shipments", {"_id": sid})
        assert "dispatch_intent" in shipment or "pending_audit" in shipment
        if "dispatch_intent" in shipment:
            # While the owner's lease runs, nobody else touches it: a new attempt is refused and recovery waits.
            with pytest.raises(ApiError) as e:
                dispatch_now(h, sid)
            assert e.value.code in ("dispatch_in_progress", "invalid_transition")
            expire_intent(h, sid)
        recover(h)
    assert_dispatched(h, sid)


def test_repeated_request_after_a_crash_settles_and_completes(flow, h, monkeypatch):  # noqa: F811
    s, oid, sid = ready(flow, h)
    crash_at(monkeypatch, "after_first_line")
    with pytest.raises(Crash):
        dispatch_now(h, sid, token="retry-1234567890abcd")
    monkeypatch.undo()
    if not _tx(h):
        expire_intent(h, sid)
    out = dispatch_now(h, sid, token="retry-1234567890abcd")  # the client retries with the same key
    assert out["shipment"]["status"] == "dispatched"
    h.run(followups.run_due, h.db, _settings(h))
    assert_dispatched(h, sid)


def test_stale_owner_loses_its_intent_and_orphan_claims_are_returned(flow, h, monkeypatch):  # noqa: F811
    if _tx(h):
        pytest.skip("intent fencing: standalone MongoDB only (transactions leave no intent behind)")
    s, oid, sid = ready(flow, h)
    before = balances(h)
    crash_at(monkeypatch, "after_first_claim")
    with pytest.raises(Crash):
        dispatch_now(h, sid)
    monkeypatch.undo()
    stale = h.find_one("shipments", {"_id": sid})["dispatch_intent"]
    assert h.run(dispatch.recover_all, h.db)["busy"] == 1  # a live lease is left alone
    expire_intent(h, sid)
    assert h.run(dispatch.recover_one, h.db, sid) == "undone"
    # The old owner wakes up: its fenced phase change fails, and a claim it makes afterwards is an orphan.
    assert h.run(dispatch._phase, h.db, sid, stale, "applying") is False
    second = stale["lines"][1]["reservation_id"]
    h.update("stock_reservations", {"_id": second}, {"$set": {"status": "dispatching", "dispatch_intent_id": stale["id"]}})
    assert h.run(dispatch.recover_all, h.db)["orphans"] == 1
    assert_untouched(h, sid, before)


# ---------------------------------------------------------------- P5-B: a line that fails


def test_reservation_changing_during_claims_moves_nothing(flow, h, monkeypatch):  # noqa: F811
    s, oid, sid = ready(flow, h)
    second = _find(h, "stock_reservations", {"order_id": ObjectId(oid)})[1]["_id"]

    async def released_meanwhile(point):
        if point == "after_first_claim":
            await inventory.release_reservation(h.db, second, actor=None, note="test: concurrent release")
    if _tx(h):
        pytest.skip("transaction path: a concurrent change is a write conflict that aborts the transaction (covered by the race test)")
    monkeypatch.setattr(dispatch, "checkpoint", released_meanwhile)
    with pytest.raises(ApiError) as e:
        dispatch_now(h, sid)
    assert e.value.code == "reservation_changed"
    shipment = h.find_one("shipments", {"_id": sid})
    assert shipment["status"] == "ready_for_dispatch" and "dispatch_intent" not in shipment
    statuses = {r["_id"]: r["status"] for r in _find(h, "stock_reservations", {"order_id": ObjectId(oid)})}
    assert statuses[second] == "released" and set(statuses.values()) == {"active", "released"}
    assert h.count("stock_movements", {"reference.id": sid}) == 0
    assert h.run(inventory.discrepancies, h.db) == []


def test_failure_on_line_two_while_moving_stock_leaves_no_net_movement(flow, h, monkeypatch):  # noqa: F811
    s, oid, sid = ready(flow, h)
    before = balances(h)
    second = _find(h, "stock_reservations", {"order_id": ObjectId(oid)})[1]["_id"]
    real_move = dispatch._move

    async def failing_move(db, line, *, op, sign, movement, session=None):
        if sign < 0 and line["reservation_id"] == second:
            raise ApiError(409, "stock_discrepancy", "test: the batch no longer holds line 2")
        return await real_move(db, line, op=op, sign=sign, movement=movement, session=session)
    monkeypatch.setattr(dispatch, "_move", failing_move)
    with pytest.raises(ApiError) as e:
        dispatch_now(h, sid)
    monkeypatch.undo()
    assert e.value.code == "stock_discrepancy"
    if _tx(h):  # the transaction aborted: no movement at all
        assert h.count("stock_movements", {"reference.id": sid}) == 0
    else:  # line 1 moved, then was reversed with a recorded movement: the ledger tells the story, the stock is back
        assert h.count("stock_movements", {"reference.id": sid, "type": "dispatch"}) == 1
        assert h.count("stock_movements", {"reference.id": sid, "type": "dispatch_reversal"}) == 1
    shipment = h.find_one("shipments", {"_id": sid})
    assert shipment["status"] == "ready_for_dispatch" and "dispatch_intent" not in shipment
    assert {r["status"] for r in _find(h, "stock_reservations", {"order_id": ObjectId(oid)})} == {"active"}
    assert balances(h) == before
    assert h.run(inventory.discrepancies, h.db) == []
    assert h.find_one("orders", {"_id": ObjectId(oid)})["status"] == "in_fulfilment"


# ---------------------------------------------------------------- P5-C: expiry and minimum shelf life


def _blocked(s, sid):
    r = s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "dispatched"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "dispatch_blocked", r.text
    return " ".join(r.json()["error"]["reasons"])


@pytest.mark.parametrize("days", [-1, 0])
def test_expired_or_expiring_on_the_dispatch_date_is_refused(days, flow, h):  # noqa: F811
    s, oid, sid = ready(flow, h)
    h.update("batches", {"batch_number": "LOT-EARLY"}, {"$set": {"expiry_date": datetime.combine(
        date.today() + timedelta(days=days), datetime.min.time(), tzinfo=UTC)}})
    assert "LOT-EARLY" in _blocked(s, sid)
    assert h.count("stock_movements", {"reference.id": sid}) == 0


def test_blocked_batch_is_refused(flow, h):  # noqa: F811
    s, oid, sid = ready(flow, h)
    h.update("batches", {"batch_number": "LOT-LATE"}, {"$set": {"status": "blocked"}})
    assert "LOT-LATE" in _blocked(s, sid)
    assert h.count("stock_movements", {"reference.id": sid}) == 0


def test_insufficient_shelf_life_after_a_stricter_rule_is_approved(flow, h):  # noqa: F811
    """Policy change after allocation: a product rule (more specific than the market rule) approved once the stock was
    reserved stops LOT-EARLY (about 200 days left) from leaving."""
    s, oid, sid = ready(flow, h)
    shelf_life_rule(s, "Nepal", 365, scope="product", product_id=str(s["c"]["p_both"]))
    reasons = _blocked(s, sid)
    assert "LOT-EARLY" in reasons and "365" in reasons and "LOT-LATE" not in reasons
    assert h.count("stock_movements", {"reference.id": sid}) == 0


def test_missing_threshold_blocks_dispatch_but_not_allocation(flow, h):  # noqa: F811
    s = flow
    [rule] = s["comp"].get("/api/admin/compliance/shelf-life-rules?market=Nepal&status=approved").json()["items"]
    r = s["comp"].post(f"/api/admin/compliance/shelf-life-rules/{rule['id']}/retire",
                       json={"version": rule["version"], "reason": "Requirement withdrawn; awaiting the new one."})
    assert r.status_code == 200 and r.json()["rule"]["status"] == "retired"
    listed = s["comp"].get("/api/admin/compliance/shelf-life-rules").json()
    assert listed["market_rule_in_place"]["Nepal"] is False  # unconfigured: never shown as approved
    o = create_order(s)
    plan = s["inv"].get(f"/api/admin/orders/{o['id']}/allocation-plan")
    assert plan.status_code == 200 and plan.json()["lines"][0]["shelf_life"]["configured"] is False
    oid = approve_all(s, o)["id"]  # allocation is still allowed...
    sid = ObjectId(_ready_shipment(s, oid))
    _verified_payment(s, oid, "261.42", "TT-ADV")
    assert "No Compliance-approved minimum shelf-life rule" in _blocked(s, sid)  # ...dispatch is not
    assert h.count("stock_movements", {"reference.id": sid}) == 0


def test_rules_need_a_second_compliance_user_and_allocation_follows_them(flow, h):  # noqa: F811
    s = flow
    body = {"market": "Nepal", "scope": "product", "product_id": str(s["c"]["p_both"]), "min_remaining_days": 365,
            "basis": "Test rule: importer contract clause.", "effective_from": date.today().isoformat()}
    rule = s["comp"].post("/api/admin/compliance/shelf-life-rules", json=body).json()["rule"]
    assert rule["status"] == "proposed"
    own = s["comp"].post(f"/api/admin/compliance/shelf-life-rules/{rule['id']}/decision",
                         json={"version": 1, "decision": "approve", "note": "Approving my own rule."})
    assert own.status_code == 403 and own.json()["error"]["code"] == "four_eyes"
    assert s["inv"].post("/api/admin/compliance/shelf-life-rules", json=body).status_code == 403  # not compliance
    assert s["comp"].post("/api/admin/compliance/shelf-life-rules", json={**body, "scope": "market"}).status_code == 422
    # Not approved yet: allocation still proposes the earliest batch (FEFO) under the market rule.
    oid = create_order(s)["id"]
    assert s["sales"].post(f"/api/admin/orders/{oid}/review/sales", json={"decision": "approve"}).status_code == 200
    assert s["comp"].post(f"/api/admin/orders/{oid}/review/compliance", json={"decision": "approve"}).status_code == 200
    first = s["inv"].get(f"/api/admin/orders/{oid}/allocation-plan").json()["lines"][0]
    assert first["allocations"][0]["batch_number"] == "LOT-EARLY" and first["shelf_life"]["min_remaining_days"] == 90
    approved = s["comp2"].post(f"/api/admin/compliance/shelf-life-rules/{rule['id']}/decision",
                               json={"version": 1, "decision": "approve", "note": "Checked against the clause."})
    assert approved.status_code == 200 and approved.json()["rule"]["status"] == "approved"
    plan = s["inv"].get(f"/api/admin/orders/{oid}/allocation-plan").json()["lines"][0]
    assert [a["batch_number"] for a in plan["allocations"]] == ["LOT-LATE"] and plan["shelf_life"]["min_remaining_days"] == 365
    early, late = batch(h, "LOT-EARLY"), batch(h, "LOT-LATE")
    manual = s["inv"].post(f"/api/admin/orders/{oid}/allocate", json={"note": "Use the early lot first.", "allocations": [
        {"line_index": 0, "batch_id": str(early["_id"]), "location_id": str(early["stock"][0]["location_id"]), "quantity": 6},
        {"line_index": 0, "batch_id": str(late["_id"]), "location_id": str(late["stock"][0]["location_id"]), "quantity": 4}]})
    assert manual.status_code == 409 and manual.json()["error"]["code"] == "shelf_life", manual.text
    assert h.count("stock_reservations", {"order_id": ObjectId(oid), "status": "active"}) == 0
    assert h.count("audit_logs", {"action": "shelf_life.approved", "target.id": ObjectId(rule["id"])}) == 1
    assert h.count("audit_logs", {"action": "shelf_life.decision_refused", "target.id": ObjectId(rule["id"])}) == 1


def test_valid_batches_pass_every_check(flow, h):  # noqa: F811
    s, oid, sid = ready(flow, h)
    assert h.run(dispatch.problems, h.db, h.find_one("shipments", {"_id": sid}), h.find_one("orders", {"_id": ObjectId(oid)}),
                 on=date.today()) == []


# ---------------------------------------------------------------- P5-E: crash-safe shipment creation


async def _create_as(h, oid, auth):
    return await admin_orders.create_shipment(str(oid), ShipmentCreateIn(shipping_method="air", carrier="Example Air Cargo"), None,
                                              h.db, _settings(h), auth)


def create_now(h, oid):
    return h.run(_create_as, h, oid, _auth(h))


def _approved_order(s):
    return approve_all(s, create_order(s))["id"]


def _open_shipments(h, oid):
    return [x for x in _find(h, "shipments", {"order_id": ObjectId(oid)}) if x["status"] != "cancelled"]


def test_crash_before_the_order_changes_leaves_nothing(flow, h, monkeypatch):  # noqa: F811
    oid = _approved_order(flow)
    crash_at(monkeypatch, "before_order_update", admin_orders, "shipment_checkpoint")
    with pytest.raises(Crash):
        create_now(h, oid)
    monkeypatch.undo()
    recover(h)
    assert h.find_one("orders", {"_id": ObjectId(oid)})["status"] == "approved" and _open_shipments(h, oid) == []
    assert create_now(h, oid)["shipment"]["status"] == "pending"


def test_crash_after_the_order_changed_is_recovered_with_exactly_one_shipment(flow, h, monkeypatch):  # noqa: F811
    oid = _approved_order(flow)
    crash_at(monkeypatch, "after_order_update", admin_orders, "shipment_checkpoint")
    with pytest.raises(Crash):
        create_now(h, oid)
    monkeypatch.undo()
    o = h.find_one("orders", {"_id": ObjectId(oid)})
    assert o["status"] == "in_fulfilment" and _open_shipments(h, oid) == []  # the shipment is a stored, pending follow-up
    assert h.count("follow_ups", {"kind": "record.insert", "status": "pending"}) == 1
    # A repeated request does not create a second one.
    with pytest.raises(ApiError) as e:
        create_now(h, oid)
    assert e.value.code in ("not_approved", "shipment_exists")
    recover(h)
    recover(h)
    [ship] = _open_shipments(h, oid)
    assert ship["open_order_id"] == o["_id"]
    assert h.count("audit_logs", {"action": "shipment.created", "target.id": ship["_id"]}) == 1
    assert h.count("audit_logs", {"action": "order.in_fulfilment", "target.id": o["_id"]}) == 1
    # No order is left in fulfilment without its shipment.
    stuck = [x for x in _find(h, "orders", {"status": "in_fulfilment"})
             if not h.count("shipments", {"order_id": x["_id"], "status": {"$ne": "cancelled"}})]
    assert stuck == []


def test_concurrent_creation_makes_one_shipment(flow, h):  # noqa: F811
    oid = _approved_order(flow)
    auth = _auth(h)

    async def attempt():
        try:
            await _create_as(h, oid, auth)
            return "ok"
        except ApiError as exc:
            return exc.code

    async def race():
        return await asyncio.gather(*(attempt() for _ in range(4)))

    outcomes = h.run(race)
    assert outcomes.count("ok") == 1, outcomes
    assert len(_open_shipments(h, oid)) == 1
    # The database itself refuses a second open shipment for the order.
    [ship] = _open_shipments(h, oid)
    dup = {**ship, "_id": ObjectId(), "reference": "SH-DUPLICATE"}
    with pytest.raises(DuplicateKeyError):
        h.run(h.db.shipments.insert_one, dup)


def test_cancelled_shipment_frees_the_order_for_a_new_one(flow, h):  # noqa: F811
    s = flow
    oid = _approved_order(s)
    sid = create_now(h, oid)["shipment"]["id"]
    r = s["ops"].post(f"/api/admin/shipments/{sid}/status", json={"status": "cancelled", "note": "Carrier withdrew the booking."})
    assert r.status_code == 200, r.text
    assert h.find_one("orders", {"_id": ObjectId(oid)})["status"] == "approved"
    assert h.find_one("shipments", {"_id": ObjectId(sid)})["open_order_id"] is None
    assert create_now(h, oid)["shipment"]["status"] == "pending"
    assert h.count("audit_logs", {"action": "shipment.cancelled", "target.id": ObjectId(sid)}) == 1
    assert h.count("audit_logs", {"action": "order.approved", "target.id": ObjectId(oid)}) == 1
