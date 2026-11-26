"""Draw review markers on a PDF at the text locations of AI-extracted fields.

The original PDF is never modified. A copy is produced with a rounded red circle
around the first occurrence of each AI field's supporting text (or its value),
so a reviewer can see which values came from the AI pass.
"""

import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

MAX_MARKS_PER_FIELD = 3


def _is_ai_field(field: dict[str, Any]) -> bool:
    source = field.get("extractionSource") or {}
    return (
        source.get("provider") == "AZURE_OPENAI"
        or source.get("method") == "LLM"
    )


def _needles(field: dict[str, Any]) -> list[str]:
    """Prefer the verbatim supporting snippet, then the raw/converted value."""
    source = field.get("extractionSource") or {}
    candidates = [
        source.get("sourceText"),
        field.get("extractedValue"),
        field.get("convertedValue"),
    ]
    needles: list[str] = []
    for candidate in candidates:
        if candidate is None:
            continue
        text = str(candidate).strip()
        if not text or len(text) > 300 or text in needles:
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


def annotate_ai_fields(
    source: Path, target: Path, fields: list[dict[str, Any]]
) -> tuple[int, int]:
    """Write ``source`` to ``target`` with AI field locations circled.

    Returns ``(marked_field_count, total_marks)``.
    """
    import pymupdf

    marked_fields = 0
    total_marks = 0

    with pymupdf.open(str(source)) as document:
        for field in fields or []:
            if not _is_ai_field(field):
                continue
            needles = _needles(field)
            if not needles:
                continue

            placed = 0
            seen: set[tuple[int, float, float, float, float]] = set()
            for page in document:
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

        target.parent.mkdir(parents=True, exist_ok=True)
        document.save(str(target), garbage=3, deflate=True)

    return marked_fields, total_marks
