"""Read/write access to active document master definitions."""

import re
from datetime import datetime, timezone
from typing import Any

from bson import ObjectId

from app.db.mongo import get_document_master_data_collection

DATA_TYPES = {
    "STRING",
    "NUMBER",
    "BOOLEAN",
    "DATE",
    "DATETIME",
    "ARRAY",
    "OBJECT",
}
FIELD_CODE_PATTERN = re.compile(r"^[A-Z0-9]+(_[A-Z0-9]+)*$")


def _oid(value: str | ObjectId) -> ObjectId:
    return value if isinstance(value, ObjectId) else ObjectId(str(value))


def _public_id(document: dict[str, Any]) -> dict[str, Any]:
    return {
        "documentMasterId": str(document["_id"]),
        "documentType": document.get("documentType") or document.get("documentTypeCategory"),
        "documentName": document.get("documentName", ""),
    }


def list_active_masters(document_type: str | None = None) -> list[dict[str, Any]]:
    query: dict[str, Any] = {"isActive": True, "isDeleted": {"$ne": True}}
    if document_type:
        query["$or"] = [
            {"documentType": document_type},
            {"documentTypeCategory": document_type},
        ]
    return [
        _public_id(doc)
        for doc in get_document_master_data_collection().find(query).sort("documentName", 1)
    ]


def get_active_master(master_id: str | ObjectId) -> dict[str, Any] | None:
    oid = master_id if isinstance(master_id, ObjectId) else ObjectId(str(master_id))
    return get_document_master_data_collection().find_one(
        {"_id": oid, "isActive": True, "isDeleted": {"$ne": True}}
    )


def get_master(master_id: str | ObjectId) -> dict[str, Any] | None:
    oid = master_id if isinstance(master_id, ObjectId) else ObjectId(str(master_id))
    return get_document_master_data_collection().find_one({"_id": oid})


def master_detail(master: dict[str, Any]) -> dict[str, Any]:
    """Return the API representation of a master, including its fields."""
    fields = []
    for field in master.get("fields", []):
        fields.append(
            {
                "fieldCode": field.get("fieldCode"),
                "fieldName": field.get("fieldName"),
                "dataType": field.get("dataType"),
                "recognizedNames": field.get("recognizedNames") or field.get("aliases") or [],
                "unit": field.get("unit"),
                "validation": field.get("validation") or {},
            }
        )
    return {**_public_id(master), "fields": fields}


def _clean_names(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    return [str(item).strip() for item in values if str(item).strip()]


def _normalize_unit(value: Any) -> dict[str, Any] | None:
    if isinstance(value, str) and value.strip():
        return {"standardUnit": value.strip(), "acceptedUnits": []}
    if not isinstance(value, dict):
        return None
    standard = str(value.get("standardUnit") or "").strip()
    if not standard:
        return None
    return {
        "standardUnit": standard,
        "acceptedUnits": _clean_names(value.get("acceptedUnits")),
    }


def _normalize_field(definition: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate and normalize one submitted field for MongoDB schema compliance."""
    code = str(definition.get("fieldCode") or "").strip().upper()
    name = str(definition.get("fieldName") or "").strip()
    data_type = str(definition.get("dataType") or "").strip().upper()

    if not FIELD_CODE_PATTERN.fullmatch(code):
        raise ValueError(
            f"Invalid fieldCode '{code}'. Use uppercase letters, digits and underscores."
        )
    if not name:
        raise ValueError(f"fieldName is required for {code}.")
    if data_type not in DATA_TYPES:
        raise ValueError(f"Invalid dataType '{data_type}' for {code}.")

    # Stored validation rules are reference-only metadata. Preserve the existing
    # object when editing a field; new fields start with the required flag.
    validation = (existing or {}).get("validation")
    if not isinstance(validation, dict) or not validation.get("isRequired"):
        validation = {"isRequired": True}

    field: dict[str, Any] = {
        "fieldCode": code,
        "fieldName": name,
        "dataType": data_type,
        "recognizedNames": _clean_names(
            definition.get("recognizedNames")
            if definition.get("recognizedNames") is not None
            else (existing or {}).get("recognizedNames")
        ),
        "validation": validation,
    }
    unit = _normalize_unit(
        definition.get("unit")
        if definition.get("unit") is not None
        else (existing or {}).get("unit")
    )
    if unit is not None:
        field["unit"] = unit
    return field


def update_master_fields(
    master_id: str | ObjectId,
    fields: list[dict[str, Any]],
    user_id: str | ObjectId,
    document_name: str | None = None,
) -> dict[str, Any] | None:
    """Replace a master's fields, add/remove/edit fields in one audited write."""
    collection = get_document_master_data_collection()
    oid = _oid(master_id)
    master = collection.find_one({"_id": oid, "isActive": True, "isDeleted": {"$ne": True}})
    if master is None:
        return None

    existing_by_code = {
        field.get("fieldCode"): field for field in master.get("fields", [])
    }
    normalized = [
        _normalize_field(definition, existing_by_code.get(str(definition.get("fieldCode") or "").strip().upper()))
        for definition in fields
    ]
    codes = [field["fieldCode"] for field in normalized]
    if len(codes) != len(set(codes)):
        raise ValueError("fieldCode values must be unique within a master.")

    update: dict[str, Any] = {
        "$set": {
            "fields": normalized,
            "updatedBy": _oid(user_id),
            "updatedAt": datetime.now(timezone.utc),
        }
    }
    if document_name is not None:
        clean_name = str(document_name).strip()
        if not clean_name:
            raise ValueError("documentName cannot be empty.")
        update["$set"]["documentName"] = clean_name

    collection.update_one({"_id": oid}, update)
    updated = collection.find_one({"_id": oid})
    return master_detail(updated) if updated else None
