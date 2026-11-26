function countByStatus(fields, status) {
  return fields.filter((field) => field.aiValidationResult?.status === status).length
}

export default function ReviewMetrics({ fields = [], markedFields = 0 }) {
  const valid = countByStatus(fields, 'VALID')
  const invalid = countByStatus(fields, 'INVALID')
  const corrected = fields.filter((field) => field.correction).length
  const confidences = fields
    .map((field) => field.confidenceScore)
    .filter((value) => typeof value === 'number' && Number.isFinite(value))
  const confidence = confidences.length
    ? Math.round((confidences.reduce((sum, value) => sum + value, 0) / confidences.length) * 100)
    : null

  return (
    <div className="metric-strip" aria-label="Extraction overview">
      <div className="metric-card">
        <span className="metric-card__label">Fields extracted</span>
        <strong className="metric-card__value">{fields.length}</strong>
        <span className="metric-card__foot">
          {markedFields > 0 ? `${markedFields} circled in PDF` : 'Master-aligned values'}
        </span>
      </div>

      <div className={`metric-card ${invalid ? 'metric-card--warn' : 'metric-card--good'}`}>
        <span className="metric-card__label">Datatype valid</span>
        <strong className="metric-card__value">
          {valid}
          <small>/{fields.length}</small>
        </strong>
        <span className="metric-card__foot">
          {invalid ? `${invalid} invalid type${invalid === 1 ? '' : 's'}` : 'Datatype check only'}
        </span>
        <span className="metric-card__bar">
          <span style={{ width: `${fields.length ? (valid / fields.length) * 100 : 0}%` }} />
        </span>
      </div>

      <div className="metric-card">
        <span className="metric-card__label">Corrected by reviewer</span>
        <strong className="metric-card__value">{corrected}</strong>
        <span className="metric-card__foot">Captured as ground truth</span>
      </div>

      <div className="metric-card">
        <span className="metric-card__label">Average AI confidence</span>
        <strong className="metric-card__value">
          {confidence == null ? '—' : `${confidence}%`}
        </strong>
        <span className="metric-card__foot">
          {confidence == null ? 'No scores supplied' : 'Use with source evidence'}
        </span>
        {confidence != null && (
          <span className="metric-card__bar">
            <span style={{ width: `${confidence}%` }} />
          </span>
        )}
      </div>
    </div>
  )
}
