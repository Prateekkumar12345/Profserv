import axios from 'axios'

const baseURL = import.meta.env.VITE_API_URL || 'http://localhost:8000'

const api = axios.create({
  baseURL,
  timeout: 180000,
})

api.interceptors.response.use(
  (response) => response,
  (error) => {
    let message = 'Something went wrong while contacting the extraction API.'

    if (error.response) {
      const data = error.response.data

      if (typeof data?.detail === 'string') {
        message = data.detail
      } else if (Array.isArray(data?.detail)) {
        message = data.detail
          .map((item) => (typeof item === 'string' ? item : item.msg || JSON.stringify(item)))
          .join('; ')
      } else if (Array.isArray(data?.errors)) {
        message = data.errors.map((item) => `${item.field}: ${item.message}`).join('; ')
      } else {
        message = `Request failed with status ${error.response.status}`
      }
    } else if (error.code === 'ECONNABORTED') {
      message = 'The request timed out. Try a smaller file.'
    } else if (error.code === 'ERR_NETWORK') {
      message = `Cannot reach the API at ${baseURL}. Is the FastAPI server running?`
    } else if (error.message) {
      message = error.message
    }

    return Promise.reject(new Error(message))
  },
)

export default api
