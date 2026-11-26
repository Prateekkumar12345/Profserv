import { useCallback, useEffect, useRef, useState } from 'react'
import { extractBatch, extractSingle } from '../api/extraction'

const initialState = {
  status: 'idle',
  data: null,
  error: null,
  progress: 0,
}

export function useExtraction() {
  const [state, setState] = useState(initialState)
  const abortRef = useRef(null)

  useEffect(() => () => abortRef.current?.abort(), [])

  const extract = useCallback(async (files, { batch = false } = {}) => {
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller

    setState({ ...initialState, status: 'uploading' })

    try {
      const data = batch
        ? await extractBatch(files, {
            signal: controller.signal,
            onProgress: (progress) =>
              setState((current) => ({ ...current, progress })),
          })
        : await extractSingle(files[0], {
            signal: controller.signal,
            onProgress: (progress) =>
              setState((current) => ({ ...current, progress })),
          })

      setState({ status: 'success', data, error: null, progress: 100 })
      return data
    } catch (error) {
      if (error.name === 'CanceledError' || error.code === 'ERR_CANCELED') {
        setState(initialState)
        return null
      }
      setState({ status: 'error', data: null, error: error.message, progress: 0 })
      return null
    }
  }, [])

  const reset = useCallback(() => {
    abortRef.current?.abort()
    setState(initialState)
  }, [])

  return { ...state, extract, reset }
}
