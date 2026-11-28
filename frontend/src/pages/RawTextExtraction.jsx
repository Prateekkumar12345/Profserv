import { useState } from 'react'
import { inspectDocument } from '../api/inspection'
import { useAsync } from '../hooks/useAsync'
import { downloadFile, formatBytes } from '../utils/format'
import ErrorAlert from '../components/ErrorAlert'
import Spinner from '../components/Spinner'

export default function RawTextExtraction() {
  const inspection = useAsync()
  const [file, setFile] = useState(null)
  const [progress, setProgress] = useState(0)

  const result = inspection.data
  const pages = result?.pages || []
  const warnings = result?.warnings || []
  const imageCount = result?.imageCount ?? pages.reduce((sum, page) => sum + (page.images?.length || 0), 0)
  const textChars = pages.reduce((sum, page) => sum + String(page.text || '').length, 0)

  const handleFileChange = (event) => {
    setFile(event.target.files?.[0] || null)
    setProgress(0)
    inspection.setData(null)
    inspection.setError(null)
  }

  const handleInspect = () => {
    if (!file || inspection.loading) return
    inspection.run(() => inspectDocument(file, { onProgress: setProgress }))
  }

  const handleDownload = () => {
    if (!result) return
    const sections = [
      `File: ${result.filename}`,
      `Pages: ${result.pageCount ?? pages.length}`,
      `Embedded images: ${imageCount}`,
      `Text characters: ${textChars}`,
      '',
      ...pages.map(
        (page) =>
          `===== PAGE ${page.page} =====\n${page.text || '[No text extracted from this page.]'}\n`,
      ),
    ]
    const baseName = String(result.filename || 'document').replace(/\.[^.]+$/, '')
    downloadFile(`${baseName}_raw.txt`, sections.join('\n'), 'text/plain')
  }

  return (
    <div className="workspace-page">
      <div className="workspace-intro">
        <div>
          <span className="panel-kicker">DIAGNOSTICS ONLY</span>
          <h3>Raw text extraction</h3>
          <p>
            Upload a PDF or DOCX to see verbatim text per page, embedded image counts,
            and whether OCR was needed. This does not use AI, create a MongoDB record,
            or keep the uploaded file.
          </p>
        </div>
        <div className="metric-strip metric-strip--inline">
          <div className="metric-card">
            <span className="metric-card__label">Pages</span>
            <strong className="metric-card__value">
              {result ? (result.pageCount ?? pages.length) : '—'}
            </strong>
            <span className="metric-card__foot">Text layer by page</span>
          </div>
          <div className="metric-card metric-card--good">
            <span className="metric-card__label">Embedded images</span>
            <strong className="metric-card__value">{result ? imageCount : '—'}</strong>
            <span className="metric-card__foot">PyMuPDF image inventory</span>
          </div>
        </div>
      </div>

      <div className="section-block">
        <div className="section-heading">
          <span className="section-label">Choose a document</span>
        </div>
        <div className="filter-panel">
          <div className="controls">
            <label className="field field--inline">
              <span>File</span>
              <input
                className="input"
                type="file"
                accept=".pdf,.docx"
                onChange={handleFileChange}
              />
            </label>
            <button
              type="button"
              className="button button--small button--primary"
              disabled={!file || inspection.loading}
              onClick={handleInspect}
            >
              {inspection.loading ? <><Spinner small /> Parsing…</> : 'Inspect document'}
            </button>
            {result && (
              <button
                type="button"
                className="button button--small button--ghost"
                onClick={handleDownload}
              >
                Download raw text
              </button>
            )}
          </div>
        </div>

        {file && (
          <p className="muted">
            Selected: <strong>{file.name}</strong> · {formatBytes(file.size)}
          </p>
        )}

        {inspection.loading && (
          <div className="progress">
            <div className="progress__bar" style={{ width: `${progress}%` }} />
            <span className="progress__label">Uploading… {progress}%</span>
          </div>
        )}

        {inspection.error && (
          <ErrorAlert title="Inspection failed" onDismiss={() => inspection.setError(null)}>
            {inspection.error}
          </ErrorAlert>
        )}

        <p className="muted">
          Image details come from PyMuPDF’s page image inventory and are available for PDFs.
          DOCX files are parsed for text only. PyMuPDF reads the PDF text layer; text drawn
          inside images is not included unless OCR is enabled on the backend. A page with no
          text layer is flagged above.
        </p>
      </div>

      {result && (
        <>
          <div className="section-block">
            <div className="section-heading">
              <span className="section-label">Extraction summary</span>
            </div>
            <div className="details-grid compact">
              <div className="detail-field">
                <span className="detail-field__label">File</span>
                <span className="detail-field__value">{result.filename || '—'}</span>
              </div>
              <div className="detail-field">
                <span className="detail-field__label">Type</span>
                <span className="detail-field__value">{result.fileType || '—'}</span>
              </div>
              <div className="detail-field">
                <span className="detail-field__label">Size</span>
                <span className="detail-field__value">{formatBytes(result.sizeBytes)}</span>
              </div>
              <div className="detail-field">
                <span className="detail-field__label">Text characters</span>
                <span className="detail-field__value">{textChars}</span>
              </div>
              <div className="detail-field">
                <span className="detail-field__label">Embedded images</span>
                <span className="detail-field__value">{imageCount}</span>
              </div>
              <div className="detail-field">
                <span className="detail-field__label">Warnings</span>
                <span className="detail-field__value">{warnings.length}</span>
              </div>
            </div>

            {warnings.length > 0 && (
              <div className="notice">
                {warnings.map((warning, index) => (
                  <p key={`${warning}-${index}`} style={{ margin: 0 }}>{warning}</p>
                ))}
              </div>
            )}
          </div>

          <div className="section-block">
            <div className="section-heading">
              <span className="section-label">Raw text by page</span>
            </div>
            <div className="raw-page-list">
              {pages.map((page) => (
                <article className="raw-page-card" key={page.page}>
                  <div className="raw-page-card__head">
                    <span className="raw-page-card__title">Page {page.page}</span>
                    <div className="raw-page-card__chips">
                      <span className="source-chip">
                        {page.hasTextLayer ? 'text layer' : 'no text layer'}
                      </span>
                      {page.ocrUsed && (
                        <span className="source-chip source-chip--llm">OCR used</span>
                      )}
                      <span className="image-chip">
                        {page.images?.length || 0} image{page.images?.length === 1 ? '' : 's'}
                      </span>
                    </div>
                  </div>

                  {page.images?.length > 0 && (
                    <div className="raw-page-card__images">
                      {page.images.slice(0, 6).map((image, index) => (
                        <span
                          className="image-chip"
                          key={`${image.xref || 'image'}-${index}`}
                          title={image.bbox ? `bbox: ${image.bbox.join(', ')}` : ''}
                        >
                          xref {image.xref || '—'} · {image.width || '?'}×{image.height || '?'}
                        </span>
                      ))}
                      {page.images.length > 6 && (
                        <span className="image-chip">+{page.images.length - 6} more</span>
                      )}
                    </div>
                  )}

                  <pre className="raw-page-card__text">
                    {page.text || '[No text extracted from this page.]'}
                  </pre>
                </article>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  )
}
