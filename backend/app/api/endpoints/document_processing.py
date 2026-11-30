"""Document upload, processing status and reprocessing endpoints."""

from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
    status,
)

from app.api.deps import (
    RequestContext,
    get_raw_extraction_store,
    get_request_context,
)
from app.api.deps import get_document_processing_service
from app.schemas.document_management import (
    ApiResponse,
    JobStatusData,
    UploadData,
)
from app.services import document_record_store, entity_store
from app.services.document_processing_service import DocumentProcessingService
from app.services.raw_extraction_store import RawExtractionStore
from app.utils.serialization import to_jsonable
from app.utils.file_utils import (
    EmptyFileError,
    FileTooLargeError,
    UnsupportedFileTypeError,
)

router = APIRouter(prefix="/document-processing", tags=["document-processing"])

ContextDep = Annotated[RequestContext, Depends(get_request_context)]
ProcessingServiceDep = Annotated[
    DocumentProcessingService, Depends(get_document_processing_service)
]
StoreDep = Annotated[RawExtractionStore, Depends(get_raw_extraction_store)]

EntityType = Literal["PATIENT", "USER", "EMPLOYEE", "STUDENT", "CLIENT", "ORGANIZATION"]


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, UnsupportedFileTypeError):
        return HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=str(exc))
    if isinstance(exc, FileTooLargeError):
        return HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(exc))
    if isinstance(exc, EmptyFileError):
        return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    if isinstance(exc, LookupError):
        return HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc))
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


@router.post("/upload", response_model=ApiResponse[UploadData])
async def upload_document(
    background_tasks: BackgroundTasks,
    file: Annotated[UploadFile, File()],
    document_master_id: Annotated[str, Form(alias="documentMasterId")],
    ctx: ContextDep,
    service: ProcessingServiceDep,
    entity_type: Annotated[EntityType | None, Form(alias="entityType")] = None,
    entity_id: Annotated[str | None, Form(alias="entityId")] = None,
    entity_name: Annotated[str | None, Form(alias="entityName")] = None,
):
    # The UI sends only a display name; resolve it to an existing entity (or
    # create one) so the uploaded document is linked for entity browsing.
    if entity_name and entity_name.strip() and not entity_id:
        try:
            resolved_type = entity_type or next(
                (
                    candidate
                    for candidate in entity_store.ENTITY_COLLECTIONS
                    if entity_store.find_entity_by_name(
                        candidate, entity_name, ctx.organization_id
                    )
                ),
                "PATIENT",
            )
            resolved = entity_store.resolve_or_create_entity(
                resolved_type,
                entity_name,
                ctx.organization_id,
                ctx.user_id,
            )
            entity_type, entity_id = resolved_type, str(resolved["_id"])
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    try:
        extraction_id, file_id = await service.start_upload(
            file,
            document_master_id=document_master_id,
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
            entity_type=entity_type,
            entity_id=entity_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc

    background_tasks.add_task(
        service.process_upload,
        extraction_id,
        file_id,
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        entity_type=entity_type,
        entity_id=entity_id,
    )
    return {
        "success": True,
        "message": "Document uploaded successfully. Processing has been initiated.",
        "data": {"processingJobId": str(extraction_id), "status": "UPLOADED"},
    }


@router.get("/jobs/{processing_job_id}", response_model=ApiResponse[JobStatusData])
def get_processing_status(
    processing_job_id: str,
    ctx: ContextDep,
    store: StoreDep,
):
    try:
        job = store.get(processing_job_id, ctx.organization_id)
    except Exception as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid processingJobId.") from exc
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Processing job not found.")

    record = document_record_store.find_record_for_raw_extraction(job["_id"])
    data = {
        "processingJobId": str(job["_id"]),
        "status": job.get("processingStatus"),
        "documentRecordId": str(record["_id"]) if record else None,
        "previousDocumentRecordId": (
            str(job["previousDocumentRecordId"])
            if job.get("previousDocumentRecordId")
            else None
        ),
        "failureDetails": to_jsonable(job.get("failureDetails")),
        "fieldProgress": to_jsonable(job.get("fieldProgress")),
    }
    return {
        "success": True,
        "message": "Document processing status retrieved successfully.",
        "data": data,
    }
