"""Map extracted text into the NutriAI ``LAB_REPORT`` structure.

This is a deterministic, offline baseline: it uses aliases and regex heuristics.
It can later be replaced or extended by an LLM while keeping the same output schema.
"""

import re
from dataclasses import dataclass

from app.schemas.extraction import ExtractedTable, KeyValue
from app.schemas.lab_report import LabReport, ReportDetails, ReportSection
from app.services.models import LabCandidate
from app.services.text_analyzer import (
    parse_columnar_pairs,
    parse_lab_line,
    parse_method_line,
    parse_standalone_reference,
    parse_table_row,
)
from app.utils.text_utils import normalize_text

DETAIL_ALIASES: dict[str, tuple[str, ...]] = {
    "patientName": ("patient name", "patient", "name", "member name"),
    "patientCode": ("patient code", "patient id", "patient no", "patient number"),
    "opId": ("op id", "op no", "op number", "opd no", "opd number", "outpatient id"),
    "labId": ("lab id", "lab no", "lab number", "report id", "sample id", "lab ref no"),
    "referringDoctor": (
        "referring doctor",
        "ref doctor",
        "referred by",
        "physician",
        "doctor",
    ),
    "age": ("age", "age years", "ageyrs", "age/gender"),
    "gender": ("gender", "sex", "age/gender"),
    "sampleCollectionDate": (
        "sample collection date",
        "sample collection date & time",
        "collection date",
        "collected on",
        "sample collected",
        "sample date",
    ),
    "reportingDate": (
        "reporting date",
        "reporting date & time",
        "report date",
        "reported on",
        "date of report",
        "report generated",
    ),
}

ADDRESS_ALIASES = ("lab address", "laboratory address", "address", "lab location")

# (canonical section name, keywords that identify it)
SECTION_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("Haematology", ("haematology", "hematology", "complete blood count", "cbc")),
    ("Clinical Biochemistry", ("clinical biochemistry", "biochemistry", "biochemical")),
    ("Lipid Profile", ("lipid profile", "lipid panel")),
    ("Thyroid Profile", ("thyroid profile", "thyroid panel", "tft")),
    ("Vitamin Profile", ("vitamin profile", "vitamin panel")),
    ("Immunology", ("immunology", "serology")),
    ("Urine Examination", ("urine examination", "urinalysis")),
]

SPECIMENS = ("Whole Blood", "Blood", "Serum", "Plasma", "Urine", "CSF", "Saliva")


@dataclass
class _SectionState:
    section: ReportSection
    start_index: int


def map_to_lab_report(
    lines: list[str],
    key_values: list[KeyValue],
    tables: list[ExtractedTable],
) -> LabReport:
    """Build a LabReport from lines, key/value pairs and extracted tables."""
    details = _build_details(key_values)
    interpretation = _find_interpretation(lines, key_values)

    candidates = _collect_candidates(lines, tables)
    sections = _group_candidates(lines, candidates)

    return LabReport(
        reportDetails=details,
        reportSections=sections,
        interpretation=interpretation,
        labAddress=_find_address(key_values),
    )


def _build_details(key_values: list[KeyValue]) -> ReportDetails:
    values: dict[str, str] = {}
    for kv in key_values:
        normalized_key = re.sub(r"[^a-z]", "", kv.key.lower())
        for field, aliases in DETAIL_ALIASES.items():
            if normalized_key in {re.sub(r"[^a-z]", "", alias) for alias in aliases}:
                values.setdefault(field, kv.value)

    age = None
    if "age" in values:
        match = re.search(r"\d+(?:\.\d+)?", values["age"])
        if match:
            number = float(match.group(0))
            age = int(number) if number.is_integer() else number

    gender = None
    if "gender" in values:
        raw = values["gender"].upper()
        if "FEMALE" in raw:
            gender = "FEMALE"
        elif "MALE" in raw:
            gender = "MALE"
        elif "OTHER" in raw:
            gender = "OTHER"
        else:
            gender = raw[:20]

    return ReportDetails(
        patientName=_clean_value(values.get("patientName")),
        patientCode=_clean_value(values.get("patientCode")),
        opId=_clean_value(values.get("opId")),
        labId=_clean_value(values.get("labId")),
        referringDoctor=_clean_value(values.get("referringDoctor")),
        age=age,
        gender=gender,
        sampleCollectionDate=_clean_value(values.get("sampleCollectionDate")),
        reportingDate=_clean_value(values.get("reportingDate")),
    )


def _clean_value(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = normalize_text(value).strip(" ,;:-")
    if cleaned.lower() in {"null", "none", "n/a", "-", "--"}:
        return None
    return cleaned or None


def _find_address(key_values: list[KeyValue]) -> str | None:
    for kv in key_values:
        normalized = re.sub(r"[^a-z]", "", kv.key.lower())
        if normalized in {re.sub(r"[^a-z]", "", a) for a in ADDRESS_ALIASES}:
            return _clean_value(kv.value)
    return None


def _find_interpretation(lines: list[str], key_values: list[KeyValue]) -> str | None:
    for kv in key_values:
        if "interpretation" in kv.key.lower() or "conclusion" in kv.key.lower():
            return _clean_value(kv.value)
    for line in lines:
        match = re.search(r"(?:interpretation|conclusion|impression)\s*[:\-]\s*(.+)", line, re.I)
        if match:
            return _clean_value(match.group(1))
    return None


def _collect_candidates(
    lines: list[str], tables: list[ExtractedTable]
) -> list[LabCandidate]:
    candidates: list[LabCandidate] = []
    seen_names: set[str] = set()

    def add(candidate: LabCandidate | None) -> None:
        if not candidate:
            return
        key = re.sub(r"[^a-z0-9]", "", candidate.name.lower())
        if not key or key in seen_names:
            return
        seen_names.add(key)
        candidates.append(candidate)

    for index, line in enumerate(lines):
        add(parse_lab_line(line, index))

    # DOCX reports can place all test names in one paragraph block and all values
    # in another; pair them positionally so they are not lost.
    for candidate in parse_columnar_pairs(lines):
        add(candidate)

    # Table rows are appended after the text lines so they attach to the last section.
    for table in tables:
        for row in table.rows:
            joined = "  ".join(cell for cell in row if cell)
            add(parse_table_row(row, len(lines)) or parse_lab_line(joined, len(lines)))

    _attach_standalone_details(lines, candidates)
    return candidates


def _attach_standalone_details(lines: list[str], candidates: list[LabCandidate]) -> None:
    """Attach ranges/methods printed on their own line to the nearest result row.

    PDF exporters frequently print the biological reference interval and the
    method below the result instead of on the same line, e.g.::

        Vitamin B12 247 pg/mL
        120 - 914 pg/mL
        (Method: CLIA)

    Without this pass those details are orphaned and the investigation loses its
    interval. The nearest preceding result row is the intended owner.
    """
    for index, line in enumerate(lines):
        reference = parse_standalone_reference(line)
        method = parse_method_line(line)
        if not reference and not method:
            continue

        preceding = [candidate for candidate in candidates if candidate.line_index <= index]
        if not preceding:
            continue
        target = max(preceding, key=lambda candidate: candidate.line_index)
        if reference and not target.reference:
            target.reference = reference
        if method and not target.method:
            target.method = method


def _detect_section(line: str) -> tuple[str, str | None, str | None] | None:
    """Return (sectionName, profileName, specimen) for a section header line."""
    if len(line) > 70 or re.search(r"\d+\s*(?:mg|g|%|ng|u|m)", line, re.I):
        return None

    lowered = line.lower()
    for section_name, keywords in SECTION_RULES:
        for keyword in keywords:
            if keyword in lowered:
                profile = line.strip() if any(
                    word in lowered for word in ("profile", "panel", "count")
                ) else None
                return section_name, _title_case(profile) if profile else None, _find_specimen(line)
    return None


def _title_case(text: str) -> str:
    return " ".join(word.capitalize() for word in text.split())


def _find_specimen(text: str) -> str | None:
    lowered = text.lower()
    for specimen in SPECIMENS:
        if specimen.lower() in lowered:
            return specimen
    return None


def _group_candidates(
    lines: list[str], candidates: list[LabCandidate]
) -> list[ReportSection]:
    states: list[_SectionState] = [
        _SectionState(ReportSection(sectionName="Unspecified"), start_index=-1)
    ]

    for index, line in enumerate(lines):
        detected = _detect_section(line)
        if not detected:
            continue

        section_name, profile, specimen = detected
        current = states[-1].section
        if current.sectionName == section_name:
            # Repeated header: enrich the existing section instead of duplicating it.
            current.profileName = current.profileName or profile
            current.specimen = current.specimen or specimen
            continue

        states.append(
            _SectionState(
                ReportSection(
                    sectionName=section_name,
                    profileName=profile,
                    specimen=specimen,
                ),
                start_index=index,
            )
        )

    for candidate in candidates:
        target = states[0]
        for state in states:
            if state.start_index <= candidate.line_index:
                target = state
        target.section.investigations.append(candidate.as_investigation())

    # Drop the default "Unspecified" section when real sections exist but have no rows.
    if len(states) > 1 and not states[0].section.investigations:
        return [state.section for state in states[1:]]

    # Attach a specimen to the default section if one appears in the text.
    for line in lines:
        specimen = _find_specimen(line)
        if specimen:
            states[0].section.specimen = specimen
            break

    return [state.section for state in states]
