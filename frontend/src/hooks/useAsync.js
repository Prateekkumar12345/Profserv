import { useCallback, useState } from 'react'

/** Tiny helper for the request/loading/error state of a single API call. */
export function useAsync() {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(false)

  const run = useCallback(async (factory) => {
    setLoading(true)
    setError(null)
    try {
      const result = await factory()
      setData(result)
      return result
    } catch (err) {
      setError(err.message || 'The request failed.')
      setData(null)
      return null
    } finally {
      setLoading(false)
    }
  }, [])

  return { data, error, loading, run, setData, setError }
}
