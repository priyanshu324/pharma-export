"""P8: worker heartbeat, health endpoints, system check and alerts (app/monitoring.py)."""

from datetime import UTC, datetime, timedelta

from app import monitoring

from .test_orders import create_order, flow  # noqa: F401  (fixture)
from .test_portal import catalogue  # noqa: F401  (fixture)
from .test_rfqs import setup, staff  # noqa: F401  (fixture)


def test_health_endpoints_report_liveness_readiness_and_worker_freshness(client, h, settings):
    assert client.get("/api/health").json() == {"status": "ok"}
    ready = client.get("/api/health/ready")
    assert ready.status_code == 200 and ready.json() == {"status": "ok", "database": True, "malware_scanner": True}

    h.run(h.db.heartbeats.delete_many, {"_id": monitoring.WORKER})  # isolated test database: no run recorded yet
    r = client.get("/api/health/worker")
    assert r.status_code == 503 and r.json() == {"status": "stale", "minutes_since_last_run": None}

    h.run(monitoring.beat, h.db, started=datetime.now(UTC), ok=True, detail="completed")
    r = client.get("/api/health/worker")
    assert r.status_code == 200 and r.json()["minutes_since_last_run"] == 0 and r.headers["cache-control"] == "no-store"

    h.update("heartbeats", {"_id": monitoring.WORKER},
             {"$set": {"last_ok_at": datetime.now(UTC) - timedelta(minutes=settings.worker_stale_minutes + 5)}})
    assert client.get("/api/health/worker").status_code == 503

    # Readiness fails when the scanner is required but not answering (port 9 has no clamd).
    saved = (settings.malware_scan, settings.clamav_port)
    settings.malware_scan, settings.clamav_port = "clamav", 9
    try:
        r = client.get("/api/health/ready")
    finally:
        settings.malware_scan, settings.clamav_port = saved
    assert r.status_code == 503 and r.json()["malware_scanner"] is False and r.json()["database"] is True


def test_system_check_finds_problems_alerts_once_and_is_staff_only(flow, browser, h, settings):
    create_order(flow)  # leaves follow-ups (notices, emails) to inspect
    h.run(monitoring.beat, h.db, started=datetime.now(UTC), ok=True, detail="completed")
    clean = h.run(monitoring.snapshot, h.db, settings)
    baseline = list(clean["problems"])  # other tests in this session may have left their own (none expected)
    assert clean["checks"]["worker"]["stale"] is False and clean["checks"]["database"]["topology"] in ("standalone", "replica set")

    task = h.find_one("follow_ups", {})
    order = h.find_one("orders", {"pending_audit": {"$exists": False}})
    marker = {"id": task["source"]["audit_id"], "action": "order.cancelled", "event": {}, "follow_ups": []}
    h.update("follow_ups", {"_id": task["_id"]}, {"$set": {"status": "failed"}})
    h.run(h.db.orders.update_one, {"_id": order["_id"]}, {"$set": {"pending_audit": marker}}, bypass_document_validation=True)
    try:
        snap = h.run(monitoring.snapshot, h.db, settings)
        assert snap["status"] == "attention"
        assert snap["checks"]["follow_ups"]["failed"] >= 1 and snap["checks"]["pending_audits"].get("orders", 0) >= 1
        assert any("follow-up(s) failed" in p for p in snap["problems"]) and any("waiting for their audit record" in p for p in snap["problems"])

        viewers = h.count("notifications", {"kind": "system.alert"})
        assert h.run(monitoring.alert_if_needed, h.db, settings, snap) is True
        sent = h.count("notifications", {"kind": "system.alert"}) - viewers
        assert sent >= 1  # every audit viewer is told
        assert h.run(monitoring.alert_if_needed, h.db, settings, snap) is False  # same problems: no repeat notice
        assert h.count("notifications", {"kind": "system.alert"}) - viewers == sent

        boss, sales = staff(browser, h, "super_admin"), staff(browser, h, "sales_admin")
        r = boss.get("/api/admin/system/status")
        assert r.status_code == 200 and r.json()["status"] == "attention" and r.json()["checks"]["follow_ups"]["failed"] >= 1
        assert sales.get("/api/admin/system/status").status_code == 403
    finally:  # put the shared test database back as it was
        h.update("follow_ups", {"_id": task["_id"]}, {"$set": {"status": task["status"]}})
        h.update("orders", {"_id": order["_id"]}, {"$unset": {"pending_audit": ""}})
    after = h.run(monitoring.snapshot, h.db, settings)
    assert after["problems"] == baseline
    if not baseline:
        assert h.run(monitoring.alert_if_needed, h.db, settings, after) is False
        assert h.find_one("heartbeats", {"_id": "alerts"})["fingerprint"] is None
