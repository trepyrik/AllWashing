import axios from 'axios'

import { ACCESS_TOKEN_KEY, REFRESH_TOKEN_KEY } from '@/stores/auth'

export const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000',
  timeout: 10_000,
})

let refreshRequest: Promise<string> | null = null

async function refreshAccessToken(): Promise<string> {
  const refreshToken = localStorage.getItem(REFRESH_TOKEN_KEY)
  if (!refreshToken) throw new Error('No refresh token')
  const response = await axios.post<{
    access_token: string
    refresh_token: string
  }>(`${api.defaults.baseURL}/api/v1/auth/refresh`, { refresh_token: refreshToken })
  localStorage.setItem(ACCESS_TOKEN_KEY, response.data.access_token)
  localStorage.setItem(REFRESH_TOKEN_KEY, response.data.refresh_token)
  return response.data.access_token
}

api.interceptors.request.use((config) => {
  const token = localStorage.getItem(ACCESS_TOKEN_KEY)
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const url = String(error.config?.url ?? '')
    const isAuthRequest = url.includes('/api/v1/auth/')
    if (error.response?.status === 401 && !isAuthRequest && !error.config?._retried) {
      try {
        refreshRequest ??= refreshAccessToken()
        const token = await refreshRequest
        error.config._retried = true
        error.config.headers.Authorization = `Bearer ${token}`
        return await api.request(error.config)
      } catch {
        localStorage.removeItem(ACCESS_TOKEN_KEY)
        localStorage.removeItem(REFRESH_TOKEN_KEY)
        window.dispatchEvent(new Event('allwashing:unauthorized'))
      } finally {
        refreshRequest = null
      }
    }
    return Promise.reject(error)
  },
)
