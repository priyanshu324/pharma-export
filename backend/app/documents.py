"""Buyer verification documents: validation and GridFS storage."""

import hashlib
import re
import unicodedata
from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from fastapi import UploadFile
from pymongo.asynchronous.database import AsyncDatabase

from .config import Settings
from .db import DOCUMENT_BUCKET, document_bucket
from .domain import DOCUMENT_TYPES, FILE_SIGNATURES
from .errors import ApiError
from .malware import check as malware_check

_EXT = {"application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg"}


class ValidatedFile:
    def __init__(self, data: bytes, content_type: str, filename: str, document_type: str) -> None:
        self.data = data
        self.content_type = content_type
        self.filename = filename
        self.document_type = document_type
        self.sha256 = hashlib.sha256(data).hexdigest()


def _sniff(data: bytes) -> str | None:
    for content_type, signatures in FILE_SIGNATURES.items():
        if any(data.startswith(sig) for sig in signatures):
            return content_type
    return None


def safe_filename(name: str | None, content_type: str) -> str:
    base = (name or "document").replace("\\", "/").rsplit("/", 1)[-1]
    base = unicodedata.normalize("NFKC", base)
    base = re.sub(r"[^\w.\- ()]+", "_", base).strip(" ._") or "document"
    stem = base.rsplit(".", 1)[0][:100]
    return f"{stem}{_EXT[content_type]}"


async def validate_uploads(
    settings: Settings, files: list[UploadFile], types: list[str], *, required: bool,
    allowed_types: tuple[str, ...] = DOCUMENT_TYPES,
) -> list[ValidatedFile]:
    files = [f for f in files if f.filename]
    if required and not files:
        raise ApiError(422, "validation_error", "Upload at least one supporting document.",
                       fields={"documents": "Upload at least one supporting document."})
    if len(files) != len(types):
        raise ApiError(422, "validation_error", "Each document needs a document type.",
                       fields={"documents": "Each document needs a document type."})
    if len(files) > settings.max_documents_per_request:
        raise ApiError(422, "validation_error", f"Upload at most {settings.max_documents_per_request} documents at once.",
                       fields={"documents": f"Upload at most {settings.max_documents_per_request} documents at once."})
    validated: list[ValidatedFile] = []
    for index, (upload, doc_type) in enumerate(zip(files, types, strict=True)):
        field = f"documents.{index}"
        if doc_type not in allowed_types:
            raise ApiError(422, "validation_error", "Choose a valid document type.", fields={field: "Choose a valid document type."})
        data = await upload.read(settings.max_upload_bytes + 1)
        if len(data) > settings.max_upload_bytes:
            limit_mb = settings.max_upload_bytes // (1024 * 1024)
            raise ApiError(413, "file_too_large", f"Each file must be {limit_mb} MB or smaller.", fields={field: f"Each file must be {limit_mb} MB or smaller."})
        if not data:
            raise ApiError(422, "validation_error", "This file is empty.", fields={field: "This file is empty."})
        # P8: scan every uploaded byte first (an infected file is quarantined whatever its type).
        await malware_check(data, settings, filename=(upload.filename or "upload")[:200], field=field)
        content_type = _sniff(data)
        if content_type is None:
            raise ApiError(415, "unsupported_file", "Upload PDF, JPEG or PNG files only.", fields={field: "Upload PDF, JPEG or PNG files only."})
        validated.append(ValidatedFile(data, content_type, safe_filename(upload.filename, content_type), doc_type))
    return validated


async def store(
    db: AsyncDatabase, files: list[ValidatedFile], *, organization_id: ObjectId, uploaded_by: ObjectId,
    bucket_name: str = DOCUMENT_BUCKET, metadata: dict[str, Any] | None = None,
) -> list[ObjectId]:
    bucket = document_bucket(db, bucket_name)
    ids: list[ObjectId] = []
    for f in files:
        file_id = await bucket.upload_from_stream(
            f.filename,
            f.data,
            metadata={
                "organization_id": organization_id,
                "uploaded_by": uploaded_by,
                "document_type": f.document_type,
                "content_type": f.content_type,
                "sha256": f.sha256,
                "size": len(f.data),
                **(metadata or {}),
            },
        )
        ids.append(file_id)
    return ids


async def count_for(db: AsyncDatabase, organization_id: ObjectId) -> int:
    return await db[f"{DOCUMENT_BUCKET}.files"].count_documents({"metadata.organization_id": organization_id})


async def list_for(db: AsyncDatabase, organization_id: ObjectId) -> list[dict[str, Any]]:
    return await list_files(db, DOCUMENT_BUCKET, {"metadata.organization_id": organization_id}, newest_first=True)


async def list_files(db: AsyncDatabase, bucket_name: str, query: dict[str, Any], *, newest_first: bool = False) -> list[dict[str, Any]]:
    cursor = db[f"{bucket_name}.files"].find(query).sort("uploadDate", -1 if newest_first else 1)
    return [
        {
            "id": str(doc["_id"]),
            "filename": doc["filename"],
            "document_type": doc["metadata"]["document_type"],
            "content_type": doc["metadata"]["content_type"],
            "size": doc["length"],
            "uploaded_at": doc["uploadDate"].astimezone(UTC).isoformat() if isinstance(doc["uploadDate"], datetime) else doc["uploadDate"],
        }
        async for doc in cursor
    ]


async def open_for(db: AsyncDatabase, organization_id: ObjectId, file_id: str) -> tuple[dict[str, Any], bytes]:
    return await open_file(db, DOCUMENT_BUCKET, {"metadata.organization_id": organization_id}, file_id)


async def open_file(db: AsyncDatabase, bucket_name: str, scope: dict[str, Any], file_id: str) -> tuple[dict[str, Any], bytes]:
    """Open a file only if it also matches `scope` (its owner), so ids from other owners look unknown."""
    if not ObjectId.is_valid(file_id):
        raise ApiError(404, "not_found", "Document not found.")
    doc = await db[f"{bucket_name}.files"].find_one({"_id": ObjectId(file_id), **scope})
    if doc is None:
        raise ApiError(404, "not_found", "Document not found.")
    stream = await document_bucket(db, bucket_name).open_download_stream(doc["_id"])
    data = await stream.read()
    return doc, data
