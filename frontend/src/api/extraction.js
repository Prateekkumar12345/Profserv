import api from './client'

const EXTRACT_PATH = '/api/v1/extract'

function progressHandler(onProgress) {
  if (!onProgress) return undefined
  return (event) => {
    if (!event.total) return
    onProgress(Math.round((event.loaded * 100) / event.total))
  }
}

export async function extractSingle(file, { onProgress, signal } = {}) {
  const form = new FormData()
  form.append('file', file)

  const { data } = await api.post(EXTRACT_PATH, form, {
    onUploadProgress: progressHandler(onProgress),
    signal,
  })
  return data
}

export async function extractBatch(files, { onProgress, signal } = {}) {
  const form = new FormData()
  files.forEach((file) => form.append('files', file))

  const { data } = await api.post(`${EXTRACT_PATH}/batch`, form, {
    onUploadProgress: progressHandler(onProgress),
    signal,
  })
  return data
}

export async function checkHealth() {
  const { data } = await api.get('/api/v1/health')
  return data
}
