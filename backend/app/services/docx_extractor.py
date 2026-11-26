"""Word (.docx) paragraph and table extraction in document order."""

import logging
import re
from pathlib import Path
from typing import Iterator

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.services.models import PageContent
from app.utils.text_utils import clean_cell, normalize_text

logger = logging.getLogger(__name__)


def _iter_blocks(document: Document) -> Iterator[Paragraph | Table]:
    """Yield paragraphs and tables in the order they appear in the document body."""
    body = document.element.body
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, document)
        elif child.tag == qn("w:tbl"):
            yield Table(child, document)


def extract_docx(path: Path) -> tuple[list[PageContent], list[str]]:
    warnings: list[str] = []
    try:
        document = Document(str(path))
    except Exception as exc:
        raise RuntimeError(f"Unable to parse DOCX: {exc}") from exc

    text_lines: list[str] = []
    tables: list[list[list[str]]] = []

    for block in _iter_blocks(document):
        if isinstance(block, Paragraph):
            content = normalize_text(block.text)
            if content:
                text_lines.append(content)
        else:
            rows: list[list[str]] = []
            for row in block.rows:
                # A single Word cell can hold several logical columns separated by
                # line breaks/tabs (e.g. "Specimen\nTotal Leukocyte Count").
                parts: list[str] = []
                for cell in row.cells:
                    for part in re.split(r"[\n\t]+", cell.text):
                        cleaned = clean_cell(part)
                        if cleaned:
                            parts.append(cleaned)
                # Merged cells repeat across columns; drop consecutive duplicates.
                deduped: list[str] = []
                for part in parts:
                    if not deduped or deduped[-1] != part:
                        deduped.append(part)
                rows.append(deduped)
            rows = [row for row in rows if row]
            if rows:
                tables.append(rows)

    # Header/footer text is useful for lab addresses and report identifiers.
    for section in document.sections:
        for container in (section.header, section.footer):
            for paragraph in container.paragraphs:
                content = normalize_text(paragraph.text)
                if content and content not in text_lines:
                    text_lines.append(content)

    raw_text = "\n".join(text_lines)
    if not raw_text.strip() and not tables:
        warnings.append("No text or tables were found in the Word document.")

    page = PageContent(page_number=1, text=raw_text, tables=tables)
    return [page], warnings
