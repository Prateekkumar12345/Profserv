export default function ErrorAlert({ title = 'Extraction failed', children, onDismiss }) {
  return (
    <div className="alert alert--error" role="alert">
      <div>
        <strong>{title}</strong>
        <p>{children}</p>
      </div>
      {onDismiss && (
        <button type="button" className="icon-button" onClick={onDismiss} aria-label="Dismiss">
          ×
        </button>
      )}
    </div>
  )
}
