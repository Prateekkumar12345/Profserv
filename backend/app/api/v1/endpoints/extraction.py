import logging
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status

from app.api.deps import (
    get_current_settings,
    get_document_extractor,
    get_raw_extraction_store,
)
from app.core.config import Settings
from app.schemas.extraction import BatchExtractionResponse, ExtractionResult
from app.services.document_extractor import DocumentExtractor
from app.services.raw_extraction_store import RawExtractionStore
from app.utils.file_utils import (
    EmptyFileError,
    FileTooLargeError,
    UnsupportedFileTypeError,
    safe_filename,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/extract", tags=["extraction"])

ExtractorDep = Annotated[DocumentExtractor, Depends(get_document_extractor)]
StoreDep = Annotated[RawExtractionStore, Depends(get_raw_extraction_store)]
SettingsDep = Annotated[Settings, Depends(get_current_settings)]

EntityType = Literal["PATIENT", "USER", "EMPLOYEE", "STUDENT", "CLIENT", "ORGANIZATION"]


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, UnsupportedFileTypeError):
        return HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=str(exc))
    if isinstance(exc, FileTooLargeError):
        return HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(exc))
    if isinstance(exc, EmptyFileError):
        return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    if isinstance(exc, RuntimeError):
        return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    logger.exception("Unexpected extraction failure")
    return HTTPException(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="An unexpected error occurred while extracting the document.",
    )


def _error_code(exc: Exception) -> str:
    if isinstance(exc, UnsupportedFileTypeError):
        return "UNSUPPORTED_FILE_TYPE"
    if isinstance(exc, FileTooLargeError):
        return "FILE_TOO_LARGE"
    if isinstance(exc, EmptyFileError):
        return "EMPTY_FILE"
    if isinstance(exc, RuntimeError):
        return "EXTRACTION_FAILED"
    return "INTERNAL_ERROR"


def _start_extraction(
    store: RawExtractionStore,
    settings: Settings,
    file: UploadFile,
    *,
    organization_id: str | None,
    document_master_id: str | None,
    entity_type: str | None,
    entity_id: str | None,
    created_by: str | None,
):
    """Create the document_raw_extractions record in UPLOADED/UPLOAD state."""
    filename = safe_filename(file.filename)
    suffix = Path(filename).suffix.lower()
    method = "PYMUPDF" if suffix == ".pdf" else "PYTHON_DOCX"
    base_url = settings.DOCUMENT_STORAGE_BASE_URL.rstrip("/")

    return store.start(
        filename=filename,
        file_url=f"{base_url}/{filename}",
        file_type=file.content_type or "application/octet-stream",
        file_size=file.size or 0,
        organization_id=organization_id,
        document_master_id=document_master_id,
        created_by=created_by,
        entity_type=entity_type,
        entity_id=entity_id,
        extraction_method=method,
    )


def _record_failure(store: RawExtractionStore, extraction_id, exc: Exception) -> None:
    try:
        store.fail(extraction_id, error_code=_error_code(exc), error_message=str(exc))
    except Exception:  # never mask the original extraction error
        logger.exception("Could not record failure for raw extraction %s", extraction_id)


@router.post(
    "",
    response_model=ExtractionResult,
    summary="Extract structured lab values from one document",
)
async def extract_document(
    file: Annotated[UploadFile, File()],
    extractor: ExtractorDep,
    store: StoreDep,
    settings: SettingsDep,
    organization_id: Annotated[str | None, Form(alias="organizationId")] = None,
    document_master_id: Annotated[str | None, Form(alias="documentMasterId")] = None,
    entity_type: Annotated[EntityType | None, Form(alias="entityType")] = None,
    entity_id: Annotated[str | None, Form(alias="entityId")] = None,
    created_by: Annotated[str | None, Form(alias="createdBy")] = None,
):
    extraction_id = None
    try:
        extraction_id = _start_extraction(
            store,
            settings,
            file,
            organization_id=organization_id,
            document_master_id=document_master_id,
            entity_type=entity_type,
            entity_id=entity_id,
            created_by=created_by,
        )
        return await extractor.extract_upload(
            file, raw_extraction_id=extraction_id, store=store
        )
    except Exception as exc:
        _record_failure(store, extraction_id, exc)
        raise _http_error(exc) from exc


@router.post(
    "/inspect",
    response_model=ExtractionResult,
    summary="Inspect raw text and embedded images without saving anything",
)
async def inspect_document(
    file: Annotated[UploadFile, File()],
    extractor: ExtractorDep,
):
    """Parse a document for diagnostics only: no MongoDB record, no retained file."""
    try:
        return await extractor.extract_upload(file, include_lab_report=False)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post(
    "/batch",
    response_model=BatchExtractionResponse,
    summary="Extract several documents in one request",
)
async def extract_documents(
    files: Annotated[list[UploadFile], File()],
    extractor: ExtractorDep,
    store: StoreDep,
    settings: SettingsDep,
    organization_id: Annotated[str | None, Form(alias="organizationId")] = None,
    document_master_id: Annotated[str | None, Form(alias="documentMasterId")] = None,
    entity_type: Annotated[EntityType | None, Form(alias="entityType")] = None,
    entity_id: Annotated[str | None, Form(alias="entityId")] = None,
    created_by: Annotated[str | None, Form(alias="createdBy")] = None,
) -> BatchExtractionResponse:
    results: list[ExtractionResult] = []
    failed: list[dict[str, str]] = []

    for file in files:
        name = safe_filename(file.filename)
        extraction_id = None
        try:
            extraction_id = _start_extraction(
                store,
                settings,
                file,
                organization_id=organization_id,
                document_master_id=document_master_id,
                entity_type=entity_type,
                entity_id=entity_id,
                created_by=created_by,
            )
            results.append(
                await extractor.extract_upload(
                    file, raw_extraction_id=extraction_id, store=store
                )
            )
        except Exception as exc:  # keep processing the remaining files
            logger.warning("Failed to extract %s: %s", name, exc)
            _record_failure(store, extraction_id, exc)
            failed.append({"filename": name, "error": str(exc)})

    return BatchExtractionResponse(results=results, failed=failed)
