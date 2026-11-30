"""Document master data endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import RequestContext, get_request_context
from app.schemas.document_management import (
    ApiResponse,
    DocumentMasterDetail,
    DocumentMasterSummary,
    MasterFieldsUpdate,
)
from app.services import document_master_store

router = APIRouter(prefix="/document-master-data", tags=["document-master-data"])

ContextDep = Annotated[RequestContext, Depends(get_request_context)]


@router.get("", response_model=ApiResponse[list[DocumentMasterSummary]])
def list_document_master_data(
    ctx: ContextDep,
    document_type: Annotated[str | None, Query(alias="documentType")] = None,
):
    masters = document_master_store.list_active_masters(document_type)
    return {
        "success": True,
        "message": "Document master data retrieved successfully.",
        "data": masters,
    }


@router.get("/{document_master_id}", response_model=ApiResponse[DocumentMasterDetail])
def get_document_master_data(document_master_id: str, ctx: ContextDep):
    try:
        master = document_master_store.get_active_master(document_master_id)
    except Exception as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid documentMasterId.") from exc
    if master is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document master not found or inactive.")
    return {
        "success": True,
        "message": "Document master data retrieved successfully.",
        "data": document_master_store.master_detail(master),
    }


@router.put("/{document_master_id}/fields", response_model=ApiResponse[DocumentMasterDetail])
def update_document_master_fields(
    document_master_id: str,
    payload: MasterFieldsUpdate,
    ctx: ContextDep,
):
    """Add, edit or remove fields by submitting the replacement field list."""
    try:
        master = document_master_store.update_master_fields(
            document_master_id,
            [field.model_dump() for field in payload.fields],
            ctx.user_id,
            document_name=payload.documentName,
            prompt_id=payload.promptId,
            additional_extraction_hints=(
                payload.additionalExtractionHints.model_dump()
                if payload.additionalExtractionHints is not None
                else None
            ),
        )
    except Exception as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if master is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document master not found or inactive.")
    return {
        "success": True,
        "message": "Document master fields updated successfully.",
        "data": master,
    }
