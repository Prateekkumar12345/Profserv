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


class PromptSettingsModel(BaseModel):
    """Shared prompt model: settingsJson contains only declared variables."""

    variables: list[str] = Field(default_factory=list)


class PromptMasterSummary(BaseModel):
    promptId: str
    type: str = "EXTRACTION"
    tech: str = "field_extraction"
    name: str
    version: int
    matchSource: str | None = None


class PromptMasterDetail(PromptMasterSummary):
    aiRole: str | None = None
    systemRole: str = ""
    objective: str = ""
    taskInstructions: str = ""
    taskInput: str | None = None
    taskOutputFormat: str | None = None
    taskExample: str | None = None
    llm: dict[str, Any] | None = None
    settingsJson: PromptSettingsModel
    isDelete: bool = False
    createdBy: str | None = None
    createdAt: datetime | None = None
    updatedBy: str | None = None
    updatedAt: datetime | None = None


class DocumentMasterSummary(BaseModel):
    documentMasterId: str
    documentType: str
    documentName: str
    documentTypeCategory: str | None = None
    promptId: str | None = None
    promptName: str | None = None
    promptVersion: int | None = None
    promptMatchSource: str | None = None


class UnitModel(BaseModel):
    standardUnit: str
    acceptedUnits: list[str] = Field(default_factory=list)


class AdditionalExtractionHintsModel(BaseModel):
    """Non-binding heading examples stored on a document master."""

    investigationHeadingHints: list[str] = Field(default_factory=list)
    resultHeadingHints: list[str] = Field(default_factory=list)
    referenceRangeHeadingHints: list[str] = Field(default_factory=list)


class MasterFieldModel(BaseModel):
    """Definition-only field metadata used by the AI to recognize a test."""

    fieldCode: str
    fieldName: str
    dataType: str
    recognizedNames: list[str] = Field(default_factory=list)
    unit: UnitModel | None = None


class DocumentMasterDetail(DocumentMasterSummary):
    fields: list[MasterFieldModel] = Field(default_factory=list)
    prompt: PromptMasterSummary | None = None
    additionalExtractionHints: AdditionalExtractionHintsModel = Field(
        default_factory=AdditionalExtractionHintsModel
    )


class MasterFieldsUpdate(BaseModel):
    """Replacement field set (and optional display name) for an active master."""

    documentName: str | None = None
    promptId: str | None = None
    additionalExtractionHints: AdditionalExtractionHintsModel | None = None
    fields: list[MasterFieldModel]


class UploadData(BaseModel):
    processingJobId: str
    status: str


class FieldProgressItem(BaseModel):
    fieldCode: str
    fieldName: str


class FieldProgressData(BaseModel):
    stage: str
    currentField: FieldProgressItem | None = None
    completedFields: list[FieldProgressItem] = Field(default_factory=list)
    totalFields: int = 0


class JobStatusData(BaseModel):
    processingJobId: str
    status: str
    documentRecordId: str | None = None
    previousDocumentRecordId: str | None = None
    failureDetails: dict[str, Any] | None = None
    fieldProgress: FieldProgressData | None = None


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
