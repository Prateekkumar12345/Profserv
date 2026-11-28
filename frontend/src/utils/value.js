export function stringify(value) {
  if (value === null || value === undefined) return ''
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

export function parseInput(raw) {
  const trimmed = String(raw ?? '').trim()
  if (/^[{[]/.test(trimmed) && /[}\]]$/.test(trimmed)) {
    try {
      return JSON.parse(trimmed)
    } catch {
      // Let the backend validate malformed JSON as a plain string.
    }
  }
  return raw
}
