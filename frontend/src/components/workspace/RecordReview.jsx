import { useEffect, useState } from 'react'
import {
  approveDocument,
  correctField,
  getRecord,
  reprocessDocument,
  revalidateField,
  rejectDocument,
} from '../../api/documentManagement'
import { useAsync } from '../../hooks/useAsync'
import Spinner from '../Spinner'

function inputValue(value) {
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
      // Treat malformed JSON as a plain string; backend validation will report it.
    }
  }
  return raw
}

export default function RecordReview({ recordId, onRecordIdChange, loadSignal, onOpenJob }) {
  const record = useAsync()
  const action = useAsync()
  const [drafts, setDrafts] = useState({})
  const [comments, setComments] = useState({})
  const [showJson, setShowJson] = useState(false)

  const load = () => {
    const id = recordId.trim()
    if (!id) return
    record.run(() => getRecord(id)).then((response) => {
      if (!response) return
      const nextDrafts = {}
      for (const field of response.data?.extractedFields || []) {
        nextDrafts[field.fieldCode] = inputValue(
          field.correction?.correctedValue ?? field.convertedValue ?? field.extractedValue,
        )
      }
      setDrafts(nextDrafts)
      setComments({})
    })
  }

  useEffect(() => {
    if (loadSignal > 0) load()
  }, [loadSignal])

  const runAction = async (factory, { reload = true } = {}) => {
    const response = await action.run(factory)
    if (response && reload) load()
    return response
  }

  const data = record.data?.data
  const fields = data?.extractedFields || []
  const review = data?.review || {}
  const busy = action.loading

  return (
    <div className="workspace-page">
      <div className="section-block">
        <h3>Load a document record</h3>
        <div className="controls">
          <label className="field field--inline">
            <span>Document record ID</span>
            <input
              className="input input--wide"
              value={recordId}
              placeholder="Paste a documentRecordId"
              onChange={(event) => onRecordIdChange(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') load()
              }}
            />
          </label>
          <button type="button" className="button button--small button--ghost" disabled={!recordId.trim() || record.loading} onClick={load}>
            {record.loading ? <><Spinner small /> Loading…</> : 'Load record'}
          </button>
        </div>
        {record.error && <p className="notice">Could not load record: {record.error}</p>}
      </div>

      {data && (
        <>
          <div className="section-block nested-panel">
            <div className="section-heading">
              <h3>{data.documentName || 'Document record'}</h3>
              <span className={`status-chip status-chip--${String(review.status || '').toLowerCase()}`}>
                {review.status || 'UNKNOWN'}
              </span>
            </div>
            <div className="details-grid compact">
              <div className="detail-field">
                <span className="detail-field__label">Record ID</span>
                <span className="detail-field__value"><code>{data.documentRecordId}</code></span>
              </div>
              <div className="detail-field">
                <span className="detail-field__label">Type</span>
                <span className="detail-field__value">{data.documentType || '—'}</span>
              </div>
              <div className="detail-field">
                <span className="detail-field__label">File</span>
                <span className="detail-field__value">{data.documentFile?.fileName || '—'}</span>
              </div>
              <div className="detail-field">
                <span className="detail-field__label">Raw extraction</span>
                <span className="detail-field__value"><code>{data.rawExtractionId || '—'}</code></span>
              </div>
              {review.reviewedBy && (
                <div className="detail-field">
                  <span className="detail-field__label">Reviewed by</span>
                  <span className="detail-field__value"><code>{review.reviewedBy}</code></span>
                </div>
              )}
            </div>

            {fields.length > 0 && (
              <div className="ai-summary">
                <span className="ai-summary__icon">✦</span>
                <div className="ai-summary__copy">
                  <strong>AI extracted fields</strong>
                  <span>
                    {fields.length} values
                    {fields.some((field) => field.referenceRange)
                      ? ` · ${fields.filter((field) => field.referenceRange).length} reference ranges`
                      : ''}
                  </span>
                </div>
              </div>
            )}

            <div className="action-row">
              <button type="button" className="button button--small" disabled={busy} onClick={() => runAction(() => approveDocument(recordId.trim()))}>
                Approve
              </button>
              <button type="button" className="button button--small button--danger" disabled={busy} onClick={() => runAction(() => rejectDocument(recordId.trim()))}>
                Reject
              </button>
              <button type="button" className="button button--small button--ghost" disabled={busy} onClick={async () => {
                const response = await runAction(() => reprocessDocument(recordId.trim()))
                if (response?.data?.processingJobId) onOpenJob(response.data.processingJobId)
              }}>
                Reprocess
              </button>
            </div>
          </div>

          <div className="section-block nested-panel">
            <div className="section-heading">
              <h3>Extracted fields ({fields.length})</h3>
              {busy && <Spinner small />}
            </div>

            {action.data?.message && (
              <div className="callout callout--success">
                <strong>{action.data.message}</strong>
                {action.data.data?.processingJobId && (
                  <p>New job: <code>{action.data.data.processingJobId}</code></p>
                )}
              </div>
            )}
            {action.error && <p className="notice">Action failed: {action.error}</p>}

            {fields.length ? (
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Field</th>
                      <th>Extracted</th>
                      <th>Converted</th>
                      <th>Validation</th>
                      <th>Correction</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {fields.map((field) => (
                      <tr key={field.fieldCode}>
                        <td>
                          <strong>{field.fieldName || field.fieldCode}</strong>
                          <div className="raw-line"><code>{field.fieldCode}</code> · {field.dataType}</div>
                          {(() => {
                            const sourceInfo = field.extractionSource || {}
                            const isLlm = sourceInfo.provider === 'AZURE_OPENAI'
                            const label = isLlm ? 'LLM' : sourceInfo.method
                            if (!label) return null
                            return (
                            <div className="raw-line">
                              <span
                                className={`source-chip source-chip--${(isLlm ? 'llm' : label).toLowerCase()}`}
                                title={sourceInfo.sourceText || ''}
                              >
                                {label}
                              </span>
                              {sourceInfo.pageNumber != null && (
                                <span className="source-chip source-chip--page" title="Page number">
                                  p.{sourceInfo.pageNumber}
                                </span>
                              )}
                              {field.confidenceScore != null &&
                                ` ${Math.round(field.confidenceScore * 100)}%`}
                            </div>
                            )
                          })()}
                        </td>
                        <td><code>{inputValue(field.extractedValue) || '—'}</code></td>
                        <td><code>{inputValue(field.convertedValue) || '—'}</code></td>
                        <td>
                          <span className={`status-chip status-chip--${String(field.aiValidationResult?.status || '').toLowerCase()}`}>
                            {field.aiValidationResult?.status || '—'}
                          </span>
                        </td>
                        <td>
                          <input
                            className="input input--compact"
                            value={drafts[field.fieldCode] ?? ''}
                            placeholder="Corrected value"
                            onChange={(event) => setDrafts((current) => ({ ...current, [field.fieldCode]: event.target.value }))}
                          />
                          {field.correction && (
                            <div className="raw-line">Saved: {inputValue(field.correction.correctedValue)}</div>
                          )}
                          <input
                            className="input input--compact"
                            value={comments[field.fieldCode] ?? ''}
                            placeholder="Comment (optional)"
                            onChange={(event) => setComments((current) => ({ ...current, [field.fieldCode]: event.target.value }))}
                          />
                        </td>
                        <td>
                          <div className="stacked-actions">
                            <button
                              type="button"
                              className="button button--small"
                              disabled={busy}
                              onClick={() => runAction(() =>
                                correctField(
                                  recordId.trim(),
                                  field.fieldCode,
                                  parseInput(drafts[field.fieldCode]),
                                  comments[field.fieldCode],
                                ),
                              )}
                            >
                              Correct
                            </button>
                            <button
                              type="button"
                              className="button button--small button--ghost"
                              disabled={busy}
                              onClick={() => runAction(() => revalidateField(recordId.trim(), field.fieldCode))}
                            >
                              Revalidate
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="empty-state">This record has no extracted fields.</p>
            )}
          </div>

          <div className="section-block nested-panel">
            <div className="toolbar">
              <button type="button" className="button button--small button--ghost" onClick={() => setShowJson((value) => !value)}>
                {showJson ? 'Hide JSON' : 'View raw JSON'}
              </button>
            </div>
            {showJson && <pre className="json-view">{JSON.stringify(data, null, 2)}</pre>}
          </div>
        </>
      )}

      {!data && !record.loading && (
        <p className="empty-state">Load a record to inspect fields, corrections and review actions.</p>
      )}
    </div>
  )
}
