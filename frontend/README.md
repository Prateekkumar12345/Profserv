# Document Intelligence Console — React frontend

A Vite + React console for the FastAPI backend. It has two sections:

- **Extract & review** (default) — one-step upload that polls the processing job and
  opens a side-by-side review: original document / raw text on the left, AI-extracted
  master-aligned fields on the right, with corrections and approval inline.
- **Document workspace** — entity and master browsing via `/api`; **Open record**
  opens an inline review panel in this same section, with full raw text, extracted
  fields and approve/reject/correct actions. Between both sections, the `/api`
  document-management endpoints are available.

AI field extraction is required by default: if Azure OpenAI is unavailable the job
fails with `AI_EXTRACTION_FAILED` instead of silently storing deterministic fields.

## Folder structure

```
frontend/
├── src/
│   ├── api/
│   │   ├── client.js              # axios instance + error normalization
│   │   ├── extraction.js          # /api/v1 extract, batch and health calls
│   │   └── documentManagement.js  # /api management calls + context headers
│   ├── components/
│   │   ├── ExtractionReview.jsx   # default: upload → split document/fields view
│   │   ├── DocumentWorkspace.jsx  # workspace tab shell
│   │   ├── workspace/
│   │   │   ├── EntityExplorer.jsx      # summary, entity list, entity documents
│   │   │   ├── MasterData.jsx          # master list + field definitions
│   │   │   ├── RecordDetail.jsx        # inline raw text + field review actions
│   │   │   └── Pagination.jsx
│   │   ├── Spinner.jsx
│   │   └── (legacy v1 viewer files — no longer in the navigation)
│   ├── hooks/
│   │   └── useAsync.js            # generic request/loading/error state
│   ├── utils/format.js            # bytes, numbers, copy, download helpers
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
     supporting text, the report's **Normal Reference Range** (`min`/`max`),
     datatype validation status (`VALID`/`INVALID`), correction input and review
     actions.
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
opens an inline split panel: the complete stored raw text (plus an AI-circled PDF
tab when the source is a PDF) on the left, and the extracted fields on the right.
The panel includes Approve, Reject, per-field correction and Revalidate, with the
record reloaded after each action. New records start at `IN_REVIEW` and stay there
until they are approved or rejected; there is no separate Start review action.
A **Back to entities** button returns to the documents list. Correction inputs accept plain values or
JSON for arrays/objects; `correctedValue` is sent as-is and converted by the
backend according to the master field's data type.

Records created by upload/reprocess include a compact **AI extracted fields**
summary with the merged-value count, reference-range count, circled-PDF count and
any warnings. Each extracted field shows its source method, confidence, supporting
text and the report's own Normal Reference Range (`min`/`max`). Failed AI runs
surface `AI_EXTRACTION_FAILED` with the real backend error instead of deterministic
fields.

The backend must be running with MongoDB available for these endpoints — unlike the
v1 extraction endpoints, they persist raw extractions and document records.
