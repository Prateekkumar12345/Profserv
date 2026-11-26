import { formatBytes, formatNumber } from '../utils/format'

function Stat({ label, value }) {
  return (
    <div className="stat">
      <span className="stat__value">{value}</span>
      <span className="stat__label">{label}</span>
    </div>
  )
}

function Field({ label, value }) {
  return (
    <div className="detail-field">
      <span className="detail-field__label">{label}</span>
      <span className="detail-field__value">{value || '—'}</span>
    </div>
  )
}

export default function OverviewTab({ result }) {
  const report = result.labReport
  const details = report?.reportDetails || {}
  const investigations = (report?.reportSections || []).reduce(
    (total, section) => total + (section.investigations?.length || 0),
    0,
  )

  return (
    <div className="tab-content">
      <div className="stats-grid">
        <Stat label="Pages" value={formatNumber(result.pageCount ?? 1)} />
        <Stat label="Lines" value={formatNumber(result.lines?.length)} />
        <Stat label="Investigations" value={formatNumber(investigations)} />
        <Stat label="File size" value={formatBytes(result.sizeBytes)} />
      </div>

      <div className="section-block">
        <h3>Patient & report details</h3>
        <div className="details-grid">
          <Field label="Patient name" value={details.patientName} />
          <Field label="Patient code" value={details.patientCode} />
          <Field label="OP ID" value={details.opId} />
          <Field label="Lab ID" value={details.labId} />
          <Field label="Referring doctor" value={details.referringDoctor} />
          <Field label="Age" value={details.age ?? null} />
          <Field label="Gender" value={details.gender} />
          <Field label="Sample collected" value={details.sampleCollectionDate} />
          <Field label="Reporting date" value={details.reportingDate} />
          <Field label="Lab address" value={report?.labAddress} />
        </div>
      </div>

      {(report?.interpretation || result.warnings?.length > 0) && (
        <div className="section-block">
          {report?.interpretation && (
            <div className="callout">
              <strong>Interpretation</strong>
              <p>{report.interpretation}</p>
            </div>
          )}
          {result.warnings?.length > 0 && (
            <div className="callout callout--warning">
              <strong>Extraction warnings</strong>
              <ul>
                {result.warnings.map((warning, index) => <li key={index}>{warning}</li>)}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
