import api from './client'

let contextHeaders = {}

/** Optional org/user identity sent with every /api management request. */
export function setRequestContext({ organizationId, userId } = {}) {
  const headers = {}
  if (organizationId && String(organizationId).trim()) {
    headers['X-Organization-Id'] = String(organizationId).trim()
  }
  if (userId && String(userId).trim()) {
    headers['X-User-Id'] = String(userId).trim()
  }
  contextHeaders = headers
}

async function request(config) {
  const response = await api.request({
    ...config,
    headers: { ...contextHeaders, ...(config.headers || {}) },
  })
  return response.data
}

const ENTITY_PATH = '/api/document-management'
const MASTER_PATH = '/api/document-master-data'
const PROMPT_PATH = '/api/prompt-master'
const PROCESSING_PATH = '/api/document-processing'
const RECORD_PATH = '/api/document-records'

// --- Entity-based document management -------------------------------------
export function listAllEntities() {
  return request({ method: 'get', url: `${ENTITY_PATH}/entities` })
}

export function listEntities(entityType, params = {}) {
  return request({
    method: 'get',
    url: `${ENTITY_PATH}/entities/${encodeURIComponent(entityType)}`,
    params,
  })
}

export function getEntityDocuments(entityType, entityId, params = {}) {
  return request({
    method: 'get',
    url: `${ENTITY_PATH}/entities/${encodeURIComponent(entityType)}/${encodeURIComponent(entityId)}/documents`,
    params,
  })
}

// --- Master data -----------------------------------------------------------
export function listMasters(documentType) {
  return request({ method: 'get', url: MASTER_PATH, params: { documentType } })
}

export function getMaster(documentMasterId) {
  return request({
    method: 'get',
    url: `${MASTER_PATH}/${encodeURIComponent(documentMasterId)}`,
  })
}

export function updateMasterFields(documentMasterId, payload) {
  return request({
    method: 'put',
    url: `${MASTER_PATH}/${encodeURIComponent(documentMasterId)}/fields`,
    data: payload,
  })
}

// --- Prompt master ---------------------------------------------------------
export function listPrompts(latestOnly = true) {
  return request({ method: 'get', url: PROMPT_PATH, params: { latestOnly } })
}

// --- Upload & processing ---------------------------------------------------
export function uploadDocument(
  { file, documentMasterId, entityName, entityType, entityId },
  onProgress,
) {
  const form = new FormData()
  form.append('file', file)
  form.append('documentMasterId', documentMasterId)
  if (entityType && entityId) {
    form.append('entityType', entityType)
    form.append('entityId', String(entityId))
  }
  if (entityName && String(entityName).trim()) {
    form.append('entityName', String(entityName).trim())
  }

  return request({
    method: 'post',
    url: `${PROCESSING_PATH}/upload`,
    data: form,
    onUploadProgress: onProgress
      ? (event) => {
          if (event.total) {
            onProgress(Math.round((event.loaded * 100) / event.total))
          }
        }
      : undefined,
  })
}

export function getJobStatus(processingJobId) {
  return request({
    method: 'get',
    url: `${PROCESSING_PATH}/jobs/${encodeURIComponent(processingJobId)}`,
  })
}

// --- Records, corrections and review --------------------------------------
export function getRecord(documentRecordId) {
  return request({
    method: 'get',
    url: `${RECORD_PATH}/${encodeURIComponent(documentRecordId)}`,
  })
}

/** Fetch the original PDF with AI-extracted fields circled; returns a blob URL. */
export async function getAnnotatedPdf(documentRecordId) {
  const response = await api.request({
    method: 'get',
    url: `${RECORD_PATH}/${encodeURIComponent(documentRecordId)}/annotated-pdf`,
    responseType: 'blob',
    headers: { ...contextHeaders },
  })
  return {
    url: URL.createObjectURL(new Blob([response.data], { type: 'application/pdf' })),
    markedFields: Number(response.headers?.['x-annotated-fields'] || 0),
    marks: Number(response.headers?.['x-annotation-marks'] || 0),
  }
}

export function correctField(documentRecordId, fieldCode, correctedValue, comments) {
  return request({
    method: 'patch',
    url: `${RECORD_PATH}/${encodeURIComponent(documentRecordId)}/fields/${encodeURIComponent(fieldCode)}`,
    data: { correctedValue, comments: comments || undefined },
  })
}

export function revalidateField(documentRecordId, fieldCode) {
  return request({
    method: 'post',
    url: `${RECORD_PATH}/${encodeURIComponent(documentRecordId)}/fields/${encodeURIComponent(fieldCode)}/revalidate`,
  })
}

export function approveDocument(documentRecordId) {
  return request({ method: 'post', url: `${RECORD_PATH}/${encodeURIComponent(documentRecordId)}/approve` })
}

export function rejectDocument(documentRecordId) {
  return request({ method: 'post', url: `${RECORD_PATH}/${encodeURIComponent(documentRecordId)}/reject` })
}

export function reprocessDocument(documentRecordId) {
  return request({ method: 'post', url: `${RECORD_PATH}/${encodeURIComponent(documentRecordId)}/reprocess` })
}
