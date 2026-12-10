"""Staff: country profiles (configurable, versioned rules), the product-country eligibility matrix and
export document checklists.

Every change to a profile is audited with the profile's state before and after and the reason given.
A change to the rules products are checked against (required documents, restrictions, roles) moves
the rules version on and sends a verified profile back to "needs review", which blocks quotations,
orders and shipments for that country until compliance verifies it again.
"""

import re
from datetime import UTC, datetime
from typing import Annotated, Any

from bson import ObjectId
from fastapi import APIRouter, Depends, Query, Request
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from .. import accounts, audit, audited, compliance, registry, shelf_life
from ..deps import Auth, DbDep, SettingsDep, csrf_protect, require_any_permission, require_permission
from ..domain import ELIGIBILITY_DECISIONS, ELIGIBILITY_STATUSES, OWNER_DOCUMENT_TYPES, SCOPE_OWNER
from ..errors import ApiError
from ..models_compliance import (
    ShelfLifeDecisionIn,
    ShelfLifeRetireIn,
    ShelfLifeRuleIn,
    CountryCreateIn,
    CountryReviewIn,
    CountryUpdateIn,
    EligibilityDecisionIn,
    EligibilityOpenIn,
    ExportNotApplicableIn,
    RemoveItemIn,
    RequirementIn,
    RestrictionIn,
    SourceIn,
)
from ..security.rbac import Permission

router = APIRouter(prefix="/api/admin/compliance", tags=["admin-compliance"],
                   dependencies=[Depends(csrf_protect), Depends(require_permission(Permission.ADMIN_ACCESS))])

P = Permission
View = Annotated[Auth, Depends(require_permission(P.COMPLIANCE_VIEW))]
Manage = Annotated[Auth, Depends(require_permission(P.COMPLIANCE_MANAGE))]
ViewShipment = Annotated[Auth, Depends(require_any_permission(P.SHIPMENTS_VIEW, P.COMPLIANCE_VIEW))]
ManageShipment = Annotated[Auth, Depends(require_permission(P.SHIPMENTS_MANAGE))]


def _oid(value: str, what: str) -> ObjectId:
    if not ObjectId.is_valid(value):
        raise ApiError(404, "not_found", f"{what} not found.")
    return ObjectId(value)


def _day(value: datetime | None) -> str | None:
    return value.date().isoformat() if value else None


async def _names(db, ids: set) -> dict[ObjectId, str]:
    ids = {i for i in ids if i is not None}
    return {u["_id"]: u["full_name"] async for u in db.users.find({"_id": {"$in": list(ids)}}, {"full_name": 1})} if ids else {}


async def _profile(db, code: str) -> dict[str, Any]:
    p = await db.country_profiles.find_one({"code": code.upper()}) if re.fullmatch(r"[A-Za-z]{2}", code) else None
    if p is None:
        raise ApiError(404, "not_found", "Country profile not found.")
    return p


async def history(db, target_type: str, target_id: ObjectId, limit: int = 60) -> list[dict[str, Any]]:
    """Audit entries for one record, newest first, with the fields each change touched."""
    rows = [r async for r in db.audit_logs.find({"target.type": target_type, "target.id": target_id}).sort([("created_at", -1), ("_id", -1)]).limit(limit)]
    names = await _names(db, {(r.get("actor") or {}).get("id") for r in rows})
    out = []
    for r in rows:
        before, after = r.get("before") or {}, r.get("after") or {}
        actor = r.get("actor")
        out.append({
            "action": r["action"], "actor": names.get(actor["id"]) if actor else "System",
            "at": accounts.iso(r["created_at"]), "reason": r.get("reason"),
            "changed": sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k)),
            "before": audit.jsonable(before) or None, "after": audit.jsonable(after) or None,
        })
    return out


# ---------------------------------------------------------------- country profiles


async def _status_counts(db, match: dict[str, Any]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    async for r in await db.product_eligibility.aggregate([{"$match": match}, {"$group": {"_id": {"c": "$country_code", "s": "$status"}, "n": {"$sum": 1}}}]):
        out.setdefault(r["_id"]["c"], {})[r["_id"]["s"]] = r["n"]
    return out


async def _profile_detail(db, p: dict[str, Any], auth: Auth) -> dict[str, Any]:
    names = await _names(db, {p.get("reviewed_by")})
    pids = [r["product_id"] for r in p["product_restrictions"] if r.get("product_id")]
    products = {x["_id"]: registry.owner_label("product", x) async for x in db.products.find({"_id": {"$in": pids}}, {"name": 1, "strength": 1})}
    return {
        "profile": compliance.profile_view(p, names, products),
        "eligibility_counts": (await _status_counts(db, {"country_code": p["code"]})).get(p["code"], {}),
        "history": await history(db, "country_profile", p["_id"]),
        "can_manage": P.COMPLIANCE_MANAGE in auth.permissions,
        "document_types": {scope: list(OWNER_DOCUMENT_TYPES[owner]) for scope, owner in SCOPE_OWNER.items()},
    }


async def _change(db, request: Request, auth: Auth, p: dict[str, Any], version: int, update: dict[str, Any], *,
                  action: str, reason: str, rules: bool) -> dict[str, Any]:
    if version != p["version"]:
        raise ApiError(409, "conflict", "This profile was changed by someone else. Reload it and try again.")
    update = {**update, "$set": {**update.get("$set", {}), "updated_at": datetime.now(UTC)}}
    inc = {"version": 1}
    if rules:
        inc["rules_version"] = 1
        if p["verification_status"] == "verified":
            update["$set"]["verification_status"] = "needs_review"
    updated = await db.country_profiles.find_one_and_update({"_id": p["_id"], "version": version}, {**update, "$inc": inc},
                                                            return_document=ReturnDocument.AFTER)
    if updated is None:
        raise ApiError(409, "conflict", "This profile was changed by someone else. Reload it and try again.")
    await audit.record(db, f"country_profile.{action}", request=request, actor=auth.user, target_type="country_profile", target_id=p["_id"],
                       before=compliance.profile_snapshot(p), after=compliance.profile_snapshot(updated), reason=reason, code=p["code"])
    return updated


@router.get("/countries")
async def list_countries(db: DbDep, auth: View) -> dict:
    counts = await _status_counts(db, {})
    rows = [p async for p in db.country_profiles.find().sort("code", 1)]
    names = await _names(db, {p.get("reviewed_by") for p in rows})
    return {"items": [{**compliance.profile_view(p, names), "eligibility_counts": counts.get(p["code"], {})} for p in rows],
            "can_manage": P.COMPLIANCE_MANAGE in auth.permissions}


@router.post("/countries", status_code=201)
async def create_country(body: CountryCreateIn, request: Request, db: DbDep, auth: Manage) -> dict:
    now = datetime.now(UTC)
    doc = {"code": body.code, "name": body.name, "roles": list(dict.fromkeys(body.roles)), "authority": {"name": body.authority_name, "website": None},
           "product_registration_requirements": None, "importer_licence_requirements": None, "required_documents": [], "product_restrictions": [],
           "source_references": [], "verification_status": "unverified", "review_note": None, "last_reviewed_at": None, "reviewed_by": None,
           "version": 1, "rules_version": 1, "created_at": now, "updated_at": now}
    try:
        await db.country_profiles.insert_one(doc)
    except DuplicateKeyError as exc:
        raise ApiError(409, "exists", "A profile for this country already exists.", fields={"code": "Already exists."}) from exc
    await audit.record(db, "country_profile.created", request=request, actor=auth.user, target_type="country_profile", target_id=doc["_id"],
                       before=None, after=compliance.profile_snapshot(doc), reason=body.reason, code=body.code)
    return await _profile_detail(db, doc, auth)


@router.get("/countries/{code}")
async def get_country(code: str, db: DbDep, auth: View) -> dict:
    return await _profile_detail(db, await _profile(db, code), auth)


@router.put("/countries/{code}")
async def update_country(code: str, body: CountryUpdateIn, request: Request, db: DbDep, auth: Manage) -> dict:
    p = await _profile(db, code)
    roles = list(dict.fromkeys(body.roles))
    fields = {"name": body.name, "roles": roles, "authority": {"name": body.authority_name, "website": body.authority_website},
              "product_registration_requirements": body.product_registration_requirements,
              "importer_licence_requirements": body.importer_licence_requirements}
    p = await _change(db, request, auth, p, body.version, {"$set": fields}, action="updated", reason=body.reason, rules=sorted(roles) != sorted(p["roles"]))
    return await _profile_detail(db, p, auth)


@router.post("/countries/{code}/requirements")
async def add_requirement(code: str, body: RequirementIn, request: Request, db: DbDep, auth: Manage) -> dict:
    p = await _profile(db, code)
    if body.document_type not in OWNER_DOCUMENT_TYPES[SCOPE_OWNER[body.scope]]:
        raise ApiError(422, "validation_error", "Choose a document type that fits this scope.", fields={"document_type": "Not valid for this scope."})
    if any(r["scope"] == body.scope and r["document_type"] == body.document_type for r in p["required_documents"]):
        raise ApiError(409, "exists", "This document is already listed for this scope.", fields={"document_type": "Already listed."})
    item = {"id": ObjectId(), "scope": body.scope, "document_type": body.document_type, "mandatory": body.mandatory, "note": body.note}
    p = await _change(db, request, auth, p, body.version, {"$push": {"required_documents": item}}, action="requirement_added", reason=body.reason, rules=True)
    return await _profile_detail(db, p, auth)


async def _remove(db, request, auth, code: str, field: str, item_id: str, body: RemoveItemIn, action: str, *, rules: bool) -> dict:
    p = await _profile(db, code)
    oid = _oid(item_id, "Item")
    if not any(x["id"] == oid for x in p[field]):
        raise ApiError(404, "not_found", "Item not found.")
    p = await _change(db, request, auth, p, body.version, {"$pull": {field: {"id": oid}}}, action=action, reason=body.reason, rules=rules)
    return await _profile_detail(db, p, auth)


@router.post("/countries/{code}/requirements/{item_id}/remove")
async def remove_requirement(code: str, item_id: str, body: RemoveItemIn, request: Request, db: DbDep, auth: Manage) -> dict:
    return await _remove(db, request, auth, code, "required_documents", item_id, body, "requirement_removed", rules=True)


@router.post("/countries/{code}/restrictions")
async def add_restriction(code: str, body: RestrictionIn, request: Request, db: DbDep, auth: Manage) -> dict:
    p = await _profile(db, code)
    if not body.product_id and not body.therapeutic_category:
        raise ApiError(422, "validation_error", "Name the product or the therapeutic category the restriction applies to.",
                       fields={"product_id": "Choose a product or a category."})
    if body.product_id and not await db.products.find_one({"_id": ObjectId(body.product_id)}, {"_id": 1}):
        raise ApiError(422, "validation_error", "Product not found.", fields={"product_id": "Product not found."})
    item = {"id": ObjectId(), "product_id": ObjectId(body.product_id) if body.product_id else None,
            "therapeutic_category": body.therapeutic_category, "rule": body.rule}
    p = await _change(db, request, auth, p, body.version, {"$push": {"product_restrictions": item}}, action="restriction_added", reason=body.reason, rules=True)
    return await _profile_detail(db, p, auth)


@router.post("/countries/{code}/restrictions/{item_id}/remove")
async def remove_restriction(code: str, item_id: str, body: RemoveItemIn, request: Request, db: DbDep, auth: Manage) -> dict:
    return await _remove(db, request, auth, code, "product_restrictions", item_id, body, "restriction_removed", rules=True)


@router.post("/countries/{code}/sources")
async def add_source(code: str, body: SourceIn, request: Request, db: DbDep, auth: Manage) -> dict:
    p = await _profile(db, code)
    item = {"id": ObjectId(), "title": body.title, "url": body.url, "accessed_on": registry.day_start(body.accessed_on) if body.accessed_on else None}
    p = await _change(db, request, auth, p, body.version, {"$push": {"source_references": item}}, action="source_added", reason=body.reason, rules=False)
    return await _profile_detail(db, p, auth)


@router.post("/countries/{code}/sources/{item_id}/remove")
async def remove_source(code: str, item_id: str, body: RemoveItemIn, request: Request, db: DbDep, auth: Manage) -> dict:
    return await _remove(db, request, auth, code, "source_references", item_id, body, "source_removed", rules=False)


@router.post("/countries/{code}/review")
async def review_country(code: str, body: CountryReviewIn, request: Request, db: DbDep, auth: Manage) -> dict:
    p = await _profile(db, code)
    if body.status == "verified" and not p["source_references"]:
        raise ApiError(409, "sources_required", "Record at least one official source for these rules before verifying the profile.")
    fields = {"verification_status": body.status, "review_note": body.note, "last_reviewed_at": datetime.now(UTC), "reviewed_by": auth.user["_id"]}
    p = await _change(db, request, auth, p, body.version, {"$set": fields}, action="reviewed", reason=body.note, rules=False)
    return await _profile_detail(db, p, auth)


# ---------------------------------------------------------------- eligibility matrix


@router.get("/eligibility")
async def eligibility_matrix(
    db: DbDep, auth: View,
    country: Annotated[str | None, Query(pattern=r"^[A-Z]{2}$")] = None,
    status: Annotated[str | None, Query(max_length=40)] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> dict:
    await compliance.expire_due(db)
    if status and status not in ELIGIBILITY_STATUSES:
        raise ApiError(422, "validation_error", "Unknown status.")
    countries = [p async for p in db.country_profiles.find({"roles": "destination"}, {"code": 1, "name": 1, "verification_status": 1, "rules_version": 1}).sort("code", 1)]
    query: dict[str, Any] = {"status": {"$ne": "archived"}}
    if q and q.strip():
        pattern = re.compile(re.escape(q.strip()), re.IGNORECASE)
        query["$or"] = [{"name": pattern}, {"generic_name": pattern}]
    if status and country:
        if status == "not_reviewed":
            reviewed = await db.product_eligibility.distinct("product_id", {"country_code": country, "status": {"$ne": "not_reviewed"}})
            query["_id"] = {"$nin": reviewed}
        else:
            query["_id"] = {"$in": await db.product_eligibility.distinct("product_id", {"country_code": country, "status": status})}
    total = await db.products.count_documents(query)
    products = [p async for p in db.products.find(query, {"name": 1, "strength": 1, "dosage_form": 1, "manufacturer_id": 1, "status": 1})
                .sort([("name", 1), ("_id", 1)]).skip((page - 1) * page_size).limit(page_size)]
    records = {(r["product_id"], r["country_code"]): r async for r in db.product_eligibility.find({"product_id": {"$in": [p["_id"] for p in products]}})}
    makers = {m["_id"]: m async for m in db.manufacturers.find({"_id": {"$in": list({p.get("manufacturer_id") for p in products})}}, {"name": 1, "verification": 1})}
    rules = {c["code"]: c["rules_version"] for c in countries}
    items = []
    for p in products:
        m = makers.get(p.get("manufacturer_id"))
        cells = []
        for c in countries:
            r = records.get((p["_id"], c["code"]))
            cells.append({"country_code": c["code"], "record_id": str(r["_id"]) if r else None, "status": r["status"] if r else "not_reviewed",
                          "registration_status": r["registration_status"] if r else None, "valid_until": _day(r.get("valid_until")) if r else None,
                          "rules_changed": bool(r and r["status"] == "approved" and r.get("rules_version") != rules[c["code"]])})
        items.append({"product": {"id": str(p["_id"]), "name": p["name"], "strength": p.get("strength"), "dosage_form": p.get("dosage_form"),
                                  "status": p.get("status")},
                      "manufacturer": {"id": str(m["_id"]), "name": m.get("name"), "verification": (m.get("verification") or {}).get("status", "unverified")}
                      if m else None,
                      "cells": cells})
    return {"countries": [{"code": c["code"], "name": c["name"], "verification_status": c["verification_status"]} for c in countries],
            "items": items, "total": total, "page": page, "page_size": page_size, "pages": max(1, -(-total // page_size)),
            "counts": await _status_counts(db, {}), "can_manage": P.COMPLIANCE_MANAGE in auth.permissions}


@router.post("/eligibility")
async def open_eligibility(body: EligibilityOpenIn, request: Request, db: DbDep, auth: Manage) -> dict:
    product = await db.products.find_one({"_id": ObjectId(body.product_id)})
    if product is None:
        raise ApiError(422, "validation_error", "Product not found.", fields={"product_id": "Product not found."})
    profile = await _profile(db, body.country_code)
    if "destination" not in profile["roles"]:
        raise ApiError(422, "validation_error", "Eligibility is recorded for destination countries.", fields={"country_code": "Not a destination."})
    rec, created = await compliance.open_record(db, product, profile["code"], auth.user)
    if created:
        await audit.record(db, "eligibility.opened", request=request, actor=auth.user, target_type="eligibility", target_id=rec["_id"],
                           before=None, after=compliance.eligibility_snapshot(rec), country=profile["code"], product_id=str(product["_id"]))
    return {"record": {"id": str(rec["_id"])}}


async def _eligibility_detail(db, rec: dict[str, Any], auth: Auth) -> dict[str, Any]:
    ctx = await compliance.review_context(db, rec)
    product = ctx["product"] or {}
    maker = await db.manufacturers.find_one({"_id": rec["manufacturer_id"]}, {"name": 1, "verification": 1}) or {}
    evidence_docs = [d async for d in db.controlled_documents.find({"_id": {"$in": [e["document_id"] for e in rec.get("evidence", [])]}})]
    names = await _names(db, {rec.get("reviewer_id")} | registry.people(evidence_docs))
    profile = ctx["profile"]
    return {
        "id": str(rec["_id"]), "status": rec["status"], "version": rec["version"],
        "product": {"id": str(rec["product_id"]), "name": product.get("name"), "strength": product.get("strength"), "generic_name": product.get("generic_name"),
                    "dosage_form": product.get("dosage_form"), "therapeutic_category": product.get("therapeutic_category"), "status": product.get("status")},
        "manufacturer": {"id": str(rec["manufacturer_id"]), "name": maker.get("name"), "verification": (maker.get("verification") or {}).get("status", "unverified")},
        "country": {"code": rec["country_code"], "name": profile["name"] if profile else rec["country_code"],
                    "verification_status": profile["verification_status"] if profile else None, "rules_version": profile["rules_version"] if profile else None},
        "origins": [{"code": o["code"], "name": o["name"], "verification_status": o["verification_status"]} for o in ctx["origins"]],
        "registration": {"status": rec["registration_status"], "number": rec.get("registration_number"), "expiry": _day(rec.get("registration_expiry"))},
        "note": rec.get("note"), "reviewer": names.get(rec.get("reviewer_id")), "decided_at": accounts.iso(rec.get("decided_at")),
        "approved_at": accounts.iso(rec.get("approved_at")), "valid_until": _day(rec.get("valid_until")), "rules_version": rec.get("rules_version"),
        "rules_changed": ctx["rules_changed"],
        "requirements": compliance.public_checks(ctx["checks"]), "restrictions": ctx["restrictions"], "approval_problems": ctx["approval_problems"],
        "evidence": [registry.view(d, staff=True, names=names) for d in evidence_docs],
        "history": await history(db, "eligibility", rec["_id"]),
        "can_decide": P.COMPLIANCE_MANAGE in auth.permissions, "decisions": list(ELIGIBILITY_DECISIONS),
    }


async def _record(db, record_id: str) -> dict[str, Any]:
    rec = await db.product_eligibility.find_one({"_id": _oid(record_id, "Record")})
    if rec is None:
        raise ApiError(404, "not_found", "Record not found.")
    return rec


@router.get("/eligibility/{record_id}")
async def get_eligibility(record_id: str, db: DbDep, auth: View) -> dict:
    await compliance.expire_due(db)
    return {"record": await _eligibility_detail(db, await _record(db, record_id), auth)}


@router.post("/eligibility/{record_id}/decision")
async def decide_eligibility(record_id: str, body: EligibilityDecisionIn, request: Request, db: DbDep, settings: SettingsDep, auth: Manage) -> dict:
    rec = await compliance.decide(db, settings, await _record(db, record_id), body, auth.user, request)
    return {"record": await _eligibility_detail(db, rec, auth)}


# ---------------------------------------------------------------- export documents


async def _checklist(db, shipment_id: ObjectId, auth: Auth) -> dict:
    s = await db.shipments.find_one({"_id": shipment_id})
    if s is None:
        raise ApiError(404, "not_found", "Shipment not found.")
    rows = await compliance.export_checklist(db, s, await db.orders.find_one({"_id": s["order_id"]}))
    return {"items": rows, "problems": compliance.export_problems(rows), "can_manage": P.SHIPMENTS_MANAGE in auth.permissions,
            "can_upload": registry.can(registry.MANAGE, "shipment", auth.permissions)}


@router.get("/shipments/{shipment_id}/export-documents")
async def export_documents(shipment_id: str, db: DbDep, auth: ViewShipment) -> dict:
    return await _checklist(db, _oid(shipment_id, "Shipment"), auth)


@router.post("/export-documents/{row_id}")
async def set_export_document(row_id: str, body: ExportNotApplicableIn, request: Request, db: DbDep, auth: ManageShipment) -> dict:
    row = await db.export_documents.find_one({"_id": _oid(row_id, "Export document")})
    if row is None:
        raise ApiError(404, "not_found", "Export document not found.")
    if body.not_applicable and row["mandatory"]:
        raise ApiError(409, "mandatory_document", "This document is mandatory for the shipment, so it cannot be marked as not needed.")
    updated = await db.export_documents.find_one_and_update(
        {"_id": row["_id"]}, {"$set": {"not_applicable": body.not_applicable, "not_applicable_reason": body.reason if body.not_applicable else None,
                                       "updated_at": datetime.now(UTC)}}, return_document=ReturnDocument.AFTER)
    snap = lambda r: {"document_type": r["document_type"], "not_applicable": r["not_applicable"], "not_applicable_reason": r.get("not_applicable_reason")}  # noqa: E731
    await audit.record(db, "export_document.updated", request=request, actor=auth.user, target_type="shipment", target_id=row["shipment_id"],
                       before=snap(row), after=snap(updated), reason=body.reason, document_type=row["document_type"])
    return await _checklist(db, row["shipment_id"], auth)



# ---------------------------------------------------------------- P5-C: minimum remaining shelf life (app/shelf_life.py)


async def _rule(db, rule_id: str) -> dict[str, Any]:
    rule = await db.shelf_life_rules.find_one({"_id": _oid(rule_id, "Rule")})
    if rule is None:
        raise ApiError(404, "not_found", "Rule not found.")
    return rule


async def _rule_view(db, rule: dict[str, Any]) -> dict[str, Any]:
    ids = {rule.get("proposed_by"), rule.get("decided_by"), *(h.get("actor_id") for h in rule.get("history", []))}
    return shelf_life.view(rule, await _names(db, ids))


@router.get("/shelf-life-rules")
async def list_shelf_life_rules(db: DbDep, auth: View, market: Annotated[str | None, Query(max_length=40)] = None,
                                status: Annotated[str | None, Query(pattern="^(proposed|approved|rejected|retired)$")] = None) -> dict:
    """Every rule (newest first) and, per market, whether an approved rule for all products is in place. A market or
    product with no approved rule is *unconfigured*: dispatch there is blocked until Compliance approves one."""
    query: dict[str, Any] = {}
    if market:
        query["market"] = market
    if status:
        query["status"] = status
    rows = [r async for r in db.shelf_life_rules.find(query).sort("created_at", -1).limit(500)]
    ids = {x for r in rows for x in (r.get("proposed_by"), r.get("decided_by"))}
    names = await _names(db, ids)
    from ..domain import MARKETS

    today = datetime.now(UTC)
    coverage = {mk: bool(await db.shelf_life_rules.count_documents(
        {"market": mk, "scope": "market", "status": "approved", "effective_from": {"$lte": today}}, limit=1)) for mk in MARKETS}
    products = [{"id": str(x["_id"]), "name": x["name"]} async for x in db.products.find({}, {"name": 1}).sort("name", 1).limit(1000)]
    categories = sorted(c for c in await db.products.distinct("therapeutic_category") if c)
    return {"items": [shelf_life.view(r, names) for r in rows], "market_rule_in_place": coverage, "markets": list(MARKETS),
            "products": products, "therapeutic_categories": categories, "can_manage": Permission.COMPLIANCE_MANAGE in auth.permissions,
            "me": str(auth.user["_id"])}


@router.post("/shelf-life-rules", status_code=201)
async def propose_shelf_life_rule(body: ShelfLifeRuleIn, request: Request, db: DbDep, auth: Manage) -> dict:
    now = datetime.now(UTC)
    product = None
    if body.product_id:
        product = await db.products.find_one({"_id": ObjectId(body.product_id)}, {"name": 1})
        if product is None:
            raise ApiError(422, "validation_error", "Choose an existing product.", fields={"product_id": "Choose an existing product."})
    rule = {"market": body.market, "scope": body.scope, "product_id": product["_id"] if product else None,
            "product_name": product["name"] if product else None, "therapeutic_category": body.therapeutic_category,
            "min_remaining_days": body.min_remaining_days, "basis": body.basis, "effective_from": shelf_life.as_datetime(body.effective_from),
            "status": "proposed", "proposed_by": auth.user["_id"], "proposed_at": now, "decided_by": None, "decided_at": None,
            "decision_note": None, "history": [{"status": "proposed", "note": body.basis[:2000], "actor_id": auth.user["_id"], "at": now}],
            "version": 1, "created_at": now, "updated_at": now}
    rule["_id"] = (await db.shelf_life_rules.insert_one(rule)).inserted_id
    await audit.record(db, "shelf_life.proposed", request=request, actor=auth.user, target_type="shelf_life_rule", target_id=rule["_id"],
                       after={k: rule[k] for k in ("market", "scope", "min_remaining_days", "therapeutic_category")},
                       product=rule["product_name"], effective_from=body.effective_from.isoformat())
    return {"rule": await _rule_view(db, rule)}


@router.post("/shelf-life-rules/{rule_id}/decision")
async def decide_shelf_life_rule(rule_id: str, body: ShelfLifeDecisionIn, request: Request, db: DbDep, auth: Manage) -> dict:
    """Approve or reject a proposed rule. Four eyes: never the person who proposed it."""
    rule = await _rule(db, rule_id)
    if rule["proposed_by"] == auth.user["_id"]:
        await audit.record(db, "shelf_life.decision_refused", request=request, actor=auth.user, target_type="shelf_life_rule",
                           target_id=rule["_id"], reason="four_eyes")
        raise ApiError(403, "four_eyes", "You proposed this rule, so another compliance user has to decide it.")
    if rule["status"] != "proposed":
        raise ApiError(409, "invalid_transition", "This rule has already been decided.")
    now = datetime.now(UTC)
    target = "approved" if body.decision == "approve" else "rejected"
    event = audit.build_event(f"shelf_life.{target}", request=request, actor=auth.user, target_type="shelf_life_rule", target_id=rule["_id"],
                              before={"status": "proposed"}, after={"status": target}, reason=body.note, market=rule["market"],
                              scope=rule["scope"], min_remaining_days=rule["min_remaining_days"])
    updated = await audited.apply(
        db, "shelf_life_rules", query={"_id": rule["_id"], "status": "proposed", "version": body.version, "proposed_by": {"$ne": auth.user["_id"]}},
        update={"$set": {"status": target, "decided_by": auth.user["_id"], "decided_at": now, "decision_note": body.note, "updated_at": now},
                "$inc": {"version": 1}, "$push": {"history": {"status": target, "note": body.note, "actor_id": auth.user["_id"], "at": now}}},
        event=event)
    if updated is None:
        raise ApiError(409, "stale_version", "This rule has changed. Reload it.")
    return {"rule": await _rule_view(db, updated)}


@router.post("/shelf-life-rules/{rule_id}/retire")
async def retire_shelf_life_rule(rule_id: str, body: ShelfLifeRetireIn, request: Request, db: DbDep, auth: Manage) -> dict:
    """Stop applying an approved rule (for example when the requirement changes). Retiring only makes dispatch stricter:
    without another approved rule the product is unconfigured again and its dispatch is blocked."""
    rule = await _rule(db, rule_id)
    if rule["status"] != "approved":
        raise ApiError(409, "invalid_transition", "Only an approved rule can be retired.")
    now = datetime.now(UTC)
    event = audit.build_event("shelf_life.retired", request=request, actor=auth.user, target_type="shelf_life_rule", target_id=rule["_id"],
                              before={"status": "approved"}, after={"status": "retired"}, reason=body.reason, market=rule["market"])
    updated = await audited.apply(
        db, "shelf_life_rules", query={"_id": rule["_id"], "status": "approved", "version": body.version},
        update={"$set": {"status": "retired", "updated_at": now}, "$inc": {"version": 1},
                "$push": {"history": {"status": "retired", "note": body.reason, "actor_id": auth.user["_id"], "at": now}}},
        event=event)
    if updated is None:
        raise ApiError(409, "stale_version", "This rule has changed. Reload it.")
    return {"rule": await _rule_view(db, updated)}
