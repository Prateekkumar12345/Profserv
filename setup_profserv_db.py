# -*- coding: utf-8 -*-
"""Create, migrate and seed the `profserv` MongoDB database.

Sources:
  * Profserv- Master Data Model.pdf  -> document_master_data
  * Profserv- Transactional.pdf      -> document_records
  * Profserv- techno func.docx       -> entity/processing requirements
  * User specification               -> document_raw_extractions

`document_raw_extractions` replaces the earlier `document_processing_jobs`
collection: it stores the raw PDF text and tracks the whole processing
lifecycle (upload -> PyMuPDF text extraction -> AI field extraction ->
validation -> completion/failure) in one record. The script is idempotent.

Usage:
    python setup_profserv_db.py
"""

import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bson import ObjectId
from pymongo import ASCENDING, DESCENDING, IndexModel, MongoClient
from pymongo.database import Database

MONGO_URI = "mongodb://localhost:27017/"
DB_NAME = "profserv"
RAW_EXTRACTION_COLLECTION = "document_raw_extractions"
LEGACY_COLLECTION = "document_processing_jobs"

# Stable ids so the script can be re-run without creating duplicates.
ORGANIZATION_ID = ObjectId("66f100000000000000000001")
USER_ID = ObjectId("66f100000000000000000002")
REVIEWER_ID = ObjectId("66f100000000000000000003")
PATIENT_ID = ObjectId("66f100000000000000000004")
MASTER_ID = ObjectId("66f100000000000000000005")
RECORD_ID = ObjectId("66f100000000000000000006")
RAW_EXTRACTION_ID = ObjectId("66f100000000000000000007")
FAILED_EXTRACTION_ID = ObjectId("66f100000000000000000008")
PROMPT_BLOOD_ID = "66f100000000000000000009"

# Raw text produced by the actual PDF upload, stored verbatim.
REPORT_RAW_TEXT = "\n".join(
    [
        "Patient Name: SRK Ref. Doctor: Dr. Radhe",
        "Patient Id: 0002XYZ23 Lab Id:",
        "OP Id: TG-SIG-0096-78902 Sample Collection Date & Time: 04-08-2026 11:15 AM",
        "Age/Gender: 59 Years/Male Reporting Date & time: 04-08-2026 05:15 PM",
        "CLINICAL BIOCHEMISTRY",
        "Investigation Result Biological Reference Interval",
        "Specimen:Whole Blood",
        "HbA1c 5.6 %",
        "4 - 6 %",
        "(Method: Immunoturbidimetry)",
        "Interpretation : HbA1c is a form of hemoglobin that is measured primarily to identify the three-month",
        "average plasma glucose concentration",
        "*** END OF REPORT ***",
        "Please correlate clinically",
        "Test Performed By : cld Consultant Biochemist",
        "Lab Address: Dream Land, Satan, 9045.",
        "Patient Name: SRK Ref. Doctor: Dr. Radhe",
        "Patient Id: 0002XYZ23 Lab Id:",
        "OP Id: TG-SIG-0096-78902 Sample Collection Date & Time: 04-08-2026 11:15 AM",
        "Age/Gender: 59 Years/Male Reporting Date & time: 04-08-2026 05:15 PM",
        "HAEMATOLOGY",
        "COMPLETE BLOOD COUNT",
        "Investigation Result Normal Reference Range",
    ]
)

DATA_TYPES = ["STRING", "NUMBER", "BOOLEAN", "DATE", "DATETIME", "ARRAY", "OBJECT"]
ENTITY_TYPES = ["PATIENT", "USER", "EMPLOYEE", "STUDENT", "CLIENT", "ORGANIZATION"]
VALIDATION_STATUSES = ["VALID", "INVALID", "NOT_VALIDATED", "NOT_APPLICABLE"]
REVIEW_STATUSES = ["NOT_REQUIRED", "PENDING", "IN_REVIEW", "APPROVED", "REJECTED"]
EXTRACTION_SOURCE_METHODS = ["OCR_AI", "TEXT_AI", "MANUAL", "API"]
PROCESSING_STATUSES = [
    "UPLOADED",
    "PROCESSING",
    "COMPLETED",
    "PARTIALLY_COMPLETED",
    "FAILED",
]
RAW_EXTRACTION_METHODS = ["PYMUPDF", "PYTHON_DOCX", "PDFPLUMBER", "PYPDF"]
RAW_EXTRACTION_STATUSES = ["PENDING", "COMPLETED", "PARTIALLY_COMPLETED", "FAILED"]
MIXED = ["string", "number", "bool", "date", "array", "object", "null"]
NULLABLE_DATE = ["date", "null"]
NULLABLE_OBJECT_ID = ["objectId", "null"]

VALIDATION_OBJECT: dict[str, Any] = {
    "bsonType": "object",
    "required": ["status"],
    "properties": {
        "status": {"enum": VALIDATION_STATUSES},
        "validatedAt": {"bsonType": NULLABLE_DATE},
    },
}

# The report's own normal reference interval is stored verbatim as one string on
# each extracted field (labels, operators, values and units included). It is
# reference-only and is never applied to aiValidationResult.
REFERENCE_INTERVAL_STRING: dict[str, Any] = {"bsonType": "string"}

DOCUMENT_FILE_OBJECT: dict[str, Any] = {
    "bsonType": "object",
    "required": ["fileName", "fileUrl", "fileType", "fileSize", "uploadedAt"],
    "properties": {
        "fileName": {"bsonType": "string"},
        "fileUrl": {"bsonType": "string"},
        "fileType": {"bsonType": "string"},
        "fileSize": {"bsonType": "int", "minimum": 0},
        "uploadedAt": {"bsonType": "date"},
    },
}

AUDIT_PROPERTIES: dict[str, Any] = {
    "isDeleted": {"bsonType": "bool"},
    "createdBy": {"bsonType": "objectId"},
    "createdAt": {"bsonType": "date"},
    "updatedBy": {"bsonType": "objectId"},
    "updatedAt": {"bsonType": "date"},
}


def utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


# ---------------------------------------------------------------------------
# JSON Schema validators
# ---------------------------------------------------------------------------

MASTER_VALIDATOR: dict[str, Any] = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": [
            "documentType",
            "documentTypeCategory",
            "documentName",
            "fields",
            "isActive",
            "isDeleted",
            "createdBy",
            "createdAt",
            "updatedBy",
            "updatedAt",
        ],
        "properties": {
            "documentType": {"bsonType": "string", "pattern": "^[A-Z0-9]+(_[A-Z0-9]+)*$"},
            # Alias used in the PDF's complete example / design rules.
            "documentTypeCategory": {"bsonType": "string", "pattern": "^[A-Z0-9]+(_[A-Z0-9]+)*$"},
            "promptId": {"bsonType": "string"},
            "documentName": {"bsonType": "string"},
            "fields": {
                "bsonType": "array",
                "minItems": 1,
                "items": {
                    "bsonType": "object",
                    "required": ["fieldCode", "fieldName", "dataType"],
                    "properties": {
                        "fieldCode": {"bsonType": "string", "pattern": "^[A-Z0-9]+(_[A-Z0-9]+)*$"},
                        "fieldName": {"bsonType": "string"},
                        "recognizedNames": {"bsonType": "array", "items": {"bsonType": "string"}},
                        # Alias used for this attribute in parts of the PDF.
                        "aliases": {"bsonType": "array", "items": {"bsonType": "string"}},
                        "dataType": {"enum": DATA_TYPES},
                        "unit": {
                            "bsonType": "object",
                            "required": ["standardUnit", "acceptedUnits"],
                            "properties": {
                                "standardUnit": {"bsonType": "string"},
                                "acceptedUnits": {
                                    "bsonType": "array",
                                    "items": {"bsonType": "string"},
                                },
                            },
                        },
                    },
                },
            },
            # Non-binding heading examples stored on the master and injected into
            # the AI request as hints only.
            "additionalExtractionHints": {
                "bsonType": "object",
                "properties": {
                    "investigationHeadingHints": {
                        "bsonType": "array",
                        "items": {"bsonType": "string"},
                    },
                    "resultHeadingHints": {
                        "bsonType": "array",
                        "items": {"bsonType": "string"},
                    },
                    "referenceRangeHeadingHints": {
                        "bsonType": "array",
                        "items": {"bsonType": "string"},
                    },
                },
            },
            "isActive": {"bsonType": "bool"},
            "isDeleted": {"bsonType": "bool"},
            "createdBy": {"bsonType": "objectId"},
            "createdAt": {"bsonType": "date"},
            "updatedBy": {"bsonType": "objectId"},
            "updatedAt": {"bsonType": "date"},
        },
    }
}

RECORD_VALIDATOR: dict[str, Any] = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": [
            "organizationId",
            "documentMasterId",
            "documentType",
            "documentName",
            "documentFile",
            "extractedFields",
            "review",
            "isDeleted",
            "createdBy",
            "createdAt",
            "updatedBy",
            "updatedAt",
        ],
        "properties": {
            "organizationId": {"bsonType": "objectId"},
            "rawExtractionId": {"bsonType": NULLABLE_OBJECT_ID},
            "entityType": {"enum": ENTITY_TYPES},
            "entityId": {"bsonType": "objectId"},
            "documentMasterId": {"bsonType": "objectId"},
            "documentType": {"bsonType": "string", "pattern": "^[A-Z0-9]+(_[A-Z0-9]+)*$"},
            "documentName": {"bsonType": "string"},
            "documentFile": DOCUMENT_FILE_OBJECT,
            "extractedFields": {
                "bsonType": "array",
                "items": {
                    "bsonType": "object",
                    "required": ["fieldCode", "fieldName", "dataType", "aiValidationResult"],
                    "properties": {
                        "fieldCode": {"bsonType": "string"},
                        "fieldName": {"bsonType": "string"},
                        "dataType": {"enum": DATA_TYPES},
                        "extractedValue": {"bsonType": "string"},
                        "convertedValue": {"bsonType": MIXED},
                        "unit": {"bsonType": "string"},
                        "referenceInterval": REFERENCE_INTERVAL_STRING,
                        "extractionSource": {
                            "bsonType": "object",
                            "required": ["method", "pageNumber"],
                            "properties": {
                                "method": {"enum": EXTRACTION_SOURCE_METHODS},
                                "sourceText": {"bsonType": "string"},
                                "pageNumber": {"bsonType": "int", "minimum": 1},
                            },
                        },
                        "confidenceScore": {"bsonType": "number", "minimum": 0, "maximum": 1},
                        "aiValidationResult": VALIDATION_OBJECT,
                        # Alias used once in the PDF's complete example.
                        "validationResult": VALIDATION_OBJECT,
                        "correction": {
                            "bsonType": ["object", "null"],
                            "required": ["correctedValue"],
                            "properties": {
                                "correctedValue": {"bsonType": MIXED},
                                "comments": {"bsonType": "string"},
                            },
                        },
                    },
                },
            },
            "review": {
                "bsonType": "object",
                "required": ["status"],
                "properties": {
                    "status": {"enum": REVIEW_STATUSES},
                    "reviewedBy": {"bsonType": NULLABLE_OBJECT_ID},
                    "reviewedAt": {"bsonType": NULLABLE_DATE},
                },
            },
            **AUDIT_PROPERTIES,
        },
    }
}

RAW_EXTRACTION_VALIDATOR: dict[str, Any] = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": [
            "organizationId",
            "documentMasterId",
            "documentFile",
            "processingStatus",
            "isDeleted",
            "createdBy",
            "createdAt",
            "updatedBy",
            "updatedAt",
        ],
        "properties": {
            "organizationId": {"bsonType": "objectId"},
            "entityType": {"enum": ENTITY_TYPES},
            "entityId": {"bsonType": "objectId"},
            "documentMasterId": {"bsonType": "objectId"},
            "documentFile": DOCUMENT_FILE_OBJECT,
            "processingStatus": {"enum": PROCESSING_STATUSES},
            # Reprocessing links the new raw extraction to the earlier record.
            "previousDocumentRecordId": {"bsonType": NULLABLE_OBJECT_ID},
            "extractionDetails": {
                "bsonType": "object",
                "properties": {
                    "extractionMethod": {"enum": RAW_EXTRACTION_METHODS},
                    "extractionStatus": {"enum": RAW_EXTRACTION_STATUSES},
                    "totalPages": {"bsonType": "int", "minimum": 0},
                    "extractedPages": {"bsonType": "int", "minimum": 0},
                    "extractedAt": {"bsonType": NULLABLE_DATE},
                },
            },
            "rawExtractedContent": {"bsonType": "string"},
            "fieldProgress": {
                "bsonType": ["object", "null"],
                "properties": {
                    "stage": {"bsonType": "string"},
                    "currentField": {
                        "bsonType": ["object", "null"],
                        "properties": {
                            "fieldCode": {"bsonType": "string"},
                            "fieldName": {"bsonType": "string"},
                        },
                    },
                    "completedFields": {
                        "bsonType": "array",
                        "items": {
                            "bsonType": "object",
                            "properties": {
                                "fieldCode": {"bsonType": "string"},
                                "fieldName": {"bsonType": "string"},
                            },
                        },
                    },
                    "totalFields": {"bsonType": "int", "minimum": 0},
                    "updatedAt": {"bsonType": "date"},
                },
            },
            "failureDetails": {
                "bsonType": ["object", "null"],
                "properties": {
                    "errorCode": {"bsonType": "string"},
                    "errorMessage": {"bsonType": "string"},
                    "failedAt": {"bsonType": "date"},
                },
            },
            "warnings": {"bsonType": "array", "items": {"bsonType": "string"}},
            **AUDIT_PROPERTIES,
        },
    }
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def ensure_collection(
    db: Database,
    name: str,
    validator: dict[str, Any] | None,
    indexes: list[IndexModel],
) -> None:
    if name in db.list_collection_names():
        if validator is not None:
            db.command(
                {
                    "collMod": name,
                    "validator": validator,
                    "validationLevel": "strict",
                    "validationAction": "error",
                }
            )
    elif validator is not None:
        db.create_collection(
            name,
            validator=validator,
            validationLevel="strict",
            validationAction="error",
        )
    else:
        db.create_collection(name)

    if indexes:
        db[name].create_indexes(indexes)


def upsert(db: Database, collection: str, document: dict[str, Any]) -> None:
    db[collection].replace_one({"_id": document["_id"]}, document, upsert=True)


def migrate_legacy_jobs(db: Database) -> None:
    """Move documents from document_processing_jobs into document_raw_extractions."""
    names = db.list_collection_names()
    if LEGACY_COLLECTION not in names:
        return

    legacy = db[LEGACY_COLLECTION]
    for old in list(legacy.find()):
        if "processingStatus" in old:  # already migrated
            continue

        data = old.get("extractedData") or {}
        raw_text = data.get("rawText", "")
        pages = data.get("pages") or []
        failure = old.get("failure") or {}
        completed = old.get("status") == "COMPLETED"

        migrated = {
            "_id": old["_id"],
            "organizationId": old["organizationId"],
            "entityType": old.get("entityType"),
            "entityId": old.get("entityId"),
            "documentMasterId": old["documentMasterId"],
            "documentFile": old["documentFile"],
            "processingStatus": "COMPLETED" if completed else "FAILED",
            "extractionDetails": {
                "extractionMethod": "PYMUPDF",
                "extractionStatus": "COMPLETED" if raw_text else "FAILED",
                "totalPages": len(pages),
                "extractedPages": sum(1 for page in pages if page.get("text")),
                "extractedAt": old.get("completedAt"),
            },
            "rawExtractedContent": raw_text,
            "failureDetails": None
            if completed
            else {
                "errorCode": failure.get("code") or "PROCESSING_FAILED",
                "errorMessage": failure.get("message") or "Processing failed.",
                "failedAt": failure.get("occurredAt") or old.get("completedAt"),
            },
            "warnings": data.get("warnings", []),
            "isDeleted": old.get("isDeleted", False),
            "createdBy": old["createdBy"],
            "createdAt": old["createdAt"],
            "updatedBy": old["updatedBy"],
            "updatedAt": old["updatedAt"],
        }
        # Drop optional keys with null values so the validator sees only valid types.
        migrated = {
            key: value
            for key, value in migrated.items()
            if value is not None or key == "failureDetails"
        }
        migrated.setdefault("entityType", "PATIENT")
        migrated.setdefault("entityId", PATIENT_ID)
        db[RAW_EXTRACTION_COLLECTION].replace_one({"_id": old["_id"]}, migrated, upsert=True)

    db.drop_collection(LEGACY_COLLECTION)


def migrate_relationship(db: Database) -> None:
    """Move the relationship onto document_records.rawExtractionId."""
    records = db["document_records"]
    raw = db[RAW_EXTRACTION_COLLECTION]

    for record in list(records.find({"rawExtractionId": {"$exists": False}})):
        source = raw.find_one({"documentRecordId": record["_id"]}) or raw.find_one(
            {"processingStatus": "COMPLETED"}
        )
        if source is not None:
            records.update_one(
                {"_id": record["_id"]},
                {"$set": {"rawExtractionId": source["_id"]}},
            )

    raw.update_many(
        {"documentRecordId": {"$exists": True}},
        {"$unset": {"documentRecordId": ""}},
    )


def remove_related_to(db: Database) -> None:
    """Drop the legacy nested relationship copied into top-level entity fields."""
    for collection_name in ("document_records", RAW_EXTRACTION_COLLECTION):
        collection = db[collection_name]
        legacy_index = "relatedTo.entityType_1_relatedTo.entityId_1"
        if legacy_index in collection.index_information():
            collection.drop_index(legacy_index)
        query = {"relatedTo": {"$exists": True}}
        projection = {"relatedTo": 1, "entityType": 1, "entityId": 1}
        for document in list(collection.find(query, projection)):
            related = document.get("relatedTo") or {}
            update: dict[str, Any] = {"$unset": {"relatedTo": ""}}
            promoted: dict[str, Any] = {}
            if not document.get("entityType") and related.get("entityType"):
                promoted["entityType"] = related["entityType"]
            if not document.get("entityId") and related.get("entityId"):
                promoted["entityId"] = related["entityId"]
            if promoted:
                update["$set"] = promoted
            collection.update_one({"_id": document["_id"]}, update)


def remove_processing_stage(db: Database) -> None:
    """Drop the redundant stage fields; processingStatus is the single source."""
    raw = db[RAW_EXTRACTION_COLLECTION]
    raw.update_many(
        {"processingStage": {"$exists": True}},
        {"$unset": {"processingStage": ""}},
    )
    raw.update_many(
        {"failureDetails.stage": {"$exists": True}},
        {"$unset": {"failureDetails.stage": ""}},
    )


def normalize_extraction_sources(db: Database) -> None:
    """Give every extracted field a pageNumber and drop the redundant AI summary.

    ``extractedFields[].extractionSource`` is now the single place that records
    where (and from whom) a value came from, including its 1-based page number.
    Older documents are normalized in place so the stricter validator can be
    applied without rejecting them.
    """
    records = db["document_records"]
    records.update_many(
        {"aiFieldExtraction": {"$exists": True}},
        {"$unset": {"aiFieldExtraction": ""}},
    )

    query = {"extractedFields": {"$exists": True}}
    for document in list(records.find(query, {"extractedFields": 1})):
        fields = document.get("extractedFields") or []
        changed = False
        for field in fields:
            source = field.get("extractionSource")
            if not isinstance(source, dict):
                field["extractionSource"] = {
                    "method": "MANUAL",
                    "sourceText": str(source or ""),
                    "pageNumber": 1,
                }
                changed = True
                continue
            if source.get("pageNumber") is None:
                source["pageNumber"] = 1
                changed = True
        if changed:
            records.update_one(
                {"_id": document["_id"]},
                {"$set": {"extractedFields": fields}},
            )


def normalize_extracted_values(db: Database) -> None:
    """Store ``extractedFields[].extractedValue`` as a string on old records."""
    records = db["document_records"]
    for document in list(
        records.find({"extractedFields.extractedValue": {"$exists": True}}, {"extractedFields": 1})
    ):
        fields = document.get("extractedFields") or []
        changed = False
        for field in fields:
            value = field.get("extractedValue")
            if value is not None and not isinstance(value, str):
                field["extractedValue"] = str(value)
                changed = True
        if changed:
            records.update_one(
                {"_id": document["_id"]},
                {"$set": {"extractedFields": fields}},
            )


def normalize_reference_intervals(db: Database) -> None:
    """Convert legacy reference range shapes to one verbatim string.

    Transactional fields now store ``referenceInterval`` as a single string.
    Existing records are upgraded in place so the collection validator can drop
    the old numeric/array shapes without losing descriptive interval text.
    """
    backend_root = Path(__file__).resolve().parent / "backend"
    if str(backend_root) not in sys.path:
        sys.path.insert(0, str(backend_root))
    from app.services.reference_range import extract_reference_interval

    records = db["document_records"]
    query = {
        "$or": [
            {"extractedFields.referenceRange": {"$exists": True}},
            {"extractedFields.referenceIntervals": {"$exists": True}},
        ]
    }
    for document in list(records.find(query, {"extractedFields": 1})):
        fields = document.get("extractedFields") or []
        changed = False
        for field in fields:
            legacy = field.pop("referenceRange", None)
            legacy_array = field.pop("referenceIntervals", None)
            if legacy is None and legacy_array is None:
                continue
            changed = True
            if field.get("referenceInterval"):
                continue
            interval = extract_reference_interval(
                legacy if legacy is not None else legacy_array
            )
            if interval:
                field["referenceInterval"] = interval
        if changed:
            records.update_one(
                {"_id": document["_id"]},
                {"$set": {"extractedFields": fields}},
            )


def normalize_master_document_types(db: Database) -> None:
    """Ensure masters carry both the unique type and its broader category."""
    masters = db["document_master_data"]
    query = {
        "$or": [
            {"documentType": {"$exists": False}},
            {"documentTypeCategory": {"$exists": False}},
        ]
    }
    for master in list(masters.find(query, {"documentType": 1, "documentTypeCategory": 1})):
        updates: dict[str, Any] = {}
        legacy_category = master.get("documentTypeCategory")
        if not master.get("documentType"):
            if isinstance(legacy_category, str) and re.fullmatch(
                r"[A-Z0-9]+(_[A-Z0-9]+)*", legacy_category
            ):
                updates["documentType"] = legacy_category
            else:
                updates["documentType"] = "MEDICAL_BLOOD_REPORT"
        if not master.get("documentTypeCategory"):
            updates["documentTypeCategory"] = "MEDICAL"
        if updates:
            masters.update_one({"_id": master["_id"]}, {"$set": updates})


def normalize_master_indexes(db: Database) -> None:
    """Drop the old unique category index; a category can have many document types."""
    masters = db["document_master_data"]
    for name, info in masters.index_information().items():
        if info.get("key") == [("documentTypeCategory", ASCENDING)] and info.get("unique"):
            masters.drop_index(name)
            break


def normalize_prompt_ids(db: Database) -> None:
    """Store prompt IDs as strings because prompts now live in local JSON files."""
    for name in ("document_master_data", RAW_EXTRACTION_COLLECTION, "document_records"):
        collection = db[name]
        for document in list(collection.find({"promptId": {"$type": "objectId"}}, {"promptId": 1})):
            collection.update_one(
                {"_id": document["_id"]},
                {"$set": {"promptId": str(document["promptId"])}},
            )


def drop_prompt_master_collection(db: Database) -> None:
    """Remove the retired MongoDB prompt collection; prompts are local JSON files."""
    if "prompt_master_data" in db.list_collection_names():
        db.drop_collection("prompt_master_data")


def normalize_validation_statuses(db: Database) -> None:
    """Map unknown validation statuses to INVALID before the validator is applied.

    The model allows VALID, INVALID, NOT_VALIDATED and NOT_APPLICABLE; only values
    outside that set are normalized.
    """
    records = db["document_records"]
    query = {
        "$or": [
            {"extractedFields.aiValidationResult.status": {"$nin": VALIDATION_STATUSES}},
            {"extractedFields.validationResult.status": {"$nin": VALIDATION_STATUSES}},
        ]
    }
    for document in list(records.find(query, {"extractedFields": 1})):
        changed = False
        for field in document.get("extractedFields", []):
            for key in ("aiValidationResult", "validationResult"):
                result = field.get(key)
                if isinstance(result, dict) and result.get("status") not in VALIDATION_STATUSES:
                    result["status"] = "INVALID"
                    changed = True
        if changed:
            records.update_one(
                {"_id": document["_id"]},
                {"$set": {"extractedFields": document["extractedFields"]}},
            )


# ---------------------------------------------------------------------------
# Seed documents
# ---------------------------------------------------------------------------

def master_field(
    code: str,
    name: str,
    recognized: list[str],
    standard_unit: str = "",
    accepted_units: list[str] | None = None,
) -> dict[str, Any]:
    field: dict[str, Any] = {
        "fieldCode": code,
        "fieldName": name,
        "recognizedNames": recognized,
        "dataType": "NUMBER",
    }
    # Ratio-style results have no physical unit; omit it instead of storing "".
    if standard_unit:
        field["unit"] = {
            "standardUnit": standard_unit,
            "acceptedUnits": accepted_units or [],
        }
    return field


# Every investigation printed in `Blood Reports (1)_edited.pdf`, in report order.
# The AI extractor can only return field codes that exist in this master, so a
# field must be listed here (or added through Master data UI) to be extracted.
BLOOD_REPORT_MASTER_FIELDS: list[dict[str, Any]] = [
    master_field("HBA1C", "HbA1c",
                 ["HbA1c", "HBA1C", "Glycated Hemoglobin"], "%", ["%"]),
    master_field("WBC_COUNT", "Total Leukocyte Count",
                 ["Total Leukocyte Count", "TLC", "WBC", "WBC Count",
                  "Total WBC Count", "White Blood Cell Count"],
                 "10³/µL", ["X 10³/uL", "10³/uL", "cells/µL", "/µL"]),
    master_field("RBC_COUNT", "Total Red Blood Cell Count",
                 ["Total Red Blood Cell Count", "RBC", "RBC Count",
                  "Total RBC Count", "Red Blood Cell Count"],
                 "10¹²/L", ["X10¹²/L", "10^12/L", "million cells/µL"]),
    master_field("HAEMOGLOBIN", "Haemoglobin",
                 ["Hb", "Hemoglobin", "Haemoglobin", "HGB"], "g/dL", ["g/dL", "g/dl", "gm/dL"]),
    master_field("HAEMATOCRIT", "Haematocrit",
                 ["HCT", "Haematocrit", "Hematocrit", "PCV", "Packed Cell Volume"], "%", ["%"]),
    master_field("MCV", "Mean Corpuscular Volume",
                 ["Mean Corpuscular Volume (MCV)", "MCV"], "fL", ["fl", "fL"]),
    master_field("MCH", "Mean Corpuscular Hemoglobin",
                 ["Mean Corpuscular Hemoglobin (MCH)", "MCH"], "pg", ["pg"]),
    master_field("MCHC", "Mean Corpuscular Hemoglobin Concentration",
                 ["MCHC"], "g/dL", ["g/dL", "g/dl"]),
    master_field("PLATELET_COUNT", "Platelet Count",
                 ["Platelet Count", "Platelets"], "10³/µL", ["X 10³/uL", "10³/uL", "cells/µL"]),
    master_field("NEUTROPHILS", "Neutrophils",
                 ["Neutrophils", "Polymorphs", "PMN"], "%", ["%"]),
    master_field("LYMPHOCYTES", "Lymphocytes", ["Lymphocytes"], "%", ["%"]),
    master_field("MONOCYTES", "Monocytes", ["Monocytes"], "%", ["%"]),
    master_field("EOSINOPHILS", "Eosinophils", ["Eosinophils"], "%", ["%"]),
    master_field("BASOPHILS", "Basophils", ["Basophils"], "%", ["%"]),
    master_field("T3_TOTAL", "Total T3",
                 ["T3 - Total", "Total T3", "T3"], "ng/mL", ["ng/ml", "ng/mL"]),
    master_field("T4_TOTAL", "Total T4",
                 ["T4 -Total", "T4 - Total", "Total T4", "T4"], "µg/dL",
                 ["ug/dL", "µg/dl", "mcg/dL"]),
    master_field("TSH", "Thyroid Stimulating Hormone",
                 ["Thyroid stimulating hormone (TSH)", "TSH", "Thyroid Stimulating Hormone"],
                 "µIU/mL", ["uIU/mL", "µIU/ml", "mIU/L"]),
    master_field("VITAMIN_B12", "Vitamin B12", ["Vitamin B12", "B12"], "pg/mL", ["pg/ml", "pg/mL"]),
    master_field("RANDOM_BLOOD_GLUCOSE", "Random Blood Glucose",
                 ["Random Blood Glucose", "RBS", "Random Blood Sugar"], "mg/dL", ["mg/dl", "mg/dL"]),
    master_field("TOTAL_CHOLESTEROL", "Total Cholesterol",
                 ["S.Total Cholesterol", "Total Cholesterol", "Serum Total Cholesterol"],
                 "mg/dL", ["mg/dl", "mg/dL"]),
    master_field("TRIGLYCERIDES", "Triglycerides",
                 ["S.Triglycerides", "Triglycerides", "Serum Triglycerides"],
                 "mg/dL", ["mg/dl", "mg/dL"]),
    master_field("HDL", "HDL Cholesterol",
                 ["S.HDL", "HDL", "HDL Cholesterol", "High Density Lipoprotein"],
                 "mg/dL", ["mg/dl", "mg/dL"]),
    master_field("VLDL", "VLDL Cholesterol",
                 ["VLDL", "VLDL Cholesterol", "Very Low Density Lipoprotein"],
                 "mg/dL", ["mg/dl", "mg/dL"]),
    master_field("LDL", "LDL Cholesterol",
                 ["S.LDL", "LDL", "LDL Cholesterol", "Low Density Lipoprotein"],
                 "mg/dL", ["mg/dl", "mg/dL"]),
    master_field("TOTAL_CHOL_HDL_RATIO", "Total Cholesterol / HDL Ratio",
                 ["T.Chol/HDL", "Total Cholesterol/HDL", "Cholesterol HDL Ratio"], "ratio", ["ratio"]),
    master_field("LDL_HDL_RATIO", "LDL / HDL Ratio",
                 ["LDL/HDL", "LDL HDL Ratio"], "ratio", ["ratio"]),
    master_field("VITAMIN_D3", "Vitamin D3",
                 ["Vitamin - D3", "Vitamin D3", "25-OH Vitamin D", "25 Hydroxy Vitamin D"],
                 "ng/mL", ["ng/ml", "ng/mL"]),
    master_field("BILIRUBIN_TOTAL", "Total Bilirubin",
                 ["S. Bilirubin T", "Total Bilirubin", "Bilirubin Total", "Serum Bilirubin Total"],
                 "mg/dL", ["mg/dl", "mg/dL"]),
    master_field("BILIRUBIN_DIRECT", "Direct Bilirubin",
                 ["S. Bilirubin D", "Direct Bilirubin", "Bilirubin Direct"],
                 "mg/dL", ["mg/dl", "mg/dL"]),
    master_field("TOTAL_PROTEIN", "Total Protein",
                 ["S.Total Protein", "Total Protein", "Serum Total Protein"], "g/dL", ["gm/dL", "g/dl"]),
    master_field("ALBUMIN", "Albumin",
                 ["S.Albumin", "Albumin", "Serum Albumin"], "g/dL", ["gm/dL", "g/dl"]),
    master_field("GLOBULIN", "Globulin", ["Globulin"], "g/dL", ["gm/dL", "g/dl"]),
    master_field("AG_RATIO", "A/G Ratio",
                 ["A/G Ratio", "AG Ratio", "Albumin Globulin Ratio"], "ratio", ["ratio"]),
    master_field("SGOT_AST", "SGOT / AST",
                 ["SGOT/AST", "AST", "SGOT", "Aspartate Aminotransferase"], "U/L", ["U/l", "IU/L"]),
    master_field("SGPT_ALT", "SGPT / ALT",
                 ["SGPT /ALT", "SGPT/ALT", "ALT", "SGPT", "Alanine Aminotransferase"],
                 "U/L", ["U/l", "IU/L"]),
    master_field("ALKALINE_PHOSPHATASE", "Alkaline Phosphatase",
                 ["S.Alkaline Phosphatase", "Alkaline Phosphatase", "ALP"], "U/L", ["U/l", "IU/L"]),
    master_field("CALCIUM", "Calcium",
                 ["S. Calcium", "Calcium", "Serum Calcium"], "mg/dL", ["mg/dl", "mg/dL"]),
    master_field("BLOOD_UREA", "Blood Urea", ["Blood Urea"], "mg/dL", ["mg/dl", "mg/dL"]),
    master_field("CREATININE", "Creatinine",
                 ["S.Creatinine", "Creatinine", "Serum Creatinine"], "mg/dL", ["mg/dl", "mg/dL"]),
]


def build_blood_report_master(existing: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build the Blood Report master, preserving its audit identity when present."""
    from app.services.document_hints import (
        DEFAULT_DOCUMENT_EXTRACTION_HINTS,
        normalize_extraction_hints,
    )
    from app.services.document_master_store import ordered_master_document

    existing = existing or {}
    existing_hints = normalize_extraction_hints(existing.get("additionalExtractionHints"))
    return ordered_master_document({
        "_id": MASTER_ID,
        "documentType": "MEDICAL_BLOOD_REPORT",
        "documentTypeCategory": "MEDICAL",
        "promptId": PROMPT_BLOOD_ID,
        "documentName": existing.get("documentName") or "Blood Report",
        "fields": BLOOD_REPORT_MASTER_FIELDS,
        "additionalExtractionHints": (
            existing_hints
            if existing_hints is not None
            else DEFAULT_DOCUMENT_EXTRACTION_HINTS
        ),
        "isActive": True,
        "isDeleted": False,
        "createdBy": existing.get("createdBy") or USER_ID,
        "createdAt": existing.get("createdAt") or utc("2026-11-20T10:00:00.000Z"),
        "updatedBy": existing.get("updatedBy") or USER_ID,
        "updatedAt": datetime.now(timezone.utc),
    })


def sync_blood_report_master(db: Database) -> None:
    """Idempotently sync the active master with every investigation in the sample report."""
    existing = db["document_master_data"].find_one({"_id": MASTER_ID})
    upsert(db, "document_master_data", build_blood_report_master(existing))


def normalize_master_field_order(db: Database) -> None:
    """Keep promptId below the document type and audit fields at the bottom."""
    from app.services.document_master_store import ordered_master_document

    masters = db["document_master_data"]
    for master in list(masters.find({})):
        ordered = ordered_master_document(master)
        if list(master.keys()) != list(ordered.keys()):
            masters.replace_one({"_id": master["_id"]}, ordered)


def extracted_field(
    code: str,
    name: str,
    value: float,
    unit: str,
    source_text: str,
    confidence: float,
    corrected_value: float | None = None,
    comments: str | None = None,
    reference_interval: str | None = None,
) -> dict[str, Any]:
    field: dict[str, Any] = {
        "fieldCode": code,
        "fieldName": name,
        "dataType": "NUMBER",
        "extractedValue": str(value),
        "unit": unit,
        "extractionSource": {
            "method": "OCR_AI",
            "sourceText": source_text,
            "pageNumber": 1,
        },
        "confidenceScore": confidence,
        "aiValidationResult": {
            "status": "VALID",
            "validatedAt": utc("2026-11-23T09:35:00.000Z"),
        },
        "correction": None,
    }
    if reference_interval:
        field["referenceInterval"] = reference_interval
    if corrected_value is not None:
        field["correction"] = {
            "correctedValue": corrected_value,
            "comments": comments or "Corrected after checking the original blood report.",
        }
    return field


def seed(db: Database) -> None:
    # Reference collections (not specified in the two PDFs).
    upsert(db, "organizations", {
        "_id": ORGANIZATION_ID,
        "name": "Sample Organization",
        "isActive": True,
        "isDeleted": False,
        "createdAt": utc("2026-11-20T10:00:00.000Z"),
        "updatedAt": utc("2026-11-20T10:00:00.000Z"),
    })
    upsert(db, "users", {
        "_id": USER_ID,
        "organizationId": ORGANIZATION_ID,
        "name": "System User",
        "isActive": True,
        "isDeleted": False,
        "createdAt": utc("2026-11-20T10:00:00.000Z"),
        "updatedAt": utc("2026-11-20T10:00:00.000Z"),
    })
    upsert(db, "users", {
        "_id": REVIEWER_ID,
        "organizationId": ORGANIZATION_ID,
        "name": "Sample Reviewer",
        "isActive": True,
        "isDeleted": False,
        "createdAt": utc("2026-11-20T10:00:00.000Z"),
        "updatedAt": utc("2026-11-20T10:00:00.000Z"),
    })
    upsert(db, "patients", {
        "_id": PATIENT_ID,
        "organizationId": ORGANIZATION_ID,
        "name": "SRK",
        "entityName": "SRK",
        "isDeleted": False,
        "createdAt": utc("2026-11-20T10:00:00.000Z"),
        "updatedAt": utc("2026-11-20T10:00:00.000Z"),
    })

    # Master data definition: every investigation in the sample Blood Report.
    sync_blood_report_master(db)
    normalize_master_field_order(db)

    # Transactional record: one uploaded Blood Report with a corrected WBC value.
    upsert(db, "document_records", {
        "_id": RECORD_ID,
        "organizationId": ORGANIZATION_ID,
        "rawExtractionId": RAW_EXTRACTION_ID,
        "entityType": "PATIENT",
        "entityId": PATIENT_ID,
        "documentMasterId": MASTER_ID,
        "documentType": "MEDICAL_BLOOD_REPORT",
        "documentName": "Blood Report",
        "documentFile": {
            "fileName": "blood_report.pdf",
            "fileUrl": "https://storage.example.com/blood_report.pdf",
            "fileType": "application/pdf",
            "fileSize": 245760,
            "uploadedAt": utc("2026-11-23T09:30:00.000Z"),
        },
        "extractedFields": [
            extracted_field("WBC_COUNT", "White Blood Cell Count", 850, "cells/µL",
                            "WBC Count: 850 cells/µL", 0.78, corrected_value=8500,
                            reference_interval="4000 - 11000 cells/µL"),
            extracted_field("RBC_COUNT", "Red Blood Cell Count", 3.2,
                            "million cells/µL", "RBC Count: 3.2 million cells/µL", 0.97,
                            reference_interval="4.5 - 5.5 million cells/µL"),
            extracted_field("HAEMOGLOBIN", "Haemoglobin", 13.5, "g/dL",
                            "Haemoglobin: 13.5 g/dL", 0.99,
                            reference_interval="Male: 13.0 - 17.0 g/dL; Female: 12.0 - 15.0 g/dL"),
        ],
        "review": {"status": "IN_REVIEW", "reviewedBy": None, "reviewedAt": None},
        "isDeleted": False,
        "createdBy": USER_ID,
        "createdAt": utc("2026-11-23T09:30:00.000Z"),
        "updatedBy": REVIEWER_ID,
        "updatedAt": utc("2026-11-23T09:40:00.000Z"),
    })

    # Raw extraction: the actual report text, stored verbatim.
    upsert(db, RAW_EXTRACTION_COLLECTION, {
        "_id": RAW_EXTRACTION_ID,
        "organizationId": ORGANIZATION_ID,
        "entityType": "PATIENT",
        "entityId": PATIENT_ID,
        "documentMasterId": MASTER_ID,
        "documentFile": {
            "fileName": "blood_report.pdf",
            "fileUrl": "https://storage.example.com/blood_report.pdf",
            "fileType": "application/pdf",
            "fileSize": 245760,
            "uploadedAt": utc("2026-11-25T09:55:00.000Z"),
        },
        "processingStatus": "COMPLETED",
        "extractionDetails": {
            "extractionMethod": "PYMUPDF",
            "extractionStatus": "COMPLETED",
            "totalPages": 2,
            "extractedPages": 2,
            "extractedAt": utc("2026-11-25T10:00:00.000Z"),
        },
        "rawExtractedContent": REPORT_RAW_TEXT,
        "failureDetails": None,
        "warnings": [],
        "isDeleted": False,
        "createdBy": USER_ID,
        "createdAt": utc("2026-11-25T09:55:00.000Z"),
        "updatedBy": USER_ID,
        "updatedAt": utc("2026-11-25T10:05:00.000Z"),
    })

    # Failed extraction example, demonstrating failure tracking.
    upsert(db, RAW_EXTRACTION_COLLECTION, {
        "_id": FAILED_EXTRACTION_ID,
        "organizationId": ORGANIZATION_ID,
        "entityType": "PATIENT",
        "entityId": PATIENT_ID,
        "documentMasterId": MASTER_ID,
        "documentFile": {
            "fileName": "blood_report_scan.pdf",
            "fileUrl": "https://storage.example.com/blood_report_scan.pdf",
            "fileType": "application/pdf",
            "fileSize": 1048576,
            "uploadedAt": utc("2026-11-24T08:15:00.000Z"),
        },
        "processingStatus": "FAILED",
        "extractionDetails": {
            "extractionMethod": "PYMUPDF",
            "extractionStatus": "FAILED",
            "totalPages": 1,
            "extractedPages": 0,
            "extractedAt": utc("2026-11-24T08:15:40.000Z"),
        },
        "rawExtractedContent": "",
        "failureDetails": {
            "errorCode": "TEXT_EXTRACTION_FAILED",
            "errorMessage": "No text layer found; OCR could not be completed.",
            "failedAt": utc("2026-11-24T08:15:40.000Z"),
        },
        "warnings": ["Scanned page with no text layer."],
        "isDeleted": False,
        "createdBy": USER_ID,
        "createdAt": utc("2026-11-24T08:15:00.000Z"),
        "updatedBy": USER_ID,
        "updatedAt": utc("2026-11-24T08:15:40.000Z"),
    })


def main() -> None:
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    client.admin.command("ping")
    db = client[DB_NAME]

    # Rename/migrate the previous processing-jobs collection first.
    names = db.list_collection_names()
    if LEGACY_COLLECTION in names:
        if RAW_EXTRACTION_COLLECTION not in names:
            client.admin.command({
                "renameCollection": f"{DB_NAME}.{LEGACY_COLLECTION}",
                "to": f"{DB_NAME}.{RAW_EXTRACTION_COLLECTION}",
            })
        migrate_legacy_jobs(db)

    # Normalize before collMod applies stricter validators.
    normalize_validation_statuses(db)
    normalize_extraction_sources(db)
    normalize_extracted_values(db)
    normalize_reference_intervals(db)
    normalize_master_document_types(db)
    normalize_master_indexes(db)
    normalize_prompt_ids(db)
    drop_prompt_master_collection(db)

    ensure_collection(db, "document_master_data", MASTER_VALIDATOR, [
        IndexModel([("documentType", ASCENDING)], unique=True, sparse=True),
        IndexModel([("documentTypeCategory", ASCENDING)]),
        IndexModel([("isActive", ASCENDING), ("isDeleted", ASCENDING)]),
    ])
    ensure_collection(db, "document_records", RECORD_VALIDATOR, [
        IndexModel([("organizationId", ASCENDING), ("documentType", ASCENDING)]),
        IndexModel([("documentMasterId", ASCENDING)]),
        IndexModel([("rawExtractionId", ASCENDING)], sparse=True),
        IndexModel([("entityType", ASCENDING), ("entityId", ASCENDING)]),
        IndexModel([("extractedFields.fieldCode", ASCENDING)]),
        IndexModel([("createdAt", DESCENDING)]),
        IndexModel([("isDeleted", ASCENDING)]),
    ])
    ensure_collection(db, RAW_EXTRACTION_COLLECTION, RAW_EXTRACTION_VALIDATOR, [
        IndexModel([("organizationId", ASCENDING), ("processingStatus", ASCENDING)]),
        IndexModel([("documentMasterId", ASCENDING)]),
        IndexModel([("entityType", ASCENDING), ("entityId", ASCENDING)]),
        IndexModel([("createdAt", DESCENDING)]),
        IndexModel([("isDeleted", ASCENDING)]),
    ])
    # Remove indexes left over from the renamed processing-jobs collection.
    raw_collection = db[RAW_EXTRACTION_COLLECTION]
    expected_indexes = {
        "_id_",
        "organizationId_1_processingStatus_1",
        "documentMasterId_1",
        "entityType_1_entityId_1",
        "createdAt_-1",
        "isDeleted_1",
    }
    for index_name in list(raw_collection.index_information()):
        if index_name not in expected_indexes:
            raw_collection.drop_index(index_name)

    for name in ("users", "organizations", "patients"):
        ensure_collection(db, name, None, [])

    migrate_relationship(db)
    remove_related_to(db)
    remove_processing_stage(db)
    seed(db)

    print(f"Database '{DB_NAME}' ready at {MONGO_URI}")
    for name in sorted(db.list_collection_names()):
        coll = db[name]
        print(f"  {name}: {coll.count_documents({})} document(s), {len(coll.index_information())} index(es)")

    print("\nSchema validation:")
    for info in db.list_collections():
        if "validator" in info["options"]:
            print(f"  {info['name']}: validator active ({info['options']['validationAction']})")

    client.close()


if __name__ == "__main__":
    main()
