import api from './client'

/** Raw PDF/DOCX text inspection for the diagnostics page. */
export async function inspectDocument(file, { onProgress, signal } = {}) {
  const form = new FormData()
  form.append('file', file)

  const { data } = await api.post('/api/v1/extract/inspect', form, {
    onUploadProgress: (event) => {
      if (onProgress && event.total) {
        onProgress(Math.round((event.loaded * 100) / event.total))
      }
    },
    signal,
  })
  return data
}
