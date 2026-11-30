"""Persistence for the document_raw_extractions lifecycle.

One record is created immediately after upload and its single status moves
through UPLOADED -> PROCESSING -> COMPLETED / PARTIALLY_COMPLETED / FAILED.
"""

from datetime import datetime, timezone
from typing import Any

from bson import ObjectId
from pymongo.collection import Collection

from app.core.config import settings
from app.db.mongo import get_raw_extractions_collection

PROCESSING_STATUSES = {
    "UPLOADED",
    "PROCESSING",
    "COMPLETED",
    "PARTIALLY_COMPLETED",
    "FAILED",
}
EXTRACTION_METHODS = {"PYMUPDF", "PYTHON_DOCX", "PDFPLUMBER", "PYPDF"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _oid(value: str | ObjectId | None) -> ObjectId:
    if isinstance(value, ObjectId):
        return value
    if value is None:
        raise ValueError("A MongoDB ObjectId is required.")
    return ObjectId(str(value))


class RawExtractionStore:
    def __init__(self, collection: Collection | None = None) -> None:
        self.collection = collection if collection is not None else get_raw_extractions_collection()

    def start(
        self,
        *,
        filename: str,
        file_url: str,
        file_type: str,
        file_size: int,
        uploaded_at: datetime | None = None,
        organization_id: str | ObjectId | None = None,
        document_master_id: str | ObjectId | None = None,
        created_by: str | ObjectId | None = None,
        entity_type: str | None = None,
        entity_id: str | ObjectId | None = None,
        extraction_method: str | None = None,
        extraction_id: ObjectId | None = None,
        previous_document_record_id: str | ObjectId | None = None,
        gridfs_id: ObjectId | str | None = None,
    ) -> ObjectId:
        """Create the record in UPLOADED state before processing starts."""
        now = _now()
        document: dict[str, Any] = {
            "_id": extraction_id or ObjectId(),
            "organizationId": _oid(organization_id or settings.DEFAULT_ORGANIZATION_ID),
            "documentMasterId": _oid(document_master_id or settings.DEFAULT_DOCUMENT_MASTER_ID),
            "documentFile": {
                "fileName": filename,
                "fileUrl": file_url,
                "fileType": file_type,
                "fileSize": int(file_size),
                "uploadedAt": uploaded_at or now,
            },
        }
        if gridfs_id is not None:
            document["documentFile"]["gridfsId"] = _oid(gridfs_id)

        document.update(
            {
                "processingStatus": "UPLOADED",
                "rawExtractedContent": "",
                "failureDetails": None,
                "warnings": [],
                "isDeleted": False,
                "createdBy": _oid(created_by or settings.DEFAULT_USER_ID),
                "createdAt": now,
                "updatedBy": _oid(created_by or settings.DEFAULT_USER_ID),
                "updatedAt": now,
            }
        )
        if entity_type and entity_id:
            document["entityType"] = entity_type
            document["entityId"] = _oid(entity_id)
        if previous_document_record_id is not None:
            document["previousDocumentRecordId"] = _oid(previous_document_record_id)
        if extraction_method:
            if extraction_method not in EXTRACTION_METHODS:
                raise ValueError(f"Unsupported extraction method: {extraction_method}")
            document["extractionDetails"] = {
                "extractionMethod": extraction_method,
                "extractionStatus": "PENDING",
                "totalPages": 0,
                "extractedPages": 0,
                "extractedAt": None,
            }

        self.collection.insert_one(document)
        return document["_id"]

    def set_status(self, extraction_id: ObjectId | None, status: str) -> None:
        if extraction_id is None:
            return
        if status not in PROCESSING_STATUSES:
            raise ValueError(f"Invalid processing status: {status}")
        self.collection.update_one(
            {"_id": _oid(extraction_id)},
            {"$set": {"processingStatus": status, "updatedAt": _now()}},
        )

    def save_extracted_text(
        self,
        extraction_id: ObjectId | None,
        *,
        raw_text: str,
        extraction_method: str,
        total_pages: int,
        extracted_pages: int,
        warnings: list[str] | None = None,
    ) -> None:
        """Store PyMuPDF output verbatim in rawExtractedContent."""
        if extraction_id is None:
            return
        if extraction_method not in EXTRACTION_METHODS:
            raise ValueError(f"Unsupported extraction method: {extraction_method}")

        if extracted_pages == 0:
            extraction_status = "FAILED"
        elif extracted_pages < total_pages or warnings:
            extraction_status = "PARTIALLY_COMPLETED"
        else:
            extraction_status = "COMPLETED"

        update: dict[str, Any] = {
            "$set": {
                "rawExtractedContent": raw_text,
                "extractionDetails": {
                    "extractionMethod": extraction_method,
                    "extractionStatus": extraction_status,
                    "totalPages": int(total_pages),
                    "extractedPages": int(extracted_pages),
                    "extractedAt": _now(),
                },
                "warnings": warnings or [],
                "updatedAt": _now(),
            }
        }
        if extraction_status == "FAILED":
            update["$set"]["processingStatus"] = "FAILED"
        elif extraction_status == "PARTIALLY_COMPLETED":
            update["$set"]["processingStatus"] = "PARTIALLY_COMPLETED"

        self.collection.update_one({"_id": _oid(extraction_id)}, update)

    def complete(
        self,
        extraction_id: ObjectId | None,
        *,
        warnings: list[str] | None = None,
    ) -> None:
        if extraction_id is None:
            return
        current = self.collection.find_one(
            {"_id": _oid(extraction_id)}, {"processingStatus": 1}
        )
        # Do not overwrite a partial result with a full-success status.
        status = "PARTIALLY_COMPLETED" if current and current.get("processingStatus") == "PARTIALLY_COMPLETED" else "COMPLETED"
        update: dict[str, Any] = {
            "$set": {
                "processingStatus": status,
                "warnings": warnings or [],
                "updatedAt": _now(),
            }
        }
        self.collection.update_one({"_id": _oid(extraction_id)}, update)

    def fail(
        self,
        extraction_id: ObjectId | None,
        *,
        error_code: str,
        error_message: str,
    ) -> None:
        if extraction_id is None:
            return
        self.collection.update_one(
            {"_id": _oid(extraction_id)},
            {
                "$set": {
                    "processingStatus": "FAILED",
                    "failureDetails": {
                        "errorCode": error_code,
                        "errorMessage": str(error_message)[:2000],
                        "failedAt": _now(),
                    },
                    "updatedAt": _now(),
                }
            },
        )

    def update_prompt(
        self, extraction_id: ObjectId | None, prompt: dict[str, Any] | None
    ) -> None:
        """Persist prompt provenance on the raw extraction record."""
        if extraction_id is None or not prompt:
            return
        update: dict[str, Any] = {
            "promptId": str(prompt["promptId"]) if prompt.get("promptId") else prompt.get("promptId"),
            "promptVersion": int(prompt.get("promptVersion") or 0),
            "promptName": prompt.get("promptName") or prompt.get("name"),
            "promptMatchSource": prompt.get("promptMatchSource"),
            "promptCapabilities": prompt.get("promptCapabilities") or [],
            "updatedAt": _now(),
        }
        self.collection.update_one({"_id": _oid(extraction_id)}, {"$set": update})

    def update_field_progress(
        self,
        extraction_id: ObjectId | None,
        *,
        stage: str,
        current_field: dict[str, Any] | None,
        completed_fields: list[dict[str, Any]],
        total_fields: int,
    ) -> None:
        """Persist live field-level extraction progress for status polling."""
        if extraction_id is None:
            return
        self.collection.update_one(
            {"_id": _oid(extraction_id)},
            {
                "$set": {
                    "fieldProgress": {
                        "stage": stage,
                        "currentField": current_field,
                        "completedFields": completed_fields,
                        "totalFields": int(total_fields),
                        "updatedAt": _now(),
                    },
                    "updatedAt": _now(),
                }
            },
        )

    def get(
        self,
        extraction_id: str | ObjectId,
        organization_id: str | ObjectId | None = None,
    ) -> dict[str, Any] | None:
        query: dict[str, Any] = {
            "_id": _oid(extraction_id),
            "isDeleted": {"$ne": True},
        }
        if organization_id is not None:
            query["organizationId"] = _oid(organization_id)
        return self.collection.find_one(query)
