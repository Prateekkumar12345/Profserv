"""Document record retrieval, correction, validation and review endpoints."""

import json
from pathlib import Path
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    status,
)
from fastapi.responses import FileResponse

from app.api.deps import (
    RequestContext,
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
from app.services.document_processing_service import DocumentProcessingService
from app.services.pdf_annotator import annotate_ai_fields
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


@router.get("/{document_record_id}/annotated-pdf")
def get_annotated_pdf(document_record_id: str, ctx: ContextDep):
    """Serve a copy of the original PDF with AI-extracted fields circled."""
    record = _get_record(document_record_id, ctx)
    raw = get_raw_extraction_store().get(record.get("rawExtractionId"), ctx.organization_id)
    file_info = (raw or {}).get("documentFile") or record.get("documentFile") or {}
    filename = safe_filename(file_info.get("fileName"))
    if Path(filename).suffix.lower() != ".pdf":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Only PDF documents can be annotated."
        )

    upload_dir = _upload_dir()
    source = resolve_uploaded_path(file_info.get("fileUrl"), filename, upload_dir)
    if source is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "The original PDF is no longer available."
        )

    record_id = safe_filename(document_record_id)
    target = upload_dir / f"{record_id}_ai_annotated.pdf"
    info_path = target.with_suffix(".json")
    try:
        stale = (
            not target.exists()
            or not info_path.exists()
            or source.stat().st_mtime > target.stat().st_mtime
        )
        if stale:
            marked, marks = annotate_ai_fields(
                source, target, record.get("extractedFields") or []
            )
            info_path.write_text(
                json.dumps({"markedFields": marked, "marks": marks}), encoding="utf-8"
            )
        else:
            info = json.loads(info_path.read_text(encoding="utf-8"))
            marked = int(info.get("markedFields", 0))
            marks = int(info.get("marks", 0))
    except Exception as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            f"Could not annotate the PDF: {exc}",
        ) from exc

    return FileResponse(
        str(target),
        media_type="application/pdf",
        filename=f"{Path(filename).stem}_ai_review.pdf",
        content_disposition_type="inline",
        headers={
            "X-Annotated-Fields": str(marked),
            "X-Annotation-Marks": str(marks),
        },
    )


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
