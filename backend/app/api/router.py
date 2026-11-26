"""Aggregates the document-management APIs under /api."""

from fastapi import APIRouter

from app.api.endpoints import (
    document_management,
    document_master,
    document_processing,
    document_records,
)

router = APIRouter(prefix="/api")
router.include_router(document_management.router)
router.include_router(document_master.router)
router.include_router(document_processing.router)
router.include_router(document_records.router)
