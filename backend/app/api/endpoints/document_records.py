"""Document record retrieval, correction, validation and review endpoints."""

import hashlib
import json
from pathlib import Path
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    status,
)
from fastapi.responses import Response

from app.api.deps import (
    RequestContext,
    get_document_file_store,
    get_document_processing_service,
    get_raw_extraction_store,
    get_request_context,
)
from app.schemas.document_management import (
    ApiResponse,
    CorrectFieldRequest,
    FieldCorrectionData,
    FieldRevalidationData,
    ReprocessData,
    ReviewData,
)
from app.core.config import settings
from app.services import document_record_store
from app.services.document_file_store import DocumentFileStore
from app.services.document_processing_service import DocumentProcessingService
from app.services.pdf_annotator import annotate_ai_fields_bytes
from app.utils.file_utils import resolve_uploaded_path, safe_filename
from app.utils.serialization import to_jsonable

router = APIRouter(prefix="/document-records", tags=["document-records"])


def _upload_dir() -> Path:
    path = Path(settings.UPLOAD_DIR)
    if not path.is_absolute():
        path = Path(__file__).resolve().parents[3] / path
    return path

ContextDep = Annotated[RequestContext, Depends(get_request_context)]
ProcessingServiceDep = Annotated[
    DocumentProcessingService, Depends(get_document_processing_service)
]
FileStoreDep = Annotated[DocumentFileStore, Depends(get_document_file_store)]


def _get_record(document_record_id: str, ctx: RequestContext) -> dict:
    try:
        record = document_record_store.get_record(document_record_id, ctx.organization_id)
    except Exception as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid documentRecordId.") from exc
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document record not found.")
    return record


def _value_error(exc: ValueError) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


@router.get("/{document_record_id}", response_model=ApiResponse[dict])
def get_document_record(document_record_id: str, ctx: ContextDep):
    record = _get_record(document_record_id, ctx)
    data = document_record_store.serialize_record(record)
    raw = get_raw_extraction_store().get(record.get("rawExtractionId"), ctx.organization_id)
    # Needed by the review UI's side-by-side raw-text panel.
    data["rawText"] = (raw or {}).get("rawExtractedContent") or ""
    return {
        "success": True,
        "message": "Document record retrieved successfully.",
        "data": data,
    }


def _load_source_pdf(
    file_info: dict, filename: str, file_store: DocumentFileStore
) -> tuple[bytes, str]:
    """Read the original PDF from GridFS, with a fallback for legacy local files."""
    file_id = file_store.file_id(file_info)
    if file_id is not None:
        stored = file_store.read(file_id)
        if stored is not None:
            return stored[0], str(file_id)

    legacy = resolve_uploaded_path(file_info.get("fileUrl"), filename, _upload_dir())
    if legacy is not None:
        return legacy.read_bytes(), str(file_info.get("fileUrl") or filename)

    raise HTTPException(
        status.HTTP_404_NOT_FOUND, "The original PDF is no longer available."
    )


def _annotation_cache_key(
    source_key: str, fields: list[dict], *, prompt_version: Any = None
) -> str:
    payload = json.dumps(
        {
            "version": "results-only-v2",
            "source": source_key,
            "promptVersion": prompt_version,
            "fields": fields,
        },
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _annotated_response(
    content: bytes, filename: str, metadata: dict
) -> Response:
    download_name = safe_filename(f"{Path(filename).stem}_ai_review.pdf")
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{download_name}"',
            "X-Annotated-Fields": str(int(metadata.get("markedFields") or 0)),
            "X-Annotation-Marks": str(int(metadata.get("marks") or 0)),
        },
    )


@router.get("/{document_record_id}/annotated-pdf")
def get_annotated_pdf(
    document_record_id: str, ctx: ContextDep, file_store: FileStoreDep
):
    """Serve a GridFS copy of the original PDF with AI-extracted fields circled."""
    record = _get_record(document_record_id, ctx)
    raw = get_raw_extraction_store().get(record.get("rawExtractionId"), ctx.organization_id)
    file_info = (raw or {}).get("documentFile") or record.get("documentFile") or {}
    filename = safe_filename(file_info.get("fileName"))
    if Path(filename).suffix.lower() != ".pdf":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Only PDF documents can be annotated."
        )

    fields = record.get("extractedFields") or []
    try:
        source_bytes, source_key = _load_source_pdf(file_info, filename, file_store)
        cache_key = _annotation_cache_key(
            source_key, fields, prompt_version=record.get("promptVersion")
        )
        cached_id = file_store.find_one(
            {
                "metadata.kind": "annotated",
                "metadata.recordId": str(record["_id"]),
                "metadata.cacheKey": cache_key,
            }
        )
        if cached_id is not None:
            cached = file_store.read(cached_id)
            if cached is not None:
                return _annotated_response(cached[0], filename, cached[1])

        output, marked, marks = annotate_ai_fields_bytes(source_bytes, fields)
        metadata = {
            "kind": "annotated",
            "recordId": str(record["_id"]),
            "sourceKey": source_key,
            "cacheKey": cache_key,
            "markedFields": marked,
            "marks": marks,
        }
        annotated_id = file_store.put(
            output,
            f"{Path(filename).stem}_ai_review.pdf",
            kind="annotated",
            metadata=metadata,
        )
        file_store.delete_many(
            {
                "metadata.kind": "annotated",
                "metadata.recordId": str(record["_id"]),
                "_id": {"$ne": annotated_id},
            }
        )
        return _annotated_response(output, filename, metadata)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            f"Could not annotate the PDF: {exc}",
        ) from exc


@router.patch(
    "/{document_record_id}/fields/{field_code}",
    response_model=ApiResponse[FieldCorrectionData],
)
def correct_extracted_field(
    document_record_id: str,
    field_code: str,
    payload: CorrectFieldRequest,
    ctx: ContextDep,
):
    record = _get_record(document_record_id, ctx)
    try:
        correction = document_record_store.correct_field(
            record,
            field_code,
            payload.correctedValue,
            payload.comments,
            ctx.user_id,
        )
    except ValueError as exc:
        raise _value_error(exc) from exc
    if correction is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Extracted field not found.")
    return {
        "success": True,
        "message": "Extracted field corrected successfully.",
        "data": correction,
    }


@router.post(
    "/{document_record_id}/fields/{field_code}/revalidate",
    response_model=ApiResponse[FieldRevalidationData],
)
def revalidate_extracted_field(
    document_record_id: str,
    field_code: str,
    ctx: ContextDep,
):
    record = _get_record(document_record_id, ctx)
    try:
        result = document_record_store.revalidate_field(record, field_code, ctx.user_id)
    except ValueError as exc:
        raise _value_error(exc) from exc
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Extracted field not found.")
    return {
        "success": True,
        "message": "Field revalidated successfully.",
        "data": result,
    }


def _review_response(record_id: str, review: dict, message: str) -> dict:
    return {
        "success": True,
        "message": message,
        "data": {"documentRecordId": record_id, "review": to_jsonable(review)},
    }


@router.post("/{document_record_id}/approve", response_model=ApiResponse[ReviewData])
def approve_document(document_record_id: str, ctx: ContextDep):
    record = _get_record(document_record_id, ctx)
    try:
        review = document_record_store.update_review(record, "approve", ctx.user_id)
    except ValueError as exc:
        raise _value_error(exc) from exc
    return _review_response(str(record["_id"]), review, "Document approved successfully.")


@router.post("/{document_record_id}/reject", response_model=ApiResponse[ReviewData])
def reject_document(document_record_id: str, ctx: ContextDep):
    record = _get_record(document_record_id, ctx)
    try:
        review = document_record_store.update_review(record, "reject", ctx.user_id)
    except ValueError as exc:
        raise _value_error(exc) from exc
    return _review_response(str(record["_id"]), review, "Document rejected successfully.")


@router.post(
    "/{document_record_id}/reprocess", response_model=ApiResponse[ReprocessData]
)
async def reprocess_document(
    document_record_id: str,
    background_tasks: BackgroundTasks,
    ctx: ContextDep,
    service: ProcessingServiceDep,
):
    record = _get_record(document_record_id, ctx)
    try:
        extraction_id, raw_text = service.start_reprocess(
            record, organization_id=ctx.organization_id, user_id=ctx.user_id
        )
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ValueError as exc:
        raise _value_error(exc) from exc

    background_tasks.add_task(
        service.process_reprocess,
        extraction_id,
        raw_text,
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        entity_type=record.get("entityType"),
        entity_id=record.get("entityId"),
    )
    return {
        "success": True,
        "message": "Document reprocessing initiated successfully.",
        "data": {
            "processingJobId": str(extraction_id),
            "status": "UPLOADED",
            "previousDocumentRecordId": str(record["_id"]),
        },
    }
