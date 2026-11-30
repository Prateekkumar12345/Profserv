"""Orchestrates asynchronous document upload, extraction and reprocessing.

The `document_raw_extractions` record is created before processing starts and
is updated as its `processingStatus` changes. The structured `document_records`
document is created only after AI extraction succeeds, with datatype-only
validation, and points back to the raw extraction through `rawExtractionId`.
"""

import asyncio
import logging
import threading
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Any

from bson import ObjectId
from fastapi import UploadFile

from app.core.config import Settings
from app.schemas.extraction import ExtractionResult
from app.services import document_record_store
from app.services.document_extractor import DocumentExtractor
from app.services.document_file_store import DocumentFileStore
from app.services.document_master_store import get_active_master
from app.services.entity_store import get_entity
from app.services.lab_report_mapper import map_to_lab_report
from app.services.llm_field_extractor import LlmFieldExtractor
from app.services.models import LlmExtractionResult
from app.services.prompt_master_store import (
    PromptResolutionError,
    prompt_provenance,
    resolve_for_master,
)
from app.services.raw_extraction_store import RawExtractionStore
from app.services.text_analyzer import extract_key_values
from app.utils.file_utils import (
    EmptyFileError,
    FileTooLargeError,
    UnsupportedFileTypeError,
    safe_filename,
    validate_extension,
    validate_size,
)
from app.utils.text_utils import clean_lines

logger = logging.getLogger(__name__)

# The model returns one JSON response; this advances the visible field cursor
# slowly enough for the status poller to show which master field is in flight.
FIELD_PROGRESS_STEP_SECONDS = 1.2


class AiExtractionError(RuntimeError):
    """AI extraction was required but did not produce a usable result."""


def _error_code(exc: Exception) -> str:
    if isinstance(exc, AiExtractionError):
        return "AI_EXTRACTION_FAILED"
    if isinstance(exc, UnsupportedFileTypeError):
        return "UNSUPPORTED_FILE_TYPE"
    if isinstance(exc, FileTooLargeError):
        return "FILE_TOO_LARGE"
    if isinstance(exc, EmptyFileError):
        return "EMPTY_FILE"
    if isinstance(exc, LookupError):
        return "NOT_FOUND"
    if isinstance(exc, ValueError):
        return "INVALID_REQUEST"
    return "PROCESSING_FAILED"


class DocumentProcessingService:
    def __init__(
        self,
        *,
        settings: Settings,
        extractor: DocumentExtractor,
        store: RawExtractionStore,
        file_store: DocumentFileStore | None = None,
        llm_extractor: LlmFieldExtractor | None = None,
    ) -> None:
        self.settings = settings
        self.extractor = extractor
        self.store = store
        self.file_store = file_store or DocumentFileStore()
        self.llm_extractor = llm_extractor or LlmFieldExtractor(settings)

    @staticmethod
    def _progress_fields(master: dict[str, Any]) -> list[dict[str, str]]:
        fields: list[dict[str, str]] = []
        for definition in master.get("fields", []):
            code = str(definition.get("fieldCode") or "").strip()
            if not code:
                continue
            fields.append(
                {
                    "fieldCode": code,
                    "fieldName": str(definition.get("fieldName") or code),
                }
            )
        return fields

    def _start_field_progress(
        self, extraction_id: ObjectId, master: dict[str, Any]
    ) -> tuple[ObjectId, threading.Event, threading.Thread, list[dict[str, str]]] | None:
        fields = self._progress_fields(master)
        if not fields:
            return None

        stop = threading.Event()
        state = {"index": 0}

        def advance() -> None:
            while not stop.is_set():
                index = state["index"] % len(fields)
                self.store.update_field_progress(
                    extraction_id,
                    stage="AI extraction",
                    current_field=fields[index],
                    completed_fields=fields[:index],
                    total_fields=len(fields),
                )
                state["index"] = index + 1
                stop.wait(FIELD_PROGRESS_STEP_SECONDS)

        thread = threading.Thread(
            target=advance, name=f"field-progress-{extraction_id}", daemon=True
        )
        thread.start()
        return extraction_id, stop, thread, fields

    def _stop_field_progress(
        self,
        progress: tuple[ObjectId, threading.Event, threading.Thread, list[dict[str, str]]] | None,
        *,
        extracted_codes: set[str] | None = None,
        failed: bool = False,
    ) -> None:
        if not progress:
            return
        extraction_id, stop, thread, fields = progress
        stop.set()
        if thread is not threading.current_thread():
            thread.join(timeout=1)
        found = extracted_codes or set()
        self.store.update_field_progress(
            extraction_id,
            stage="failed" if failed else "complete",
            current_field=None,
            completed_fields=[field for field in fields if field["fieldCode"] in found],
            total_fields=len(fields),
        )

    def _extract_ai_fields(
        self,
        extraction_id: ObjectId,
        *,
        fallback_text: str,
        master_id: str | ObjectId | None,
        filename: str,
    ) -> LlmExtractionResult | None:
        """Ask the LLM for master-aligned values using the verbatim stored text.

        The prompt is resolved once and recorded on the raw extraction before the
        model call so failures still keep prompt provenance. While the model call
        runs, field-level progress is written to the raw extraction for the UI.
        """
        required = self.settings.AI_FIELD_EXTRACTION_REQUIRED
        if master_id is None:
            if required:
                raise AiExtractionError("AI field extraction requires a document master.")
            return None

        master = get_active_master(master_id)
        if master is None:
            if required:
                raise AiExtractionError(
                    "Document master not found or inactive; AI extraction cannot run."
                )
            return None

        try:
            prompt = resolve_for_master(master)
        except PromptResolutionError as exc:
            if required:
                raise AiExtractionError(f"Prompt resolution failed: {exc}") from exc
            return None

        provenance = prompt_provenance(prompt)
        self.store.update_prompt(extraction_id, provenance)

        if required and not getattr(self.llm_extractor, "enabled", True):
            raise AiExtractionError(
                "AI field extraction is not configured. Set AZURE_OPENAI_KEY, "
                "AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_DEPLOYMENT in backend/.env."
            )

        progress = (
            self._start_field_progress(extraction_id, master)
            if getattr(self.llm_extractor, "enabled", True)
            else None
        )
        extracted_codes: set[str] = set()
        failed = False
        try:
            raw = self.store.get(extraction_id)
            text = (raw or {}).get("rawExtractedContent") or fallback_text
            result = self.llm_extractor.extract(
                raw_text=text, master=master, filename=filename, prompt=prompt
            )
            extracted_codes = {str(field.fieldCode) for field in result.fields}
            self.store.update_prompt(extraction_id, prompt_provenance(prompt))

            if required:
                if not result.succeeded:
                    detail = result.warnings[0] if result.warnings else "unknown error"
                    raise AiExtractionError(f"AI field extraction failed: {detail}")
                if not result.fields:
                    raise AiExtractionError(
                        "AI field extraction returned no values for the active document master."
                    )
            return result
        except Exception:
            failed = True
            raise
        finally:
            self._stop_field_progress(progress, extracted_codes=extracted_codes, failed=failed)

    async def start_upload(
        self,
        file: UploadFile,
        *,
        document_master_id: str | ObjectId,
        organization_id: str | ObjectId,
        user_id: str | ObjectId,
        entity_type: str | None = None,
        entity_id: str | ObjectId | None = None,
    ) -> tuple[ObjectId, ObjectId]:
        """Validate, persist the file to GridFS and create the raw extraction."""
        filename = safe_filename(file.filename)
        suffix = validate_extension(filename, self.settings.allowed_extensions_set)

        data = await file.read()
        validate_size(len(data), self.settings.max_upload_bytes)
        await file.seek(0)

        if get_active_master(document_master_id) is None:
            raise LookupError("Document master not found or inactive.")
        if bool(entity_type) != bool(entity_id):
            raise ValueError("entityType and entityId must be supplied together.")
        if entity_type and entity_id:
            if get_entity(entity_type, entity_id, organization_id) is None:
                raise LookupError("Entity not found for the authenticated organization.")

        extraction_id = ObjectId()
        stored_name = f"{extraction_id}_{filename}"
        gridfs_id = self.file_store.put(
            data,
            stored_name,
            metadata={
                "kind": "original",
                "rawExtractionId": extraction_id,
                "organizationId": ObjectId(str(organization_id)),
            },
        )
        file_url = self.file_store.make_url(gridfs_id)
        method = "PYMUPDF" if suffix == ".pdf" else "PYTHON_DOCX"
        try:
            self.store.start(
                extraction_id=extraction_id,
                filename=filename,
                file_url=file_url,
                file_type=file.content_type or "application/octet-stream",
                file_size=len(data),
                organization_id=organization_id,
                document_master_id=document_master_id,
                created_by=user_id,
                entity_type=entity_type,
                entity_id=entity_id,
                extraction_method=method,
                gridfs_id=gridfs_id,
            )
        except Exception:
            self.file_store.delete(gridfs_id)
            raise
        return extraction_id, gridfs_id

    def process_upload(
        self,
        extraction_id: ObjectId,
        file_id: ObjectId | str,
        *,
        organization_id: str | ObjectId,
        user_id: str | ObjectId,
        entity_type: str | None = None,
        entity_id: str | ObjectId | None = None,
    ) -> None:
        """Run upload processing off the API event loop.

        FastAPI executes synchronous background tasks in a threadpool. Keeping
        this callable synchronous is what lets status/entity endpoints keep
        responding while a large PDF or a slow AI call is being processed.
        """
        asyncio.run(
            self._process_upload(
                extraction_id,
                file_id,
                organization_id=organization_id,
                user_id=user_id,
                entity_type=entity_type,
                entity_id=entity_id,
            )
        )

    async def _process_upload(
        self,
        extraction_id: ObjectId,
        file_id: ObjectId | str,
        *,
        organization_id: str | ObjectId,
        user_id: str | ObjectId,
        entity_type: str | None = None,
        entity_id: str | ObjectId | None = None,
    ) -> None:
        """Coroutine body for :meth:`process_upload`."""
        try:
            raw = self.store.get(extraction_id) or {}
            file_info = raw.get("documentFile") or {}
            filename = file_info.get("fileName", "document")
            stored = self.file_store.read(file_id)
            if stored is None:
                raise LookupError("The uploaded file is no longer available in GridFS.")
            upload = UploadFile(filename=filename, file=BytesIO(stored[0]))
            result = await self.extractor.extract_upload(
                upload, raw_extraction_id=extraction_id, store=self.store
            )
            raw = self.store.get(extraction_id) or {}
            ai_fields = self._extract_ai_fields(
                extraction_id,
                fallback_text=result.rawText,
                master_id=raw.get("documentMasterId"),
                filename=result.filename,
            )
            self._create_record(
                extraction_id,
                result,
                organization_id=organization_id,
                user_id=user_id,
                entity_type=entity_type,
                entity_id=entity_id,
                llm_result=ai_fields,
            )
            # Only now is there a stored document record for the UI to open.
            self.store.complete(extraction_id, warnings=result.warnings)
        except Exception as exc:
            logger.exception("Processing failed for raw extraction %s", extraction_id)
            self.store.fail(
                extraction_id, error_code=_error_code(exc), error_message=str(exc)
            )

    def start_reprocess(
        self,
        record: dict[str, Any],
        *,
        organization_id: str | ObjectId,
        user_id: str | ObjectId,
    ) -> tuple[ObjectId, str]:
        """Create a new raw extraction linked to the previous document record."""
        raw_extraction_id = record.get("rawExtractionId")
        if raw_extraction_id is None:
            raise LookupError("The document record has no linked raw extraction.")

        source = self.store.get(raw_extraction_id, organization_id)
        if source is None or not source.get("rawExtractedContent"):
            raise LookupError("The original document content is not available for reprocessing.")
        if get_active_master(record["documentMasterId"]) is None:
            raise LookupError("Document master not found or inactive.")

        entity_type = record.get("entityType")
        entity_id = record.get("entityId")
        file = source.get("documentFile") or {}
        details = source.get("extractionDetails") or {}
        suffix = Path(file.get("fileName", "")).suffix.lower()

        extraction_id = ObjectId()
        self.store.start(
            extraction_id=extraction_id,
            filename=file.get("fileName", "document.pdf"),
            file_url=file.get("fileUrl", ""),
            file_type=file.get("fileType", "application/octet-stream"),
            file_size=int(file.get("fileSize", 0)),
            uploaded_at=datetime.now(timezone.utc),
            organization_id=organization_id,
            document_master_id=record["documentMasterId"],
            created_by=user_id,
            entity_type=entity_type,
            entity_id=entity_id,
            extraction_method=details.get("extractionMethod")
            or ("PYMUPDF" if suffix == ".pdf" else "PYTHON_DOCX"),
            previous_document_record_id=record["_id"],
            gridfs_id=self.file_store.file_id(file),
        )
        return extraction_id, source["rawExtractedContent"]

    def process_reprocess(
        self,
        extraction_id: ObjectId,
        raw_text: str,
        *,
        organization_id: str | ObjectId,
        user_id: str | ObjectId,
        entity_type: str | None = None,
        entity_id: str | ObjectId | None = None,
    ) -> None:
        """Run reprocessing off the API event loop (see :meth:`process_upload`)."""
        asyncio.run(
            self._process_reprocess(
                extraction_id,
                raw_text,
                organization_id=organization_id,
                user_id=user_id,
                entity_type=entity_type,
                entity_id=entity_id,
            )
        )

    async def _process_reprocess(
        self,
        extraction_id: ObjectId,
        raw_text: str,
        *,
        organization_id: str | ObjectId,
        user_id: str | ObjectId,
        entity_type: str | None = None,
        entity_id: str | ObjectId | None = None,
    ) -> None:
        """Coroutine body for :meth:`process_reprocess`."""
        try:
            raw = self.store.get(extraction_id, organization_id)
            if raw is None:
                raise LookupError("Raw extraction not found.")
            file = raw.get("documentFile") or {}
            suffix = Path(file.get("fileName", "")).suffix.lower()

            self.store.set_status(extraction_id, "PROCESSING")
            lines = clean_lines(raw_text)
            key_values = extract_key_values(lines)
            lab_report = map_to_lab_report(lines=lines, key_values=key_values, tables=[])
            result = ExtractionResult(
                filename=file.get("fileName", "document.pdf"),
                fileType="pdf" if suffix == ".pdf" else "docx",
                sizeBytes=int(file.get("fileSize", 0)),
                rawText=raw_text,
                lines=lines,
                labReport=lab_report,
                warnings=[],
            )

            self.store.set_status(extraction_id, "PROCESSING")
            ai_fields = self._extract_ai_fields(
                extraction_id,
                fallback_text=raw_text,
                master_id=raw.get("documentMasterId"),
                filename=result.filename,
            )
            self._create_record(
                extraction_id,
                result,
                organization_id=organization_id,
                user_id=user_id,
                entity_type=entity_type,
                entity_id=entity_id,
                file_url=file.get("fileUrl"),
                llm_result=ai_fields,
            )
            self.store.complete(extraction_id)
        except Exception as exc:
            logger.exception("Reprocessing failed for raw extraction %s", extraction_id)
            self.store.fail(
                extraction_id, error_code=_error_code(exc), error_message=str(exc)
            )

    def _create_record(
        self,
        extraction_id: ObjectId,
        result: ExtractionResult,
        *,
        organization_id: str | ObjectId,
        user_id: str | ObjectId,
        entity_type: str | None = None,
        entity_id: str | ObjectId | None = None,
        file_url: str | None = None,
        gridfs_id: ObjectId | str | None = None,
        llm_result: LlmExtractionResult | None = None,
    ) -> ObjectId:
        raw = self.store.get(extraction_id, organization_id)
        stored_file = (raw or {}).get("documentFile") or {}
        if file_url is None:
            file_url = stored_file.get("fileUrl", "")
        if gridfs_id is None:
            gridfs_id = self.file_store.file_id(stored_file)
        master_id = (raw or {}).get("documentMasterId") or self.settings.DEFAULT_DOCUMENT_MASTER_ID
        return document_record_store.create_from_result(
            organization_id=organization_id,
            raw_extraction_id=extraction_id,
            document_master_id=master_id,
            result=result,
            file_url=file_url,
            gridfs_id=gridfs_id,
            entity_type=entity_type,
            entity_id=entity_id,
            created_by=user_id,
            llm_result=llm_result,
            ai_only=self.settings.AI_FIELD_EXTRACTION_REQUIRED,
        )
