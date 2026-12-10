"""The signed-in buyer's own company file. The company is always taken from the
session, never from the URL, so one buyer can never reach another's data."""

from datetime import UTC, datetime
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile

from .. import accounts, audit, documents, ratelimit
from ..deps import Auth, DbDep, SettingsDep, csrf_protect, require_permission
from ..domain import VerificationStatus
from ..errors import ApiError
from ..models import ResubmitIn
from ..security.rbac import Permission

router = APIRouter(prefix="/api/buyer", tags=["buyer"], dependencies=[Depends(csrf_protect)])

ViewOwn = Annotated[Auth, Depends(require_permission(Permission.ORG_VIEW_OWN))]
ManageOwn = Annotated[Auth, Depends(require_permission(Permission.ORG_MANAGE_OWN))]

UPLOAD_ALLOWED = {VerificationStatus.PENDING, VerificationStatus.INFO_REQUESTED, VerificationStatus.APPROVED}


def file_response(doc: dict[str, Any], data: bytes) -> Response:
    name = doc["filename"]
    ascii_name = name.encode("ascii", "replace").decode().replace('"', "")
    return Response(
        content=data,
        media_type=doc["metadata"]["content_type"],
        headers={
            "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cache-Control": "private, no-store",
        },
    )


async def _own_org(db, auth: Auth) -> dict[str, Any]:
    org = await db.organizations.find_one({"_id": auth.user.get("organization_id")})
    if org is None:
        raise ApiError(404, "not_found", "No company is linked to this account.")
    return org


def organization_detail(org: dict[str, Any]) -> dict[str, Any]:
    v = org["verification"]
    return {
        **accounts.organization_summary(org),  # type: ignore[arg-type]
        "country": org["country"],
        "country_other": org.get("country_other"),
        "address": org["address"],
        "registration_number": org["registration_number"],
        "tax_id": org.get("tax_id"),
        "importer_licence": org.get("importer_licence"),
        "business_category": org["business_category"],
        "product_interests": org["product_interests"],
        "submitted_at": accounts.iso(v.get("submitted_at")),
        "decided_at": accounts.iso(v.get("decided_at")),
        "history": [{"status": h["status"], "note": h.get("note"), "at": accounts.iso(h["at"])} for h in v["history"]],
    }


@router.get("/organization")
async def get_organization(db: DbDep, auth: ViewOwn) -> dict:
    org = await _own_org(db, auth)
    return {"organization": organization_detail(org), "documents": await documents.list_for(db, org["_id"])}


@router.post("/organization/documents", status_code=201)
async def upload_documents(
    request: Request,
    db: DbDep,
    settings: SettingsDep,
    auth: ManageOwn,
    documents_: Annotated[list[UploadFile], File(alias="documents")],
    document_types: Annotated[list[str], Form()],
) -> dict:
    await ratelimit.enforce(db, "upload-user", str(auth.user["_id"]), limit=30, window_seconds=3600)
    org = await _own_org(db, auth)
    if org["verification"]["status"] not in UPLOAD_ALLOWED:
        raise ApiError(409, "invalid_state", "Documents cannot be added while your account is in this state.")
    files = await documents.validate_uploads(settings, documents_, document_types, required=True)
    if await documents.count_for(db, org["_id"]) + len(files) > settings.max_documents_per_organization:
        raise ApiError(409, "too_many_documents", "Your company has reached the document limit. Contact us to remove old files.")
    ids = await documents.store(db, files, organization_id=org["_id"], uploaded_by=auth.user["_id"])
    await audit.record(db, "document.uploaded", request=request, actor=auth.user, target_type="organization",
                       target_id=org["_id"], documents=[str(i) for i in ids])
    return {"documents": await documents.list_for(db, org["_id"])}


@router.get("/organization/documents/{document_id}")
async def download_document(document_id: str, request: Request, db: DbDep, auth: ViewOwn) -> Response:
    org = await _own_org(db, auth)
    doc, data = await documents.open_for(db, org["_id"], document_id)
    await audit.record(db, "document.downloaded", request=request, actor=auth.user, target_type="organization",
                       target_id=org["_id"], document=document_id)
    return file_response(doc, data)


@router.post("/organization/resubmit")
async def resubmit(body: ResubmitIn, request: Request, db: DbDep, auth: ManageOwn) -> dict:
    org = await _own_org(db, auth)
    now = datetime.now(UTC)
    result = await db.organizations.update_one(
        {"_id": org["_id"], "verification.status": VerificationStatus.INFO_REQUESTED.value},
        {
            "$set": {"verification.status": VerificationStatus.PENDING.value, "verification.submitted_at": now,
                     "verification.note": None, "updated_at": now},
            "$push": {"verification.history": {"status": VerificationStatus.PENDING.value, "note": body.note,
                                               "actor_id": auth.user["_id"], "at": now}},
        },
    )
    if result.matched_count == 0:
        raise ApiError(409, "invalid_state", "Only an application with an information request can be resubmitted.")
    await audit.record(db, "buyer.resubmitted", request=request, actor=auth.user, target_type="organization", target_id=org["_id"])
    org = await _own_org(db, auth)
    return {"organization": organization_detail(org)}
