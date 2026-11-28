"""Shared FastAPI dependencies for the document APIs."""

from dataclasses import dataclass
from typing import Annotated

from bson import ObjectId
from fastapi import Header, HTTPException, status

from app.core.config import Settings, get_settings
from app.services.document_extractor import DocumentExtractor
from app.services.document_file_store import DocumentFileStore
from app.services.document_processing_service import DocumentProcessingService
from app.services.llm_field_extractor import LlmFieldExtractor
from app.services.raw_extraction_store import RawExtractionStore

_extractor: DocumentExtractor | None = None
_store: RawExtractionStore | None = None
_file_store: DocumentFileStore | None = None
_processing_service: DocumentProcessingService | None = None
_llm_extractor: LlmFieldExtractor | None = None


@dataclass(frozen=True)
class RequestContext:
    """Identity used for organization scoping and audit fields.

    There is no authentication layer yet, so configured defaults are used.
    Headers allow callers/tests to act as another organization or reviewer.
    """

    organization_id: ObjectId
    user_id: ObjectId


def _oid(value: str, label: str) -> ObjectId:
    try:
        return ObjectId(value)
    except Exception as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail=f"Invalid {label}."
        ) from exc


def get_request_context(
    organization_id: Annotated[str | None, Header(alias="X-Organization-Id")] = None,
    user_id: Annotated[str | None, Header(alias="X-User-Id")] = None,
) -> RequestContext:
    settings = get_settings()
    return RequestContext(
        organization_id=_oid(
            organization_id or settings.DEFAULT_ORGANIZATION_ID, "organization ID"
        ),
        user_id=_oid(user_id or settings.DEFAULT_USER_ID, "user ID"),
    )


def get_document_extractor() -> DocumentExtractor:
    """Return a shared extractor instance (cheap, stateless service)."""
    global _extractor
    if _extractor is None:
        _extractor = DocumentExtractor(get_settings())
    return _extractor


def get_raw_extraction_store() -> RawExtractionStore:
    """Return a shared store for document_raw_extractions."""
    global _store
    if _store is None:
        _store = RawExtractionStore()
    return _store


def get_document_file_store() -> DocumentFileStore:
    """Return a shared GridFS store for original and annotated PDFs."""
    global _file_store
    if _file_store is None:
        _file_store = DocumentFileStore()
    return _file_store


def get_llm_field_extractor() -> LlmFieldExtractor:
    """Return a shared Azure OpenAI field extractor (lazy client creation)."""
    global _llm_extractor
    if _llm_extractor is None:
        _llm_extractor = LlmFieldExtractor(get_settings())
    return _llm_extractor


def get_document_processing_service() -> DocumentProcessingService:
    global _processing_service
    if _processing_service is None:
        _processing_service = DocumentProcessingService(
            settings=get_settings(),
            extractor=get_document_extractor(),
            store=get_raw_extraction_store(),
            file_store=get_document_file_store(),
            llm_extractor=get_llm_field_extractor(),
        )
    return _processing_service


def get_current_settings() -> Settings:
    return get_settings()
