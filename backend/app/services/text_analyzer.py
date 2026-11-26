"""Heuristic analysis of extracted text: key/value pairs and lab rows."""

import re

from app.schemas.extraction import KeyValue
from app.services.models import LabCandidate

QUALITATIVE = (
    r"(?:Positive|Negative|Reactive|Non-?Reactive|Normal|Abnormal|Present|Absent|"
    r"Detected|Not\s+Detected|Trace)"
)

KV_RE = re.compile(
    r"^\s*(?P<key>[A-Za-z][A-Za-z0-9 ._/\-()]{1,45}?)\s*(?::|：|\s{2,})\s*(?P<value>.+?)\s*$"
)

# PDF exporters often place several header fields on one visual line, e.g.
# "Patient Name: SRK Ref. Doctor: Dr. Radhe". Split such values at the next label.
EMBEDDED_LABEL_RE = re.compile(
    r"\s+(?P<label>"
    r"Patient\s+Name|Patient\s+Id|OP\s+Id|Age\s*/\s*Gender|"
    r"Sample\s+Collection\s+Date\s*&\s*Time|Reporting\s+Date\s*&\s*time|"
    r"Ref\.\s*Doctor|Lab\s+Id|Lab\s+Address|Test\s+Performed\s+By"
    r")\s*:\s*",
    re.IGNORECASE,
)

# A result token is the first standalone number (or qualitative word) on a line.
# Requiring a token boundary prevents "Vitamin D3" from being split at the "3".
VALUE_TOKEN_RE = re.compile(
    rf"(?<![A-Za-z0-9])"
    rf"(?P<value>(?:[<>]=?\s*)?[+-]?\d[\d,]*(?:\.\d+)?(?:\s*[-–]\s*\d[\d,]*(?:\.\d+)?)?"
    rf"|{QUALITATIVE})"
    rf"(?![A-Za-z0-9])",
    re.IGNORECASE,
)

REFERENCE_RE = re.compile(
    rf"[+-]?\d[\d,]*(?:\.\d+)?\s*[-–]\s*[+-]?\d[\d,]*(?:\.\d+)?"
    rf"|[<>]=?\s*\d[\d,]*(?:\.\d+)?"
    rf"|{QUALITATIVE}",
    re.IGNORECASE,
)

# Units appear immediately after the result value and before any reference range.
UNIT_AT_START_RE = re.compile(
    r"^\s*(?:X\s*10\s*[³²¹]{1,3}\s*/\s*[uµμ]?L|x\s*10\^?3\s*/\s*[uµμ]?L|"
    r"mg/dL|ng/mL|pg/mL|ng/dL|mg/L|mIU/L|mU/L|mmol/L|[uµμ]mol/L|"
    r"IU/L|U/L|mm/hr|/µL|/uL|g/dL|fL|pg|mL|%)",
    re.IGNORECASE,
)

# "Deficient: <10; Sufficient: 30-100 ng/mL" starts with a label, not a number.
THRESHOLD_START_RE = re.compile(
    rf"\b[A-Za-z][A-Za-z ]{{1,25}}?\s*:\s*(?:{QUALITATIVE}|[<>]=?\s*\d|\d+\s*[-–]\s*\d+)",
    re.IGNORECASE,
)

# Header / metadata rows that should never become investigations.
STOP_NAMES = {
    "test",
    "test name",
    "investigation",
    "investigations",
    "parameter",
    "parameters",
    "result",
    "results",
    "value",
    "reference",
    "reference range",
    "reference interval",
    "biological reference interval",
    "unit",
    "units",
    "method",
    "s.no",
    "sr no",
    "sr. no",
    "s no",
    "no",
    "age",
    "sex",
    "gender",
    "patient name",
    "patient id",
    "patient",
    "age/gender",
    "age / gender",
    "investigation result",
    "investigation result normal reference range",
    "investigation result biological reference interval",
    "normal reference range",
    "biological reference interval",
    "end of report",
    "interpretation",
    # Reference-interval labels printed on their own line are not investigations.
    "borderline",
    "borderline high",
    "borderline risk",
    "near optimal",
    "high",
    "very high",
    "undesirable",
    "desirable",
    "optimal",
    "average risk",
    "moderate risk",
    "high risk",
    "low risk",
    "deficient",
    "insufficient",
    "sufficient",
    "potential toxicity",
    "op id",
    "lab id",
    "lab address",
    "laboratory address",
    "address",
    "referring doctor",
    "ref doctor",
    "doctor",
    "sample",
    "specimen",
    "sample collection date",
    "collection date",
    "collected on",
    "report",
    "reporting date",
    "report date",
    "date",
    "time",
    "page",
}

# Unicode ligatures (e.g. "ﬃ") appear in some Word/PDF exports and break
# plain-text stop-name matching ("Insuﬃcient" vs "insufficient").
LIGATURE_MAP = str.maketrans(
    {
        "\ufb00": "ff",
        "\ufb01": "fi",
        "\ufb02": "fl",
        "\ufb03": "ffi",
        "\ufb04": "ffl",
        "\ufb05": "st",
        "\ufb06": "st",
    }
)


def _is_stop_name(name: str) -> bool:
    return name.translate(LIGATURE_MAP).strip().lower() in STOP_NAMES


# Generic document labels that are never useful metadata in a lab report.
KV_STOP_NAMES = {
    "type",
    "description",
    "rules / possibilities",
    "field name",
    "possible example",
    "note",
    "important design rule",
}

KNOWN_METHODS = [
    "Automated Cell Counter",
    "Photometric Method",
    "Immunoturbidimetry",
    "Immunoturbidimetric",
    "CLIA",
    "ELISA",
    "HPLC",
    "Flow Cytometry",
    "Colorimetry",
    "Nephelometry",
    "Microscopy",
]


def extract_key_values(lines: list[str]) -> list[KeyValue]:
    """Extract ``key: value`` and ``key    value`` style pairs."""
    results: list[KeyValue] = []
    seen: set[tuple[str, str]] = set()

    for line in lines:
        match = KV_RE.match(line)
        if not match:
            continue
        key = re.sub(r"\s+", " ", match.group("key")).strip(" .:-")
        value = match.group("value").strip()
        if not key or not value:
            continue
        # A value that is itself just a label ("Patient Id: OP Id:") is a merged
        # page header, not real metadata.
        if value.endswith(":") and len(value.split()) <= 4:
            continue

        # Split values that actually contain another labelled header field.
        embedded = list(EMBEDDED_LABEL_RE.finditer(value))
        if embedded:
            segments: list[tuple[str, str]] = [(key, value[: embedded[0].start()].strip())]
            for position, found in enumerate(embedded):
                end = embedded[position + 1].start() if position + 1 < len(embedded) else len(value)
                segments.append((found.group("label"), value[found.end() : end].strip()))
        else:
            segments = [(key, value)]

        for segment_key, segment_value in segments:
            if not segment_key or not segment_value:
                continue
            if segment_key.lower() in KV_STOP_NAMES:
                continue
            # Ignore rows that are clearly a test result rather than metadata,
            # while keeping numeric metadata such as "Age: 59".
            if re.fullmatch(r"[<>]?\d[\d.,]*\s*\S*", segment_value) and any(
                word in segment_key.lower() for word in ("result", "value", "reference")
            ):
                continue
            normalized = (segment_key.lower(), segment_value.lower())
            if normalized in seen:
                continue
            seen.add(normalized)
            results.append(KeyValue(key=segment_key, value=segment_value))
    return results


def detect_method(line: str) -> str | None:
    # DOCX table cells can hold "(Method: XYZ)" inline with the test name/value.
    found = re.search(r"\(\s*method\s*:\s*(?P<method>[^)]+?)\s*\)", line, re.IGNORECASE)
    if found and found.group("method").strip():
        return found.group("method").strip()
    lowered = line.lower()
    for method in KNOWN_METHODS:
        if method.lower() in lowered:
            return method
    return None


# A range/threshold printed on its own line, optionally followed by a unit.
STANDALONE_RANGE_RE = re.compile(
    r"^(?:[<>]=?\s*)?[+-]?\d[\d,]*(?:\.\d+)?"
    r"(?:\s*[-–]\s*[+-]?\d[\d,]*(?:\.\d+)?)?"
)
EXPONENT_UNIT_RE = re.compile(
    r"^(?:[xX]\s*)?10\s*[³²¹]{1,3}\s*/\s*[uµμ]?L$"
)


def parse_standalone_reference(line: str) -> str | None:
    """Return a biological reference interval printed on its own line.

    PDF exporters routinely lay a result out as three lines::

        S.Total Protein 6.69 gm/dL
        6.6 - 8.3 gm/dL
        (Method: Biuret)

    The middle line has no test name, so the normal row parser rejects it. Only
    accept a leading range or threshold (plus an optional unit) so single result
    values and prose cannot be mistaken for a reference interval.
    """
    cleaned = line.strip()
    if not cleaned or len(cleaned.split()) > 5:
        return None
    if not (
        re.search(r"\d\s*[-–]\s*\d", cleaned)
        or re.match(r"^\s*[<>]=?\s*\d", cleaned)
    ):
        return None
    match = STANDALONE_RANGE_RE.match(cleaned)
    if not match:
        return None
    rest = cleaned[match.end():].strip(" ,;:")
    if rest and not _looks_like_unit(rest):
        return None
    return cleaned


def parse_method_line(line: str) -> str | None:
    """Return a method printed on its own line, e.g. ``(Method: CLIA)``."""
    match = re.match(
        r"^\(?\s*method\s*:\s*(?P<method>[^)]+?)\s*\)?\s*$",
        line.strip(),
        re.IGNORECASE,
    )
    if not match:
        return None
    return match.group("method").strip(" ():") or None


def parse_lab_line(line: str, line_index: int = 0) -> LabCandidate | None:
    """Parse a line such as ``Haemoglobin 14.5 g/dL 13-17 g/dL``.

    The parser is staged: find the first standalone result value, treat everything
    before it as the test name, then split the remainder into unit and reference
    interval. This tolerates both single- and multi-space column separators.
    """
    cleaned = line.strip()
    # Skip JSON/code fragments (common in data-model or spec documents).
    if cleaned.startswith(('"', "'", "{", "}", "[", "]")):
        return None
    # Standalone IDs ("TG-SIG-0096-78902") and long narrative sentences are not test rows.
    if len(cleaned.split()) < 2 or len(cleaned.split()) > 12:
        return None

    match = VALUE_TOKEN_RE.search(cleaned)
    if not match:
        return None

    # A prefix ending in a comma is a prose/list continuation (e.g. "inadequate
    # alimentary intake, decreased absorption, abnormal metabolism"), not a
    # column-aligned test name.
    if cleaned[: match.start()].rstrip().endswith(","):
        return None

    name = re.sub(r"\s+", " ", cleaned[: match.start()]).strip(" .:|-,\t")
    if (
        len(name) < 2
        or len(name.split()) > 6
        or ":" in name
        or name.isdigit()
        or _is_stop_name(name)
        or not re.search(r"[A-Za-z]", name)
    ):
        return None

    value = re.sub(r"\s+", " ", match.group("value")).strip()
    if value.endswith(","):  # JSON fragment such as "min": 13,
        return None
    tail = cleaned[match.end() :]

    # Pull a leading unit off first so it cannot be mistaken for a threshold label.
    unit = None
    unit_match = UNIT_AT_START_RE.match(tail)
    if unit_match:
        unit = unit_match.group(0).strip()
        tail = tail[unit_match.end() :]

    threshold_match = THRESHOLD_START_RE.search(tail)
    reference_match = REFERENCE_RE.search(tail)
    start = threshold_match.start() if threshold_match else (
        reference_match.start() if reference_match else None
    )

    if start is not None:
        reference = tail[start:].strip()
        leftover = tail[:start].strip(" ,:;|-")
    else:
        reference = None
        leftover = tail.strip(" ,:;|-")

    if not unit and leftover and _looks_like_unit(leftover):
        unit = leftover

    # "2.0-7.5 X 10³/uL (40-80%)" -> keep both ranges for MULTIPLE parsing.
    if re.search(r"\d\s*[-–]\s*\d", value):
        reference = f"{value} {reference}" if reference else value
        value = re.split(r"\s*[-–]\s*", value, maxsplit=1)[0]

    return LabCandidate(
        name=name,
        value=value,
        unit=unit,
        reference=reference,
        method=detect_method(cleaned),
        line_index=line_index,
        raw_line=cleaned,
    )


# Lines that are narrative/metadata rather than a test name whose value is on a
# later line (common in DOCX reports that flatten a table column-by-column).
NON_NAME_PREFIXES = (
    "please", "test performed", "consultant", "interpretation", "notes",
    "***", "end of report", "ref.", "lab address", "patient", "specimen",
    "investigation", "method", "(", "sample collection", "reporting date",
    "age/gender", "result", "normal reference", "biological reference",
)

# Section/profile headers reset positional pairing. Keyword matching is used
# instead of ``isupper()`` so all-caps test names (S.HDL, VLDL, SGOT/AST) are
# not mistaken for headers.
SECTION_KEYWORDS = (
    "haematology", "hematology", "biochemistry", "biochemical", "lipid",
    "thyroid", "vitamin", "immunology", "serology", "urine", "urinalysis",
    "complete blood count", "cbc", "profile", "function test", "differential",
    "investigation result",
)


def _is_section_header(line: str) -> bool:
    stripped = line.strip()
    letters = [char for char in stripped if char.isalpha()]
    # Section headers are uppercase titles; mixed-case test names such as
    # "Thyroid stimulating hormone (TSH)" must not reset the pairing queue.
    if not letters or not all(char.isupper() for char in letters):
        return False
    lowered = stripped.lower()
    return any(keyword in lowered for keyword in SECTION_KEYWORDS)


def _is_pending_name(line: str) -> bool:
    """A line that looks like a test name whose result appears on a later line."""
    cleaned = line.strip()
    if len(cleaned) < 2 or len(cleaned.split()) > 6 or ":" in cleaned:
        return False
    if cleaned[0].isdigit() or cleaned[0] in "<>=+-":
        return False
    if not re.search(r"[A-Za-z]", cleaned):
        return False
    # Threshold labels such as "Insufficient 10 - 29" carry a range, not a name.
    if re.search(r"\d\s*[-–]\s*\d|[<>]=?\s*\d", cleaned):
        return False
    if _is_section_header(cleaned):
        return False
    lowered = cleaned.lower()
    if lowered.startswith(NON_NAME_PREFIXES) or _is_stop_name(cleaned):
        return False
    return True


def parse_columnar_pairs(lines: list[str]) -> list[LabCandidate]:
    """Pair test names and values that DOCX exporters place in separate blocks.

    Such reports list all investigation names first (often with ``(Method: ...)``
    lines), then all result values later. We queue name-like lines and attach each
    following value-only line positionally. The queue is reset at section headers
    and at any line that already contains a full result, so unrelated text cannot
    be paired.
    """
    paired: list[LabCandidate] = []
    pending: list[str] = []
    pending_methods: dict[str, str] = {}

    for index, line in enumerate(lines):
        cleaned = line.strip()
        if not cleaned:
            continue

        # DOCX keeps the method between the test name and its value block.
        method = parse_method_line(cleaned)
        if method and pending:
            pending_methods.setdefault(pending[0], method)
            continue

        # A value-only line begins with a result token and has no name before it.
        value_match = VALUE_TOKEN_RE.match(cleaned)
        value_only = bool(value_match and parse_lab_line(cleaned, index) is None)
        if value_only and pending:
            name = pending.pop(0)
            # Only the first part of the value line holds the result, unit and
            # primary reference; trailing threshold labels can be long, so cap it.
            value_part = " ".join(cleaned.split()[:10])
            candidate = parse_lab_line(f"{name} {value_part}", index)
            # A real lab value carries a unit or reference interval. Requiring one
            # prevents prose section numbers ("... model" + "1") from being paired.
            if candidate and (candidate.unit or candidate.reference):
                if not candidate.method:
                    candidate.method = pending_methods.pop(name, None)
                paired.append(candidate)
            continue

        if _is_pending_name(cleaned):
            pending.append(cleaned)
            continue

        # Section header or an already-complete row: start clean.
        if _is_section_header(cleaned) or parse_lab_line(cleaned, index) is not None:
            pending.clear()

    return paired


def _is_metadata_cell(cell: str) -> bool:
    """Word tables often glue labels such as 'Specimen:' onto the first row cell."""
    lowered = cell.lower().strip()
    return lowered.startswith(
        ("specimen", "(method", "method:", "investigation", "test name", "reference", "unit")
    ) or _is_stop_name(cell)


def parse_table_row(row: list[str], line_index: int = 0) -> LabCandidate | None:
    """Parse a table row such as ['Haemoglobin', '14.5', 'g/dL', '13 - 17']."""
    cells = [cell.strip() for cell in row if cell and cell.strip()]
    while cells and _is_metadata_cell(cells[0]):
        cells.pop(0)
    if len(cells) < 2:
        return None

    # A merged cell may still carry a label prefix before the real test name.
    name = cells[0]
    if ":" in name and not name.lower().startswith("s."):
        name = name.split(":", 1)[1]
    name = re.sub(r"\s+", " ", name).strip(" .:|-,")
    if len(name) < 2 or _is_stop_name(name):
        return None

    value_index = None
    for index in range(1, len(cells)):
        if re.match(r"^[<>]?\s*[+-]?\d", cells[index]) or re.fullmatch(
            QUALITATIVE, cells[index], flags=re.IGNORECASE
        ):
            value_index = index
            break
    if value_index is None:
        return None

    value = cells[value_index]
    unit = None
    reference = None
    for cell in cells[value_index + 1 :]:
        if reference is None and re.search(r"\d\s*[-–]\s*\d|[<>]\s*\d", cell):
            reference = cell
        elif unit is None and _looks_like_unit(cell):
            unit = cell

    return LabCandidate(
        name=name,
        value=value,
        unit=unit,
        reference=reference,
        method=detect_method("  ".join(cells)),
        line_index=line_index,
        raw_line="  ".join(cells),
    )


def _looks_like_unit(cell: str) -> bool:
    if not cell or len(cell) > 20:
        return False
    # Multi-token units are exponent notation such as "X 10³/uL"; anything else
    # containing spaces is a label ("Low Risk", "Desirable Level"), not a unit.
    if re.match(r"^(?:[xX]\s*)?10\s*[³²¹]", cell):
        return bool(EXPONENT_UNIT_RE.fullmatch(cell))
    if any(char.isspace() for char in cell):
        return False
    return bool(
        re.fullmatch(
            r"[A-Za-z%µμﬂ][A-Za-z0-9/³²¹.·\-]{0,18}", cell, flags=re.IGNORECASE
        )
    )
