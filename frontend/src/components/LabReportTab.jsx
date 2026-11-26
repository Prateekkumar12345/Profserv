import { useState } from 'react'
import { copyText, downloadFile } from '../utils/format'

function ReferenceCell({ interval }) {
  if (!interval) return <span className="muted">—</span>
  return (
    <div>
      <span className={`pill pill--${interval.type.toLowerCase()}`}>{interval.type}</span>
      <div className="reference-text">{interval.displayText || '—'}</div>
    </div>
  )
}

export default function LabReportTab({ result }) {
  const [showJson, setShowJson] = useState(false)
  const [copied, setCopied] = useState(false)
  const report = result.labReport
  const sections = report?.reportSections || []
  const json = JSON.stringify(report ?? {}, null, 2)

  const handleCopy = async () => {
    setCopied(await copyText(json))
    window.setTimeout(() => setCopied(false), 2000)
  }

  if (!report) return <p className="empty-state">No structured report was produced.</p>

  return (
    <div className="tab-content">
      <div className="toolbar">
        <button type="button" className="button button--small" onClick={() => setShowJson((v) => !v)}>
          {showJson ? 'Show table view' : 'View JSON'}
        </button>
        {showJson && (
          <>
            <button type="button" className="button button--small" onClick={handleCopy}>
              {copied ? 'Copied ✓' : 'Copy JSON'}
            </button>
            <button
              type="button"
              className="button button--small button--ghost"
              onClick={() =>
                downloadFile(`${result.filename.replace(/\.[^.]+$/, '')}.labreport.json`, json)
              }
            >
              Download JSON
            </button>
          </>
        )}
      </div>

      {showJson ? (
        <pre className="json-view">{json}</pre>
      ) : sections.length === 0 ? (
        <p className="empty-state">No investigation rows were recognized in this document.</p>
      ) : (
        sections.map((section, index) => (
          <div key={index} className="section-block">
            <div className="section-heading">
              <h3>{section.sectionName}</h3>
              {section.profileName && <span className="badge">{section.profileName}</span>}
              {section.specimen && <span className="badge badge--soft">{section.specimen}</span>}
            </div>
            {section.interpretation && <p className="muted">{section.interpretation}</p>}
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Investigation</th>
                    <th>Result</th>
                    <th>Reference interval</th>
                    <th>Method / code</th>
                  </tr>
                </thead>
                <tbody>
                  {section.investigations.map((item, itemIndex) => (
                    <tr key={itemIndex}>
                      <td>
                        <strong>{item.investigationName}</strong>
                        {item.rawLine && <div className="raw-line">{item.rawLine}</div>}
                      </td>
                      <td><code>{item.result?.displayValue ?? '—'}</code></td>
                      <td><ReferenceCell interval={item.biologicalReferenceInterval} /></td>
                      <td className="muted">
                        {[item.method, item.investigationCode].filter(Boolean).join(' · ') || '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ))
      )}
    </div>
  )
}
