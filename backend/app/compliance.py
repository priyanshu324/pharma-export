"""Regulatory compliance: country profiles, the product-country eligibility matrix, export document
checklists, and the checks that stop quotations, orders and shipments while mandatory compliance work
is incomplete.

The software never decides that a product is legally approved for export or import. A product counts
as eligible for a country only while all of these hold:
  * a compliance reviewer recorded an approval, and it has not reached its review date;
  * the country's rules have not changed since that approval;
  * the country profiles involved (destination and export origin) are verified by compliance;
  * the manufacturer is verified; and
  * every mandatory document the rules name is on file, verified by a second person, and not expired.
Each failed condition is reported as a plain-language reason."""

from datetime import UTC, datetime, timedelta
from typing import Any

from bson import ObjectId
from fastapi import Request
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from . import audit, documents, registry
from .config import Settings
from .db import SHIPMENT_DOCUMENT_BUCKET
from .domain import COUNTRY_CODES, EXPORT_ISSUERS, REQUIRED_SHIPMENT_DOCUMENTS, SCOPE_OWNER, STANDARD_EXPORT_DOCUMENTS
from .domain import EligibilityStatus as ES
from .errors import ApiError
from .models_compliance import EligibilityDecisionIn

STATUS_TEXT = {
    "not_reviewed": "not reviewed", "information_required": "waiting for information", "under_review": "under review",
    "approved": "approved by compliance", "restricted": "restricted", "rejected": "rejected", "expired": "expired (due for review)",
}
PROFILE_TEXT = {"unverified": "not yet verified", "verified": "verified", "needs_review": "waiting for a review after a rule change"}
DOC_NAMES = {
    "coa": "certificate of analysis", "certificate_of_analysis": "certificate of analysis", "gmp": "GMP certificate",
    "gmp_certificate": "GMP certificate", "copp": "certificate of pharmaceutical product (CoPP)", "importer_licence": "importer licence",
    "product_registration": "product registration certificate", "marketing_authorisation": "marketing authorisation",
}
STATE_TEXT = {"missing": "is not on file", "pending": "has not been verified yet", "rejected": "was rejected in verification"}


def doc_name(document_type: str) -> str:
    return DOC_NAMES.get(document_type, document_type.replace("_", " "))


def code_for(country: str | None) -> str | None:
    if not country:
        return None
    return country if country in COUNTRY_CODES.values() else COUNTRY_CODES.get(country)


def product_name(product: dict[str, Any] | None) -> str:
    return registry.owner_label("product", product) or "A product"


async def profiles(db: AsyncDatabase, code: str | None) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """(destination profile, export-origin profiles other than the destination)."""
    dest = await db.country_profiles.find_one({"code": code}) if code else None
    origins = [p async for p in db.country_profiles.find({"roles": "export_origin", "code": {"$ne": code}}).sort("code", 1)]
    return dest, origins


def restrictions_for(profile: dict[str, Any], product: dict[str, Any]) -> list[dict[str, Any]]:
    category = (product.get("therapeutic_category") or "").casefold()
    return [
        r for r in profile["product_restrictions"]
        if (r.get("product_id") and r["product_id"] == product["_id"])
        or (r.get("therapeutic_category") and r["therapeutic_category"].casefold() == category)
    ]


async def requirement_checks(
    db: AsyncDatabase, profiles_: list[dict[str, Any]], scopes: tuple[str, ...], *,
    product: dict[str, Any] | None = None, organization_id: ObjectId | None = None, shipment_id: ObjectId | None = None,
) -> list[dict[str, Any]]:
    """One entry per requirement in scope: which document satisfies it and in what state."""
    owners = {"product": product["_id"] if product else None, "manufacturer": product.get("manufacturer_id") if product else None,
              "buyer": organization_id, "shipment": shipment_id}
    checks = []
    for p in profiles_:
        for req in p["required_documents"]:
            if req["scope"] not in scopes:
                continue
            doc = await registry.best(db, SCOPE_OWNER[req["scope"]], owners[req["scope"]], req["document_type"])
            checks.append({
                "country": p["name"], "country_code": p["code"], "requirement_id": str(req["id"]), "scope": req["scope"],
                "document_type": req["document_type"], "mandatory": req["mandatory"], "note": req.get("note"),
                "state": registry.state(doc) if doc else "missing",
                "document": {"id": str(doc["_id"]), "version": doc["version"], "title": doc["title"],
                             "expiry_date": doc["expiry_date"].date().isoformat() if doc.get("expiry_date") else None} if doc else None,
                "_doc": doc,
            })
    return checks


def check_problem(check: dict[str, Any], subject: str) -> str | None:
    if not check["mandatory"] or check["state"] == "verified":
        return None
    what = f"the {doc_name(check['document_type'])} required by the {check['country']} rules"
    if check["state"] == "expired":
        return f"{subject}: {what} expired on {check['document']['expiry_date']}. Upload the current one and have it verified."
    return f"{subject}: {what} {STATE_TEXT[check['state']]}."


def subject_for(scope: str, product: dict[str, Any] | None) -> str:
    return {"product": product_name(product), "manufacturer": f"The manufacturer of {product_name(product)}",
            "buyer": "The buyer company", "shipment": "This shipment"}[scope]


def public_checks(checks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in c.items() if k != "_doc"} for c in checks]


def _unverified(profiles_: list[dict[str, Any]]) -> list[str]:
    return [f"The {p['name']} country profile is {PROFILE_TEXT[p['verification_status']]}. Compliance has to review and verify its rules first."
            for p in profiles_ if p["verification_status"] != "verified"]


async def _manufacturer_problem(db: AsyncDatabase, product: dict[str, Any]) -> str | None:
    m = await db.manufacturers.find_one({"_id": product.get("manufacturer_id")}, {"name": 1, "verification": 1})
    status = ((m or {}).get("verification") or {}).get("status", "unverified")
    if status != "verified":
        return f"{product_name(product)}: the manufacturer {(m or {}).get('name', '')} is not verified (status: {status}).".replace("  ", " ")
    return None


def _dedupe(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


# ---------------------------------------------------------------- eligibility


def eligibility_snapshot(rec: dict[str, Any]) -> dict[str, Any]:
    day = lambda v: v.date().isoformat() if v else None  # noqa: E731
    return {"status": rec["status"], "registration_status": rec["registration_status"], "registration_number": rec.get("registration_number"),
            "registration_expiry": day(rec.get("registration_expiry")), "valid_until": day(rec.get("valid_until")),
            "rules_version": rec.get("rules_version"), "evidence": [str(e["document_id"]) for e in rec.get("evidence", [])], "note": rec.get("note")}


async def open_record(db: AsyncDatabase, product: dict[str, Any], code: str, actor: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """The product's eligibility record for the country, created as not reviewed if missing. Returns (record, created)."""
    now = datetime.now(UTC)
    before = await db.product_eligibility.find_one({"product_id": product["_id"], "country_code": code})
    if before:
        return before, False
    rec = await db.product_eligibility.find_one_and_update(
        {"product_id": product["_id"], "country_code": code},
        {"$setOnInsert": {"product_id": product["_id"], "manufacturer_id": product["manufacturer_id"], "country_code": code,
                          "registration_status": "unknown", "registration_number": None, "registration_expiry": None,
                          "status": ES.NOT_REVIEWED.value, "note": None, "reviewer_id": None, "decided_at": None, "approved_at": None,
                          "valid_until": None, "rules_version": None, "evidence": [], "created_by": actor["_id"], "version": 1,
                          "created_at": now, "updated_at": now}},
        upsert=True, return_document=ReturnDocument.AFTER,
    )
    return rec, True


async def review_context(db: AsyncDatabase, rec: dict[str, Any]) -> dict[str, Any]:
    """Everything a reviewer needs to see before deciding, and what stops an approval right now."""
    product = await db.products.find_one({"_id": rec["product_id"]})
    dest, origins = await profiles(db, rec["country_code"])
    involved = [p for p in [dest, *origins] if p]
    checks = await requirement_checks(db, involved, ("product", "manufacturer"), product=product) if product else []
    restrictions = [{"country": p["name"], "rule": r["rule"]} for p in involved for r in restrictions_for(p, product)] if product else []
    problems: list[str] = []
    if dest is None:
        problems.append("There is no country profile for this destination.")
    problems += _unverified(involved)
    if product is None or product.get("status") == "archived":
        problems.append("The product is archived or missing.")
    else:
        problem = await _manufacturer_problem(db, product)
        if problem:
            problems.append(problem)
        problems += [p for c in checks if (p := check_problem(c, subject_for(c["scope"], product)))]
    stale = rec["status"] == ES.APPROVED and dest is not None and rec.get("rules_version") != dest["rules_version"]
    return {"product": product, "profile": dest, "origins": origins, "checks": checks, "restrictions": restrictions,
            "approval_problems": _dedupe(problems), "rules_changed": stale}


async def decide(db: AsyncDatabase, settings: Settings, rec: dict[str, Any], body: EligibilityDecisionIn, actor: dict[str, Any],
                 request: Request) -> dict[str, Any]:
    if body.version != rec["version"]:
        raise ApiError(409, "conflict", "This record has changed since you opened it. Reload it.")
    if body.registration_status == "registered":
        missing = {k: "Required for a registered product." for k in ("registration_number", "registration_expiry") if not getattr(body, k)}
        if missing:
            raise ApiError(422, "validation_error", "Enter the registration number and its expiry date.", fields=missing)
        if body.registration_expiry < datetime.now(UTC).date():
            raise ApiError(422, "validation_error", "This registration has already expired.", fields={"registration_expiry": "Already expired."})
    now = datetime.now(UTC)
    fields: dict[str, Any] = {
        "status": body.status, "registration_status": body.registration_status, "registration_number": body.registration_number,
        "registration_expiry": registry.day_start(body.registration_expiry) if body.registration_expiry else None,
        "note": body.note, "reviewer_id": actor["_id"], "decided_at": now, "updated_at": now,
        "approved_at": None, "valid_until": None, "rules_version": None, "evidence": [],
    }
    if body.status == ES.APPROVED:
        ctx = await review_context(db, rec)
        problems = list(ctx["approval_problems"])
        if body.registration_status not in ("registered", "not_required"):
            problems.append("Record the registration as registered (with its number and expiry) or as not required. "
                            "An unknown, pending or missing registration cannot be approved.")
        if ctx["restrictions"] and not body.restrictions_acknowledged:
            problems.append("Confirm that you checked the country restrictions that apply to this product.")
        if problems:
            raise ApiError(409, "approval_blocked", "This product cannot be approved for this country yet.", reasons=_dedupe(problems))
        evidence = [c["_doc"] for c in ctx["checks"] if c["state"] == "verified"]
        limits = [now + timedelta(days=settings.eligibility_review_days)]
        if fields["registration_expiry"]:
            limits.append(fields["registration_expiry"] + timedelta(days=1))
        limits += [d["expiry_date"] + timedelta(days=1) for d in evidence if d.get("expiry_date")]
        fields.update({
            "approved_at": now, "valid_until": min(limits), "rules_version": ctx["profile"]["rules_version"],
            "evidence": [{"document_id": d["_id"], "document_type": d["document_type"], "version": d["version"], "expiry_date": d.get("expiry_date")}
                         for d in evidence],
        })
    # P6: the decision and its audit event are stored together (app/audited.py).
    from . import audited

    event = audit.build_event(f"eligibility.{body.status}", request=request, actor=actor, target_type="eligibility", target_id=rec["_id"],
                              before=eligibility_snapshot(rec), after=eligibility_snapshot({**rec, **fields, "version": rec["version"] + 1}),
                              reason=body.note, country=rec["country_code"], product_id=str(rec["product_id"]))
    updated = await audited.apply(db, "product_eligibility", query={"_id": rec["_id"], "version": rec["version"]},
                                  update={"$set": fields, "$inc": {"version": 1}}, event=event)
    if updated is None:
        raise ApiError(409, "conflict", "This record has changed since you opened it. Reload it.")
    return updated


async def expire_due(db: AsyncDatabase) -> int:
    """Approvals past their review date (or the expiry of the registration or documents they rest on) become expired."""
    now = datetime.now(UTC)
    count = 0
    async for rec in db.product_eligibility.find({"status": ES.APPROVED.value, "valid_until": {"$lte": now}}):
        updated = await db.product_eligibility.find_one_and_update(
            {"_id": rec["_id"], "status": ES.APPROVED.value, "valid_until": {"$lte": now}},
            {"$set": {"status": ES.EXPIRED.value, "updated_at": now}, "$inc": {"version": 1}}, return_document=ReturnDocument.AFTER)
        if updated:
            count += 1
            await audit.record(db, "eligibility.expired", target_type="eligibility", target_id=rec["_id"],
                               before=eligibility_snapshot(rec), after=eligibility_snapshot(updated),
                               reason="The approval reached its review date or the expiry of the registration or documents it was based on.",
                               country=rec["country_code"], product_id=str(rec["product_id"]))
    return count


# ---------------------------------------------------------------- the gate


async def blocks_for(db: AsyncDatabase, *, product_ids: list[ObjectId], destination: str | None, organization_id: ObjectId | None) -> list[str]:
    """Every reason a quotation, order or shipment for these products cannot progress. Empty means no block."""
    await expire_due(db)
    code = code_for(destination)
    dest, origins = await profiles(db, code)
    if dest is None:
        return [f"There is no compliance country profile for {destination or 'this destination'}. Compliance has to add and verify one first."]
    involved = [dest, *origins]
    reasons = _unverified(involved)
    ids = list(dict.fromkeys(ObjectId(p) if isinstance(p, str) else p for p in product_ids))
    products = {p["_id"]: p async for p in db.products.find({"_id": {"$in": ids}})}
    records = {r["product_id"]: r async for r in db.product_eligibility.find({"product_id": {"$in": ids}, "country_code": dest["code"]})}
    for pid in ids:
        product = products.get(pid)
        name = product_name(product)
        rec = records.get(pid)
        status = rec["status"] if rec else ES.NOT_REVIEWED.value
        if status != ES.APPROVED:
            reason = f"{name}: eligibility for {dest['name']} is {STATUS_TEXT[status]}. A compliance reviewer has to approve it first."
            if rec and rec.get("note") and status in (ES.RESTRICTED, ES.REJECTED, ES.INFORMATION_REQUIRED):
                reason += f" Reviewer's note: {rec['note']}"
            reasons.append(reason)
            continue
        if rec.get("rules_version") != dest["rules_version"]:
            reasons.append(f"{name}: the {dest['name']} rules changed after this product was approved, so it has to be reviewed again.")
        if product is None:
            continue
        problem = await _manufacturer_problem(db, product)
        if problem:
            reasons.append(problem)
        for c in await requirement_checks(db, involved, ("product", "manufacturer"), product=product):
            if (p := check_problem(c, subject_for(c["scope"], product))):
                reasons.append(p)
    for c in await requirement_checks(db, involved, ("buyer",), organization_id=organization_id):
        if (p := check_problem(c, "The buyer company")):
            reasons.append(p)
    return _dedupe(reasons)


def raise_if_blocked(reasons: list[str], action: str) -> None:
    if reasons:
        noun = "check is" if len(reasons) == 1 else "checks are"
        raise ApiError(409, "compliance_blocked", f"{action} is blocked: {len(reasons)} compliance {noun} incomplete.", reasons=reasons)


# ---------------------------------------------------------------- export document checklist


async def export_checklist(db: AsyncDatabase, shipment: dict[str, Any], order: dict[str, Any]) -> list[dict[str, Any]]:
    """The shipment's export documents: the standard set plus any the destination's rules name.

    Records are created on first use; the documents themselves are uploaded as controlled documents
    of the shipment (never generated here), and a row's state follows the current version on file."""
    now = datetime.now(UTC)
    dest, _ = await profiles(db, code_for(order["destination_country"]))
    rules = {r["document_type"]: r for r in (dest or {}).get("required_documents", []) if r["scope"] == "shipment" and r["document_type"] in EXPORT_ISSUERS}
    for doc_type in dict.fromkeys([*STANDARD_EXPORT_DOCUMENTS, *rules]):
        rule = rules.get(doc_type)
        mandatory = doc_type in REQUIRED_SHIPMENT_DOCUMENTS or bool(rule and rule["mandatory"])
        await db.export_documents.update_one(
            {"shipment_id": shipment["_id"], "document_type": doc_type},
            {"$setOnInsert": {"shipment_id": shipment["_id"], "order_id": order["_id"], "document_type": doc_type,
                              "issuer_type": EXPORT_ISSUERS[doc_type], "not_applicable": False, "not_applicable_reason": None, "created_at": now},
             "$set": {"mandatory": mandatory, "source": "country_rule" if rule else "standard", "updated_at": now}},
            upsert=True,
        )
    attached = {d["document_type"] for d in await documents.list_files(db, SHIPMENT_DOCUMENT_BUCKET, {"metadata.shipment_id": shipment["_id"]})}
    rows = []
    async for row in db.export_documents.find({"shipment_id": shipment["_id"]}).sort("_id", 1):
        doc = await registry.best(db, "shipment", shipment["_id"], row["document_type"])
        if row["not_applicable"]:
            state = "not_applicable"
        elif doc:
            state = registry.state(doc)
        else:
            state = "attached" if row["document_type"] in attached else "missing"
        rule = rules.get(row["document_type"])
        rows.append({
            "id": str(row["_id"]), "document_type": row["document_type"], "issuer_type": row["issuer_type"], "mandatory": row["mandatory"],
            "source": row["source"], "rule_note": rule.get("note") if rule else None, "not_applicable": row["not_applicable"],
            "not_applicable_reason": row.get("not_applicable_reason"), "state": state,
            "document": registry.view(doc, staff=True) if doc else None,
        })
    return rows


def export_problems(rows: list[dict[str, Any]]) -> list[str]:
    """Mandatory documents a country rule names must be verified and current before the shipment can be ready or leave.
    The standard commercial invoice and packing list are checked separately (they may be Phase 6 shipment attachments)."""
    problems = []
    for r in rows:
        if r["mandatory"] and r["source"] == "country_rule" and r["state"] != "verified":
            state = {"missing": "is not on file", "attached": "is attached but not in the controlled register", "pending": "has not been verified yet",
                     "expired": "has expired", "rejected": "was rejected in verification"}.get(r["state"], r["state"])
            problems.append(f"This shipment: the {doc_name(r['document_type'])} required by the destination's rules {state}.")
    return problems


# ---------------------------------------------------------------- views


def profile_view(p: dict[str, Any], names: dict[ObjectId, str], products: dict[ObjectId, str] | None = None) -> dict[str, Any]:
    products = products or {}
    return {
        "code": p["code"], "name": p["name"], "roles": p["roles"], "authority": p["authority"],
        "product_registration_requirements": p.get("product_registration_requirements"),
        "importer_licence_requirements": p.get("importer_licence_requirements"),
        "required_documents": [{"id": str(r["id"]), "scope": r["scope"], "document_type": r["document_type"], "mandatory": r["mandatory"],
                                "note": r.get("note")} for r in p["required_documents"]],
        "product_restrictions": [{"id": str(r["id"]), "product_id": str(r["product_id"]) if r.get("product_id") else None,
                                  "product": products.get(r.get("product_id")), "therapeutic_category": r.get("therapeutic_category"),
                                  "rule": r["rule"]} for r in p["product_restrictions"]],
        "source_references": [{"id": str(s["id"]), "title": s["title"], "url": s.get("url"),
                               "accessed_on": s["accessed_on"].date().isoformat() if s.get("accessed_on") else None} for s in p["source_references"]],
        "verification_status": p["verification_status"], "review_note": p.get("review_note"),
        "last_reviewed_at": p["last_reviewed_at"].astimezone(UTC).isoformat() if p.get("last_reviewed_at") else None,
        "reviewed_by": names.get(p.get("reviewed_by")), "version": p["version"], "rules_version": p["rules_version"],
        "updated_at": p["updated_at"].astimezone(UTC).isoformat(),
    }


def profile_snapshot(p: dict[str, Any]) -> dict[str, Any]:
    return audit.jsonable({k: p.get(k) for k in ("name", "roles", "authority", "product_registration_requirements", "importer_licence_requirements",
                                                 "required_documents", "product_restrictions", "source_references", "verification_status",
                                                 "version", "rules_version")})
