import ErrorAlert from './ErrorAlert'
import FileUploader from './FileUploader'
import ResultsPanel from './ResultsPanel'
import { useExtraction } from '../hooks/useExtraction'

export default function ExtractionView() {
  const { status, data, error, progress, extract, reset } = useExtraction()
  const busy = status === 'uploading'

  return (
    <>
      {error && (
        <ErrorAlert onDismiss={reset} title="Could not extract the document">
          {error}
        </ErrorAlert>
      )}

      <FileUploader
        onExtract={extract}
        onClear={reset}
        status={status}
        progress={progress}
        busy={busy}
      />

      <ResultsPanel data={data} />

      {status === 'idle' && !data && (
        <div className="empty-hint">
          <span className="empty-hint__icon">🧪</span>
          <div>
            <strong>Nothing extracted yet</strong>
            <p>Add a PDF or DOCX file above and click Extract to see the results here.</p>
          </div>
        </div>
      )}
    </>
  )
}
