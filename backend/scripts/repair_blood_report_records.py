"""Re-extract every investigation for existing Blood Report records.

Records created before the master contained all investigations (or before the
"extract every matching investigation" prompt change) only have a few fields.
This script re-runs the AI pass against the stored report text and replaces each
record's ``extractedFields`` in place, preserving review state and corrections.

Usage (from the backend directory):
    python -B scripts/repair_blood_report_records.py
    python -B scripts/repair_blood_report_records.py <recordId> [<recordId> ...]
"""

import hashlib
import sys
from pathlib import Path

from bson import ObjectId

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import settings
from app.db.mongo import get_document_records_collection, get_raw_extractions_collection
from app.schemas.extraction import ExtractionResult
from app.services import document_record_store
from app.services.document_extractor import DocumentExtractor
from app.services.document_file_store import DocumentFileStore
from app.services.document_master_store import get_master
from app.services.lab_report_mapper import map_to_lab_report
from app.services.llm_field_extractor import LlmFieldExtractor
from app.services.models import LlmExtractionResult
from app.services.text_analyzer import extract_key_values
from app.utils.file_utils import resolve_uploaded_path, safe_filename
from app.utils.text_utils import clean_lines

REPORT_FILENAME = "Blood Reports (1)_edited.pdf"


def _upload_dir() -> Path:
    path = Path(settings.UPLOAD_DIR)
    if not path.is_absolute():
        path = BACKEND_ROOT / path
    return path


def _source_bytes(
    file_info: dict, filename: str | None = None
) -> tuple[bytes, int] | None:
    """Read the original report from GridFS, falling back to legacy local files."""
    store = DocumentFileStore()
    file_id = store.file_id(file_info)
    if file_id is not None:
        stored = store.read(file_id)
        if stored is not None:
            size = int(file_info.get("fileSize") or len(stored[0]))
            return stored[0], size

    fallback_name = safe_filename(filename or REPORT_FILENAME)
    path = resolve_uploaded_path(file_info.get("fileUrl"), fallback_name, _upload_dir())
    if path is None or not path.is_file():
        candidates = sorted(_upload_dir().glob(f"*_{fallback_name}"))
        path = candidates[-1] if candidates else None
    if path is not None and path.is_file():
        data = path.read_bytes()
        return data, int(file_info.get("fileSize") or len(data))
    return None


def _build_result(
    record: dict,
    raw: dict,
    text: str,
) -> ExtractionResult:
    """Prefer re-parsing the stored PDF so page numbers stay accurate."""
    file_info = raw.get("documentFile") or record.get("documentFile") or {}
    filename = file_info.get("fileName") or REPORT_FILENAME
    source = _source_bytes(file_info, filename)
    if source is not None:
        return DocumentExtractor(settings).extract_bytes(
            source[0], filename=filename, size=source[1]
        )

    lines = clean_lines(text)
    key_values = extract_key_values(lines)
    lab_report = map_to_lab_report(lines=lines, key_values=key_values, tables=[])
    return ExtractionResult(
        filename=filename,
        fileType="pdf" if filename.lower().endswith(".pdf") else "docx",
        sizeBytes=int(file_info.get("fileSize") or 0),
        rawText=text,
        lines=lines,
        labReport=lab_report,
        warnings=["Original file unavailable; page numbers fall back to page 1."],
    )


def repair(record_ids: list[str] | None = None) -> None:
    records_collection = get_document_records_collection()
    raw_collection = get_raw_extractions_collection()

    query = {"isDeleted": {"$ne": True}}
    if record_ids:
        query["_id"] = {"$in": [ObjectId(value) for value in record_ids]}
    else:
        query["documentFile.fileName"] = REPORT_FILENAME

    records = list(records_collection.find(query))
    if not records:
        print("No matching document records found.")
        return

    llm_cache: dict[str, LlmExtractionResult] = {}
    extractor = LlmFieldExtractor(settings)

    for record in records:
        record_id = str(record["_id"])
        raw_id = record.get("rawExtractionId")
        raw = raw_collection.find_one({"_id": ObjectId(str(raw_id))}) if raw_id else None
        text = (raw or {}).get("rawExtractedContent") or ""
        if not text.strip():
            print(f"{record_id}: skipped - no stored raw text.")
            continue

        master = get_master(record.get("documentMasterId"))
        if master is None:
            print(f"{record_id}: skipped - document master not found.")
            continue

        cache_key = hashlib.sha256(text.encode("utf-8")).hexdigest()
        llm_result = llm_cache.get(cache_key)
        if llm_result is None:
            llm_result = extractor.extract(
                raw_text=text,
                master=master,
                filename=(raw or {}).get("documentFile", {}).get("fileName") or REPORT_FILENAME,
            )
            if not llm_result.succeeded or not llm_result.fields:
                detail = llm_result.warnings[0] if llm_result.warnings else "no fields returned"
                print(f"{record_id}: AI extraction failed - {detail}")
                continue
            llm_cache[cache_key] = llm_result

        result = _build_result(record, raw or {}, text)
        before = len(record.get("extractedFields") or [])
        fields = document_record_store.replace_extracted_fields(
            record,
            result=result,
            llm_result=llm_result,
            updated_by=settings.DEFAULT_USER_ID,
            ai_only=True,
        )
        print(f"{record_id}: {before} -> {len(fields)} fields replaced in place.")


if __name__ == "__main__":
    repair(sys.argv[1:] or None)
