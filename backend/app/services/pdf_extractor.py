"""PDF text/table extraction with a pdfplumber -> pypdf -> optional OCR fallback."""

import logging
import re
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.services.models import PageContent, PageImage
from app.utils.text_utils import clean_cell, normalize_text

logger = logging.getLogger(__name__)


def _ocr_page(pdf_path: Path, page_number: int) -> str:
    """OCR a single PDF page. Requires poppler and tesseract to be installed."""
    try:
        import pytesseract
        from pdf2image import convert_from_path

        if settings.TESSERACT_CMD:
            pytesseract.pytesseract.tesseract_cmd = settings.TESSERACT_CMD

        images = convert_from_path(
            str(pdf_path), first_page=page_number, last_page=page_number, dpi=200
        )
        return "\n".join(pytesseract.image_to_string(image) for image in images)
    except Exception as exc:  # pragma: no cover - depends on external binaries
        logger.warning("OCR failed for page %s: %s", page_number, exc)
        return ""


def _page_images(page: Any) -> list[PageImage]:
    """List displayed/embedded image instances reported by PyMuPDF."""
    images: list[PageImage] = []
    try:
        for item in page.get_image_info(xrefs=True) or []:
            bbox = item.get("bbox")
            coords: tuple[float, float, float, float] | None = None
            if bbox:
                try:
                    coords = tuple(round(float(value), 1) for value in bbox)  # type: ignore[assignment]
                except (TypeError, ValueError):
                    coords = None
            images.append(
                PageImage(
                    xref=int(item.get("xref") or 0) or None,
                    width=int(item.get("width") or 0) or None,
                    height=int(item.get("height") or 0) or None,
                    bbox=coords,
                )
            )
    except Exception as exc:  # pragma: no cover - depends on PDF internals
        logger.warning("Could not inspect embedded images: %s", exc)
    return images


def _text_based_table_rows(page) -> list[list[str]]:
    """Recover a borderless table, but reject layouts that split words mid-token."""
    try:
        candidates = page.find_tables(
            table_settings={"vertical_strategy": "text", "horizontal_strategy": "text"}
        )
    except Exception:
        return []

    # Words as the PDF actually stores them. A real table is made of whole words;
    # text-strategy layouts that cut words in half ("Age/Ge" + "nder:") are rejected.
    page_words = {
        word["text"].strip(".,:;()[]'\"")
        for word in page.extract_words()
    }

    for table in candidates:
        try:
            extracted = table.extract() or []
        except Exception:
            continue
        rows = [[clean_cell(cell) for cell in row] for row in extracted if row]
        rows = [row for row in rows if any(row)]
        if len(rows) < 2 or max((len(row) for row in rows), default=0) < 2:
            continue

        valid = True
        for row in rows:
            for cell in row:
                if not cell:
                    continue
                for token in re.findall(r"[^\s]+", cell):
                    core = token.strip(".,:;()[]'\"")
                    if not core or re.fullmatch(r"[<>=+\-\d.,/%×x]+", core):
                        continue
                    if core not in page_words:
                        valid = False
                        break
                if not valid:
                    break
            if not valid:
                break

        if valid:
            return rows
    return []


def extract_pdf_with_pymupdf(path: Path) -> tuple[list[PageContent], list[str]]:
    """Extract page text with PyMuPDF. Text is stored verbatim, unnormalized."""
    import pymupdf

    warnings: list[str] = []
    pages: list[PageContent] = []

    with pymupdf.open(str(path)) as document:
        for index, page in enumerate(document, start=1):
            raw = page.get_text("text") or ""
            text = normalize_text(raw)
            has_text_layer = bool(raw.strip())
            ocr_used = False
            images = _page_images(page)
            if not text.strip() and settings.OCR_ENABLED:
                text = normalize_text(_ocr_page(path, index))
                ocr_used = bool(text.strip())
            if not text.strip():
                image_note = f" {len(images)} embedded image(s) found." if images else ""
                warnings.append(
                    f"Page {index} has no extractable text (likely image-only).{image_note} "
                    "Enable OCR with OCR_ENABLED=true to read text inside images."
                )
            pages.append(
                PageContent(
                    index,
                    text,
                    [],
                    raw_text=raw,
                    images=images,
                    has_text_layer=has_text_layer,
                    ocr_used=ocr_used,
                )
            )

    if not pages:
        warnings.append("PDF contains no pages.")
    return pages, warnings


def extract_pdf(path: Path) -> tuple[list[PageContent], list[str]]:
    """PyMuPDF text extraction, with pdfplumber for tables and as a fallback."""
    try:
        pages, warnings = extract_pdf_with_pymupdf(path)
    except Exception as exc:
        logger.warning("PyMuPDF failed to parse %s (%s); using pdfplumber fallback", path.name, exc)
        return _extract_with_pdfplumber(path)

    # pdfplumber is still used to recover tables, which PyMuPDF text mode omits.
    try:
        table_pages, _ = _extract_with_pdfplumber(path)
        tables_by_page = {page.page_number: page.tables for page in table_pages if page.tables}
        for page in pages:
            page.tables = tables_by_page.get(page.page_number, [])
    except Exception as exc:  # tables are best-effort; raw text is already stored
        logger.warning("Table extraction failed for %s: %s", path.name, exc)

    return pages, warnings


def _extract_with_pdfplumber(path: Path) -> tuple[list[PageContent], list[str]]:
    """Extract text and tables from a PDF with pdfplumber. Returns (pages, warnings)."""
    warnings: list[str] = []

    try:
        import pdfplumber
    except ImportError:
        warnings.append("pdfplumber is not installed; used pypdf text-only fallback.")
        return _extract_with_pypdf(path, warnings)

    try:
        pages: list[PageContent] = []
        with pdfplumber.open(str(path)) as pdf:
            for index, page in enumerate(pdf.pages, start=1):
                text = normalize_text(page.extract_text() or "")

                tables: list[list[list[str]]] = []
                for table in page.extract_tables() or []:
                    rows = [
                        [clean_cell(cell) for cell in row] for row in table if row
                    ]
                    if rows:
                        tables.append(rows)

                if not tables:
                    recovered = _text_based_table_rows(page)
                    if recovered:
                        tables = [recovered]
                        warnings.append(
                            f"Page {index}: table recovered with a text-based fallback."
                        )

                has_text_layer = bool(text.strip())
                ocr_used = False
                if not text.strip() and settings.OCR_ENABLED:
                    text = normalize_text(_ocr_page(path, index))
                    ocr_used = bool(text.strip())
                    if ocr_used:
                        warnings.append(f"Page {index} contained no text layer; OCR was used.")

                if not text.strip():
                    warnings.append(
                        f"Page {index} has no extractable text. "
                        "It may be a scanned image (enable OCR with OCR_ENABLED=true)."
                    )

                pages.append(
                    PageContent(
                        index,
                        text,
                        tables,
                        has_text_layer=has_text_layer,
                        ocr_used=ocr_used,
                    )
                )
        return pages, warnings
    except Exception as exc:
        logger.exception("pdfplumber failed to parse %s", path.name)
        warnings.append(f"pdfplumber could not read the file ({exc}); used pypdf fallback.")
        return _extract_with_pypdf(path, warnings)


def _extract_with_pypdf(path: Path, warnings: list[str]) -> tuple[list[PageContent], list[str]]:
    try:
        from pypdf import PdfReader
    except ImportError:  # pragma: no cover - PyPDF2 is an accepted legacy fallback
        try:
            from PyPDF2 import PdfReader  # type: ignore[no-redef]
        except ImportError as exc:
            raise RuntimeError(
                "No PDF library available. Install 'pdfplumber' and 'pypdf'."
            ) from exc

    try:
        reader = PdfReader(str(path))
        pages = []
        for index, page in enumerate(reader.pages, start=1):
            text = normalize_text(page.extract_text() or "")
            has_text_layer = bool(text.strip())
            ocr_used = False
            if not text.strip() and settings.OCR_ENABLED:
                text = normalize_text(_ocr_page(path, index))
                ocr_used = bool(text.strip())
            if not text.strip():
                warnings.append(
                    f"Page {index} has no extractable text (scanned image?). "
                    "Enable OCR with OCR_ENABLED=true."
                )
            pages.append(
                PageContent(
                    index,
                    text,
                    [],
                    has_text_layer=has_text_layer,
                    ocr_used=ocr_used,
                )
            )
        return pages, warnings
    except Exception as exc:
        raise RuntimeError(f"Unable to parse PDF: {exc}") from exc
