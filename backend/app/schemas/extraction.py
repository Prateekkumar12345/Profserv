from pydantic import BaseModel, Field

from app.schemas.lab_report import LabReport


class KeyValue(BaseModel):
    key: str
    value: str


class ExtractedTable(BaseModel):
    page: int | None = None
    index: int
    rows: list[list[str]]


class ExtractedImage(BaseModel):
    xref: int | None = None
    width: int | None = None
    height: int | None = None
    bbox: list[float] | None = None


class TextPage(BaseModel):
    page: int
    text: str
    hasTextLayer: bool = True
    ocrUsed: bool = False
    images: list[ExtractedImage] = Field(default_factory=list)


class ExtractionResult(BaseModel):
    filename: str
    fileType: str
    sizeBytes: int
    rawExtractionId: str | None = None
    pageCount: int | None = None
    imageCount: int = 0
    rawText: str = ""
    pages: list[TextPage] = Field(default_factory=list)
    lines: list[str] = Field(default_factory=list)
    labReport: LabReport | None = None
    warnings: list[str] = Field(default_factory=list)


class BatchExtractionResponse(BaseModel):
    results: list[ExtractionResult] = Field(default_factory=list)
    failed: list[dict[str, str]] = Field(default_factory=list)


class MessageResponse(BaseModel):
    message: str
