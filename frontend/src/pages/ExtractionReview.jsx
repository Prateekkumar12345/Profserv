import { useEffect, useRef, useState } from 'react'
import {
  approveDocument,
  correctField,
  getAnnotatedPdf,
  getJobStatus,
  getRecord,
  listAllEntities,
  listMasters,
  rejectDocument,
  reprocessDocument,
  revalidateField,
  setRequestContext,
  uploadDocument,
} from '../api/documentManagement'
import Spinner from '../components/Spinner'
import ReviewMetrics from '../components/ReviewMetrics'
import RecognizedNames from '../components/RecognizedNames'
import { copyText, downloadFile } from '../utils/format'
import { parseInput, stringify } from '../utils/value'

const TERMINAL = new Set(['COMPLETED', 'PARTIALLY_COMPLETED', 'FAILED'])
const ENTITY_GROUPS = [
  { type: 'PATIENT', label: 'Patients' },
  { type: 'USER', label: 'Users' },
  { type: 'EMPLOYEE', label: 'Employees' },
  { type: 'STUDENT', label: 'Students' },
  { type: 'CLIENT', label: 'Clients' },
  { type: 'ORGANIZATION', label: 'Organizations' },
]
const NEW_ENTITY = '__new__'

export default function ExtractionReview({ context }) {
  useEffect(() => {
    setRequestContext(context)
  }, [context])

  const [masters, setMasters] = useState([])
  const [file, setFile] = useState(null)
  const [masterId, setMasterId] = useState('')
  const [entityName, setEntityName] = useState('')
  const [entities, setEntities] = useState([])
  const [entitiesLoading, setEntitiesLoading] = useState(true)
  const [entityChoice, setEntityChoice] = useState('')
  const [entityLoadError, setEntityLoadError] = useState('')
  const [phase, setPhase] = useState('idle') // idle | uploading | processing | ready | error
  const [progress, setProgress] = useState(0)
  const [job, setJob] = useState(null)
  const [record, setRecord] = useState(null)
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState(null)
  const [leftTab, setLeftTab] = useState('document')
  const [drafts, setDrafts] = useState({})
  const [comments, setComments] = useState({})
  const [busy, setBusy] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [copied, setCopied] = useState(false)
  const [markedFields, setMarkedFields] = useState(0)
  const [annotationMarks, setAnnotationMarks] = useState(0)
  const pollRef = useRef(null)
  const previewRef = useRef(null)
  const missingRecordPollsRef = useRef(0)

  useEffect(() => {
    listMasters()
      .then((response) => {
        const items = response?.data || []
        setMasters(items)
        setMasterId(items[0]?.documentMasterId || '')
      })
      .catch((err) => setError(err.message || 'Could not load document masters.'))
  }, [])

  useEffect(() => {
    listAllEntities()
      .then((response) => setEntities(response?.data || []))
      .catch((err) => setEntityLoadError(err.message || 'Could not load entities.'))
      .finally(() => setEntitiesLoading(false))
  }, [])

  useEffect(
    () => () => {
      if (pollRef.current) window.clearInterval(pollRef.current)
      if (previewRef.current) URL.revokeObjectURL(previewRef.current)
    },
    [],
  )

  const stopPolling = () => {
    if (pollRef.current) {
      window.clearInterval(pollRef.current)
      pollRef.current = null
    }
  }

  const reset = () => {
    stopPolling()
    if (previewRef.current) {
      URL.revokeObjectURL(previewRef.current)
      previewRef.current = null
    }
    setFile(null)
    setJob(null)
    setRecord(null)
    setError(null)
    setNotice(null)
    setProgress(0)
    setPhase('idle')
    setLeftTab('document')
    setDrafts({})
    setComments({})
    setMarkedFields(0)
    setAnnotationMarks(0)
    missingRecordPollsRef.current = 0
    setEntityName('')
    setEntityChoice('')
  }

  const loadRecord = async (id) => {
    const response = await getRecord(id)
    const data = response?.data
    if (!data) throw new Error('The processed record could not be loaded.')
    setRecord(data)
    setDrafts(
      Object.fromEntries(
        (data.extractedFields || []).map((field) => [
          field.fieldCode,
          stringify(
            field.correction?.correctedValue ?? field.convertedValue ?? field.extractedValue,
          ),
        ]),
      ),
    )
    setComments({})
    setMarkedFields(0)
    setAnnotationMarks(0)

    // Replace the local upload preview with a PDF that circles AI field values.
    if (previewRef.current) {
      URL.revokeObjectURL(previewRef.current)
      previewRef.current = null
    }
    if (/\.pdf$/i.test(data?.documentFile?.fileName || '')) {
      try {
        const annotation = await getAnnotatedPdf(id)
        previewRef.current = annotation.url
        setMarkedFields(annotation.markedFields)
        setAnnotationMarks(annotation.marks)
      } catch {
        // Raw text remains available if the annotation cannot be generated.
      }
    }

    setPhase('ready')
    return data
  }

  const watchJob = (id) => {
    stopPolling()
    missingRecordPollsRef.current = 0
    const tick = async () => {
      try {
        const response = await getJobStatus(id)
        const data = response?.data
        setJob(data)
        if (!TERMINAL.has(data?.status)) return

        // A job can briefly report COMPLETED before the document record is
        // visible on a slow machine. Keep polling until the record appears;
        // only a real FAILED status (or a long grace period) is an error.
        if (!data.documentRecordId) {
          if (data.status === 'FAILED') {
            stopPolling()
            setPhase('error')
            setError(data.failureDetails?.errorMessage || 'Processing failed.')
            return
          }
          missingRecordPollsRef.current += 1
          if (missingRecordPollsRef.current > 10) {
            stopPolling()
            setPhase('error')
            setError('Processing finished but no document record was found. Try again.')
          }
          return
        }

        stopPolling()
        const name = file?.name || ''
        const pdf = file?.type === 'application/pdf' || /\.pdf$/i.test(name)
        setLeftTab(pdf ? 'document' : 'raw')
        await loadRecord(data.documentRecordId)
      } catch (err) {
        stopPolling()
        setPhase('error')
        setError(err.message || 'Could not check the job status.')
      }
    }
    tick()
    pollRef.current = window.setInterval(tick, 1500)
  }

  const handleUpload = async () => {
    if (!file || !masterId) return
    const selectedEntity =
      entityChoice === NEW_ENTITY
        ? null
        : entities.find((item) => item.entityId === entityChoice) || null
    setError(null)
    setNotice(null)
    setProgress(0)
    setMarkedFields(0)
    setAnnotationMarks(0)
    setPhase('uploading')

    if (previewRef.current) URL.revokeObjectURL(previewRef.current)
    previewRef.current = URL.createObjectURL(file)

    try {
      const response = await uploadDocument(
        {
          file,
          documentMasterId: masterId,
          entityName: entityName || undefined,
          entityType: selectedEntity?.entityType,
          entityId: selectedEntity?.entityId,
        },
        setProgress,
      )
      const id = response?.data?.processingJobId
      if (!id) throw new Error('The upload did not return a job ID.')
      setPhase('processing')
      watchJob(id)
    } catch (err) {
      setPhase('error')
      setError(err.message || 'The upload failed.')
    }
  }

  const handleReprocess = async () => {
    if (!record) return
    setError(null)
    setNotice(null)
    setBusy(true)
    try {
      const response = await reprocessDocument(record.documentRecordId)
      const id = response?.data?.processingJobId
      if (!id) throw new Error('Reprocessing did not return a job ID.')
      setRecord(null)
      setJob(null)
      setPhase('processing')
      watchJob(id)
    } catch (err) {
      setError(err.message || 'Could not start reprocessing.')
    } finally {
      setBusy(false)
    }
  }

  const runFieldAction = async (factory, message) => {
    if (!record) return
    setBusy(true)
    setError(null)
    try {
      await factory()
      await loadRecord(record.documentRecordId)
      setNotice(message)
    } catch (err) {
      setError(err.message || 'The action failed.')
    } finally {
      setBusy(false)
    }
  }

  const rawText = record?.rawText || ''
  const handleCopy = async () => {
    setCopied(await copyText(rawText))
    window.setTimeout(() => setCopied(false), 2000)
  }

  const busyPhase = phase === 'uploading' || phase === 'processing'
  const stageIndex =
    phase === 'processing' ? 1 : phase === 'ready' ? 2 : 0
  const sourceName = file?.name || record?.documentFile?.fileName || ''
  const isPdf = file?.type === 'application/pdf' || /\.pdf$/i.test(sourceName)
  const fields = record?.extractedFields || []
  const aiFieldCount = fields.filter(
    (field) => field.extractionSource?.provider === 'AZURE_OPENAI',
  ).length
  const ai = fields.length ? { extractedFieldCount: aiFieldCount || fields.length } : null
  const fieldProgress = job?.fieldProgress
  const completedFields = fieldProgress?.completedFields || []
  const fieldProgressPercent = fieldProgress?.totalFields
    ? Math.min(100, Math.round((completedFields.length / fieldProgress.totalFields) * 100))
    : 0

  return (
    <div className="review-flow">
      {phase === 'ready' ? (
        <>
          <section className="card review-toolbar">
            <div className="doc-identity">
              <span className="doc-identity__icon">{isPdf ? 'PDF' : 'DOC'}</span>
              <div className="doc-identity__copy">
                <span className="panel-kicker">ACTIVE DOCUMENT</span>
                <strong>
                  {file?.name || record?.documentFile?.fileName || 'Processed document'}
                </strong>
              </div>
            </div>
            <div className="action-row">
              <button type="button" className="button button--small button--ghost" onClick={reset}>
                Upload another
              </button>
              <button
                type="button"
                className="button button--small"
                disabled={busy}
                onClick={handleReprocess}
              >
                {busy ? <><Spinner small /> Working…</> : 'Reprocess with AI'}
              </button>
            </div>
          </section>
          <ReviewMetrics fields={fields} markedFields={markedFields} />
        </>
      ) : (
        <section className="card upload-card">
          <div className="panel-heading">
            <div className="panel-heading__icon">01</div>
            <div className="panel-heading__copy">
              <span className="panel-kicker">NEW EXTRACTION</span>
              <h2>Upload a document</h2>
              <p>
                Upload once. You’ll land directly in a side-by-side review of the source and the
                AI-extracted fields.
              </p>
            </div>
            {busyPhase && <Spinner small />}
          </div>

          <div className="stage-timeline" aria-label="Extraction stages">
            {['Upload file', 'AI extraction', 'Review & approve'].map((label, index) => (
              <span
                key={label}
                className={`stage-timeline__step${
                  index === stageIndex ? ' is-active' : ''
                }${index < stageIndex ? ' is-done' : ''}`}
              >
                <span className="stage-timeline__dot">{index < stageIndex ? '✓' : index + 1}</span>
                {label}
              </span>
            ))}
          </div>

          <div className="form-grid">
            <label className="field">
              <span>File (.pdf or .docx)</span>
              <div
                className={`dropzone${dragging ? ' dropzone--active' : ''}`}
                onDragOver={(event) => {
                  event.preventDefault()
                  setDragging(true)
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(event) => {
                  event.preventDefault()
                  setDragging(false)
                  const dropped = event.dataTransfer.files?.[0]
                  if (dropped) setFile(dropped)
                }}
              >
                <div className="dropzone__visual">
                  <span className="dropzone__icon">{file ? '✓' : '⇪'}</span>
                  <span className="dropzone__title">
                    {file ? 'Document ready' : 'Drop your document here'}
                  </span>
                  <span className="dropzone__hint">
                    {file
                      ? `${file.name} · ${(file.size / 1024).toFixed(0)} KB`
                      : 'PDF or DOCX · click to browse'}
                  </span>
                </div>
                <input
                  className="dropzone__input"
                  type="file"
                  accept=".pdf,.docx"
                  disabled={busyPhase}
                  onChange={(event) => setFile(event.target.files?.[0] || null)}
                />
              </div>
            </label>
            <label className="field">
              <span>Document master *</span>
              <select
                className="select"
                value={masterId}
                disabled={busyPhase}
                onChange={(event) => setMasterId(event.target.value)}
              >
                <option value="">Select a master…</option>
                {masters.map((master) => (
                  <option key={master.documentMasterId} value={master.documentMasterId}>
                    {master.documentName} ({master.documentType})
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Entity name (optional)</span>
              <select
                className="select"
                value={entityChoice}
                disabled={busyPhase}
                onChange={(event) => {
                  const value = event.target.value
                  setEntityChoice(value)
                  const selected = entities.find((item) => item.entityId === value)
                  setEntityName(selected?.entityName || '')
                }}
              >
                <option value="">No entity</option>
                {entitiesLoading && <option disabled>Loading entities…</option>}
                {ENTITY_GROUPS.map((group) => {
                  const items = entities.filter((item) => item.entityType === group.type)
                  if (!items.length) return null
                  return (
                    <optgroup key={group.type} label={group.label}>
                      {items.map((item) => (
                        <option key={item.entityId} value={item.entityId}>
                          {item.entityName}
                        </option>
                      ))}
                    </optgroup>
                  )
                })}
                <option value={NEW_ENTITY}>Enter a new entity name…</option>
              </select>
              {entityLoadError && (
                <span className="dropzone__hint">Could not load entities: {entityLoadError}</span>
              )}
            </label>
            {entityChoice === NEW_ENTITY && (
              <label className="field">
                <span>New entity name</span>
                <input
                  className="input"
                  value={entityName}
                  disabled={busyPhase}
                  placeholder="e.g. SRK — a patient entity is created"
                  onChange={(event) => setEntityName(event.target.value)}
                />
              </label>
            )}
          </div>

          {phase === 'uploading' && (
            <div className="progress">
              <div className="progress__bar" style={{ width: `${progress}%` }} />
              <span className="progress__label">Uploading… {progress}%</span>
            </div>
          )}

          {phase === 'processing' && (
            <div className="processing-status">
              <p className="muted">
                Processing status:{' '}
                <span className={`status-chip status-chip--${String(job?.status || 'uploaded').toLowerCase()}`}>
                  {job?.status || 'UPLOADED'}
                </span>
              </p>
              {fieldProgress?.currentField && (
                <div className="callout callout--ai">
                  <div className="field-progress__head">
                    <span className="panel-kicker">AI EXTRACTING FIELD</span>
                    <strong>{fieldProgress.currentField.fieldName}</strong>
                    <code>{fieldProgress.currentField.fieldCode}</code>
                  </div>
                  <div className="progress">
                    <div className="progress__bar" style={{ width: `${fieldProgressPercent}%` }} />
                    <span className="progress__label">
                      {completedFields.length} of {fieldProgress.totalFields} fields reported so far
                    </span>
                  </div>
                  {completedFields.length > 0 && (
                    <div className="field-progress__done">
                      {completedFields.slice(-6).map((field) => (
                        <span className="badge badge--soft" key={field.fieldCode}>
                          {field.fieldCode}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              )}
              {fieldProgress && !fieldProgress.currentField && (
                <div className="callout callout--ai">
                  <strong>Finalizing extracted fields…</strong>
                </div>
              )}
            </div>
          )}

          {error && (
            <div className="callout callout--warning">
              <strong>{job?.failureDetails?.errorCode || 'Could not complete'}</strong>
              <p>{error}</p>
              <div className="action-row">
                <button type="button" className="button button--small button--ghost" onClick={reset}>
                  Try again
                </button>
              </div>
            </div>
          )}

          <div className="form-footer">
            <div className="form-footer__note">
              <span className="form-footer__icon">✦</span>
              <span>
                AI extraction is mandatory. If the extractor fails, the upload fails loudly instead
                of falling back to deterministic values.
              </span>
            </div>
            <div className="action-row">
              <button
                type="button"
                className="button button--primary button--lg"
                disabled={
                  !file ||
                  !masterId ||
                  busyPhase ||
                  (entityChoice === NEW_ENTITY && !entityName.trim())
                }
                onClick={handleUpload}
              >
                {busyPhase ? <><Spinner small /> Processing…</> : 'Upload & extract fields'}
              </button>
            </div>
          </div>
        </section>
      )}

      {phase === 'ready' && record && (
        <section className="card split-card">
          <div className="split-card__header">
            <div className="split-title">
              <span className="panel-kicker">SIDE-BY-SIDE REVIEW</span>
              <h2>{record.documentName || 'Extracted document'}</h2>
              <p className="muted">
                Source evidence on the left · master-aligned fields and decisions on the right
              </p>
            </div>
            <div className="split-header__meta">
              <span className="split-header__label">Review decision</span>
              <span
                className={`status-chip status-chip--${String(record.review?.status || '').toLowerCase()}`}
              >
                {record.review?.status || 'UNKNOWN'}
              </span>
            </div>
          </div>

          {notice && <div className="callout callout--success split-card__notice">{notice}</div>}
          {error && <div className="callout callout--warning split-card__notice">{error}</div>}

          <div className="split-view">
            <div className="split-pane split-pane--document">
              <div className="split-pane__head">
                <div className="pane-heading">
                  <span className="pane-index">01</span>
                  <div>
                    <strong>Source evidence</strong>
                    <span>Cross-check the AI values</span>
                  </div>
                </div>
                <div className="split-pane__controls">
                  <div className="segmented">
                    {isPdf && previewRef.current && (
                      <button
                        type="button"
                        className={leftTab === 'document' ? 'is-active' : ''}
                        onClick={() => setLeftTab('document')}
                      >
                        Document
                      </button>
                    )}
                    <button
                      type="button"
                      className={leftTab === 'raw' ? 'is-active' : ''}
                      onClick={() => setLeftTab('raw')}
                    >
                      Raw text
                    </button>
                  </div>
                  <span className="raw-line">{sourceName}</span>
                  {markedFields > 0 && previewRef.current && (
                    <span
                      className="source-chip source-chip--llm"
                      title="AI-extracted values are circled in the PDF"
                    >
                      AI-circled
                    </span>
                  )}
                </div>
              </div>

              <div className="split-pane__body">
                {leftTab === 'document' && isPdf && previewRef.current ? (
                  <iframe
                    className="pdf-frame"
                    src={previewRef.current}
                    title="Original document"
                  />
                ) : (
                  <>
                    <div className="raw-panel-toolbar">
                      <button
                        type="button"
                        className="button button--small"
                        disabled={!rawText}
                        onClick={handleCopy}
                      >
                        {copied ? 'Copied ✓' : 'Copy text'}
                      </button>
                      <button
                        type="button"
                        className="button button--small button--ghost"
                        disabled={!rawText}
                        onClick={() =>
                          downloadFile(
                            `${sourceName.replace(/\.[^.]+$/, '') || 'document'}.txt`,
                            rawText,
                            'text/plain',
                          )
                        }
                      >
                        Download .txt
                      </button>
                      <span className="toolbar__info">
                        {rawText.length.toLocaleString()} characters
                      </span>
                    </div>
                    <pre className="raw-text raw-text--review">
                      {rawText || 'No raw text was stored for this record.'}
                    </pre>
                  </>
                )}
              </div>
            </div>

            <div className="split-pane split-pane--fields">
              <div className="split-pane__head">
                <div className="pane-heading">
                  <span className="pane-index pane-index--accent">02</span>
                  <div>
                    <strong>Extracted fields</strong>
                    <span>{fields.length} master-aligned values</span>
                  </div>
                </div>
                <div className="action-row review-decisions">
                  <span className="decision-label">Decision</span>
                  <button
                    type="button"
                    className="button button--small"
                    disabled={busy}
                    onClick={() => runFieldAction(() => approveDocument(record.documentRecordId), 'Document approved.')}
                  >
                    Approve
                  </button>
                  <button
                    type="button"
                    className="button button--small button--danger"
                    disabled={busy}
                    onClick={() => runFieldAction(() => rejectDocument(record.documentRecordId), 'Document rejected.')}
                  >
                    Reject
                  </button>
                </div>
              </div>

              <div className="split-pane__body">
                {ai && (
                  <div className="ai-summary">
                    <span className="ai-summary__icon">✦</span>
                    <div className="ai-summary__copy">
                      <strong>AI extracted fields</strong>
                      <span>
                        {ai.extractedFieldCount} values
                        {markedFields > 0
                          ? ` · ${markedFields} circled in PDF${
                              annotationMarks > markedFields
                                ? ` (${annotationMarks} marks)`
                                : ''
                            }`
                          : ''}
                      </span>
                    </div>
                  </div>
                )}

                {fields.length ? (
                  <div className="fields-list">
                    {fields.map((field) => {
                      const sourceInfo = field.extractionSource || {}
                      const isLlm = sourceInfo.provider === 'AZURE_OPENAI'
                      const sourceLabel = isLlm ? 'LLM' : sourceInfo.method
                      const effective =
                        field.correction?.correctedValue ??
                        field.convertedValue ??
                        field.extractedValue
                      const confidence =
                        field.confidenceScore == null
                          ? null
                          : Math.round(field.confidenceScore * 100)
                      const sourceText = sourceInfo.sourceText
                      return (
                        <article className="field-card" key={field.fieldCode}>
                          <div className="field-card__top">
                            <div className="field-card__title">
                              <strong>{field.fieldName || field.fieldCode}</strong>
                              <div className="raw-line">
                                <code>{field.fieldCode}</code> · {field.dataType}
                                {field.unit ? ` · ${field.unit}` : ''}
                              </div>
                            </div>
                            <div className="field-card__flags">
                              {sourceLabel && (
                                <span
                                  className={`source-chip source-chip--${(isLlm ? 'llm' : sourceLabel).toLowerCase()}`}
                                  title={sourceText || ''}
                                >
                                  {sourceLabel}
                                </span>
                              )}
                              {sourceInfo.pageNumber != null && (
                                <span className="source-chip source-chip--page" title="Page number">
                                  p.{sourceInfo.pageNumber}
                                </span>
                              )}
                              {confidence != null && (
                                <span className="confidence" title="AI confidence">
                                  <span>{confidence}%</span>
                                  <span className="confidence__track">
                                    <span style={{ width: `${confidence}%` }} />
                                  </span>
                                </span>
                              )}
                            </div>
                          </div>

                          <div className="field-card__value-block">
                            <span className="micro-label">Extracted value</span>
                            <div className="field-card__value">{stringify(effective) || '—'}</div>
                          </div>

                          {sourceText && (
                            <div className="field-card__evidence">
                              <span className="micro-label">Evidence from source</span>
                              <q>{sourceText}</q>
                            </div>
                          )}

                          <div className="field-card__status">
                            <span
                              className={`status-chip status-chip--${String(field.aiValidationResult?.status || '').toLowerCase()}`}
                            >
                              {field.aiValidationResult?.status || '—'}
                            </span>
                            {field.correction && (
                              <span className="field-card__corrected">Corrected</span>
                            )}
                            <span className="field-card__status-note">Datatype check only</span>
                          </div>

                          <div className="field-card__edit">
                            <span className="micro-label">Correction & reviewer note</span>
                            <div className="field-card__inputs">
                              <input
                                className="input input--compact"
                                aria-label={`Corrected value for ${field.fieldName || field.fieldCode}`}
                                value={drafts[field.fieldCode] ?? ''}
                                placeholder="Corrected value"
                                disabled={busy}
                                onChange={(event) =>
                                  setDrafts((current) => ({
                                    ...current,
                                    [field.fieldCode]: event.target.value,
                                  }))
                                }
                              />
                              <input
                                className="input input--compact"
                                aria-label={`Reviewer note for ${field.fieldName || field.fieldCode}`}
                                value={comments[field.fieldCode] ?? ''}
                                placeholder="Comment (optional)"
                                disabled={busy}
                                onChange={(event) =>
                                  setComments((current) => ({
                                    ...current,
                                    [field.fieldCode]: event.target.value,
                                  }))
                                }
                              />
                            </div>
                            <div className="field-card__buttons">
                              <button
                                type="button"
                                className="button button--small"
                                disabled={busy}
                                onClick={() =>
                                  runFieldAction(
                                    () =>
                                      correctField(
                                        record.documentRecordId,
                                        field.fieldCode,
                                        parseInput(drafts[field.fieldCode]),
                                        comments[field.fieldCode],
                                      ),
                                    `${field.fieldCode} saved.`,
                                  )
                                }
                              >
                                Save correction
                              </button>
                              <button
                                type="button"
                                className="button button--small button--ghost"
                                disabled={busy}
                                onClick={() =>
                                  runFieldAction(
                                    () => revalidateField(record.documentRecordId, field.fieldCode),
                                    `${field.fieldCode} revalidated.`,
                                  )
                                }
                              >
                                Revalidate
                              </button>
                              <RecognizedNames
                                fieldCode={field.fieldCode}
                                names={field.recognizedNames}
                              />
                            </div>
                          </div>
                        </article>
                      )
                    })}
                  </div>
                ) : (
                  <p className="empty-state">No fields were extracted for this master.</p>
                )}
              </div>
            </div>
          </div>
        </section>
      )}
    </div>
  )
}
