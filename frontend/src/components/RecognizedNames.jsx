import { useId, useState } from 'react'

export default function RecognizedNames({ fieldCode, names = [] }) {
  const [open, setOpen] = useState(false)
  const panelId = useId()
  const values = Array.isArray(names)
    ? names.map((name) => String(name).trim()).filter(Boolean)
    : []

  return (
    <div className="recognized-names">
      <button
        type="button"
        className="button button--small button--ghost"
        aria-expanded={open}
        aria-controls={panelId}
        aria-label={`Recognized names for ${fieldCode}`}
        onClick={() => setOpen((current) => !current)}
      >
        Recognized names ({values.length}) {open ? '⌃' : '⌄'}
      </button>

      {open && (
        <div className="recognized-names__panel" id={panelId}>
          <span className="micro-label">recognizedNames · Array ({values.length})</span>
          {values.length ? (
            <ol className="recognized-names__list">
              {values.map((name, index) => (
                <li key={`${name}-${index}`}>
                  <code>{name}</code>
                </li>
              ))}
            </ol>
          ) : (
            <p className="muted">No recognized names configured for this master field.</p>
          )}
          <p className="recognized-names__hint">
            Aliases from the master definition that the AI may match in the report.
          </p>
        </div>
      )}
    </div>
  )
}
