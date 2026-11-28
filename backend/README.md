# Blood Report Extraction API (FastAPI)

Extracts **all text, numbers, key/value pairs, tables and lab investigations** from
PDF and Word (`.docx`) reports and returns them in one JSON response. The
`labReport` field follows the `LAB_REPORT` MongoDB model from
`Blood_Report_dataModel.pdf`.

## Folder structure

```
backend/
├── app/
│   ├── main.py                  # app factory, CORS, exception handlers, root route
│   ├── api/
│   │   ├── deps.py              # DI, org/user context, shared services
│   │   ├── router.py            # /api route aggregation
│   │   ├── endpoints/
│   │   │   ├── document_management.py   # entity summary/list/documents
│   │   │   ├── document_master.py       # master data list/detail
│   │   │   ├── document_processing.py   # upload/status
│   │   │   └── document_records.py      # record/correction/review/reprocess
│   │   └── v1/
│   │       ├── router.py        # v1 route aggregation
│   │       └── endpoints/
│   │           ├── health.py    # GET /api/v1/health
│   │           └── extraction.py# POST /api/v1/extract, /extract/batch
│   ├── db/
│   │   └── mongo.py             # MongoDB connection + indexes
│   ├── core/
│   │   ├── config.py            # pydantic-settings configuration
│   │   └── logging.py
│   ├── schemas/
│   │   ├── document_management.py # API response models for /api endpoints
│   │   ├── extraction.py        # API response models
│   │   └── lab_report.py        # LAB_REPORT model (camelCase for MongoDB)
│   ├── services/
│   │   ├── document_master_store.py   # active master definitions
│   │   ├── document_record_store.py   # structured records, corrections, reviews
│   │   ├── document_processing_service.py # threadpool upload/reprocess orchestration
│   │   ├── document_file_store.py     # GridFS originals/annotated PDFs
│   │   ├── entity_store.py            # entity lookup + document counts
│   │   ├── document_extractor.py# orchestration + temp file lifecycle
│   │   ├── pdf_extractor.py     # PyMuPDF -> pdfplumber/pypdf -> OCR fallback
│   │   ├── docx_extractor.py    # paragraphs + tables in document order
│   │   ├── text_analyzer.py     # numbers, key-values, lab-row detection
│   │   ├── lab_report_mapper.py # text -> LAB_REPORT structure
│   │   ├── llm_field_extractor.py # Azure OpenAI master-aligned field extraction
│   │   ├── reference_range.py     # AI range -> {min, max, unit, displayText}
│   │   ├── raw_extraction_store.py # document_raw_extractions lifecycle persistence
│   │   ├── pdf_annotator.py       # result-only PDF review markers
│   │   └── models.py            # internal dataclasses + reference interval parser
│   └── utils/
│       ├── file_utils.py        # extension/size validation
│       ├── serialization.py     # MongoDB/API JSON normalization
│       └── text_utils.py        # text normalization
├── scripts/
│   ├── migrate_uploads_to_gridfs.py # one-time legacy upload migration
│   └── repair_blood_report_records.py # in-place re-extraction for older records
├── requirements.txt
├── .env.example
└── README.md
```

## Run locally

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Open <http://localhost:8000/docs> for interactive Swagger UI.

## Endpoints

| Method | Path | Description |
| --- | --- | --- |
| GET | `/` | Service info |
| GET | `/api/v1/health` | Health + supported formats |
| POST | `/api/v1/extract` | Upload one `.pdf`/`.docx` as form field `file` |
| POST | `/api/v1/extract/batch` | Upload many files as form field `files` |
| POST | `/api/v1/extract/inspect` | Parse in memory only: raw text per page + embedded image inventory; no lab-report mapping, DB record or retained file |

### Document management APIs (`/api`)

The management endpoints from `Profserv— techno func.docx` are implemented. Every
response uses `{"success": true, "message": "...", "data": ...}`.

| Method | Path | Description |
| --- | --- | --- |
| GET | `/api/document-management/entity-summary` | Document counts per entity type |
| GET | `/api/document-management/entities` | Flat entity picker across all entity types |
| GET | `/api/document-management/entities/{entityType}` | Entities with counts; `page`, `limit`, `search`, `sortBy`, `sortDir` |
| GET | `/api/document-management/entities/{entityType}/{entityId}/documents` | Documents for one entity |
| GET | `/api/document-master-data` | Active masters; optional `documentType` filter |
| GET | `/api/document-master-data/{documentMasterId}` | Master fields and stored reference rules |
| PUT | `/api/document-master-data/{documentMasterId}/fields` | Add, edit or delete master fields; optional `documentName` |
| POST | `/api/document-processing/upload` | Upload and start async processing |
| GET | `/api/document-processing/jobs/{processingJobId}` | Processing status / failure details |
| GET | `/api/document-records/{documentRecordId}` | Full structured record |
| GET | `/api/document-records/{documentRecordId}/annotated-pdf` | Original PDF with AI-extracted fields circled |
| PATCH | `/api/document-records/{documentRecordId}/fields/{fieldCode}` | Correct one field |
| POST | `/api/document-records/{documentRecordId}/fields/{fieldCode}/revalidate` | Revalidate one field |
| POST | `/api/document-records/{documentRecordId}/approve` | Approve the record |
| POST | `/api/document-records/{documentRecordId}/reject` | Reject the record |
| POST | `/api/document-records/{documentRecordId}/reprocess` | Start a new job for the same document |

New document records are created with `review.status = IN_REVIEW`. Approve and
Reject are the only review transitions; records remain in review until one of
those actions is taken. Legacy `PENDING` records are reported as `IN_REVIEW` by
the APIs. There is no `start-review` endpoint.

`/api/document-processing/upload` accepts `file`, `documentMasterId` and optional
`entityName` (reuses an entity with that name or creates a patient entity). The
UI dropdown also sends `entityType`/`entityId` so an exact database entity is
linked even when names repeat. The original file is saved to the GridFS bucket
`document_files` (configurable with `GRIDFS_BUCKET_NAME`); `documentFile.fileUrl`
uses `gridfs://<bucket>/<fileId>` and `documentFile.gridfsId` holds the same id.
A `document_raw_extractions` record is created in `UPLOADED` before the
background task runs. Reprocessing reuses the stored raw text, creates a new
raw extraction with `previousDocumentRecordId`, and creates a new
`document_records` document linked by `rawExtractionId`. Upload and reprocessing
work runs in a threadpool via synchronous background callables, so status,
entity and master endpoints continue responding while AI extraction is in progress.

`GET /api/document-records/{id}/annotated-pdf` returns an inline PDF copy (never
modifying the stored original) with a rounded red circle around the first
occurrence of each field's effective result value inside the report's Result
column. Investigation names and normal reference ranges are deliberately
excluded. Generated PDFs are cached in the same GridFS bucket and rebuilt when
the source file or extracted fields change; `X-Annotated-Fields` and
`X-Annotation-Marks` headers report the counts. DOCX records return 400 (there
is no inline PDF to mark).

Existing `local://uploads/...` records still work through a read-only fallback.
Run `python scripts/migrate_uploads_to_gridfs.py` once to copy them into GridFS and
update the metadata; add `--delete-local` to remove the migrated local files
after verification.

Organization scoping uses `DEFAULT_ORGANIZATION_ID`; send `X-Organization-Id`
and `X-User-Id` headers to act as another organization/reviewer. There is no
authentication layer yet, so these headers are not trusted in production.

### AI field extraction (Azure OpenAI)

Upload and reprocess also run an AI pass over the **verbatim stored raw text**,
constrained to the field codes of the active document master. The seeded Blood
Report master includes all 39 investigations from `Blood Reports (1)_edited.pdf`
(HbA1c, CBC, thyroid, vitamin B12, glucose, lipid, vitamin D, LFT, calcium and
renal profiles). An investigation must exist as a master field for the AI to return it.

1. The master's `fieldCode`, `fieldName`, `recognizedNames`, unit and datatype
   are sent as a JSON schema; the model may only return those field codes. Master
   fields are definition-only: they carry no validation rules and no reference
   intervals. The AI finds each interval from the uploaded report's context and
   layout.
2. LLM values replace deterministic matches with the same `fieldCode`. By
   default (`AI_FIELD_EXTRACTION_REQUIRED=true`) deterministic matching is
   skipped entirely, so a record only contains values the AI actually stated.
3. Each stored field carries `extractionSource` with `method`, `sourceText` and
   the 1-based `pageNumber` located from the extracted page text, plus a
   datatype-only `aiValidationResult` (`VALID` or `INVALID`) and, when available,
   `confidenceScore`. There is no separate `aiFieldExtraction` summary block;
   provenance lives only on each field.
   To stay compatible with the
   collection validator — which only allows `OCR_AI`, `TEXT_AI`, `MANUAL` and
   `API` for `extractionSource.method` — LLM-sourced fields use `method: "API"`
   plus `provider: "AZURE_OPENAI"` and `model`; the UI displays these as `LLM`.
   Heuristic fields keep `method: "TEXT_AI"`.
4. For every investigation the AI also reads the report's own **Normal Reference
   Range** / Biological Reference Interval and returns it with the field. The
   backend stores it on `document_records.extractedFields[].referenceInterval`
   as one verbatim string, e.g.
   `"Desirable Level: <200 mg/dL; Borderline: 200 - 239 mg/dL"`. Labels,
   comparison operators, values and units are preserved; nothing is converted to
   numeric `min`/`max` fields. The master definition stays generic and contains
   no interval data. This is reference-only metadata and is never applied to the
   value or to `aiValidationResult`.
5. `GET /api/document-records/{id}` also returns `rawText` from the linked raw
   extraction, used by the frontend's side-by-side review panel.

Configure it in `.env` (never in `.env.example`):

```text
AZURE_OPENAI_KEY=replace-with-your-azure-openai-key
AZURE_OPENAI_ENDPOINT=https://your-resource.cognitiveservices.azure.com
AZURE_OPENAI_DEPLOYMENT=gpt-oss-120b
AZURE_OPENAI_API_VERSION=2024-10-21
# Required by default — failures fail the job instead of using heuristics.
AI_FIELD_EXTRACTION_REQUIRED=true
AI_FIELD_EXTRACTION_ENABLED=true
AI_FIELD_EXTRACTION_TIMEOUT_SECONDS=90
AI_FIELD_EXTRACTION_MAX_CHARS=20000
AI_FIELD_EXTRACTION_MAX_OUTPUT_TOKENS=8000
```

Extraction is **fail-loud** when `AI_FIELD_EXTRACTION_REQUIRED=true` (the default):
missing configuration, an API error, a timeout, an empty master, an unparseable
response or zero returned values all fail the job with `AI_EXTRACTION_FAILED`
and the real error text in `failureDetails.errorMessage`. No deterministic
fields are stored in that case. Set `AI_FIELD_EXTRACTION_REQUIRED=false` to
restore the old fail-safe heuristic fallback.

`gpt-oss-120b` is a Responses API model, so the extractor tries
`client.responses.create` against the deployment URL first, then the Foundry
`/openai/v1` base URL, and finally classic Chat Completions for other
deployments. The parser accepts fenced JSON, reasoning-model wrappers and
several field-array shapes. The `/api/v1` extract endpoints are unchanged and
remain deterministic text extraction only.

Records created before the master contained every investigation (or before the
"extract every matching investigation" prompt update) can be upgraded in place:

```powershell
cd backend
python -B scripts/repair_blood_report_records.py
```

Pass one or more record IDs to repair only those records. The script reuses the
stored report text, re-parses the source PDF for page numbers, calls the AI pass
once per distinct report text, and replaces `extractedFields` without changing
review state or corrections.

Both `/api/v1/extract` upload endpoints also accept optional form fields `organizationId`,
`documentMasterId`, `entityType`, `entityId` and `createdBy`; omitted values use
the defaults in `.env`. Every upload creates a `document_raw_extractions`
record in MongoDB, which is updated through its `processingStatus` and stores
the raw extracted text verbatim. The response includes `rawExtractionId`.

### curl example

```powershell
curl -X POST "http://localhost:8000/api/v1/extract" `
  -F "file=@..\Blood_Report_dataModel.pdf"
```

### Response shape (abridged)

```json
{
  "filename": "report.pdf",
  "fileType": "pdf",
  "pageCount": 25,
  "rawText": "...every character extracted...",
  "lines": ["Patient Name: SRK", "Haemoglobin 14.5 g/dL 13-17 g/dL", "..."],
  "labReport": {
    "documentType": "LAB_REPORT",
    "reportDetails": { "patientName": "SRK", "age": 59, "gender": "MALE" },
    "reportSections": [{
      "sectionName": "Haematology",
      "profileName": "Complete Blood Count",
      "specimen": "Whole Blood",
      "investigations": [{
        "investigationName": "Haemoglobin",
        "result": { "value": 14.5, "unit": "g/dL", "displayValue": "14.5 g/dL" },
        "biologicalReferenceInterval": {
          "type": "RANGE", "unit": "g/dL",
          "ranges": [{ "min": 13, "max": 17, "minInclusive": true, "maxInclusive": true }],
          "displayText": "13-17 g/dL"
        }
      }]
    }],
    "interpretation": null,
    "labAddress": "123 Medical Street, Chennai"
  },
  "warnings": []
}
```

## Notes

- `/api/v1/extract` streams uploads to a temporary file and deletes it after parsing. `/api/document-processing/upload` stores the binary in GridFS so reprocessing and annotated PDFs can reuse it. MongoDB stores metadata (`documentFile.fileUrl`, `documentFile.gridfsId`) plus the verbatim extracted text and lifecycle status in `profserv.document_raw_extractions`; `document_records.rawExtractionId` points to that raw extraction. `UPLOAD_DIR` is only a compatibility fallback for unmigrated legacy records.
- PDF text extraction uses PyMuPDF first, with pdfplumber/pypdf fallbacks. DOCX uses python-docx.
  Each `ExtractionResult.pages[]` entry also reports `hasTextLayer`, `ocrUsed` and an
  `images[]` inventory (`xref`, `width`, `height`, `bbox`) from PyMuPDF, with a
  top-level `imageCount`. `/api/v1/extract/inspect` exposes this without persisting
  anything or running lab-report mapping (`labReport` is `null`), which is useful for
  checking how a PDF's text layer and embedded images behave.
- Text extraction and structuring are deterministic regex/heuristic based and work offline.
  The required Azure OpenAI pass supplies *master-aligned field values* on document
  upload/reprocess; it never changes the `/api/v1` response contract. Deterministic
  field matching is only used when `AI_FIELD_EXTRACTION_REQUIRED=false`.
- Reference intervals support `RANGE` (`13-17`), `THRESHOLDS` (`Deficient: <10; ...`) and
  `MULTIPLE` (`2.0-7.5 X 10³/uL (40-80%)`) exactly as described in the data model.
  They are descriptive only: `aiValidationResult` checks datatype matching and
  never marks an out-of-range RBC/WBC result as `INVALID`. Transactional records
  additionally carry the per-investigation interval extracted by the AI at
  `document_records.extractedFields[].referenceInterval` (one verbatim string,
  never numeric `min`/`max`). Master definitions contain no interval data;
  the lab-specific text comes from the uploaded report.
- Scanned PDFs have no text layer. Install Poppler + Tesseract, uncomment the optional requirements,
  and set `OCR_ENABLED=true` (and optionally `TESSERACT_CMD`) in `.env`.
- Old `.doc` files are not supported; save them as `.docx` first.
