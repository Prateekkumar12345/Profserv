"""Domain detection shared by document masters, prompts and generic extraction.

The master carries a ``documentType``. When it is missing or still the generic
placeholder, we infer it from the master name and its field definitions. This is
what lets the backend auto-match a prompt without asking the user to choose one.
"""

import re
from typing import Any

GENERIC_DOCUMENT_TYPE = "GENERIC_DOCUMENT"
LAB_DOCUMENT_TYPES = {
    "LAB_REPORT",
    "BLOOD_REPORT",
    "MEDICAL_BLOOD_REPORT",
    "MEDICAL_LAB_REPORT",
}
INVOICE_DOCUMENT_TYPES = {"INVOICE", "BILL", "TAX_INVOICE", "INVOICE_DOCUMENT"}

LAB_TOKENS = (
    "HAEMOGLOBIN",
    "HEMOGLOBIN",
    "HBA1C",
    "WBC",
    "RBC",
    "PLATELET",
    "TSH",
    "T3_TOTAL",
    "T4_TOTAL",
    "VITAMIN",
    "CHOLESTEROL",
    "TRIGLYCERIDE",
    "GLUCOSE",
    "CREATININE",
    "BILIRUBIN",
    "ALBUMIN",
    "REFERENCE_RANGE",
    "REFERENCE_INTERVAL",
    "BLOOD",
    "LABORATORY",
    "HAEMATOLOGY",
    "BIOCHEMISTRY",
    "INVESTIGATION",
)

INVOICE_TOKENS = (
    "INVOICE",
    "BILL",
    "GSTIN",
    "GST",
    "TOTAL_AMOUNT",
    "TAX_AMOUNT",
    "VENDOR",
    "SUPPLIER",
    "PURCHASE_ORDER",
    "PO_NUMBER",
    "SUBTOTAL",
)


def _token_text(master: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in ("documentName", "documentType", "documentTypeCategory"):
        value = master.get(key)
        if value:
            parts.append(str(value))
    for field in master.get("fields", []) or []:
        if not isinstance(field, dict):
            continue
        for key in ("fieldCode", "fieldName"):
            if field.get(key):
                parts.append(str(field[key]))
        for name in field.get("recognizedNames") or field.get("aliases") or []:
            if name:
                parts.append(str(name))
    return " ".join(parts).upper()


def normalize_document_type(value: Any) -> str | None:
    """Normalize a caller-supplied document type to the uppercase-code form."""
    text = re.sub(r"[^A-Z0-9]+", "_", str(value or "").strip().upper()).strip("_")
    return text or None


def infer_document_type(master: dict[str, Any]) -> str:
    """Return the master's declared type, or infer one from its name and fields."""
    declared = normalize_document_type(
        master.get("documentType") or master.get("documentTypeCategory")
    )
    if declared and declared not in {"GENERIC", GENERIC_DOCUMENT_TYPE, "MEDICAL"}:
        return declared

    text = _token_text(master)
    if any(token in text for token in INVOICE_TOKENS):
        return "INVOICE"
    if any(token in text for token in LAB_TOKENS):
        return "MEDICAL_BLOOD_REPORT"
    return GENERIC_DOCUMENT_TYPE


def document_type_category(document_type: str | None) -> str:
    value = document_type or GENERIC_DOCUMENT_TYPE
    if value in LAB_DOCUMENT_TYPES:
        return "MEDICAL"
    if value in INVOICE_DOCUMENT_TYPES:
        return "FINANCE"
    return "GENERAL"


def is_lab_document_type(document_type: str | None) -> bool:
    value = document_type or ""
    return value in LAB_DOCUMENT_TYPES or "BLOOD" in value or "LAB" in value
