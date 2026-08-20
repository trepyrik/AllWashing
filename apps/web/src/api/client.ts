import axios from 'axios'

import { ACCESS_TOKEN_KEY } from '@/stores/auth'

export const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000',
  timeout: 10_000,
})

api.interceptors.request.use((config) => {
  const token = localStorage.getItem(ACCESS_TOKEN_KEY)
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

api.interceptors.response.use(
  (response) => response,
  (error) => {
    const url = String(error.config?.url ?? '')
    const isAuthRequest = url.includes('/api/v1/auth/')
    if (error.response?.status === 401 && !isAuthRequest) {
      window.dispatchEvent(new Event('allwashing:unauthorized'))
    }
    return Promise.reject(error)
  },
)
