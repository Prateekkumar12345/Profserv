"""Normalize reference ranges extracted by the AI into ``min``/``max`` values.

Lab reports print normal reference ranges in several shapes (``13 - 17 g/dL``,
``<200 mg/dL``, ``>60 mg/dL``, labelled thresholds, or a primary range with a
percentage range in parentheses). This module keeps one tolerant parser so the
LLM output, the deterministic lab-report mapper and MongoDB storage all use the
same shape::

    {"min": 13, "max": 17, "unit": "g/dL", "displayText": "13 - 17 g/dL"}

No clinical interpretation is performed here: these are reference-only values
and are never used to judge the reported result.
"""

import re
from typing import Any

from app.services.models import _detect_unit, _range_from_text
from app.utils.text_utils import normalize_text


def _clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = normalize_text(str(value))
    return text or None


def _as_number(value: Any) -> int | float | None:
    """Return a numeric bound from a number or a numeric string."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        cleaned = re.sub(r"[<>=~]", "", str(value)).replace(",", "").strip()
        if not cleaned:
            return None
        try:
            number = float(cleaned)
        except ValueError:
            return None
    return int(number) if number.is_integer() else number


def _split_ranges(text: str) -> list[str]:
    """Split labelled thresholds or a primary + parenthesized range."""
    normalized = normalize_text(text)
    parts = [part.strip() for part in re.split(r"[;\n]", normalized) if part.strip()]
    if len(parts) > 1:
        return parts
    nested = re.findall(r"\(([^)]+)\)", normalized)
    if nested:
        primary = re.sub(r"\([^)]*\)", "", normalized).strip()
        return [primary] + [part.strip() for part in nested if part.strip()]
    return [normalized]


def parse_reference_range(value: Any) -> dict[str, Any] | None:
    """Normalize an AI/provided value into a reference-range object."""
    if value is None or isinstance(value, bool):
        return None

    if isinstance(value, dict):
        display = _clean_text(
            value.get("displayText")
            or value.get("display")
            or value.get("rawText")
            or value.get("sourceText")
        )
        unit = _clean_text(value.get("unit"))
        minimum = _as_number(value.get("min"))
        maximum = _as_number(value.get("max"))

        ranges: list[dict[str, Any]] = []
        raw_ranges = value.get("ranges")
        if isinstance(raw_ranges, list):
            for item in raw_ranges:
                parsed = parse_reference_range(item)
                if parsed:
                    ranges.append(parsed)

        if minimum is None and maximum is None and display:
            derived = parse_reference_range(display)
            if derived:
                minimum = derived.get("min")
                maximum = derived.get("max")
                if not unit:
                    unit = derived.get("unit")
                if not ranges:
                    ranges = derived.get("ranges") or []

        if minimum is None and maximum is None and not display and not ranges:
            return None

        result: dict[str, Any] = {"min": minimum, "max": maximum}
        if unit:
            result["unit"] = unit
        if display:
            result["displayText"] = display[:300]
        if ranges:
            result["ranges"] = ranges[:10]
        return result

    if isinstance(value, (str, int, float)):
        display = _clean_text(value)
        if not display:
            return None
        parsed = _range_from_text(display)
        result: dict[str, Any] = {
            "min": parsed["min"] if parsed else None,
            "max": parsed["max"] if parsed else None,
            "displayText": display[:300],
        }
        unit = _detect_unit(display)
        if unit:
            result["unit"] = unit
        ranges: list[dict[str, Any]] = []
        parts = _split_ranges(display)
        if len(parts) > 1:
            for part in parts:
                parsed_part = parse_reference_range(part)
                if parsed_part:
                    ranges.append(parsed_part)
        if len(ranges) > 1:
            result["ranges"] = ranges[:10]
        return result

    return None


def from_biological_reference_interval(interval: Any) -> dict[str, Any] | None:
    """Convert a deterministic lab-report interval into the stored shape."""
    if interval is None:
        return None
    data = interval.model_dump() if hasattr(interval, "model_dump") else dict(interval)

    ranges: list[dict[str, Any]] = []
    for item in data.get("ranges") or []:
        parsed = parse_reference_range(item)
        if parsed:
            ranges.append(parsed)
    primary = ranges[0] if ranges else {}

    result: dict[str, Any] = {
        "min": primary.get("min"),
        "max": primary.get("max"),
        "unit": _clean_text(data.get("unit")),
        "displayText": _clean_text(data.get("displayText")),
    }
    if len(ranges) > 1:
        result["ranges"] = ranges
    return parse_reference_range(result)
