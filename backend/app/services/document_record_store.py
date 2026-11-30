"""Creation, querying and review of structured document_records."""

import re
from datetime import date, datetime, timezone
from typing import Any

from bson import ObjectId

from app.core.config import settings
from app.db.mongo import get_document_records_collection
from app.schemas.extraction import ExtractionResult
from app.services.document_master_store import get_active_master, get_master
from app.services.document_type import document_type_category, infer_document_type, is_lab_document_type
from app.services.models import LlmExtractionResult
from app.services.reference_range import (
    extract_reference_interval,
    from_biological_reference_interval,
)
from app.utils.serialization import to_jsonable


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _oid(value: str | ObjectId | None) -> ObjectId:
    if isinstance(value, ObjectId):
        return value
    return ObjectId(str(value))


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _match_master_field(master: dict[str, Any], investigation_name: str) -> dict[str, Any] | None:
    """Match an AI investigation label to a field code from the master definition."""
    target = _normalize(investigation_name)
    for field in master.get("fields", []):
        names = [field.get("fieldCode", ""), field.get("fieldName", "")]
        names += field.get("recognizedNames") or field.get("aliases") or []
        normalized = [_normalize(name) for name in names if name]
        if target in normalized:
            return field
        if any(target and (target in name or name in target) for name in normalized):
            return field
    return None


def _convert_value(field: dict[str, Any], value: Any) -> Any:
    data_type = field.get("dataType")
    if value is None:
        return None
    try:
        if data_type == "NUMBER":
            if isinstance(value, (int, float)):
                return value
            cleaned = re.sub(r"[<>=~]\s*", "", str(value)).replace(",", "").strip()
            number = float(cleaned)
            return int(number) if number.is_integer() else number
        if data_type == "BOOLEAN":
            if isinstance(value, bool):
                return value
            normalized = str(value).strip().lower()
            if normalized in {"true", "yes", "positive", "1"}:
                return True
            if normalized in {"false", "no", "negative", "0"}:
                return False
            # Leave unrecognized text unchanged so datatype validation can reject it.
            return value
        if data_type in {"STRING", "DATE", "DATETIME", "ARRAY", "OBJECT"}:
            return value
    except (TypeError, ValueError):
        return value
    return value


def _matches_declared_type(data_type: str | None, value: Any) -> bool:
    """Check only that the stored value matches the master field's datatype."""
    if value is None:
        return False
    if data_type == "NUMBER":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if data_type == "BOOLEAN":
        return isinstance(value, bool)
    if data_type == "STRING":
        return isinstance(value, str)
    if data_type in {"DATE", "DATETIME"}:
        return isinstance(value, (str, date, datetime))
    if data_type == "ARRAY":
        return isinstance(value, (list, tuple))
    if data_type == "OBJECT":
        return isinstance(value, dict)
    return False


def validate_value(field: dict[str, Any], value: Any) -> str:
    """Return VALID/INVALID from datatype matching alone.

    Clinical ranges, required flags, length limits, decimal places and allowed
    values are deliberately ignored. A high or low RBC/WBC value is still valid
    as long as it was extracted as the configured datatype.
    """
    return "VALID" if _matches_declared_type(field.get("dataType"), value) else "INVALID"


def _fragment(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _page_number_from_pages(pages: list[Any] | None, *fragments: Any) -> int:
    """Find the 1-based page containing the AI's evidence snippet.

    Extraction results keep each page's verbatim text, so the page can be
    derived locally without asking the model for it. Falls back to page 1 when
    the snippet cannot be located (e.g. normalized punctuation differs).
    """
    needles = [_fragment(item) for item in fragments]
    needles = [needle for needle in needles if needle]
    for page in pages or []:
        page_number = getattr(page, "page", None)
        text = getattr(page, "text", None)
        if isinstance(page, dict):
            page_number = page.get("page", page_number)
            text = page.get("text", text)
        page_text = _fragment(text)
        if not page_text:
            continue
        if any(needle in page_text for needle in needles):
            try:
                return max(1, int(page_number or 1))
            except (TypeError, ValueError):
                return 1
    return 1


def build_extracted_fields(
    *,
    master: dict[str, Any],
    result: ExtractionResult,
    llm_result: LlmExtractionResult | None = None,
    ai_only: bool = False,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Build stored ``extractedFields`` from an AI pass and, optionally, heuristics.

    Shared by new uploads and by ``replace_extracted_fields`` so a repair uses the
    exact same provenance, page numbers, units and reference intervals as ingestion.
    """
    now = now or _now()

    # Build LLM fields first so the deterministic matcher can skip duplicates.
    llm_fields: list[dict[str, Any]] = []
    llm_codes: set[str] = set()
    if llm_result is not None:
        definitions = {
            definition.get("fieldCode"): definition
            for definition in master.get("fields", [])
            if definition.get("fieldCode")
        }
        for proposed in llm_result.fields:
            definition = definitions.get(proposed.fieldCode)
            if definition is None or proposed.value is None:
                continue

            converted = _convert_value(definition, proposed.value)
            page_number = _page_number_from_pages(
                result.pages, proposed.sourceText, proposed.value, converted
            )
            # The collection validator restricts method to OCR_AI/TEXT_AI/MANUAL/API.
            # "API" plus provider/model identifies an Azure OpenAI sourced value.
            source: dict[str, Any] = {
                "method": "API",
                "provider": "AZURE_OPENAI",
                "model": llm_result.model,
                "pageNumber": page_number,
            }
            if proposed.sourceText:
                source["sourceText"] = proposed.sourceText

            field: dict[str, Any] = {
                "fieldCode": proposed.fieldCode,
                "fieldName": definition.get("fieldName") or proposed.fieldCode,
                "dataType": definition.get("dataType") or "STRING",
                "extractedValue": str(proposed.value),
                "convertedValue": converted,
                "extractionSource": source,
                "aiValidationResult": {
                    "status": validate_value(definition, converted),
                    "validatedAt": now,
                },
                "correction": None,
            }
            # confidenceScore is a required-number property in the schema: omit
            # it entirely rather than storing null.
            if proposed.confidence is not None:
                field["confidenceScore"] = proposed.confidence
            unit = proposed.unit
            if not unit:
                master_unit = definition.get("unit")
                unit = (
                    master_unit.get("standardUnit")
                    if isinstance(master_unit, dict)
                    else master_unit
                )
            if unit:
                field["unit"] = str(unit)
            reference_interval = extract_reference_interval(proposed.referenceInterval)
            if reference_interval:
                field["referenceInterval"] = reference_interval
            llm_fields.append(field)
            llm_codes.add(proposed.fieldCode)

    heuristic_fields: list[dict[str, Any]] = []
    lab_report = result.labReport
    if not ai_only and lab_report is not None and is_lab_document_type(infer_document_type(master)):
        for section in lab_report.reportSections or []:
            for investigation in section.investigations or []:
                field_def = _match_master_field(master, investigation.investigationName)
                if field_def is None:
                    continue
                code = field_def.get("fieldCode")
                if code in llm_codes:
                    continue
                raw_value = investigation.result.value if investigation.result else None
                converted = _convert_value(field_def, raw_value)
                unit = investigation.result.unit if investigation.result else None
                page_number = _page_number_from_pages(
                    result.pages,
                    investigation.rawLine,
                    investigation.investigationName,
                    raw_value,
                )
                matched: dict[str, Any] = {
                    "fieldCode": code,
                    "fieldName": field_def.get("fieldName") or code,
                    "dataType": field_def.get("dataType") or "STRING",
                    "extractedValue": "" if raw_value is None else str(raw_value),
                    "convertedValue": converted,
                    "extractionSource": {
                        "method": "TEXT_AI",
                        "sourceText": investigation.rawLine or investigation.investigationName,
                        "pageNumber": page_number,
                    },
                    "confidenceScore": 0.9,
                    "aiValidationResult": {
                        "status": validate_value(field_def, converted),
                        "validatedAt": now,
                    },
                    "correction": None,
                }
                # The schema only permits a string unit; omit it when absent.
                if unit:
                    matched["unit"] = unit
                reference_interval = from_biological_reference_interval(
                    getattr(investigation, "biologicalReferenceInterval", None)
                )
                if reference_interval:
                    matched["referenceInterval"] = reference_interval
                heuristic_fields.append(matched)

    return llm_fields + heuristic_fields


def create_from_result(
    *,
    organization_id: str | ObjectId,
    raw_extraction_id: ObjectId,
    document_master_id: str | ObjectId,
    result: ExtractionResult,
    file_url: str,
    gridfs_id: str | ObjectId | None = None,
    entity_type: str | None = None,
    entity_id: str | ObjectId | None = None,
    created_by: str | ObjectId | None = None,
    llm_result: LlmExtractionResult | None = None,
    ai_only: bool = False,
) -> ObjectId:
    """Create a document_records document from an AI extraction.

    ``llm_result`` values are preferred: any field code proposed by the LLM
    replaces the deterministic match for that code. When ``ai_only`` is true,
    deterministic matching is skipped entirely so the record contains only
    values explicitly proposed by the AI pass. ``aiValidationResult`` reflects
    datatype matching only, never clinical or configured ranges.
    """
    master = get_active_master(document_master_id)
    if master is None:
        raise ValueError("Document master not found or inactive.")

    now = _now()
    extracted_fields = build_extracted_fields(
        master=master,
        result=result,
        llm_result=llm_result,
        ai_only=ai_only,
        now=now,
    )

    document_type = infer_document_type(master)
    document: dict[str, Any] = {
        "_id": ObjectId(),
        "organizationId": _oid(organization_id),
        "rawExtractionId": _oid(raw_extraction_id),
        "documentMasterId": master["_id"],
        "documentType": document_type,
        "documentTypeCategory": master.get("documentTypeCategory")
        or document_type_category(document_type),
        "documentName": master.get("documentName", ""),
        "documentFile": {
            "fileName": result.filename,
            "fileUrl": file_url,
            "fileType": "application/pdf" if result.fileType == "pdf" else "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "fileSize": int(result.sizeBytes),
            "uploadedAt": now,
        },
    }
    if gridfs_id is not None:
        document["documentFile"]["gridfsId"] = _oid(gridfs_id)
    if llm_result:
        if llm_result.promptId:
            document["promptId"] = str(llm_result.promptId)
        if llm_result.promptVersion is not None:
            document["promptVersion"] = int(llm_result.promptVersion)
        if llm_result.promptName:
            document["promptName"] = llm_result.promptName

    document.update(
        {
            "extractedFields": extracted_fields,
            # A processed record is already awaiting human decision, so it starts in
            # review. There is no separate "start review" step.
            "review": {"status": "IN_REVIEW", "reviewedBy": None, "reviewedAt": None},
            "isDeleted": False,
            "createdBy": _oid(created_by) if created_by else _oid(settings.DEFAULT_USER_ID),
            "createdAt": now,
            "updatedBy": _oid(created_by) if created_by else _oid(settings.DEFAULT_USER_ID),
            "updatedAt": now,
        }
    )
    if entity_type and entity_id:
        document["entityType"] = entity_type
        document["entityId"] = _oid(entity_id)

    get_document_records_collection().insert_one(document)
    return document["_id"]


def replace_extracted_fields(
    record: dict[str, Any],
    *,
    result: ExtractionResult,
    llm_result: LlmExtractionResult | None,
    updated_by: str | ObjectId,
    ai_only: bool = True,
) -> list[dict[str, Any]]:
    """Rebuild one existing record's fields from a fresh AI pass.

    Review decision, corrections and audit history are untouched; only the
    extracted field list (and the audit timestamp) are replaced. This is used by
    `scripts/repair_blood_report_records.py` to upgrade records created before the master
    contained every investigation.
    """
    master = get_master(record.get("documentMasterId"))
    if master is None:
        raise ValueError("Document master not found for this record.")

    now = _now()
    fields = build_extracted_fields(
        master=master,
        result=result,
        llm_result=llm_result,
        ai_only=ai_only,
        now=now,
    )
    get_document_records_collection().update_one(
        {"_id": record["_id"]},
        {
            "$set": {
                "extractedFields": fields,
                "updatedBy": _oid(updated_by),
                "updatedAt": now,
            }
        },
    )
    return fields


def get_record(record_id: str | ObjectId, organization_id: str | ObjectId) -> dict[str, Any] | None:
    return get_document_records_collection().find_one(
        {"_id": _oid(record_id), "organizationId": _oid(organization_id), "isDeleted": {"$ne": True}}
    )


def find_record_for_raw_extraction(raw_extraction_id: ObjectId) -> dict[str, Any] | None:
    return get_document_records_collection().find_one(
        {"rawExtractionId": _oid(raw_extraction_id), "isDeleted": {"$ne": True}}
    )


def serialize_record(record: dict[str, Any]) -> dict[str, Any]:
    review = dict(record.get("review") or {})
    # Older records were created as PENDING before review started automatically.
    if review.get("status") == "PENDING":
        review["status"] = "IN_REVIEW"

    # The stored extractedFields stay transactional-only. Recognized names come
    # from the active master definition and are joined here for the review UI so
    # an admin can see which aliases the AI could have matched.
    recognized_by_code: dict[str, list[str]] = {}
    master_id = record.get("documentMasterId")
    if master_id:
        try:
            master = get_master(master_id)
        except Exception:
            master = None
        for definition in (master or {}).get("fields", []):
            code = definition.get("fieldCode")
            if not code:
                continue
            names = definition.get("recognizedNames") or definition.get("aliases") or []
            recognized_by_code[str(code)] = [
                str(name).strip() for name in names if str(name).strip()
            ]

    extracted_fields = to_jsonable(record.get("extractedFields", []))
    for field in extracted_fields:
        field["recognizedNames"] = recognized_by_code.get(field.get("fieldCode"), [])

    prompt = None
    if record.get("promptId"):
        try:
            from app.services.prompt_master_store import get_prompt, prompt_match_summary

            prompt = prompt_match_summary(get_prompt(record.get("promptId")))
            if prompt and record.get("promptVersion") is not None:
                prompt["version"] = int(record["promptVersion"])
        except Exception:
            prompt = None

    return {
        "documentRecordId": str(record["_id"]),
        "documentName": record.get("documentName"),
        "documentType": record.get("documentType"),
        "documentMasterId": str(master_id) if master_id else None,
        "prompt": prompt,
        "documentFile": to_jsonable(record.get("documentFile")),
        "extractedFields": extracted_fields,
        "review": to_jsonable(review),
        "rawExtractionId": str(record.get("rawExtractionId")) if record.get("rawExtractionId") else None,
    }


def _field_definition(master: dict[str, Any] | None, field: dict[str, Any]) -> dict[str, Any]:
    if master:
        for definition in master.get("fields", []):
            if definition.get("fieldCode") == field.get("fieldCode"):
                return definition
    return {
        "fieldCode": field.get("fieldCode"),
        "dataType": field.get("dataType"),
    }


def correct_field(
    record: dict[str, Any],
    field_code: str,
    corrected_value: Any,
    comments: str | None,
    updated_by: str | ObjectId,
) -> dict[str, Any] | None:
    master = get_master(record.get("documentMasterId"))
    fields = record.get("extractedFields", [])
    field = next((item for item in fields if item.get("fieldCode") == field_code), None)
    if field is None:
        return None

    definition = _field_definition(master, field)
    converted = _convert_value(definition, corrected_value)
    if validate_value(definition, converted) == "INVALID":
        raise ValueError("Corrected value does not match the master field datatype.")

    correction: dict[str, Any] = {"correctedValue": converted}
    if comments is not None:
        correction["comments"] = comments
    get_document_records_collection().update_one(
        {"_id": record["_id"]},
        {
            "$set": {
                "extractedFields.$[field].correction": correction,
                "updatedBy": _oid(updated_by),
                "updatedAt": _now(),
            }
        },
        array_filters=[{"field.fieldCode": field_code}],
    )
    return {"fieldCode": field_code, "correction": correction}


def revalidate_field(
    record: dict[str, Any],
    field_code: str,
    updated_by: str | ObjectId,
) -> dict[str, Any] | None:
    master = get_master(record.get("documentMasterId"))
    fields = record.get("extractedFields", [])
    field = next((item for item in fields if item.get("fieldCode") == field_code), None)
    if field is None:
        return None

    definition = _field_definition(master, field)
    correction = field.get("correction") or {}
    effective_value = correction.get("correctedValue")
    if effective_value is None:
        effective_value = field.get("convertedValue")
    if effective_value is None:
        effective_value = field.get("extractedValue")

    result = {
        "status": validate_value(definition, effective_value),
        "validatedAt": _now(),
    }
    get_document_records_collection().update_one(
        {"_id": record["_id"]},
        {
            "$set": {
                "extractedFields.$[field].aiValidationResult": result,
                "updatedBy": _oid(updated_by),
                "updatedAt": _now(),
            }
        },
        array_filters=[{"field.fieldCode": field_code}],
    )
    return {"fieldCode": field_code, "aiValidationResult": result}


def update_review(
    record: dict[str, Any],
    action: str,
    reviewed_by: str | ObjectId,
) -> dict[str, Any]:
    now = _now()
    if action not in {"approve", "reject"}:
        raise ValueError(f"Unknown review action: {action}")
    review = {
        "status": "APPROVED" if action == "approve" else "REJECTED",
        "reviewedBy": _oid(reviewed_by),
        "reviewedAt": now,
    }

    get_document_records_collection().update_one(
        {"_id": record["_id"]},
        {
            "$set": {
                "review": review,
                "updatedBy": _oid(reviewed_by),
                "updatedAt": now,
            }
        },
    )
    return review
