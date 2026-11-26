import { useEffect, useState } from 'react'
import ErrorAlert from './ErrorAlert'
import LabReportTab from './LabReportTab'
import OverviewTab from './OverviewTab'
import Tabs from './Tabs'
import TextTab from './TextTab'

export default function ResultsPanel({ data }) {
  const [active, setActive] = useState('overview')
  const [selected, setSelected] = useState(0)

  useEffect(() => {
    setSelected(0)
    setActive('overview')
  }, [data])

  const results = Array.isArray(data?.results) ? data.results : data ? [data] : []
  const failed = Array.isArray(data?.failed) ? data.failed : []
  const result = results[selected]

  if (!result && failed.length === 0) return null

  const investigationCount = (result?.labReport?.reportSections || []).reduce(
    (total, section) => total + (section.investigations?.length || 0),
    0,
  )

  const tabs = [
    { id: 'overview', label: 'Overview' },
    { id: 'text', label: 'Raw text' },
    { id: 'lab', label: 'Lab report', count: investigationCount },
  ]

  return (
    <section className="card results">
      <div className="card__header">
        <div>
          <h2>Extraction results</h2>
          <p>Review every extracted field below.</p>
        </div>
        {results.length > 0 && (
          <select
            className="select"
            value={selected}
            onChange={(event) => setSelected(Number(event.target.value))}
            aria-label="Select result file"
          >
            {results.map((item, index) => (
              <option key={`${item.filename}-${index}`} value={index}>
                {item.filename} ({item.fileType?.toUpperCase()})
              </option>
            ))}
          </select>
        )}
      </div>

      {failed.length > 0 && (
        <ErrorAlert title={`${failed.length} file(s) could not be extracted`}>
          {failed.map((item) => `${item.filename}: ${item.error}`).join(' | ')}
        </ErrorAlert>
      )}

      {result && (
        <>
          <Tabs tabs={tabs} active={active} onChange={setActive} />
          {active === 'overview' && <OverviewTab result={result} />}
          {active === 'text' && <TextTab result={result} />}
          {active === 'lab' && <LabReportTab result={result} />}
        </>
      )}
    </section>
  )
}
