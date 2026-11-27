export function formatBytes(bytes = 0) {
  if (!bytes) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1)
  const value = bytes / 1024 ** index
  return `${value.toFixed(value >= 10 || index === 0 ? 0 : 1)} ${units[index]}`
}

export function formatNumber(value) {
  if (value === null || value === undefined) return '—'
  return typeof value === 'number' ? value.toLocaleString() : String(value)
}

export function formatReferenceRange(range) {
  if (!range) return ''
  const min = range.min
  const max = range.max
  const unit = range.unit ? ` ${range.unit}` : ''
  if (min !== null && min !== undefined && max !== null && max !== undefined) {
    return `${min} – ${max}${unit}`
  }
  if (min !== null && min !== undefined) return `≥ ${min}${unit}`
  if (max !== null && max !== undefined) return `≤ ${max}${unit}`
  return range.displayText || '—'
}

export function downloadFile(filename, content, type = 'application/json') {
  const blob = new Blob([content], { type })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    return false
  }
}
