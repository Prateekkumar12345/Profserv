"""Entity-based document management endpoints."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import RequestContext, get_request_context
from app.schemas.document_management import (
    ApiResponse,
    EntityDocumentsData,
    EntityItem,
    EntityListData,
    EntitySummaryItem,
    Pagination,
)
from app.services import entity_store

router = APIRouter(prefix="/document-management", tags=["document-management"])

ContextDep = Annotated[RequestContext, Depends(get_request_context)]

EntitySortBy = Literal["entityName", "entityId", "totalDocuments", "lastUploadedAt"]
DocumentSortBy = Literal["uploadedAt", "documentName", "reviewStatus"]
SortDir = Literal["asc", "desc"]


def _pagination(page: int, limit: int, total: int) -> Pagination:
    return Pagination(
        page=page,
        limit=limit,
        totalRecords=total,
        totalPages=(total + limit - 1) // limit if limit else 0,
    )


@router.get("/entity-summary", response_model=ApiResponse[list[EntitySummaryItem]])
def get_entity_document_summary(ctx: ContextDep):
    counts = entity_store.entity_document_summary(ctx.organization_id)
    return {
        "success": True,
        "message": "Entity document summary retrieved successfully.",
        "data": [
            {"entityType": entity_type, "totalDocuments": total}
            for entity_type, total in counts.items()
        ],
    }


@router.get("/entities", response_model=ApiResponse[list[EntityItem]])
def get_all_entities(ctx: ContextDep):
    """Flat entity picker for upload; grouped by type on the client."""
    return {
        "success": True,
        "message": "Entities retrieved successfully.",
        "data": entity_store.all_entities(ctx.organization_id),
    }


@router.get("/entities/{entity_type}", response_model=ApiResponse[EntityListData])
def get_entities_by_type(
    entity_type: str,
    ctx: ContextDep,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
    search: Annotated[str | None, Query()] = None,
    sort_by: Annotated[EntitySortBy, Query(alias="sortBy")] = "entityName",
    sort_dir: Annotated[SortDir, Query(alias="sortDir")] = "asc",
):
    if entity_type not in entity_store.ENTITY_COLLECTIONS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid entityType.")

    entities, total = entity_store.list_entities(
        entity_type,
        ctx.organization_id,
        page=page,
        limit=limit,
        search=search,
        sort_by=sort_by,
        sort_dir=sort_dir,
    )
    return {
        "success": True,
        "message": "Entities retrieved successfully.",
        "data": {
            "entities": entities,
            "pagination": _pagination(page, limit, total).model_dump(),
        },
    }


@router.get(
    "/entities/{entity_type}/{entity_id}/documents",
    response_model=ApiResponse[EntityDocumentsData],
)
def get_documents_for_entity(
    entity_type: str,
    entity_id: str,
    ctx: ContextDep,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
    sort_by: Annotated[DocumentSortBy, Query(alias="sortBy")] = "uploadedAt",
    sort_dir: Annotated[SortDir, Query(alias="sortDir")] = "desc",
):
    if entity_type not in entity_store.ENTITY_COLLECTIONS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid entityType.")
    try:
        entity = entity_store.get_entity(entity_type, entity_id, ctx.organization_id)
        docs, total, pending = entity_store.documents_for_entity(
            entity_type,
            entity_id,
            ctx.organization_id,
            page=page,
            limit=limit,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    if entity is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Entity not found.")

    return {
        "success": True,
        "message": "Entity documents retrieved successfully.",
        "data": {
            "entity": {
                "entityType": entity_type,
                "entityId": str(entity["_id"]),
                "entityName": entity_store.display_name(entity),
            },
            "totalDocuments": total,
            "pendingReviewCount": pending,
            "documents": [
                {
                    "documentRecordId": str(doc["_id"]),
                    "documentName": doc.get("documentName"),
                    "documentType": doc.get("documentType"),
                    "uploadedAt": (doc.get("documentFile") or {}).get("uploadedAt"),
                    "reviewStatus": entity_store.review_status(doc),
                }
                for doc in docs
            ],
        },
    }
