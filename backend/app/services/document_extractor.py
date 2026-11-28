"""Orchestrates validation, parsing and structuring of uploaded documents."""

import logging
import re
import tempfile
from pathlib import Path

from bson import ObjectId
from fastapi import UploadFile

from app.core.config import Settings
from app.schemas.extraction import ExtractedImage, ExtractedTable, ExtractionResult, TextPage
from app.services.docx_extractor import extract_docx
from app.services.lab_report_mapper import map_to_lab_report
from app.services.models import RawDocument
from app.services.pdf_extractor import extract_pdf
from app.services.raw_extraction_store import RawExtractionStore
from app.services.text_analyzer import extract_key_values
from app.utils.file_utils import (
    read_upload_to_temp,
    safe_filename,
    validate_extension,
    validate_size,
)
from app.utils.text_utils import clean_lines

logger = logging.getLogger(__name__)


class DocumentExtractor:
    # Page headers/footers repeated by PDF exporters (and by multi-section DOCX files).
    REPEATED_HEADER_PREFIXES = (
        "patient name",
        "patient id",
        "op id",
        "age/gender",
        "age / gender",
        "sample collection date",
        "reporting date",
        "ref. doctor",
        "ref doctor",
        "lab address",
        "test performed by",
        "*** end of report",
    )

    def __init__(self, settings: Settings):
        self.settings = settings

    @classmethod
    def _is_repeating_metadata(cls, line: str) -> bool:
        stripped = line.strip()
        lowered = stripped.lower()
        if any(lowered.startswith(prefix) for prefix in cls.REPEATED_HEADER_PREFIXES):
            return True
        return bool(
            # Standalone IDs such as "TG-SIG-0096-78902".
            re.fullmatch(r"[A-Za-z]{2,}(?:-[A-Za-z0-9]+)+", stripped)
            # Standalone "59 Years/Male" values.
            or re.fullmatch(r"\d+\s+Years?\s*/\s*\w+.*", stripped, re.IGNORECASE)
            # Standalone date lines used by section headers in DOCX files.
            or re.fullmatch(r"\d{2}[-/]\d{2}[-/]\d{4}.*", stripped)
        )

    async def extract_upload(
        self,
        file: UploadFile,
        *,
        raw_extraction_id: ObjectId | None = None,
        store: RawExtractionStore | None = None,
        include_lab_report: bool = True,
    ) -> ExtractionResult:
        filename = safe_filename(file.filename)
        suffix = validate_extension(filename, self.settings.allowed_extensions_set)

        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            temp_path = Path(tmp.name)

        try:
            size = await read_upload_to_temp(file, suffix, temp_path)
            validate_size(size, self.settings.max_upload_bytes)

            if store:
                store.set_status(raw_extraction_id, "PROCESSING")

            document = self._parse(temp_path, filename, suffix, size)

            if store:
                extracted_pages = sum(1 for page in document.pages if page.text.strip())
                store.save_extracted_text(
                    raw_extraction_id,
                    raw_text=document.raw_text,
                    extraction_method="PYMUPDF" if suffix == ".pdf" else "PYTHON_DOCX",
                    total_pages=len(document.pages),
                    extracted_pages=extracted_pages,
                    warnings=document.warnings,
                )
                if extracted_pages == 0:
                    raise RuntimeError("No text could be extracted from the document.")

            result = self._build_result(document, include_lab_report=include_lab_report)
            # Do not mark the job COMPLETED here: AI extraction and record
            # creation still run after text parsing. The processing service
            # completes the job once the document record exists.
            result.rawExtractionId = str(raw_extraction_id) if raw_extraction_id else None
            return result
        finally:
            temp_path.unlink(missing_ok=True)

    def extract_bytes(
        self,
        data: bytes,
        filename: str,
        *,
        size: int | None = None,
        include_lab_report: bool = True,
    ) -> ExtractionResult:
        """Parse bytes already loaded from GridFS without using UPLOAD_DIR."""
        name = safe_filename(filename)
        suffix = validate_extension(name, self.settings.allowed_extensions_set)
        file_size = int(size if size is not None else len(data))
        validate_size(file_size, self.settings.max_upload_bytes)
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(data)
            temp_path = Path(tmp.name)
        try:
            document = self._parse(temp_path, name, suffix, file_size)
        finally:
            temp_path.unlink(missing_ok=True)
        return self._build_result(document, include_lab_report=include_lab_report)

    def _parse(self, path: Path, filename: str, suffix: str, size: int) -> RawDocument:
        if suffix == ".pdf":
            pages, warnings = extract_pdf(path)
            file_type = "pdf"
        elif suffix == ".docx":
            pages, warnings = extract_docx(path)
            file_type = "docx"
        else:  # guarded by validate_extension
            raise RuntimeError(f"Unhandled extension: {suffix}")

        return RawDocument(
            filename=filename,
            file_type=file_type,
            size_bytes=size,
            pages=pages,
            warnings=warnings,
        )

    def _build_result(
        self,
        document: RawDocument,
        *,
        include_lab_report: bool = True,
    ) -> ExtractionResult:
        lines: list[str] = []
        seen_metadata: set[str] = set()

        for page in document.pages:
            for line in clean_lines(page.text):
                # Keep the first occurrence of a repeated page header/footer only.
                if self._is_repeating_metadata(line):
                    key = line.lower()
                    if key in seen_metadata:
                        continue
                    seen_metadata.add(key)
                lines.append(line)

        lab_report = None
        investigations = 0
        if include_lab_report:
            tables: list[ExtractedTable] = []
            table_index = 0
            for page in document.pages:
                for rows in page.tables:
                    tables.append(
                        ExtractedTable(
                            page=page.page_number,
                            index=table_index,
                            rows=rows,
                        )
                    )
                    table_index += 1

            key_values = extract_key_values(lines)

            lab_report = map_to_lab_report(
                lines=lines,
                key_values=key_values,
                tables=tables,
            )
            investigations = sum(
                len(section.investigations) for section in lab_report.reportSections
            )

        logger.info(
            "Extracted %s: %s lines, %s investigations",
            document.filename,
            len(lines),
            investigations,
        )

        return ExtractionResult(
            filename=document.filename,
            fileType=document.file_type,
            sizeBytes=document.size_bytes,
            pageCount=len(document.pages) or None,
            imageCount=sum(len(page.images) for page in document.pages),
            rawText=document.raw_text,
            pages=[
                TextPage(
                    page=page.page_number,
                    text=page.text,
                    hasTextLayer=page.has_text_layer,
                    ocrUsed=page.ocr_used,
                    images=[
                        ExtractedImage(
                            xref=image.xref,
                            width=image.width,
                            height=image.height,
                            bbox=list(image.bbox) if image.bbox else None,
                        )
                        for image in page.images
                    ],
                )
                for page in document.pages
            ],
            lines=lines,
            labReport=lab_report,
            warnings=document.warnings,
        )
