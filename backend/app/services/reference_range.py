"""Keep the report's reference interval as one verbatim string.

Lab reports print normal reference intervals in many shapes (``13 - 17 g/dL``,
``<200 mg/dL``, ``Desirable Level: <200 mg/dL; Borderline: 200 - 239 mg/dL``).
The AI returns the interval exactly as printed and this module only
cleans/deduplicates the pieces before joining them with ``"; "``::

    "Desirable Level: <200 mg/dL; Borderline: 200 - 239 mg/dL"

Labels, comparison operators, values and units are preserved. Nothing is
classified into numeric ``min``/``max`` fields and no clinical interpretation is
performed: this interval is descriptive only and is never used to judge the
reported result.
"""

import re
from typing import Any

from app.services.models import _detect_unit
from app.utils.text_utils import normalize_text

MAX_INTERVALS = 20
MAX_INTERVAL_LENGTH = 300
JOINER = "; "


def _clean_interval(text: Any) -> str | None:
    if text is None or isinstance(text, (dict, list, tuple, bool)):
        return None
    cleaned = normalize_text(str(text)).strip()
    return cleaned[:MAX_INTERVAL_LENGTH] or None


def _format_bound(value: Any) -> str | None:
    if isinstance(value, float) and value.is_integer():
        return _clean_interval(int(value))
    return _clean_interval(value)


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result[:MAX_INTERVALS]


def _split_interval_text(text: str) -> list[str]:
    """Separate labelled thresholds printed on one line or on separate lines."""
    parts = [part.strip() for part in re.split(r"[;\n]+", text) if part.strip()]
    return parts or [text.strip()]


def _bound_interval(item: dict[str, Any]) -> str | None:
    """Render a legacy/deterministic numeric range back as readable text."""
    label = _clean_interval(item.get("label"))
    display = _clean_interval(
        item.get("displayText") or item.get("display") or item.get("rawText")
    )
    minimum = item.get("min")
    maximum = item.get("max")
    unit = _clean_interval(item.get("unit"))

    if display and minimum is None and maximum is None:
        body = display
    else:
        minimum_text = _format_bound(minimum) if minimum is not None else None
        maximum_text = _format_bound(maximum) if maximum is not None else None
        if minimum_text and maximum_text:
            body = f"{minimum_text} - {maximum_text}"
        elif maximum_text:
            operator = "<=" if item.get("maxInclusive") is True else "<"
            body = f"{operator}{maximum_text}"
        elif minimum_text:
            operator = ">=" if item.get("minInclusive") is True else ">"
            body = f"{operator}{minimum_text}"
        else:
            body = display

    if not body:
        return None
    if label and ":" not in body:
        body = f"{label}: {body}"
    if unit and unit not in body:
        body = f"{body} {unit}"
    return body[:MAX_INTERVAL_LENGTH]


def _from_dict(value: dict[str, Any]) -> list[str]:
    direct = value.get("referenceInterval")
    if isinstance(direct, str):
        return _split_interval_text(normalize_text(direct))
    if isinstance(direct, list):
        return _collect(direct)

    legacy = value.get("referenceIntervals")
    if isinstance(legacy, list):
        return _collect(legacy)

    intervals: list[str] = []
    for key in ("ranges", "referenceSets"):
        nested = value.get(key)
        if isinstance(nested, list):
            intervals.extend(_collect(nested))
    if intervals:
        parent_unit = _clean_interval(value.get("unit"))
        if parent_unit:
            intervals = [
                item if _detect_unit(item) else f"{item} {parent_unit}"
                for item in intervals
            ]
        return intervals

    text = _clean_interval(
        value.get("displayText")
        or value.get("display")
        or value.get("rawText")
        or value.get("sourceText")
        or value.get("text")
    )
    if text:
        return [part for part in _split_interval_text(text) if part]

    bound = _bound_interval(value)
    return [bound] if bound else []


def _collect(value: Any) -> list[str]:
    """Flatten any accepted shape into clean interval pieces."""
    if value is None or isinstance(value, bool):
        return []
    if isinstance(value, str):
        return [part for part in _split_interval_text(normalize_text(value)) if part][:MAX_INTERVALS]
    if isinstance(value, (int, float)):
        text = _clean_interval(value)
        return [text] if text else []
    if isinstance(value, dict):
        return _dedupe(_from_dict(value))
    if isinstance(value, (list, tuple)):
        collected: list[str] = []
        for item in value:
            collected.extend(_collect(item))
        return _dedupe(collected)
    # Pydantic models such as BiologicalReferenceInterval.
    if hasattr(value, "model_dump"):
        return _collect(value.model_dump())
    return []


def extract_reference_interval(value: Any) -> str | None:
    """Return the report's reference interval as one verbatim string.

    Accepts the AI's ``referenceInterval`` string, a legacy ``referenceIntervals``
    array, legacy ``referenceRange`` objects, deterministic
    ``BiologicalReferenceInterval`` models and plain strings. Every accepted
    shape is flattened into text without numeric classification.
    """
    intervals = _dedupe(_collect(value))
    if not intervals:
        return None
    text = JOINER.join(intervals)
    return text[:MAX_INTERVAL_LENGTH * MAX_INTERVALS] or None


def from_biological_reference_interval(interval: Any) -> str | None:
    """Convert a deterministic lab-report interval to one verbatim string."""
    return extract_reference_interval(interval)
