import { useRef, useState } from 'react'
import Spinner from './Spinner'
import { formatBytes } from '../utils/format'

const ACCEPTED = /\.(pdf|docx)$/i
const fileKey = (file) => `${file.name}-${file.size}-${file.lastModified}`

export default function FileUploader({ onExtract, onClear, status, progress, busy }) {
  const [files, setFiles] = useState([])
  const [dragging, setDragging] = useState(false)
  const [notice, setNotice] = useState('')
  const inputRef = useRef(null)

  const addFiles = (fileList) => {
    const incoming = Array.from(fileList || [])
    const accepted = incoming.filter((file) => ACCEPTED.test(file.name))
    const rejected = incoming.length - accepted.length

    setNotice(
      rejected > 0 ? `${rejected} file(s) skipped — only PDF and DOCX are supported.` : '',
    )

    setFiles((current) => {
      const map = new Map(current.map((file) => [fileKey(file), file]))
      accepted.forEach((file) => map.set(fileKey(file), file))
      return Array.from(map.values())
    })
  }

  const removeFile = (key) => setFiles((current) => current.filter((file) => fileKey(file) !== key))

  const handleDrop = (event) => {
    event.preventDefault()
    setDragging(false)
    if (!busy) addFiles(event.dataTransfer.files)
  }

  const handleSubmit = () => {
    if (!files.length || busy) return
    onExtract(files, { batch: files.length > 1 })
  }

  const clearAll = () => {
    setFiles([])
    setNotice('')
    onClear?.()
  }

  return (
    <section className="card uploader">
      <div className="card__header">
        <div>
          <h2>Upload blood report</h2>
          <p>Drop PDF or Word files here. Multiple files are supported.</p>
        </div>
        <span className="badge">PDF · DOCX</span>
      </div>

      <div
        className={`dropzone${dragging ? ' dropzone--active' : ''}${busy ? ' dropzone--busy' : ''}`}
        onDragOver={(event) => {
          event.preventDefault()
          if (!busy) setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
        onClick={() => !busy && inputRef.current?.click()}
        role="button"
        tabIndex={0}
        onKeyDown={(event) => {
          if ((event.key === 'Enter' || event.key === ' ') && !busy) inputRef.current?.click()
        }}
      >
        <div className="dropzone__icon">⇪</div>
        <p className="dropzone__title">Click to browse or drag and drop files</p>
        <p className="dropzone__hint">Maximum 25 MB per file (configurable on the backend)</p>
        <input
          ref={inputRef}
          type="file"
          accept=".pdf,.docx,.doc"
          multiple
          hidden
          onChange={(event) => {
            addFiles(event.target.files)
            event.target.value = ''
          }}
        />
      </div>

      {notice && <p className="notice">{notice}</p>}

      {files.length > 0 && (
        <ul className="file-list">
          {files.map((file) => {
            const key = fileKey(file)
            return (
              <li key={key} className="file-item">
                <span className="file-item__type">
                  {file.name.toLowerCase().endsWith('.pdf') ? 'PDF' : 'DOC'}
                </span>
                <span className="file-item__name" title={file.name}>{file.name}</span>
                <span className="file-item__size">{formatBytes(file.size)}</span>
                <button
                  type="button"
                  className="icon-button"
                  disabled={busy}
                  onClick={() => removeFile(key)}
                  aria-label={`Remove ${file.name}`}
                >
                  ×
                </button>
              </li>
            )
          })}
        </ul>
      )}

      {status === 'uploading' && (
        <div className="progress">
          <div className="progress__bar" style={{ width: `${progress}%` }} />
          <span className="progress__label">Uploading… {progress}%</span>
        </div>
      )}

      <div className="uploader__actions">
        <button type="button" className="button button--primary" onClick={handleSubmit} disabled={!files.length || busy}>
          {busy ? <><Spinner small /> Extracting…</> : `Extract ${files.length > 1 ? `${files.length} files` : 'file'}`}
        </button>
        <button type="button" className="button button--ghost" onClick={clearAll} disabled={!files.length || busy}>
          Clear
        </button>
      </div>
    </section>
  )
}
