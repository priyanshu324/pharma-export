"""Admin panel management: the module/action matrix, archive and deactivation rules with dependency checks,
CSV exports and their permissions, and the routes that must never exist (audit and ledger edits)."""

import csv
import io
from datetime import UTC, datetime

import pytest
from bson import ObjectId

from app.security.capabilities import ACTIONS, MODULE_ACTIONS, capabilities, role_matrix
from app.security.rbac import STAFF_ROLES, Permission, Role, permissions_for

from .test_inventory import make_warehouse, receive, release
from .test_portal import catalogue  # noqa: F401  (fixture)
from .test_rfqs import staff

WHY = {"reason": "No longer supplied to us."}


def mfr_body(name="Archive Labs"):
    return {"name": name, "country": "India", "contact": {"email": "qa@archive.example"},
            "permissions": [{"type": "manufacturing_licence", "number": "ML-9"}]}


# ---------------------------------------------------------------- matrix


def test_matrix_only_names_real_permissions_and_actions():
    for module, actions in MODULE_ACTIONS.items():
        assert "view" in actions, module
        for action, perms in actions.items():
            assert action in ACTIONS and perms and all(isinstance(p, Permission) for p in perms), (module, action)
    # The audit trail can be read and exported, never edited or archived, by anyone.
    assert set(MODULE_ACTIONS["audit"]) == {"view", "export"}
    for caps in role_matrix().values():
        assert not {"create", "edit", "archive", "approve", "manage"} & set(caps.get("audit", []))


def test_role_capabilities_follow_responsibilities():
    m = role_matrix()
    assert m[Role.BUYER] == {} and m[Role.BUYER_ADMIN] == {}  # buyers have no admin modules
    assert set(m[Role.SUPER_ADMIN]) == set(MODULE_ACTIONS)
    inv, ops = m[Role.INVENTORY_ADMIN], m[Role.OPERATIONS_ADMIN]
    assert "shipments" not in inv  # shipments belong to Operations
    assert set(ops["shipments"]) >= {"view", "create", "edit", "manage"}
    assert set(inv["manufacturers"]) >= {"create", "edit", "archive"} and "approve" not in inv["manufacturers"]  # compliance verifies
    assert "approve" in m[Role.COMPLIANCE_ADMIN]["manufacturers"]
    assert set(inv["products"]) >= {"create", "edit", "archive"} and set(inv["warehouses"]) >= {"create", "edit", "archive"}
    assert "manage" in inv["inventory"] and "approve" not in inv["inventory"]  # release is a compliance decision
    for role in STAFF_ROLES - {Role.SUPER_ADMIN}:
        assert "staff" not in m[role]  # only super admins manage staff
    assert "approve" in m[Role.FINANCE_ADMIN]["quotations"] and "approve" not in m[Role.SALES_ADMIN]["quotations"]
    assert "approve" in m[Role.FINANCE_ADMIN]["payments"] and "payments" not in inv
    assert "export" in m[Role.COMPLIANCE_ADMIN]["buyers"] and "export" not in m[Role.SALES_ADMIN]["buyers"]


def test_me_reports_capabilities_for_staff_only(browser, h):
    from .conftest import registered_buyer

    s = staff(browser, h, "inventory_admin")
    caps = s.get("/api/auth/me").json()["user"]["capabilities"]
    assert caps == capabilities(permissions_for("inventory_admin"))
    b = browser()
    registered_buyer(b, h, "caps@example.com")
    assert b.get("/api/auth/me").json()["user"]["capabilities"] == {}


def test_roles_endpoint_returns_the_matrix(browser, h):
    boss = staff(browser, h, "super_admin")
    data = boss.get("/api/admin/staff/roles").json()
    ops = next(r for r in data["roles"] if r["role"] == "operations_admin")
    assert "shipments" in ops["capabilities"] and data["actions"] == list(ACTIONS)
    assert {m["key"] for m in data["modules"]} == set(MODULE_ACTIONS)


# ---------------------------------------------------------------- manufacturers


@pytest.fixture
def setup(browser, h, catalogue):  # noqa: F811
    inv = staff(browser, h, "inventory_admin")
    _, loc = make_warehouse(inv)
    return {"inv": inv, "comp": staff(browser, h, "compliance_admin"), "sales": staff(browser, h, "sales_admin"),
            "ops": staff(browser, h, "operations_admin"), "fin": staff(browser, h, "finance_admin"), "boss": staff(browser, h, "super_admin"),
            "loc": loc, "c": catalogue}


def test_manufacturer_archive_checks_dependencies_and_keeps_history(setup, h):
    inv, sales, c = setup["inv"], setup["sales"], setup["c"]
    m = inv.post("/api/admin/manufacturers", json=mfr_body()).json()["manufacturer"]
    path = f"/api/admin/manufacturers/{m['id']}"
    assert sales.post(f"{path}/archive", json=WHY).status_code == 403  # sales cannot manage manufacturers
    assert inv.post(f"{path}/archive", json={"reason": "short"}).status_code == 422  # a real reason is required
    # In use by a product: refused until the product is archived.
    product = h.find_one("products", {"_id": c["p_both"]})
    h.update("products", {"_id": c["p_both"]}, {"$set": {"manufacturer_id": ObjectId(m["id"])}})
    assert inv.post(f"{path}/archive", json=WHY).json()["error"]["code"] == "in_use"
    h.update("products", {"_id": c["p_both"]}, {"$set": {"manufacturer_id": product["manufacturer_id"]}})
    # Stock from it on hand: refused.
    receive(inv, c["p_both"], "LOT-ARCH", setup["loc"]["Q-01"], qty=5, manufacturer_id=m["id"])
    assert inv.post(f"{path}/archive", json=WHY).json()["error"]["code"] == "stock_on_hand"
    h.update("batches", {"batch_number": "LOT-ARCH"}, {"$set": {"on_hand": 0, "quantity_available": 0, "stock.$[].on_hand": 0}})
    archived = inv.post(f"{path}/archive", json=WHY).json()["manufacturer"]
    assert archived["status"] == "archived" and archived["archived_at"]
    assert [b["batch_number"] for b in archived["supply_history"]] == ["LOT-ARCH"]  # history kept
    assert inv.put(path, json=mfr_body("Renamed")).json()["error"]["code"] == "archived"
    assert inv.post(f"{path}/archive", json=WHY).status_code == 409
    assert m["id"] not in [x["id"] for x in inv.get("/api/admin/manufacturers").json()["items"]]
    assert m["id"] in [x["id"] for x in inv.get("/api/admin/manufacturers?status=archived").json()["items"]]
    assert inv.post(f"{path}/restore", json=WHY).json()["manufacturer"]["status"] == "active"
    events = h.run(lambda: h.db.audit_logs.find({"action": {"$in": ["manufacturer.archived", "manufacturer.restored"]}}).to_list())
    assert [e["action"] for e in events] == ["manufacturer.archived", "manufacturer.restored"]
    assert events[0]["reason"] == WHY["reason"] and events[0]["before"] == {"status": "active"} and events[0]["after"] == {"status": "archived"}
    assert events[0]["actor"]["role"] == "inventory_admin"


def test_manufacturer_list_search_and_filters(setup):
    inv = setup["inv"]
    inv.post("/api/admin/manufacturers", json=mfr_body("Zeta Pharma"))
    names = [m["name"] for m in inv.get("/api/admin/manufacturers?q=zeta").json()["items"]]
    assert names == ["Zeta Pharma"]
    assert all(m["verification"]["status"] == "unverified"
               for m in inv.get("/api/admin/manufacturers?verification=unverified").json()["items"])


def test_product_archive_needs_a_reason_and_no_open_orders(setup, h):
    inv, c = setup["inv"], setup["c"]
    pid = str(c["p_both"])
    # A minimal open order line referencing the product (inserted directly; the order workflow is covered elsewhere).
    now = datetime.now(UTC)
    oid = h.run(lambda: h.db.orders.insert_one({"status": "pending_sales_review", "lines": [{"product_id": c["p_both"]}],
                                                "created_at": now, "updated_at": now}, bypass_document_validation=True)).inserted_id
    assert inv.post(f"/api/admin/products/{pid}/archive", json=WHY).json()["error"]["code"] == "open_orders"
    h.run(lambda: h.db.orders.update_one({"_id": oid}, {"$set": {"status": "delivered"}}, bypass_document_validation=True))
    assert inv.post(f"/api/admin/products/{pid}/archive", json=WHY).json()["product"]["status"] == "archived"
    e = h.find_one("audit_logs", {"action": "product.archived"})
    assert e["reason"] == WHY["reason"] and e["after"] == {"status": "archived"}
    assert setup["ops"].post(f"/api/admin/products/{pid}/restore", json=WHY).status_code == 403  # operations cannot manage products


# ---------------------------------------------------------------- warehouses


def test_warehouse_deactivation_is_refused_while_it_holds_stock(setup, h):
    inv, ops, c, loc = setup["inv"], setup["ops"], setup["c"], setup["loc"]
    w = next(x for x in inv.get("/api/admin/warehouses").json()["items"] if x["code"] == "KTM-1")
    path = f"/api/admin/warehouses/{w['id']}"
    detail = inv.get(path).json()["warehouse"]
    assert detail["code"] == "KTM-1" and detail["can_manage"] is True and len(detail["locations"]) == 3
    assert ops.get(path).json()["warehouse"]["can_manage"] is False
    assert ops.post(f"{path}/deactivate", json=WHY).status_code == 403
    edit = {"code": "KTM-1", "name": "Kathmandu main", "country": "Nepal", "status": "inactive"}
    assert inv.put(path, json=edit).json()["error"]["code"] == "use_status_action"  # status changes need a reason
    assert inv.put(path, json={**edit, "status": "active"}).json()["warehouse"]["name"] == "Kathmandu main"
    receive(inv, c["p_both"], "LOT-WH", loc["Q-01"], qty=7)
    r = inv.post(f"{path}/deactivate", json=WHY)
    assert r.status_code == 409 and r.json()["error"]["code"] == "stock_on_hand"
    # An empty warehouse can be deactivated and reactivated, each with a reason in the audit log.
    empty = inv.post("/api/admin/warehouses", json={"code": "EMPTY-1", "name": "Spare store", "country": "Kenya"}).json()["warehouse"]
    off = inv.post(f"/api/admin/warehouses/{empty['id']}/deactivate", json=WHY).json()["warehouse"]
    assert off["status"] == "inactive" and off["events"][0]["note"] == WHY["reason"]
    assert inv.post(f"/api/admin/warehouses/{empty['id']}/deactivate", json=WHY).status_code == 409
    assert [x["code"] for x in inv.get("/api/admin/warehouses?status=inactive").json()["items"]] == ["EMPTY-1"]
    spare = inv.post(f"/api/admin/warehouses/{empty['id']}/locations", json={"code": "S-01", "type": "ambient"}).json()["location"]["id"]
    r = inv.post("/api/admin/batches", json={"product_id": str(c["p_both"]), "batch_number": "LOT-OFF", "manufacturing_date": "2026-01-01",
                                             "expiry_date": "2029-01-01", "unit": "cartons", "quantity": 1, "location_id": spare})
    assert r.status_code == 422  # no stock can be received into a deactivated warehouse
    assert h.count("batches", {"batch_number": "LOT-OFF"}) == 0  # and the refused receipt leaves no empty batch behind
    assert inv.post(f"/api/admin/warehouses/{empty['id']}/reactivate", json=WHY).json()["warehouse"]["status"] == "active"
    assert h.count("audit_logs", {"action": {"$in": ["warehouse.deactivated", "warehouse.reactivated"]}}) == 2


# ---------------------------------------------------------------- exports


def rows(r):
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    return list(csv.DictReader(io.StringIO(r.text)))


@pytest.mark.parametrize(("module", "allowed", "refused"), [
    ("products", ["inv", "ops", "boss"], ["sales", "fin"]),
    ("manufacturers", ["inv", "comp"], ["sales", "fin", "ops"]),
    ("inventory", ["inv", "comp", "ops"], ["sales", "fin"]),
    ("orders", ["sales", "inv", "fin", "ops"], []),
    ("payments", ["fin", "boss"], ["sales", "inv", "ops"]),  # payment records: finance only
    ("shipments", ["ops", "sales", "fin"], ["inv", "comp"]),  # Inventory has no shipment access
    ("buyers", ["comp", "boss"], ["sales", "inv", "fin", "ops"]),  # contact data: verification permission
    ("rfqs", ["sales", "boss"], ["inv", "fin", "ops", "comp"]),  # P7: the people who handle RFQs
    ("quotations", ["sales", "boss"], ["inv", "fin", "ops", "comp"]),  # P7: the people who prepare quotations
])
def test_exports_follow_the_matrix(setup, module, allowed, refused):
    for who in allowed:
        rows(setup[who].get(f"/api/admin/exports/{module}"))
    for who in refused:
        assert setup[who].get(f"/api/admin/exports/{module}").status_code == 403, (module, who)


def test_export_content_is_escaped_and_audited(setup, h):
    inv, c = setup["inv"], setup["c"]
    inv.post("/api/admin/manufacturers", json=mfr_body("=HYPERLINK(\"x\")"))
    out = rows(inv.get("/api/admin/exports/manufacturers?q=hyperlink"))
    assert [r["name"] for r in out] == ["'=HYPERLINK(\"x\")"]  # formula injection neutralised
    products = rows(inv.get("/api/admin/exports/products?q=alphacillin"))
    assert [p["name"] for p in products] == ["Alphacillin"] and products[0]["manufacturer"] == "Open Labs"
    e = h.find_one("audit_logs", {"action": "product.exported"})
    assert e["metadata"]["rows"] == 1 and e["metadata"]["filters"] == {"q": "alphacillin"} and e["actor"]["role"] == "inventory_admin"
    assert e["module"] == "products_inventory"
    receive(inv, c["p_both"], "LOT-EXP", setup["loc"]["Q-01"], qty=3)
    batches = rows(inv.get("/api/admin/exports/inventory?q=LOT-EXP"))
    assert batches[0]["on_hand"] == "3" and batches[0]["status"] == "quarantine"
    assert setup["fin"].get("/api/admin/exports/payments?status=nonsense").status_code == 422


def test_exports_need_a_session(browser):
    assert browser().get("/api/admin/exports/orders").status_code == 401


# ---------------------------------------------------------------- what must never exist


def _routes(client, prefix: str) -> dict[str, set[str]]:
    """Every documented path under `prefix` with its HTTP methods (from the app's OpenAPI schema)."""
    return {path: {m.upper() for m in ops} for path, ops in client.app.openapi()["paths"].items() if path.startswith(prefix)}


def test_audit_log_has_no_edit_or_delete_routes(setup, client):
    routes = _routes(client, "/api/admin/audit-logs")
    assert routes and all(methods <= {"GET", "HEAD"} for methods in routes.values())
    boss = setup["boss"]
    event = boss.get("/api/admin/audit-logs").json()["items"][0]["id"]
    for method in ("put", "patch", "delete"):
        assert getattr(boss, method)(f"/api/admin/audit-logs/{event}").status_code == 405


def test_stock_ledger_has_no_edit_or_delete_routes(setup, h, client):
    routes = _routes(client, "/api/admin/stock-movements")
    assert routes and all(methods <= {"GET", "HEAD"} for methods in routes.values())
    inv, c = setup["inv"], setup["c"]
    b = receive(inv, c["p_both"], "LOT-LEDGER", setup["loc"]["Q-01"], qty=4)
    release(setup["comp"], b["id"])
    movement = h.find_one("stock_movements", {"batch_id": ObjectId(b["id"])})
    for method in ("put", "patch", "delete"):
        assert getattr(inv, method)(f"/api/admin/stock-movements/{movement['_id']}").status_code in (404, 405)
    assert h.count("stock_movements", {"batch_id": ObjectId(b["id"])}) >= 1
