# Document Intelligence Console — React frontend

A Vite + React console for the FastAPI backend. It has three sections:

- **Extract & review** (default) — one-step upload that polls the processing job and
  opens a side-by-side review: original document / raw text on the left, AI-extracted
  master-aligned fields on the right, with corrections and approval inline.
- **Document workspace** — entity and master browsing via `/api`; **Open record**
  opens an inline review panel in this same section, with full raw text, extracted
  fields and approve/reject/correct actions. Between both sections, the `/api`
  document-management endpoints are available.
- **Raw text extraction** — diagnostics-only upload that calls `/api/v1/extract/inspect`
  to show verbatim text per page, embedded image counts and OCR/text-layer status
  without lab-report mapping, AI, MongoDB writes, or a retained upload.

All sections stay mounted while navigating the sidebar, so an in-flight upload,
its polling, and an open document record are preserved when switching sections.

AI field extraction is required by default: if Azure OpenAI is unavailable the job
fails with `AI_EXTRACTION_FAILED` instead of silently storing deterministic fields.

## Folder structure

```
frontend/
├── src/
│   ├── api/
│   │   ├── client.js              # axios instance + error normalization
│   │   ├── inspection.js          # diagnostics-only /api/v1 extract/inspect call
│   │   └── documentManagement.js  # /api management calls + context headers
│   ├── components/
│   │   ├── workspace/
│   │   │   ├── EntityExplorer.jsx      # summary, entity list, entity documents
│   │   │   ├── MasterData.jsx          # master list + field definitions
│   │   │   ├── RecordDetail.jsx        # inline raw text + field review actions
│   │   │   └── Pagination.jsx
│   │   ├── ErrorAlert.jsx
│   │   ├── ReviewMetrics.jsx
│   │   ├── Spinner.jsx
│   │   └── Tabs.jsx
│   ├── pages/
│   │   ├── ExtractionReview.jsx   # default: upload → split document/fields view
│   │   ├── DocumentWorkspace.jsx  # workspace tab shell
│   │   └── RawTextExtraction.jsx  # diagnostics-only text/image inspector
│   ├── hooks/
│   │   └── useAsync.js            # generic request/loading/error state
│   ├── utils/
│   │   ├── format.js              # bytes, copy and download helpers
│   │   └── value.js               # shared field value parsing/formatting
│   ├── styles/index.css
│   ├── App.jsx                    # left sidebar navigation + content topbar
│   └── main.jsx
├── index.html
├── vite.config.js
├── package.json
├── .env.example
└── README.md
```

## Run locally

```powershell
cd frontend
npm install
copy .env.example .env
npm run dev
```

Open <http://localhost:5173>.

The UI calls `http://localhost:8000` by default. Set `VITE_API_URL` in `.env` if the
backend runs elsewhere. CORS is already configured on the backend for port 5173.

## Extract & review (main flow)

1. Choose a PDF/DOCX and a document master (the AI extractor is constrained to that
   master's field codes). Optionally pick an **Entity name** from the grouped
   dropdown (patients, users, employees, students, clients and organizations are
   loaded from the database). Select **Enter a new entity name…** to keep the old
   create-on-upload behavior; the exact selection links the document under that
   entity in **Entities & documents**.
2. Click **Upload & extract fields**. Upload progress and the live processing
   status are shown inline; there is no separate upload-status step.
3. When the job completes, the record opens directly in a split view:
   - **Left:** the original PDF with **AI-extracted fields circled** (via
     `GET /api/document-records/{id}/annotated-pdf`), or for DOCX and non-PDF files
     the stored raw text with **Copy text**, **Download .txt** and a character count.
   - **Right:** every AI-extracted field with its source (`LLM`), confidence,
     supporting text, datatype validation status (`VALID`/`INVALID`), correction
     input and review actions. The report's own reference interval is still stored
     in MongoDB/API responses as verbatim strings, but they are intentionally hidden
     in the review UI.
4. **Reprocess with AI** reruns the AI pass on the stored text and returns to the
   same split view; **Upload another** resets the flow.

DOCX files cannot be previewed inline, so that case opens on the raw-text tab.
The backend `GET /api/document-records/{id}` response includes `rawText` from the
linked raw extraction for this panel.

## Document workspace

Switch to **Document workspace** in the left sidebar to use the `/api` endpoints.
Requests use the backend's default organization/user unless overridden by
`X-Organization-Id` / `X-User-Id` headers from an API client.

| Tab | Endpoints exposed |
| --- | --- |
| Entities & documents | `GET /api/document-management/entity-summary`, `GET .../entities`, `GET .../entities/{entityType}`, `GET .../entities/{entityType}/{entityId}/documents` |
| Master data | `GET /api/document-master-data`, `GET /api/document-master-data/{id}`, `PUT /api/document-master-data/{id}/fields` |

In **Master data**, select a master and click **Edit fields** to add, edit or
delete field definitions and rename the master. Saving replaces the field set in
one audited write; existing document records are not rewritten.

There is no separate upload-status or record-review tab in the workspace.
**Open record** in the entity documents table stays in **Document workspace** and
opens an inline split panel in **HUMAN-IN-THE-LOOP REVIEW → Record review**:
for PDF records, the annotated PDF with result values circled is shown first on
the left, with the complete stored raw text available in a tab; for other file
types, raw text is shown. Extracted fields appear on the right.
The panel includes Approve, Reject, per-field correction and Revalidate, with the
record reloaded after each action. New records start at `IN_REVIEW` and stay there
until they are approved or rejected; there is no separate Start review action.
A **Back to entities** button returns to the documents list. Correction inputs accept plain values or
JSON for arrays/objects; `correctedValue` is sent as-is and converted by the
backend according to the master field's data type.

Records created by upload/reprocess include a compact **AI extracted fields**
summary with the merged-value count, circled-PDF count and any warnings. Each
extracted field shows its source method, confidence and supporting text, plus a
**Recognized names** button that reveals the master aliases used to map the
report label. The report's own reference interval is still extracted and stored
in MongoDB/API responses as verbatim text, but it is intentionally hidden in the
review UI.
Failed AI runs
surface `AI_EXTRACTION_FAILED` with the real backend error instead of deterministic
fields.

## Raw text extraction

Switch to **Raw text extraction** in the left sidebar to inspect how the parser
sees a file. It calls `POST /api/v1/extract/inspect`, which parses the uploaded
bytes in memory and returns an `ExtractionResult` without creating a
`document_raw_extractions` record or keeping the file on disk.

The page shows a summary (pages, image count, text characters, warnings) and one
card per page with verbatim text plus PyMuPDF's embedded-image inventory
(`xref`, dimensions, bounding box). Pages with no text layer are flagged, and
`ocrUsed` shows when OCR supplied the text. This is the quickest way to check
whether PyMuPDF is reading a PDF's text layer correctly and how many embedded
images each page contains. Image inventory is PDF-specific; DOCX is text-only here.

The backend must be running with MongoDB available for these endpoints — unlike the
v1 extraction endpoints, they persist raw extractions and document records.
