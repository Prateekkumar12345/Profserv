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

from datetime import datetime, timezone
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
VALIDATION_STATUSES = ["VALID", "INVALID"]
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
NULLABLE_NUMBER = ["number", "null"]
NULLABLE_DATE = ["date", "null"]
NULLABLE_OBJECT_ID = ["objectId", "null"]
NULLABLE_BOOL = ["bool", "null"]

VALIDATION_OBJECT: dict[str, Any] = {
    "bsonType": "object",
    "required": ["status"],
    "properties": {
        "status": {"enum": VALIDATION_STATUSES},
        "validatedAt": {"bsonType": NULLABLE_DATE},
    },
}

# The report's own normal reference range, stored on each extracted field.
# It is reference-only and is never applied to aiValidationResult.
REFERENCE_RANGE_ITEM: dict[str, Any] = {
    "bsonType": "object",
    "properties": {
        "min": {"bsonType": NULLABLE_NUMBER},
        "max": {"bsonType": NULLABLE_NUMBER},
        "minInclusive": {"bsonType": NULLABLE_BOOL},
        "maxInclusive": {"bsonType": NULLABLE_BOOL},
        "label": {"bsonType": "string"},
        "unit": {"bsonType": "string"},
        "displayText": {"bsonType": "string"},
    },
}

REFERENCE_RANGE_OBJECT: dict[str, Any] = {
    "bsonType": "object",
    "properties": {
        "min": {"bsonType": NULLABLE_NUMBER},
        "max": {"bsonType": NULLABLE_NUMBER},
        "unit": {"bsonType": "string"},
        "displayText": {"bsonType": "string"},
        "ranges": {
            "bsonType": "array",
            "items": REFERENCE_RANGE_ITEM,
        },
    },
}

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
            "documentName": {"bsonType": "string"},
            "fields": {
                "bsonType": "array",
                "minItems": 1,
                "items": {
                    "bsonType": "object",
                    "required": ["fieldCode", "fieldName", "dataType", "validation"],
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
                        "validation": {
                            "bsonType": "object",
                            "required": ["isRequired"],
                            "properties": {
                                "isRequired": {"bsonType": "bool"},
                                "min": {"bsonType": NULLABLE_NUMBER},
                                "max": {"bsonType": NULLABLE_NUMBER},
                                "minLength": {"bsonType": NULLABLE_NUMBER},
                                "maxLength": {"bsonType": NULLABLE_NUMBER},
                                "decimalPlaces": {"bsonType": NULLABLE_NUMBER},
                                "allowNegative": {"bsonType": "bool"},
                                "allowZero": {"bsonType": "bool"},
                                "allowedValues": {
                                    "bsonType": "array",
                                    "items": {"bsonType": "string"},
                                },
                            },
                        },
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
                        "extractedValue": {"bsonType": MIXED},
                        "convertedValue": {"bsonType": MIXED},
                        "unit": {"bsonType": "string"},
                        "referenceRange": REFERENCE_RANGE_OBJECT,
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
                            "bsonType": "object",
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


def normalize_validation_statuses(db: Database) -> None:
    """Map legacy validation statuses to INVALID before the validator is tightened.

    Validation now answers only "does this value match the master datatype?", so
    statuses such as NOT_VALIDATED / NOT_APPLICABLE are no longer part of the model.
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
    standard_unit: str,
    accepted_units: list[str],
) -> dict[str, Any]:
    return {
        "fieldCode": code,
        "fieldName": name,
        "recognizedNames": recognized,
        "dataType": "NUMBER",
        "unit": {"standardUnit": standard_unit, "acceptedUnits": accepted_units},
        "validation": {
            "isRequired": True,
            "min": 0,
            "max": None,
            "minLength": None,
            "maxLength": None,
            "decimalPlaces": None,
            "allowNegative": False,
            "allowZero": True,
            "allowedValues": [],
        },
    }


def extracted_field(
    code: str,
    name: str,
    value: float,
    unit: str,
    source_text: str,
    confidence: float,
    corrected_value: float | None = None,
    comments: str | None = None,
) -> dict[str, Any]:
    field: dict[str, Any] = {
        "fieldCode": code,
        "fieldName": name,
        "dataType": "NUMBER",
        "extractedValue": value,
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
    }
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

    # Master data definition: one Blood Report master with three fields.
    upsert(db, "document_master_data", {
        "_id": MASTER_ID,
        "documentType": "MEDICAL_BLOOD_REPORT",
        "documentTypeCategory": "MEDICAL_BLOOD_REPORT",
        "documentName": "Blood Report",
        "fields": [
            master_field("WBC_COUNT", "White Blood Cell Count",
                         ["WBC", "WBC Count", "TLC", "Total Leukocyte Count"],
                         "cells/µL", ["cells/µL", "10³/µL"]),
            master_field("RBC_COUNT", "Red Blood Cell Count",
                         ["RBC", "RBC Count", "Total RBC Count"],
                         "million cells/µL", ["million cells/µL"]),
            master_field("HAEMOGLOBIN", "Haemoglobin", ["Hb", "HGB"],
                         "g/dL", ["g/dL"]),
        ],
        "isActive": True,
        "isDeleted": False,
        "createdBy": USER_ID,
        "createdAt": utc("2026-11-20T10:00:00.000Z"),
        "updatedBy": USER_ID,
        "updatedAt": utc("2026-11-20T10:00:00.000Z"),
    })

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
                            "WBC Count: 850 cells/µL", 0.78, corrected_value=8500),
            extracted_field("RBC_COUNT", "Red Blood Cell Count", 3.2,
                            "million cells/µL", "RBC Count: 3.2 million cells/µL", 0.97),
            extracted_field("HAEMOGLOBIN", "Haemoglobin", 13.5, "g/dL",
                            "Haemoglobin: 13.5 g/dL", 0.99),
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

    ensure_collection(db, "document_master_data", MASTER_VALIDATOR, [
        IndexModel([("documentType", ASCENDING)], unique=True),
        IndexModel([("documentTypeCategory", ASCENDING)], unique=True, sparse=True),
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
