"""Schemas mirroring the NutriAI ``LAB_REPORT`` MongoDB data model.

Field names intentionally use camelCase so responses can be inserted into MongoDB
with little or no transformation.
"""

from typing import Literal

from pydantic import BaseModel, Field


class ReferenceRange(BaseModel):
    min: float | None = None
    max: float | None = None
    minInclusive: bool | None = None
    maxInclusive: bool | None = None
    label: str | None = None


class ReferenceSet(BaseModel):
    unit: str | None = None
    ranges: list[ReferenceRange] = Field(default_factory=list)
    displayText: str | None = None


class BiologicalReferenceInterval(BaseModel):
    type: Literal["RANGE", "THRESHOLDS", "MULTIPLE"]
    unit: str | None = None
    ranges: list[ReferenceRange] = Field(default_factory=list)
    referenceSets: list[ReferenceSet] = Field(default_factory=list)
    displayText: str | None = None


class InvestigationResult(BaseModel):
    value: float | str | None = None
    unit: str | None = None
    displayValue: str | None = None


class Investigation(BaseModel):
    investigationName: str
    investigationCode: str | None = None
    method: str | None = None
    result: InvestigationResult
    biologicalReferenceInterval: BiologicalReferenceInterval | None = None
    rawLine: str | None = None


class ReportSection(BaseModel):
    sectionName: str = "Unspecified"
    profileName: str | None = None
    specimen: str | None = None
    interpretation: str | None = None
    investigations: list[Investigation] = Field(default_factory=list)


class ReportDetails(BaseModel):
    patientName: str | None = None
    patientCode: str | None = None
    opId: str | None = None
    labId: str | None = None
    referringDoctor: str | None = None
    age: int | float | None = None
    gender: str | None = None
    sampleCollectionDate: str | None = None
    reportingDate: str | None = None


class LabReport(BaseModel):
    documentType: Literal["LAB_REPORT"] = "LAB_REPORT"
    reportDetails: ReportDetails = Field(default_factory=ReportDetails)
    reportSections: list[ReportSection] = Field(default_factory=list)
    interpretation: str | None = None
    labAddress: str | None = None
