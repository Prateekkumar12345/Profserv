"""Regenerate samples/sample_blood_report.docx (requires python-docx)."""

from pathlib import Path

from docx import Document

LINES = [
    "NutriAI Diagnostics - Laboratory Report",
    "Patient Name: SRK",
    "Age: 59",
    "Gender: MALE",
    "OP ID: TG-SIG-0096-78902",
    "Lab ID: LAB-2026-1001",
    "Referring Doctor: Dr. Radhe",
    "Sample Collection Date: 2026-08-04 11:15",
    "Reporting Date: 2026-08-04 17:15",
    "",
    "Haematology - Complete Blood Count - Whole Blood",
    "Investigation   Result   Unit   Reference Range",
    "Haemoglobin   14.5   g/dL   13-17 g/dL",
    "Neutrophils   65   %   40-80%",
    "RBC Count   4.8   X 10³/uL   4.2-5.5 X 10³/uL",
    "",
    "Clinical Biochemistry - Lipid Profile - Serum",
    "Total Cholesterol   185   mg/dL   <200 mg/dL",
    "Vitamin D3   25   ng/mL   Deficient: <10; Insufficient: 10-29; Sufficient: 30-100 ng/mL",
    "",
    "Interpretation: Please correlate clinically.",
    "Lab Address: 123 Medical Street, Chennai",
]

TABLE_ROWS = [
    ["Test", "Result", "Unit", "Reference"],
    ["Creatinine", "0.9", "mg/dL", "0.7-1.3 mg/dL"],
    ["TSH", "3.2", "mIU/L", "0.4-4.0 mIU/L"],
]


def main() -> None:
    document = Document()
    for line in LINES:
        document.add_paragraph(line)

    table = document.add_table(rows=len(TABLE_ROWS), cols=4)
    for row, values in zip(table.rows, TABLE_ROWS):
        for cell, value in zip(row.cells, values):
            cell.text = value

    output = Path(__file__).with_name("sample_blood_report.docx")
    document.save(output)
    print(f"Wrote {output}")


if __name__ == "__main__":
    main()
