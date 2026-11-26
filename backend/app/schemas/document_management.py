"""Request/response models for the document-management APIs."""

from datetime import datetime
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, Field

EntityType = Literal["PATIENT", "USER", "EMPLOYEE", "STUDENT", "CLIENT", "ORGANIZATION"]

T = TypeVar("T")


class Pagination(BaseModel):
    page: int
    limit: int
    totalRecords: int
    totalPages: int


class ApiResponse(BaseModel, Generic[T]):
    success: bool = True
    message: str
    data: T


class EntitySummaryItem(BaseModel):
    entityType: str
    totalDocuments: int


class EntityItem(BaseModel):
    entityType: EntityType
    entityId: str
    entityName: str
    totalDocuments: int
    lastUploadedAt: datetime | None = None


class EntityListData(BaseModel):
    entities: list[EntityItem]
    pagination: Pagination


class EntityDetails(BaseModel):
    entityType: str
    entityId: str
    entityName: str


class DocumentSummaryItem(BaseModel):
    documentRecordId: str
    documentName: str
    documentType: str
    uploadedAt: datetime | None = None
    reviewStatus: str


class EntityDocumentsData(BaseModel):
    entity: EntityDetails
    totalDocuments: int
    pendingReviewCount: int
    documents: list[DocumentSummaryItem]


class DocumentMasterSummary(BaseModel):
    documentMasterId: str
    documentType: str
    documentName: str


class UnitModel(BaseModel):
    standardUnit: str
    acceptedUnits: list[str] = Field(default_factory=list)


class ValidationModel(BaseModel):
    isRequired: bool
    min: float | None = None
    max: float | None = None
    minLength: int | None = None
    maxLength: int | None = None
    decimalPlaces: int | None = None
    allowNegative: bool | None = None
    allowZero: bool | None = None
    allowedValues: list[str] = Field(default_factory=list)


class MasterFieldModel(BaseModel):
    fieldCode: str
    fieldName: str
    dataType: str
    recognizedNames: list[str] = Field(default_factory=list)
    unit: UnitModel | None = None
    validation: ValidationModel


class DocumentMasterDetail(DocumentMasterSummary):
    fields: list[MasterFieldModel] = Field(default_factory=list)


class MasterFieldsUpdate(BaseModel):
    """Replacement field set (and optional display name) for an active master."""

    documentName: str | None = None
    fields: list[MasterFieldModel]


class UploadData(BaseModel):
    processingJobId: str
    status: str
    previousDocumentRecordId: str | None = None


class JobStatusData(BaseModel):
    processingJobId: str
    status: str
    documentRecordId: str | None = None
    previousDocumentRecordId: str | None = None
    failureDetails: dict[str, Any] | None = None


class CorrectFieldRequest(BaseModel):
    correctedValue: Any
    comments: str | None = None


class FieldCorrectionData(BaseModel):
    fieldCode: str
    correction: dict[str, Any]


class FieldRevalidationData(BaseModel):
    fieldCode: str
    aiValidationResult: dict[str, Any]


class ReviewData(BaseModel):
    documentRecordId: str
    review: dict[str, Any]


class ReprocessData(BaseModel):
    processingJobId: str
    status: str
    previousDocumentRecordId: str
