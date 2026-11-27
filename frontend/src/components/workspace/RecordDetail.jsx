import { useEffect, useRef, useState } from 'react'
import {
  approveDocument,
  correctField,
  getAnnotatedPdf,
  getRecord,
  rejectDocument,
  revalidateField,
} from '../../api/documentManagement'
import { copyText, downloadFile, formatReferenceRange } from '../../utils/format'
import Spinner from '../Spinner'
import ReviewMetrics from '../ReviewMetrics'

function stringify(value) {
  if (value === null || value === undefined) return ''
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function parseInput(raw) {
  const trimmed = String(raw ?? '').trim()
  if (/^[{[]/.test(trimmed) && /[}\]]$/.test(trimmed)) {
    try {
      return JSON.parse(trimmed)
    } catch {
      // Let the backend validate malformed JSON as a plain string.
    }
  }
  return raw
}

export default function RecordDetail({ recordId, onBack }) {
  const [record, setRecord] = useState(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState(null)
  const [drafts, setDrafts] = useState({})
  const [comments, setComments] = useState({})
  const [leftTab, setLeftTab] = useState('raw')
  const [previewUrl, setPreviewUrl] = useState('')
  const [markedFields, setMarkedFields] = useState(0)
  const [annotationMarks, setAnnotationMarks] = useState(0)
  const [copied, setCopied] = useState(false)
  const previewRef = useRef(null)
  const mountedRef = useRef(true)

  const revokePreview = () => {
    if (previewRef.current) URL.revokeObjectURL(previewRef.current)
    previewRef.current = null
  }

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      revokePreview()
    }
  }, [])

  const loadRecord = async (id, { quiet = false } = {}) => {
    if (!quiet) setLoading(true)
    setError(null)

    try {
      const response = await getRecord(id)
      const data = response?.data
      if (!data) throw new Error('The document record could not be loaded.')
      if (!mountedRef.current) return data

      setRecord(data)
      setDrafts(
        Object.fromEntries(
          (data.extractedFields || []).map((field) => [
            field.fieldCode,
            stringify(
              field.correction?.correctedValue ??
                field.convertedValue ??
                field.extractedValue,
            ),
          ]),
        ),
      )
      setComments({})
      setLeftTab('raw')
      setCopied(false)

      revokePreview()
      setPreviewUrl('')
      setMarkedFields(0)
      setAnnotationMarks(0)

      // The PDF tab is a bonus; raw text stays visible by default so the full
      // extracted document is always available in the workspace.
      if (/\.pdf$/i.test(data.documentFile?.fileName || '')) {
        try {
          const annotation = await getAnnotatedPdf(id)
          if (!mountedRef.current) {
            URL.revokeObjectURL(annotation.url)
            return data
          }
          previewRef.current = annotation.url
          setPreviewUrl(annotation.url)
          setMarkedFields(annotation.markedFields)
          setAnnotationMarks(annotation.marks)
        } catch {
          // Keep the raw-text view if annotations cannot be generated.
        }
      }

      return data
    } catch (err) {
      if (mountedRef.current) setError(err.message || 'Could not load the record.')
      return null
    } finally {
      if (mountedRef.current && !quiet) setLoading(false)
    }
  }

  useEffect(() => {
    if (recordId) loadRecord(recordId)
  }, [recordId])

  const runAction = async (factory, message) => {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await factory()
      await loadRecord(recordId, { quiet: true })
      if (mountedRef.current) setNotice(message)
    } catch (err) {
      if (mountedRef.current) setError(err.message || 'The action failed.')
    } finally {
      if (mountedRef.current) setBusy(false)
    }
  }

  const rawText = record?.rawText || ''
  const sourceName = record?.documentFile?.fileName || ''
  const fields = record?.extractedFields || []
  const aiFieldCount = fields.filter(
    (field) => field.extractionSource?.provider === 'AZURE_OPENAI',
  ).length
  const referenceRangeCount = fields.filter((field) => field.referenceRange).length
  const ai = fields.length ? { extractedFieldCount: aiFieldCount || fields.length, referenceRangeCount } : null

  const handleCopy = async () => {
    setCopied(await copyText(rawText))
    window.setTimeout(() => {
      if (mountedRef.current) setCopied(false)
    }, 2000)
  }

  return (
    <div className="review-flow">
      <section className="card review-toolbar">
        <div className="doc-identity">
          <span className="doc-identity__icon">DOC</span>
          <div className="doc-identity__copy">
            <span className="panel-kicker">OPEN RECORD</span>
            <strong>{record?.documentName || 'Document record'}</strong>
          </div>
        </div>
        <div className="action-row">
          {record && (
            <span
              className={`status-chip status-chip--${String(record.review?.status || '').toLowerCase()}`}
            >
              {record.review?.status || 'UNKNOWN'}
            </span>
          )}
          <button type="button" className="button button--small button--ghost" onClick={onBack}>
            ← Back to entities
          </button>
        </div>
      </section>

      {record && <ReviewMetrics fields={fields} markedFields={markedFields} />}

      {notice && <div className="callout callout--success">{notice}</div>}
      {error && (
        <div className="callout callout--warning">
          <strong>Could not complete the request</strong>
          <p>{error}</p>
        </div>
      )}

      {loading && (
        <section className="card">
          <Spinner /> Loading record…
        </section>
      )}

      {!loading && !record && !error && (
        <section className="card">
          <p className="empty-state">This record is no longer available.</p>
        </section>
      )}

      {record && (
        <section className="card split-card">
          <div className="split-card__header">
            <div className="split-title">
              <span className="panel-kicker">HUMAN-IN-THE-LOOP REVIEW</span>
              <h2>Record review</h2>
              <p className="muted">
                Full raw text and source PDF alongside master-aligned AI fields and actions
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

          <div className="split-view">
            <div className="split-pane split-pane--document">
              <div className="split-pane__head">
                <div className="pane-heading">
                  <span className="pane-index">01</span>
                  <div>
                    <strong>Source evidence</strong>
                    <span>Raw text and circled PDF values</span>
                  </div>
                </div>
                <div className="split-pane__controls">
                  <div className="segmented">
                    <button
                      type="button"
                      className={leftTab === 'raw' ? 'is-active' : ''}
                      onClick={() => setLeftTab('raw')}
                    >
                      Raw text
                    </button>
                    {previewUrl && (
                      <button
                        type="button"
                        className={leftTab === 'document' ? 'is-active' : ''}
                        onClick={() => setLeftTab('document')}
                      >
                        Document
                      </button>
                    )}
                  </div>
                  {markedFields > 0 && (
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
                {leftTab === 'document' && previewUrl ? (
                  <iframe
                    className="pdf-frame"
                    src={previewUrl}
                    title="Annotated document"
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
                    onClick={() =>
                      runAction(
                        () => approveDocument(recordId),
                        'Document approved.',
                      )
                    }
                  >
                    Approve
                  </button>
                  <button
                    type="button"
                    className="button button--small button--danger"
                    disabled={busy}
                    onClick={() =>
                      runAction(
                        () => rejectDocument(recordId),
                        'Document rejected.',
                      )
                    }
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
                        {ai.referenceRangeCount > 0
                          ? ` · ${ai.referenceRangeCount} reference ranges`
                          : ''}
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

                          {field.referenceRange && (
                            <div
                              className="field-card__reference"
                              title={field.referenceRange.displayText || ''}
                            >
                              <span className="micro-label">Normal reference range</span>
                              <span className="field-card__reference-value">
                                {formatReferenceRange(field.referenceRange)}
                              </span>
                            </div>
                          )}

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
                                  runAction(
                                    () =>
                                      correctField(
                                        recordId,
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
                                  runAction(
                                    () => revalidateField(recordId, field.fieldCode),
                                    `${field.fieldCode} revalidated.`,
                                  )
                                }
                              >
                                Revalidate
                              </button>
                            </div>
                          </div>
                        </article>
                      )
                    })}
                  </div>
                ) : (
                  <p className="empty-state">No fields were extracted for this record.</p>
                )}
              </div>
            </div>
          </div>
        </section>
      )}
    </div>
  )
}
