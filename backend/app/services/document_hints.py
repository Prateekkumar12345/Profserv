"""Document-master heading hints used to guide AI extraction.

These hints are intentionally non-binding. They help the model when a report uses
common labels, but the prompt must continue to rely on full document context,
layout and value patterns. Never treat the lists as an exhaustive allow-list.
"""

from typing import Any

MAX_HINTS_PER_GROUP = 40
MAX_HINT_LENGTH = 100

HINT_KEYS = (
    "investigationHeadingHints",
    "resultHeadingHints",
    "referenceRangeHeadingHints",
)

HINT_LABELS = {
    "investigationHeadingHints": "Investigation/test headings",
    "resultHeadingHints": "Result/value headings",
    "referenceRangeHeadingHints": "Reference interval headings",
}

DEFAULT_DOCUMENT_EXTRACTION_HINTS: dict[str, list[str]] = {
    "investigationHeadingHints": [
        "Investigation",
        "Investigations",
        "Test",
        "Test Name",
        "Parameter",
        "Parameters",
        "Analyte",
        "Examination",
        "Observations",
    ],
    "resultHeadingHints": [
        "Result",
        "Results",
        "Value",
        "Observed Value",
        "Reported Value",
        "Reading",
        "Measured Value",
    ],
    "referenceRangeHeadingHints": [
        "Reference Range",
        "Reference Interval",
        "Reference Values",
        "Biological Reference Interval",
        "Normal Range",
        "Normal Reference Range",
        "Interpretation",
        "Desirable Level",
        "Expected Range",
        "Range",
    ],
}


def _clean_hints(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = str(item or "").strip()
        if not text:
            continue
        text = text[:MAX_HINT_LENGTH]
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(text)
        if len(cleaned) >= MAX_HINTS_PER_GROUP:
            break
    return cleaned


def normalize_extraction_hints(value: Any) -> dict[str, list[str]] | None:
    """Normalize submitted hints; return None only when nothing was submitted."""
    if value is None:
        return None
    if not isinstance(value, dict):
        return {}
    return {
        key: cleaned
        for key in HINT_KEYS
        if (cleaned := _clean_hints(value.get(key)))
    }


def has_extraction_hints(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    return any(_clean_hints(value.get(key)) for key in HINT_KEYS)


def build_hint_section(value: Any) -> str:
    """Return prompt text for document-master hints, or an empty string."""
    if not isinstance(value, dict):
        return ""
    lines: list[str] = []
    for key in HINT_KEYS:
        hints = _clean_hints(value.get(key))
        if hints:
            lines.append(f"- {HINT_LABELS[key]}: {', '.join(hints)}")
    if not lines:
        return ""
    return (
        "DOCUMENT-SPECIFIC HEADING HINTS (non-exhaustive examples only):\n"
        + "\n".join(lines)
        + "\nUse these labels as helpful examples when present. Do NOT require these "
        "exact words: the report may use different wording or no heading. Continue "
        "to identify investigations, result values and reference intervals from the "
        "full document context, layout and value patterns. Never guess a value or "
        "interval that is not printed."
    )
