import re
from dataclasses import dataclass, field
from typing import Any

from app.schemas.lab_report import BiologicalReferenceInterval, InvestigationResult


@dataclass
class PageImage:
    """An embedded/displayed PDF image instance reported by PyMuPDF."""

    xref: int | None = None
    width: int | None = None
    height: int | None = None
    bbox: tuple[float, float, float, float] | None = None


@dataclass
class PageContent:
    page_number: int
    text: str = ""
    tables: list[list[list[str]]] = field(default_factory=list)
    # Unmodified text as returned by the extractor (used for raw storage).
    raw_text: str = ""
    images: list[PageImage] = field(default_factory=list)
    has_text_layer: bool = True
    ocr_used: bool = False


@dataclass
class RawDocument:
    filename: str
    file_type: str
    size_bytes: int
    pages: list[PageContent] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def raw_text(self) -> str:
        """Concatenated page text without normalization, for verbatim storage."""
        return "\n".join(page.raw_text or page.text for page in self.pages)


@dataclass
class LlmFieldValue:
    """One field proposed by the LLM for a master-data field code."""

    fieldCode: str
    value: Any = None
    unit: str | None = None
    sourceText: str | None = None
    confidence: float | None = None
    # The report's own normal reference interval for this investigation, stored
    # verbatim as text (labels, operators, values and units included). It is
    # descriptive only and is never used to judge the reported value.
    referenceInterval: str | None = None


@dataclass
class LlmExtractionResult:
    """Output of an AI field-extraction attempt."""

    fields: list[LlmFieldValue] = field(default_factory=list)
    model: str | None = None
    warnings: list[str] = field(default_factory=list)
    truncated: bool = False
    succeeded: bool = True
    promptId: str | None = None
    promptVersion: int | None = None
    promptName: str | None = None
    promptMatchSource: str | None = None
    promptCapabilities: list[str] = field(default_factory=list)


@dataclass
class LabCandidate:
    """A single line/row that looks like a laboratory investigation."""

    name: str
    value: str
    unit: str | None = None
    reference: str | None = None
    method: str | None = None
    line_index: int = 0
    raw_line: str = ""

    def as_investigation(self):  # type: ignore[no-untyped-def]
        from app.schemas.lab_report import Investigation

        numeric = _to_number(self.value)
        display = f"{self.value.strip()}"
        if self.unit:
            display += f" {self.unit}" if not display.endswith(self.unit) else ""

        return Investigation(
            investigationName=self.name,
            investigationCode=_find_code(self.raw_line),
            method=self.method,
            result=InvestigationResult(
                value=numeric if numeric is not None else self.value.strip(),
                unit=self.unit,
                displayValue=display,
            ),
            biologicalReferenceInterval=_parse_reference(self.reference),
            rawLine=self.raw_line,
        )


def _to_number(token: str) -> float | int | None:
    import re

    cleaned = re.sub(r"[<>=~]\s*", "", token or "").replace(",", "").strip()
    if not cleaned:
        return None
    try:
        number = float(cleaned)
    except ValueError:
        return None
    return int(number) if number.is_integer() else number


def _find_code(line: str) -> str | None:
    import re

    # Only accept an explicitly labelled code. Scanning arbitrary result text
    # produces false codes such as "Hb 14" from "Hb 14.7 g/dL" or
    # "Count 337" from "Platelet Count 337 X 10³/uL".
    match = re.search(
        r"\b(?:test\s+)?code\s*[:#]\s*(?P<code>[A-Za-z0-9][A-Za-z0-9._/-]{1,19})\b",
        line or "",
        re.IGNORECASE,
    )
    return match.group("code").strip() if match else None


def _normalize(text: str) -> str:
    from app.utils.text_utils import normalize_text

    return normalize_text(text or "")


def _range_from_text(text: str) -> dict | None:
    import re

    t = _normalize(text)
    num = r"[+-]?\d+(?:\.\d+)?"

    less = re.search(rf"<\s*=?\s*({num})", t)
    if less:
        return {
            "min": None,
            "max": float(less.group(1)),
            "minInclusive": None,
            "maxInclusive": False,
            "label": None,
        }

    greater = re.search(rf">\s*=?\s*({num})", t)
    if greater:
        return {
            "min": float(greater.group(1)),
            "max": None,
            "minInclusive": False,
            "maxInclusive": None,
            "label": None,
        }

    between = re.search(rf"({num})\s*(?:-|–|—|µ|to)\s*({num})", t, re.IGNORECASE)
    if between:
        return {
            "min": float(between.group(1)),
            "max": float(between.group(2)),
            "minInclusive": True,
            "maxInclusive": True,
            "label": None,
        }
    return None


# Ordered longest-first so "mg/dL" wins over "g/dL", etc.
KNOWN_UNITS = [
    "X 10³/uL",
    "x 10^3/uL",
    "x10³/uL",
    "x10^3/uL",
    "10³/uL",
    "X 10¹²/L",
    "X10¹²/L",
    "x10¹²/L",
    "10¹²/L",
    "mIU/L",
    "µIU/mL",
    "uIU/mL",
    "mmol/L",
    "umol/L",
    "µmol/L",
    "mg/dL",
    "ng/mL",
    "pg/mL",
    "ng/dL",
    "mg/L",
    "IU/L",
    "U/L",
    "mm/hr",
    "/µL",
    "/uL",
    "g/dL",
    "fL",
    "pg",
    "mL",
    "%",
]


def _detect_unit(text: str) -> str | None:
    import re

    t = _normalize(text)
    for unit in KNOWN_UNITS:
        if re.search(re.escape(unit), t, flags=re.IGNORECASE):
            return unit
    return None


def _parse_reference(text: str | None) -> BiologicalReferenceInterval | None:
    if not text or not text.strip():
        return None

    t = _normalize(text)

    # THRESHOLDS: "Deficient: <10; Sufficient: 30-100 ng/mL"
    if ":" in t and ";" in t:
        ranges = []
        for part in t.split(";"):
            label, sep, rest = part.partition(":")
            if not sep:
                continue
            item = _range_from_text(rest)
            if item:
                item["label"] = label.strip() or None
                ranges.append(item)
        if ranges:
            return BiologicalReferenceInterval(
                type="THRESHOLDS",
                unit=_detect_unit(t),
                ranges=ranges,  # type: ignore[arg-type]
                displayText=t,
            )

    # MULTIPLE: "2.0-7.5 X 10³/uL (40-80%)"
    multiple = re.match(r"^(?P<first>[^(]+?)\s*\((?P<second>[^)]+)\)\s*$", t)
    if multiple:
        first, second = multiple.group("first").strip(), multiple.group("second").strip()
        ranges = [_range_from_text(first), _range_from_text(second)]
        if all(ranges):
            return BiologicalReferenceInterval(
                type="MULTIPLE",
                referenceSets=[  # type: ignore[arg-type]
                    {
                        "unit": _detect_unit(first),
                        "ranges": [ranges[0]],
                        "displayText": first,
                    },
                    {
                        "unit": _detect_unit(second),
                        "ranges": [ranges[1]],
                        "displayText": second,
                    },
                ],
                displayText=t,
            )

    single = _range_from_text(t)
    if single:
        return BiologicalReferenceInterval(
            type="RANGE",
            unit=_detect_unit(t),
            ranges=[single],  # type: ignore[list-item]
            displayText=t,
        )
    return None
