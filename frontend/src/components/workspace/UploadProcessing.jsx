import { useEffect, useState } from 'react'
import { getJobStatus, listMasters, uploadDocument } from '../../api/documentManagement'
import { useAsync } from '../../hooks/useAsync'
import Spinner from '../Spinner'

const ENTITY_TYPES = ['PATIENT', 'USER', 'EMPLOYEE', 'STUDENT', 'CLIENT', 'ORGANIZATION']
const TERMINAL_STATUSES = ['COMPLETED', 'PARTIALLY_COMPLETED', 'FAILED']

export default function UploadProcessing({ jobId, onJobChange, onOpenRecord }) {
  const masters = useAsync()
  const upload = useAsync()
  const status = useAsync()

  const [file, setFile] = useState(null)
  const [documentMasterId, setDocumentMasterId] = useState('')
  const [entityType, setEntityType] = useState('')
  const [entityId, setEntityId] = useState('')
  const [progress, setProgress] = useState(0)
  const [autoPoll, setAutoPoll] = useState(true)

  useEffect(() => {
    masters.run(listMasters)
  }, [])

  useEffect(() => {
    const items = masters.data?.data || []
    if (items.length && !documentMasterId) {
      setDocumentMasterId(items[0].documentMasterId)
    }
  }, [masters.data])

  const job = status.data?.data
  const isTerminal = TERMINAL_STATUSES.includes(job?.status)

  useEffect(() => {
    if (!jobId || !autoPoll || isTerminal) return undefined
    const tick = () => status.run(() => getJobStatus(jobId))
    tick()
    const timer = window.setInterval(tick, 2000)
    return () => window.clearInterval(timer)
  }, [jobId, autoPoll, isTerminal])

  const handleSubmit = async () => {
    if (!file || !documentMasterId) return
    setProgress(0)
    const response = await upload.run(() =>
      uploadDocument(
        {
          file,
          documentMasterId,
          entityType: entityType || undefined,
          entityId: entityId || undefined,
        },
        setProgress,
      ),
    )
    const newJobId = response?.data?.processingJobId
    if (newJobId) {
      onJobChange(newJobId)
      setProgress(100)
    }
  }

  return (
    <div className="workspace-page">
      <div className="section-block">
        <h3>Upload a document</h3>
        <p className="muted">
          Starts an async job. The file is kept in <code>UPLOAD_DIR</code> so it can be reprocessed later.
        </p>
        <div className="form-grid">
          <label className="field">
            <span>File (.pdf or .docx)</span>
            <input
              className="input"
              type="file"
              accept=".pdf,.docx"
              onChange={(event) => setFile(event.target.files?.[0] || null)}
            />
          </label>
          <label className="field">
            <span>Document master *</span>
            <select
              className="select"
              value={documentMasterId}
              onChange={(event) => setDocumentMasterId(event.target.value)}
            >
              <option value="">Select a master…</option>
              {(masters.data?.data || []).map((item) => (
                <option key={item.documentMasterId} value={item.documentMasterId}>
                  {item.documentName} ({item.documentType})
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Entity type (optional)</span>
            <select
              className="select"
              value={entityType}
              onChange={(event) => {
                setEntityType(event.target.value)
                setEntityId('')
              }}
            >
              <option value="">None</option>
              {ENTITY_TYPES.map((type) => (
                <option key={type} value={type}>{type}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Entity ID (optional)</span>
            <input
              className="input"
              value={entityId}
              placeholder="Required when entity type is set"
              disabled={!entityType}
              onChange={(event) => setEntityId(event.target.value)}
            />
          </label>
        </div>

        {upload.loading && (
          <div className="progress">
            <div className="progress__bar" style={{ width: `${progress}%` }} />
            <span className="progress__label">Uploading… {progress}%</span>
          </div>
        )}

        <div className="action-row">
          <button
            type="button"
            className="button button--primary"
            disabled={!file || !documentMasterId || upload.loading}
            onClick={handleSubmit}
          >
            {upload.loading ? <><Spinner small /> Uploading…</> : 'Upload & process'}
          </button>
        </div>

        {upload.error && <p className="notice">Upload failed: {upload.error}</p>}

        {upload.data?.message && (
          <div className="callout callout--success">
            <strong>{upload.data.message}</strong>
            {upload.data.data?.processingJobId && (
              <p>
                Job ID: <code>{upload.data.data.processingJobId}</code>
              </p>
            )}
          </div>
        )}
      </div>

      <div className="section-block nested-panel">
        <div className="section-heading">
          <h3>Processing job</h3>
          {status.loading && <Spinner small />}
        </div>
        <div className="controls">
          <label className="field field--inline">
            <span>Job ID</span>
            <input
              className="input input--wide"
              value={jobId}
              placeholder="Paste a processingJobId"
              onChange={(event) => onJobChange(event.target.value)}
            />
          </label>
          <button
            type="button"
            className="button button--small button--ghost"
            disabled={!jobId}
            onClick={() => status.run(() => getJobStatus(jobId))}
          >
            Refresh
          </button>
          <label className="checkbox">
            <input
              type="checkbox"
              checked={autoPoll}
              onChange={(event) => setAutoPoll(event.target.checked)}
            />
            Auto-refresh every 2s
          </label>
        </div>

        {status.error && <p className="notice">Could not load job: {status.error}</p>}

        {job ? (
          <>
            <div className="details-grid compact">
              <div className="detail-field">
                <span className="detail-field__label">Status</span>
                <span className="detail-field__value">
                  <span className={`status-chip status-chip--${job.status?.toLowerCase()}`}>{job.status}</span>
                </span>
              </div>
              <div className="detail-field">
                <span className="detail-field__label">Document record</span>
                <span className="detail-field__value">
                  {job.documentRecordId ? (
                    <button
                      type="button"
                      className="link-button"
                      onClick={() => onOpenRecord(job.documentRecordId)}
                    >
                      {job.documentRecordId}
                    </button>
                  ) : (
                    '—'
                  )}
                </span>
              </div>
              <div className="detail-field">
                <span className="detail-field__label">Previous record</span>
                <span className="detail-field__value">{job.previousDocumentRecordId || '—'}</span>
              </div>
            </div>
            {job.failureDetails && (
              <div className="callout callout--warning">
                <strong>{job.failureDetails.errorCode || 'FAILED'}</strong>
                <p>{job.failureDetails.errorMessage}</p>
              </div>
            )}
          </>
        ) : (
          !status.loading && <p className="empty-state">Enter a job ID or upload a file to see its status.</p>
        )}
      </div>
    </div>
  )
}
