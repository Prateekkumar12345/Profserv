# Blood Report Extractor — full-stack scaffold

A FastAPI backend that extracts **all text, numbers, key/value pairs, tables and lab
investigations** from PDF / DOCX blood reports, plus a React (Vite) test UI. The
structured output follows the `LAB_REPORT` MongoDB model described in
`Blood_Report_dataModel.pdf`.

```
Z:\profserv
├── backend/     # FastAPI application (see backend/README.md)
├── frontend/    # React + Vite test UI (see frontend/README.md)
├── samples/     # generated sample DOCX for a quick smoke test
└── Blood_Report_dataModel.pdf
```

## Quick start

**Terminal 1 — API**

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

**Terminal 2 — UI**

```powershell
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>, upload `samples/sample_blood_report.docx`, and click
**Extract**. API docs are at <http://localhost:8000/docs>.

## What you get in one response

- `rawText`, `pages`, `lines` — extracted text, page by page
- `labReport` — `LAB_REPORT` structure with `reportDetails`, `reportSections`,
  `investigations`, `result` and `biologicalReferenceInterval`
  (`RANGE` / `THRESHOLDS` / `MULTIPLE`)
- `warnings` — e.g. scanned pages with no text layer

Field extraction uses Azure OpenAI over the verbatim stored report text and is
constrained to the active document master. If AI is unavailable the processing job
fails loudly instead of storing deterministic fallback fields.
