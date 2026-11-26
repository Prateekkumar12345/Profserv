import { useState } from 'react'
import { copyText, downloadFile } from '../utils/format'

export default function TextTab({ result }) {
  const [copied, setCopied] = useState(false)
  const text = result.rawText || ''

  const handleCopy = async () => {
    setCopied(await copyText(text))
    window.setTimeout(() => setCopied(false), 2000)
  }

  return (
    <div className="tab-content">
      <div className="toolbar">
        <button type="button" className="button button--small" onClick={handleCopy} disabled={!text}>
          {copied ? 'Copied ✓' : 'Copy text'}
        </button>
        <button
          type="button"
          className="button button--small button--ghost"
          onClick={() =>
            downloadFile(`${result.filename.replace(/\.[^.]+$/, '')}.txt`, text, 'text/plain')
          }
          disabled={!text}
        >
          Download .txt
        </button>
        <span className="toolbar__info">{text.length.toLocaleString()} characters</span>
      </div>
      {text ? (
        <pre className="raw-text">{text}</pre>
      ) : (
        <p className="empty-state">No raw text was extracted from this document.</p>
      )}
    </div>
  )
}
