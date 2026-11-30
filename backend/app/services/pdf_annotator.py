"""Draw review markers on a PDF at the result value of extracted fields.

The original PDF is never modified. A copy is produced with a rounded red circle
around the first occurrence of each field's value inside the report's Result
column, so investigation names and normal reference ranges are not circled.
"""

import logging
from typing import Any

logger = logging.getLogger(__name__)

MAX_MARKS_PER_FIELD = 3


def _is_ai_field(field: dict[str, Any]) -> bool:
    source = field.get("extractionSource") or {}
    return (
        source.get("provider") == "AZURE_OPENAI"
        or source.get("method") == "LLM"
    )


def _effective_value(field: dict[str, Any]) -> Any:
    correction = field.get("correction") or {}
    if correction.get("correctedValue") is not None:
        return correction.get("correctedValue")
    if field.get("correctedValue") is not None:
        return field.get("correctedValue")
    if field.get("convertedValue") is not None:
        return field.get("convertedValue")
    return field.get("extractedValue")


def _needles(field: dict[str, Any]) -> list[str]:
    """Use only the effective result value, never the investigation name/range."""
    candidates = [_effective_value(field)]
    needles: list[str] = []
    for candidate in candidates:
        if candidate is None:
            continue
        text = str(candidate).strip()
        if not text or len(text) > 100 or text in needles:
            continue
        needles.append(text)
    return needles[:3]


def _draw_circle(page: Any, rect: Any, pymupdf: Any) -> bool:
    """Draw a rounded outline + light fill around one matched text rectangle."""
    padding = 2.5
    box = pymupdf.Rect(
        max(rect.x0 - padding, page.rect.x0),
        max(rect.y0 - padding, page.rect.y0),
        min(rect.x1 + padding, page.rect.x1),
        min(rect.y1 + padding, page.rect.y1),
    )
    if box.is_empty or box.width < 1 or box.height < 1:
        return False
    page.draw_rect(
        box,
        color=(0.82, 0.12, 0.12),
        fill=(1, 0.92, 0.68),
        width=1.6,
        fill_opacity=0.16,
        radius=0.18,
        overlay=True,
    )
    return True


def _result_column(page: Any, pymupdf: Any) -> tuple[float, float] | None:
    """Return the x-range of the report's Result column on this page.

    Lab reports print the investigation name, value and reference interval in
    separate columns. Restricting to the Result column avoids circling the
    label or the normal range. When no such layout is detected (for example an
    invoice or generic document), return ``None`` and search the whole page.
    """
    result_rects = page.search_for("Result") or []
    if not result_rects:
        return None

    header = min(result_rects, key=lambda rect: rect.y0)
    left = header.x0 - 50  # values can start slightly left of the header

    right = page.rect.x1
    for label in (
        "Normal Reference Range",
        "Biological Reference Interval",
        "Reference Range",
    ):
        rects = page.search_for(label) or []
        if rects:
            right = min(rect.x0 for rect in rects)
            break
    return left, max(right, left + 1)


def _mark_fields(document: Any, fields: list[dict[str, Any]], pymupdf: Any) -> tuple[int, int]:
    """Draw markers on an already-open PyMuPDF document."""
    marked_fields = 0
    total_marks = 0
    columns: dict[int, tuple[float, float]] = {}

    for field in fields or []:
        if not _is_ai_field(field):
            continue
        needles = _needles(field)
        if not needles:
            continue

        placed = 0
        seen: set[tuple[int, float, float, float, float]] = set()
        for page in document:
            if page.number not in columns:
                columns[page.number] = _result_column(page, pymupdf)
            bounds = columns[page.number]
            for needle in needles:
                try:
                    rects = page.search_for(needle) or []
                except Exception as exc:  # pragma: no cover - malformed search text
                    logger.warning("PDF search failed for %r: %s", needle[:40], exc)
                    continue
                for rect in rects:
                    key = (
                        page.number,
                        round(rect.x0, 1),
                        round(rect.y0, 1),
                        round(rect.x1, 1),
                        round(rect.y1, 1),
                    )
                    if key in seen:
                        continue
                    if bounds is not None:
                        left, right = bounds
                        if rect.x0 < left or rect.x1 > right:
                            continue  # name column or normal reference range column
                    if _draw_circle(page, rect, pymupdf):
                        seen.add(key)
                        placed += 1
                        total_marks += 1
                        if placed >= MAX_MARKS_PER_FIELD:
                            break
                if placed >= MAX_MARKS_PER_FIELD:
                    break
            if placed >= MAX_MARKS_PER_FIELD:
                break
        if placed:
            marked_fields += 1

    return marked_fields, total_marks


def annotate_ai_fields_bytes(
    source_bytes: bytes, fields: list[dict[str, Any]]
) -> tuple[bytes, int, int]:
    """Return annotated PDF bytes plus ``(marked_fields, marks)``."""
    import pymupdf

    with pymupdf.open(stream=source_bytes, filetype="pdf") as document:
        marked, marks = _mark_fields(document, fields, pymupdf)
        return document.tobytes(garbage=3, deflate=True), marked, marks
