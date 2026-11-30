"""Read/write access to active document master definitions."""

import re
from datetime import datetime, timezone
from typing import Any

from bson import ObjectId

from app.db.mongo import get_document_master_data_collection
from app.services.document_hints import normalize_extraction_hints
from app.services.document_type import (
    document_type_category,
    infer_document_type,
)
from app.services.prompt_master_store import (
    get_prompt,
    prompt_match_summary,
    try_resolve_for_master,
)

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

# Keep document master records readable: prompt link directly under the type,
# business fields next, and audit fields at the bottom.
_MASTER_FIELD_ORDER = (
    "_id",
    "documentType",
    "documentTypeCategory",
    "promptId",
    "documentName",
    "fields",
    "additionalExtractionHints",
    "isActive",
    "isDeleted",
)
_MASTER_AUDIT_FIELDS = ("createdBy", "createdAt", "updatedBy", "updatedAt")


def ordered_master_document(master: dict[str, Any]) -> dict[str, Any]:
    """Return a master document with a stable field order."""
    ordered: dict[str, Any] = {}
    reserved = set(_MASTER_FIELD_ORDER) | set(_MASTER_AUDIT_FIELDS)

    for key in _MASTER_FIELD_ORDER:
        if key in master:
            ordered[key] = master[key]
    for key, value in master.items():
        if key not in reserved:
            ordered[key] = value
    for key in _MASTER_AUDIT_FIELDS:
        if key in master:
            ordered[key] = master[key]
    return ordered


def _oid(value: str | ObjectId) -> ObjectId:
    return value if isinstance(value, ObjectId) else ObjectId(str(value))


def _public_id(document: dict[str, Any]) -> dict[str, Any]:
    document_type = infer_document_type(document)
    prompt = try_resolve_for_master(document)
    summary = prompt_match_summary(prompt) or {}
    return {
        "documentMasterId": str(document["_id"]),
        "documentType": document_type,
        "documentTypeCategory": document.get("documentTypeCategory")
        or document_type_category(document_type),
        "documentName": document.get("documentName", ""),
        "promptId": str(document["promptId"]) if document.get("promptId") else None,
        "promptName": summary.get("name"),
        "promptVersion": summary.get("version"),
        "promptMatchSource": summary.get("matchSource"),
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
            }
        )
    return {
        **_public_id(master),
        "fields": fields,
        "prompt": prompt_match_summary(try_resolve_for_master(master)),
        "additionalExtractionHints": normalize_extraction_hints(
            master.get("additionalExtractionHints")
        )
        or {},
    }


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

    field: dict[str, Any] = {
        "fieldCode": code,
        "fieldName": name,
        "dataType": data_type,
        "recognizedNames": _clean_names(
            definition.get("recognizedNames")
            if definition.get("recognizedNames") is not None
            else (existing or {}).get("recognizedNames")
        ),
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
    prompt_id: str | ObjectId | None = None,
    additional_extraction_hints: dict[str, Any] | None = None,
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

    if additional_extraction_hints is not None:
        update["$set"]["additionalExtractionHints"] = (
            normalize_extraction_hints(additional_extraction_hints) or {}
        )

    candidate = {
        **master,
        "fields": normalized,
        "documentName": update["$set"].get("documentName", master.get("documentName")),
    }
    inferred_type = infer_document_type(candidate)
    if not master.get("documentType") or master.get("documentType") in {
        "GENERIC",
        "GENERIC_DOCUMENT",
        "MEDICAL",
    }:
        update["$set"]["documentType"] = inferred_type
        update["$set"]["documentTypeCategory"] = document_type_category(inferred_type)

    if prompt_id is not None and str(prompt_id).strip():
        selected_prompt = get_prompt(str(prompt_id))
        if selected_prompt is None:
            raise ValueError("The selected prompt was not found in the local JSON prompt files.")
        update["$set"]["promptId"] = str(prompt_id)
    else:
        update["$unset"] = {"promptId": ""}

    collection.update_one({"_id": oid}, update)
    updated = collection.find_one({"_id": oid})
    if updated:
        ordered = ordered_master_document(updated)
        if list(updated.keys()) != list(ordered.keys()):
            collection.replace_one({"_id": oid}, ordered)
            updated = ordered
    return master_detail(updated) if updated else None
